import asyncio
import json
import sys
from pathlib import Path

import typer
import uvicorn

from hisba_ai.config import get_settings
from hisba_ai.domain.errors import HisbaAiError
from hisba_ai.entrypoints.api.app import create_app
from hisba_ai.entrypoints.api.schemas import CheckReportOut
from hisba_ai.entrypoints.container import Container, configure_logging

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
