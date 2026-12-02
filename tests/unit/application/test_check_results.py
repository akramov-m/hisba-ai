"""Every check is saved, but a save can never break or delay the answer."""

import hashlib

import pytest

from hisba_ai.application.check_results import CheckRecorder
from hisba_ai.application.report import CheckReport
from hisba_ai.config import Settings
from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.verdict import Verdict
from tests.conftest import day
from tests.fakes import RecordingSink
from tests.unit.application.test_use_cases import World, photo_extraction


@pytest.fixture
def world(settings: Settings) -> World:
    return World(settings)


async def test_photo_check_is_saved_with_the_image_hash(world: World) -> None:
    world.extractor.result = photo_extraction()
    world.hit(0.95)

    report = await world.use_cases.check_photo.execute(b"jpeg-bytes")

    assert world.sink.saved == [report]
    assert report.image_sha256 == hashlib.sha256(b"jpeg-bytes").hexdigest()


async def test_code_and_manual_checks_are_saved_without_a_hash(world: World) -> None:
    world.codes.texts = []
    claim = PromotionClaim(source=ClaimSource.MANUAL, site_code="idea", new_price=None)
    manual = await world.use_cases.check_manual.execute(claim, product_id=None)

    assert world.sink.saved == [manual]
    assert manual.image_sha256 is None


async def test_a_failing_sink_never_breaks_the_check(world: World) -> None:
    world.sink.error = ConnectionError("hisba-main is down")
    world.extractor.result = photo_extraction()
    world.hit(0.95)

    report = await world.use_cases.check_photo.execute(b"jpeg")

    assert report.verdict is Verdict.VIOLATION
    assert world.sink.saved == []


async def test_a_slow_sink_is_cut_off() -> None:
    sink = RecordingSink(delay=5)
    recorder = CheckRecorder(sink, timeout_seconds=0.05)
    report = CheckReport(
        id="c-1",
        checked_at=day(1),
        verdict=Verdict.PRODUCT_NOT_FOUND,
        title="t",
        summary="s",
        claim=PromotionClaim(source=ClaimSource.MANUAL),
    )

    await recorder.record(report)  # returns after ~0.05s, no exception

    assert sink.saved == []
