import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from hisba_ai.config import get_settings
from hisba_ai.domain.errors import HisbaAiError
from hisba_ai.entrypoints.api.app import create_app
from hisba_ai.entrypoints.api.schemas import CheckReportOut
from hisba_ai.entrypoints.container import Container, build_extractor, configure_logging
from hisba_ai.evaluation.dataset import DatasetError, load_dataset
from hisba_ai.evaluation.report import format_report
from hisba_ai.evaluation.runner import EvalReport, run_evaluation
from hisba_ai.infrastructure.image.preprocessor import ImageSettings, PillowImagePreprocessor

app = typer.Typer(no_args_is_help=True, help="hisba-ai: promotion checks")


@app.command()
def serve() -> None:
    """Run the HTTP API (Swagger at /docs)."""
    settings = get_settings()
    configure_logging(settings.log_level)
    uvicorn.run(create_app(settings), host=settings.api.host, port=settings.api.port)


@app.command()
def openapi(out: Path = Path("openapi.json")) -> None:
    """Write the OpenAPI spec for frontend type generation (no network, no keys needed).

    Example: npx openapi-typescript openapi.json -o app/types/hisba-ai.d.ts
    """
    spec = create_app(get_settings()).openapi()
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    typer.echo(f"wrote {out} ({len(spec['paths'])} paths)")


@app.command()
def evaluate(
    dataset: Annotated[Path, typer.Argument(help="Folder of labeled photos (eval/README.md)")],
    out: Annotated[Path | None, typer.Option(help="Write the full JSON report here")] = None,
    delay: Annotated[float, typer.Option(help="Seconds between photos (free-tier limits)")] = 0.0,
    limit: Annotated[int | None, typer.Option(help="Only the first N cases")] = None,
    min_accuracy: Annotated[
        float | None, typer.Option(help="Exit 1 if case accuracy is below this (0..1), for CI")
    ] = None,
) -> None:
    """Score the vision model on labeled price-tag photos (calls the real model; costs quota)."""
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        cases = load_dataset(dataset)
    except DatasetError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(code=2) from None
    if not cases:
        typer.echo(f"error: no labeled photos in {dataset}", err=True)
        raise typer.Exit(code=2)
    if limit is not None:
        cases = cases[:limit]

    async def run() -> EvalReport:
        extractor, close = build_extractor(settings.llm)
        try:
            return await run_evaluation(
                cases,
                preprocessor=PillowImagePreprocessor(
                    ImageSettings(
                        max_side=settings.image.max_side,
                        min_side=settings.image.min_side,
                        jpeg_quality=settings.image.jpeg_quality,
                    )
                ),
                extractor=extractor,
                sites=sorted(set(settings.site_hosts.values())),
                delay_seconds=delay,
            )
        finally:
            await close()

    report = asyncio.run(run())
    typer.echo(format_report(report))
    if out is not None:
        out.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        typer.echo(f"wrote {out}")
    accuracy = report.summary.case_accuracy
    if min_accuracy is not None and (accuracy is None or accuracy < min_accuracy):
        raise typer.Exit(code=1)


@app.command()
def check(photo: Path) -> None:
    """Check one photo from disk and print the JSON report (calls hisba-main and the model)."""
    settings = get_settings()
    configure_logging(settings.log_level)

    data = photo.read_bytes()

    async def run() -> CheckReportOut:
        container = Container(settings)
        await container.start()
        try:
            return CheckReportOut.of(await container.use_cases.check_photo.execute(data))
        finally:
            await container.stop()

    try:
        report = asyncio.run(run())
    except HisbaAiError as e:  # expected failures: a message, not a traceback
        typer.echo(f"error: {type(e).__name__}: {e}", err=True)
        raise typer.Exit(code=1) from None
    text = json.dumps(report.model_dump(mode="json", by_alias=True), ensure_ascii=False, indent=2)
    # Always UTF-8: a redirected stdout on Windows defaults to cp1252 and cannot encode Cyrillic.
    sys.stdout.buffer.write(text.encode("utf-8") + b"\n")
    sys.stdout.flush()


if __name__ == "__main__":
    app()
