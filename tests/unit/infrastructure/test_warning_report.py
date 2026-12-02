"""The warning-report adapters: the Kafka message contract, the real PDF renderer, the mailers."""

import json
import smtplib
from decimal import Decimal
from email import message_from_bytes
from pathlib import Path
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

import pytest

from hisba_ai.application.grounded import AnswerSource, GroundedText
from hisba_ai.application.report_text_uz import UzbekReportWriter
from hisba_ai.application.report_warning import ReportPromotionWarning
from hisba_ai.config import Settings
from hisba_ai.domain.errors import DeliveryError
from hisba_ai.domain.ports import Attachment, OutgoingMail
from hisba_ai.domain.warning import FakeDiscountType, PromotionWarning
from hisba_ai.entrypoints.container import build_mailer, build_use_cases
from hisba_ai.infrastructure.hisba_main.schemas import WarningPromotionMessageDto
from hisba_ai.infrastructure.mail.mailers import OutboxMailer, SmtpMailer, SmtpSettings
from hisba_ai.infrastructure.pdf.warning_pdf import PdfDossierRenderer, _blocks
from tests.fakes import (
    InMemoryCatalog,
    InMemoryHistory,
    InMemoryPromotions,
    PassThroughPreprocessor,
    RecordingMailer,
    StubCodes,
    StubExplainer,
    StubExtractor,
)

# A real record of the warning-promotion topic, as hisba-main published it.
FIXTURE = Path(__file__).parents[2] / "fixtures" / "warning_promotion.json"
TZ = ZoneInfo("Asia/Tashkent")


def real_warning() -> PromotionWarning:
    return WarningPromotionMessageDto.model_validate_json(FIXTURE.read_bytes()).to_domain()


# ---------------------------------------------------------------- message contract
def test_real_message_parses() -> None:
    w = real_warning()
    assert w.message_id == "2d17863c-4ee9-4f21-a0fe-2f6cdd75c463"
    assert w.sent_by is not None and w.sent_by.full_name == "Super admin"
    fd = w.fake_discount
    assert fd.types == (
        FakeDiscountType.PRICE_RAISED_BEFORE_DISCOUNT,
        FakeDiscountType.INFLATED_OLD_PRICE,
    )
    e = fd.evidence
    assert e.claimed_old_amount == Decimal(2_689_000)
    assert e.raise_percent == Decimal("38.26")
    assert e.raised_at is not None and e.raised_at.tzinfo is not None
    assert w.promotion.id == e.promotion_id
    assert len(w.promotion.history) == 46


def test_unknown_signal_types_are_ignored() -> None:
    data = json.loads(FIXTURE.read_text("utf-8"))
    data["fakeDiscount"]["types"] = ["INFLATED_OLD_PRICE", "SOMETHING_NEW"]
    w = WarningPromotionMessageDto.model_validate(data).to_domain()
    assert w.fake_discount.types == (FakeDiscountType.INFLATED_OLD_PRICE,)


# ---------------------------------------------------------------- PDF
def renderer() -> PdfDossierRenderer:
    return PdfDossierRenderer(UzbekReportWriter(TZ), TZ)


def use_case(settings: Settings, analyst: StubExplainer) -> ReportPromotionWarning:
    return build_use_cases(
        settings,
        catalog=InMemoryCatalog(),
        history=InMemoryHistory(),
        promotions=InMemoryPromotions(),
        extractor=StubExtractor(),
        explainer=StubExplainer(),
        analyst=analyst,
        codes=StubCodes(),
        preprocessor=PassThroughPreprocessor(),
        mailer=RecordingMailer(),
        renderer=renderer(),
    ).report_warning


async def test_real_message_renders_to_pdf(settings: Settings) -> None:
    analysis = "Xulosa.\n\nDalillar:\n• Birinchi <dalil> & belgi.\n• Ikkinchi.\n\nOxiri."
    document = await use_case(settings, StubExplainer(text=analysis)).prepare(real_warning())

    assert document.dossier.analysis.source is AnswerSource.AI
    assert document.pdf.startswith(b"%PDF-")
    assert document.pdf.rstrip().endswith(b"%%EOF")
    assert document.pdf.count(b"/Type /Page\n") >= 3  # summary, evidence + charts, history
    assert len(document.pdf) > 50_000  # two embedded charts


async def test_pdf_with_template_analysis_and_no_history(settings: Settings) -> None:
    from dataclasses import replace

    w = real_warning()
    bare = replace(w, promotion=replace(w.promotion, history=()))
    dossier = (await use_case(settings, StubExplainer(text="")).prepare(bare)).dossier
    assert dossier.analysis.source is AnswerSource.TEMPLATE

    pdf = renderer().render_sync(replace(dossier, analysis=GroundedText("", AnswerSource.TEMPLATE)))
    assert pdf.startswith(b"%PDF-")


def test_analysis_text_is_split_into_paragraphs_and_bullets() -> None:
    text = "Birinchi qator\ndavomi.\n\nDalillar:\n• bir\n- ikki\nNima uchun: chunki."
    assert _blocks(text) == [
        "Birinchi qator davomi.",
        "Dalillar:",
        "• bir",
        "- ikki",
        "Nima uchun: chunki.",
    ]


# ---------------------------------------------------------------- mail
MAIL = OutgoingMail(
    to=("a@example.uz", "b@example.uz"),
    subject="Hisba: soxta chegirma ogohlantirishi - Смартфон POCO",
    text="Salom",
    attachments=(Attachment("report.pdf", b"%PDF-1.4 data", "application/pdf"),),
)


async def test_outbox_writes_mail_and_attachment(tmp_path: Path) -> None:
    await OutboxMailer(tmp_path, "Hisba <noreply@hisba.uz>").send(MAIL)

    pdf, eml = _outbox_files(tmp_path)
    assert pdf == b"%PDF-1.4 data"
    message = message_from_bytes(eml)
    assert message["To"] == "a@example.uz, b@example.uz"
    parts = [p.get_filename() for p in message.walk() if p.get_filename()]
    assert parts == ["report.pdf"]


def _outbox_files(directory: Path) -> tuple[bytes, bytes]:
    [eml] = list(directory.glob("*.eml"))
    return (directory / "report.pdf").read_bytes(), eml.read_bytes()


class FakeSmtp:
    instances: ClassVar[list["FakeSmtp"]] = []

    def __init__(self, host: str, port: int, timeout: float, **_: Any) -> None:
        self.host, self.port = host, port
        self.calls: list[str] = []
        self.sent: list[Any] = []
        FakeSmtp.instances.append(self)

    def __enter__(self) -> "FakeSmtp":
        return self

    def __exit__(self, *_: object) -> None:
        self.calls.append("quit")

    def starttls(self, context: object) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        if password == "wrong":
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
        self.calls.append(f"login:{user}")

    def send_message(self, message: Any) -> None:
        self.sent.append(message)


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> type[FakeSmtp]:
    FakeSmtp.instances = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    return FakeSmtp


def gmail(password: str = "app-password") -> SmtpMailer:
    return SmtpMailer(
        SmtpSettings(
            host="smtp.gmail.com",
            sender="Hisba <hisba@gmail.com>",
            username="hisba@gmail.com",
            password=password,
        )
    )


async def test_smtp_sends_with_starttls_and_login(fake_smtp: type[FakeSmtp]) -> None:
    await gmail().send(MAIL)

    [smtp] = fake_smtp.instances
    assert (smtp.host, smtp.port) == ("smtp.gmail.com", 587)
    assert smtp.calls == ["starttls", "login:hisba@gmail.com", "quit"]
    [message] = smtp.sent
    assert message["Subject"] == MAIL.subject


async def test_smtp_rejected_login_is_a_delivery_error(fake_smtp: type[FakeSmtp]) -> None:
    with pytest.raises(DeliveryError, match="rejected the login"):
        await gmail(password="wrong").send(MAIL)


async def test_smtp_needs_recipients(fake_smtp: type[FakeSmtp]) -> None:
    with pytest.raises(DeliveryError, match="no recipients"):
        await gmail().send(OutgoingMail(to=(), subject="s", text="t"))
    assert fake_smtp.instances == []


def test_mailer_choice(settings: Settings, tmp_path: Path) -> None:
    outbox = settings.mail.model_copy(update={"outbox_dir": tmp_path})
    assert isinstance(build_mailer(outbox), OutboxMailer)
    smtp = settings.mail.model_copy(update={"smtp_host": "smtp.gmail.com"})
    assert isinstance(build_mailer(smtp), SmtpMailer)
