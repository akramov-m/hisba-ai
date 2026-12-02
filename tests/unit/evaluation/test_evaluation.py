"""The evaluation harness on synthetic photos and a stub model: no network, no real data."""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image
from typer.testing import CliRunner

from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.errors import ExtractionError, NotAPromotionError
from hisba_ai.domain.ports import Extraction
from hisba_ai.entrypoints import cli
from hisba_ai.evaluation.dataset import DatasetError, load_dataset
from hisba_ai.evaluation.report import format_report
from hisba_ai.evaluation.runner import EvalReport, run_evaluation
from hisba_ai.infrastructure.image.preprocessor import ImageSettings, PillowImagePreprocessor
from tests.fakes import StubExtractor

PREPROCESSOR = PillowImagePreprocessor(ImageSettings())


def add_case(directory: Path, name: str, expected: dict[str, object] | None = None) -> None:
    Image.new("RGB", (400, 400), "white").save(directory / f"{name}.jpg")
    body = {"is_promotion_image": True} if expected is None else expected
    (directory / f"{name}.expected.json").write_text(json.dumps(body), "utf-8")


def read(confidence: float = 0.9, **claim: object) -> Extraction:
    return Extraction(
        claim=PromotionClaim(source=ClaimSource.PHOTO, **claim),  # type: ignore[arg-type]
        confidence=confidence,
        model="stub-model",
        prompt_version="stub_v1",
    )


# ---------------------------------------------------------------- dataset
def test_dataset_loads_cases_and_ignores_templates(tmp_path: Path) -> None:
    add_case(tmp_path, "b-case", {"new_price": "29.99", "currency": "USD"})
    add_case(tmp_path, "a-case", {"promotion_start_date": None})
    (tmp_path / "_template.expected.json").write_text("{}", "utf-8")
    (tmp_path / "notes.txt").write_text("hi", "utf-8")

    cases = load_dataset(tmp_path)

    assert [c.name for c in cases] == ["a-case", "b-case"]
    assert cases[1].expected.money["new_price"] == Decimal("29.99")
    assert cases[0].expected.score_start_date and cases[0].expected.promotion_start_date is None
    assert not cases[1].expected.score_start_date


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{not json", "invalid JSON"),
        ('{"colour": "red"}', "unknown fields"),
        ('{"new_price": "abc"}', "not a number"),
        ('{"promotion_start_date": "01.12"}', "YYYY-MM-DD"),
        ("[]", "JSON object"),
    ],
)
def test_malformed_expected_files_are_reported(tmp_path: Path, content: str, message: str) -> None:
    add_case(tmp_path, "x")
    (tmp_path / "x.expected.json").write_text(content, "utf-8")

    with pytest.raises(DatasetError, match=message):
        load_dataset(tmp_path)


def test_photo_without_labels_is_an_error(tmp_path: Path) -> None:
    Image.new("RGB", (400, 400)).save(tmp_path / "lonely.jpg")

    with pytest.raises(DatasetError, match=r"missing lonely\.expected\.json"):
        load_dataset(tmp_path)


# ---------------------------------------------------------------- scoring
async def evaluate(tmp_path: Path, extractor: StubExtractor) -> EvalReport:
    return await run_evaluation(
        load_dataset(tmp_path),
        preprocessor=PREPROCESSOR,
        extractor=extractor,
        sites=["idea"],
    )


async def test_exact_reading_passes_and_models_are_recorded(tmp_path: Path) -> None:
    add_case(
        tmp_path,
        "usd",
        {"model": "ww70t-4020ee", "new_price": "29.99", "old_price": "39.99", "currency": "usd"},
    )
    extractor = StubExtractor(
        read(
            model="WW70T4020EE",
            new_price=Decimal("29.99"),
            old_price=Decimal("39.990"),
            currency="USD",
        )
    )

    report = await evaluate(tmp_path, extractor)

    assert report.summary.passed == 1 and report.summary.case_accuracy == 1.0
    assert report.summary.models == ["stub-model"]


async def test_the_2999_bug_is_caught(tmp_path: Path) -> None:
    add_case(tmp_path, "usd", {"new_price": "29.99", "currency": "USD"})
    extractor = StubExtractor(read(new_price=Decimal("2999"), currency="USD"))

    report = await evaluate(tmp_path, extractor)

    case = report.cases[0]
    assert not case.passed
    wrong = [f for f in case.fields if not f.correct]
    assert [(f.field, f.expected, f.actual) for f in wrong] == [("new_price", "29.99", "2999")]
    assert report.summary.avg_confidence_when_wrong == 0.9


async def test_reporting_a_value_the_label_does_not_show_is_a_hallucination(
    tmp_path: Path,
) -> None:
    add_case(tmp_path, "no-old-price", {"old_price": None, "new_price": "1000"})
    extractor = StubExtractor(read(old_price=Decimal(1500), new_price=Decimal(1000)))

    report = await evaluate(tmp_path, extractor)

    assert report.summary.hallucinations == 1 and report.summary.passed == 0


async def test_not_a_promotion_and_failures(tmp_path: Path) -> None:
    add_case(tmp_path, "a-scenery", {"is_promotion_image": False})
    add_case(tmp_path, "b-tag", {"new_price": "1000"})

    scenery_ok = await evaluate(tmp_path, StubExtractor(error=NotAPromotionError("no tag")))
    assert [(c.name, c.passed) for c in scenery_ok.cases] == [("a-scenery", True), ("b-tag", False)]

    broken = await evaluate(tmp_path, StubExtractor(error=ExtractionError("429")))
    assert broken.summary.extraction_failures == 2 and broken.summary.passed == 0


async def test_unreadable_image_is_counted(tmp_path: Path) -> None:
    (tmp_path / "bad.jpg").write_bytes(b"not an image")
    (tmp_path / "bad.expected.json").write_text("{}", "utf-8")

    report = await evaluate(tmp_path, StubExtractor(read()))

    assert report.summary.rejected_images == 1


async def test_report_text_lists_failures(tmp_path: Path) -> None:
    add_case(tmp_path, "usd", {"new_price": "29.99"})
    report = await evaluate(tmp_path, StubExtractor(read(new_price=Decimal("2999"))))

    text = format_report(report)

    assert "accuracy: 0.0%" in text and "new_price: expected '29.99', got '2999'" in text


# ---------------------------------------------------------------- CLI
def test_cli_evaluate_writes_report_and_gates_on_accuracy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_case(tmp_path, "usd", {"new_price": "29.99"})
    stub = StubExtractor(read(new_price=Decimal("2999")))

    async def noop() -> None:
        return None

    monkeypatch.setattr(cli, "build_extractor", lambda llm: (stub, noop))
    out = tmp_path / "run.json"

    result = CliRunner().invoke(
        cli.app, ["evaluate", str(tmp_path), "--out", str(out), "--min-accuracy", "0.9"]
    )

    assert result.exit_code == 1
    assert json.loads(out.read_text("utf-8"))["summary"]["passed"] == 0
    ok = CliRunner().invoke(cli.app, ["evaluate", str(tmp_path)])
    assert ok.exit_code == 0


def test_cli_rejects_an_empty_or_broken_dataset(tmp_path: Path) -> None:
    assert CliRunner().invoke(cli.app, ["evaluate", str(tmp_path)]).exit_code == 2
    (tmp_path / "x.jpg").write_bytes(b"x")
    assert CliRunner().invoke(cli.app, ["evaluate", str(tmp_path)]).exit_code == 2
