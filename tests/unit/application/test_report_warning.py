from dataclasses import replace
from decimal import Decimal

import pytest

from hisba_ai.application.grounded import AnswerSource
from hisba_ai.application.report_warning import ReportPromotionWarning
from hisba_ai.config import Settings
from hisba_ai.domain.errors import DeliveryError, ExplanationError
from hisba_ai.domain.product import PricePoint
from hisba_ai.domain.verdict import Verdict
from hisba_ai.domain.warning import (
    FakeDiscount,
    FakeDiscountEvidence,
    FakeDiscountType,
    PromotionWarning,
    Sender,
)
from hisba_ai.entrypoints.container import build_use_cases
from tests.conftest import daily, day, make_promotion, series
from tests.fakes import (
    InMemoryCatalog,
    InMemoryHistory,
    InMemoryPromotions,
    PassThroughPreprocessor,
    RecordingMailer,
    StubCodes,
    StubExplainer,
    StubExtractor,
    StubRenderer,
)

# 30 days at 1.0M, raised to 1.3M for two days, then "1 500 000 -> 1 200 000 (-20%)".
RAISED = series(
    daily(0, 30, 1_000_000),
    daily(30, 32, 1_300_000),
    daily(32, 36, 1_200_000, old=1_500_000),
)


def make_warning(points: list[PricePoint], start: int = 32) -> PromotionWarning:
    promotion = make_promotion(points, start)
    return PromotionWarning(
        message_id="msg-1",
        sent_at=day(40),
        sent_by=Sender(full_name="Super admin", email="admin@hisba.uz", role="ADMIN"),
        fake_discount=FakeDiscount(
            id="01a237a5-bf72-79bc-9023-802da7692534",
            status="NEW",
            types=(
                FakeDiscountType.PRICE_RAISED_BEFORE_DISCOUNT,
                FakeDiscountType.INFLATED_OLD_PRICE,
            ),
            evidence=FakeDiscountEvidence(
                promotion_id=promotion.id,
                promotion_started_at=promotion.started_at,
                promotion_amount=Decimal(1_200_000),
                currency="UZS",
                observations_before=30,
                claimed_old_amount=Decimal(1_500_000),
                claimed_discount_percent=Decimal(20),
                real_discount_percent=Decimal("-20.00"),
                lowest_price_before=Decimal(1_000_000),
                highest_price_before=Decimal(1_300_000),
                price_before_raise=Decimal(1_000_000),
                raised_price=Decimal(1_300_000),
                raise_percent=Decimal("30.00"),
                raised_at=day(30),
            ),
            detections_count=1,
            detected_at=day(39),
        ),
        promotion=promotion,
    )


class World:
    def __init__(self, settings: Settings) -> None:
        settings = settings.model_copy(
            update={"mail": settings.mail.model_copy(update={"recipients": ["a@example.uz"]})}
        )
        self.analyst = StubExplainer(text="Sayt narxlariga ko'ra aksiya qoidaga mos emas.")
        self.mailer = RecordingMailer()
        self.renderer = StubRenderer()
        self.use_case: ReportPromotionWarning = build_use_cases(
            settings,
            catalog=InMemoryCatalog(),
            history=InMemoryHistory(),
            promotions=InMemoryPromotions(),
            extractor=StubExtractor(),
            explainer=StubExplainer(),
            analyst=self.analyst,
            codes=StubCodes(),
            preprocessor=PassThroughPreprocessor(),
            mailer=self.mailer,
            renderer=self.renderer,
            clock=lambda: day(40),
        ).report_warning


@pytest.fixture
def world(settings: Settings) -> World:
    return World(settings)


async def test_warning_is_rechecked_reported_and_mailed(world: World) -> None:
    delivery = await world.use_case.execute(make_warning(RAISED))

    dossier = delivery.document.dossier
    assert dossier.report.verdict is Verdict.VIOLATION
    assert dossier.analysis.source is AnswerSource.AI
    assert delivery.recipients == ("a@example.uz",)

    [mail] = world.mailer.sent
    assert mail.to == ("a@example.uz",)
    assert "Kir yuvish mashinasi Samsung WW70T4020EE" in mail.subject
    assert "1 500 000 so'm" in mail.text  # key figures in the body
    [attachment] = mail.attachments
    assert attachment.content == b"%PDF-stub"
    assert attachment.media_type == "application/pdf"
    assert attachment.filename == "hisba-ogohlantirish-20261011-01a237a5.pdf"


async def test_analyst_gets_both_checks_as_facts(world: World) -> None:
    await world.use_case.prepare(make_warning(RAISED))

    facts = world.analyst.requests[0].facts
    assert facts["verdict"] == "violation"
    assert facts["promotion_price_above_lowest"] == "20%"
    detection = facts["hisba_main_detection"]
    assert isinstance(detection, dict)
    signals = detection["signals"]
    assert isinstance(signals, list) and len(signals) == 2
    assert "1 000 000 so'm dan 1 300 000 so'm gacha (+30%" in str(signals[0])
    evidence = detection["evidence"]
    assert isinstance(evidence, dict)
    assert evidence["claimed_old_price"] == "1 500 000 so'm"
    assert evidence["real_discount"] == "-20%"


async def test_figures_and_steps(world: World) -> None:
    dossier = (await world.use_case.prepare(make_warning(RAISED))).dossier

    figures = {f.label: f for f in dossier.figures}
    assert figures["Ko'rsatilgan eski narx"].value == "1 500 000 so'm"
    assert figures["30 kundagi eng past narx"].value == "1 000 000 so'm"
    real = figures["Haqiqiy chegirma"]
    assert real.value == "0%"
    assert real.note == "Aksiya narxi eng past narxdan 20% qimmat"

    # The price-raise signal is carried into the legal assessment.
    assert len(dossier.legal) == 6
    assert "sun'iy oshirish" in dossier.legal[0].assessment

    titles = [s.title for s in dossier.steps]
    assert titles.index("Narx ko'tarildi") < titles.index("Aksiya boshlandi")
    assert titles[-1] == "Ogohlantirish yuborildi"
    times = [s.at for s in dossier.steps if s.at is not None]
    assert times == sorted(times)


async def test_model_failure_gives_template_analysis(world: World) -> None:
    world.analyst.error = ExplanationError("quota exhausted")

    dossier = (await world.use_case.prepare(make_warning(RAISED))).dossier

    assert dossier.analysis.source is AnswerSource.TEMPLATE
    assert dossier.analysis.model is None
    assert "Dalillar:" in dossier.analysis.text
    assert dossier.signals[0] in dossier.analysis.text
    assert "Huquqiy baho:" in dossier.analysis.text
    assert dossier.legal[0].assessment in dossier.analysis.text


async def test_invented_amount_is_rejected(world: World) -> None:
    world.analyst.text = "Haqiqiy narx 950 000 so'm edi."
    dossier = (await world.use_case.prepare(make_warning(RAISED))).dossier
    assert dossier.analysis.source is AnswerSource.TEMPLATE


async def test_prepare_does_not_send(world: World) -> None:
    await world.use_case.prepare(make_warning(RAISED))
    assert world.mailer.sent == []
    assert len(world.renderer.dossiers) == 1


async def test_delivery_failure_reaches_the_caller(world: World) -> None:
    # The Kafka consumer retries on it, so it must not be swallowed.
    world.mailer.error = DeliveryError("smtp down")
    with pytest.raises(DeliveryError):
        await world.use_case.execute(make_warning(RAISED))


async def test_warning_without_raise_evidence(world: World) -> None:
    warning = make_warning(RAISED)
    fd = warning.fake_discount
    plain = replace(
        warning,
        fake_discount=replace(
            fd,
            types=(FakeDiscountType.INFLATED_OLD_PRICE,),
            evidence=replace(fd.evidence, raised_at=None, raised_price=None, raise_percent=None),
        ),
    )

    dossier = (await world.use_case.prepare(plain)).dossier

    titles = [s.title for s in dossier.steps]
    assert "Narx ko'tarildi" not in titles
    assert "Aksiyadan oldingi oxirgi narx" in titles
    assert len(dossier.signals) == 1
