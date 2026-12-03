"""The warning-promotion consumer against a fake Kafka consumer: no broker needed."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

from aiokafka.errors import KafkaConnectionError

from hisba_ai.config import Settings
from hisba_ai.domain.errors import DeliveryError
from hisba_ai.domain.warning import PromotionWarning
from hisba_ai.entrypoints.container import Container
from hisba_ai.entrypoints.kafka_consumer import ConsumerSettings, WarningConsumer

FIXTURE = (Path(__file__).parents[2] / "fixtures" / "warning_promotion.json").read_bytes()
SETTINGS = ConsumerSettings(
    bootstrap_servers="kafka:29092",
    topic="warning-promotion",
    group_id="hisba-ai",
    max_attempts=3,
    retry_delay_seconds=0,
)


@dataclass
class Handler:
    fail_times: int = 0
    seen: list[PromotionWarning] = field(default_factory=list)
    calls: int = 0

    async def __call__(self, warning: PromotionWarning) -> None:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise DeliveryError("smtp down")
        self.seen.append(warning)


@dataclass
class Record:
    value: bytes | None
    offset: int


@dataclass
class FakeKafka:
    records: list[Record]
    fail_start: bool = False
    commits: int = 0
    stopped: bool = False

    async def start(self) -> None:
        if self.fail_start:
            raise KafkaConnectionError("no broker")

    async def stop(self) -> None:
        self.stopped = True

    async def commit(self) -> None:
        self.commits += 1

    def __aiter__(self) -> "FakeKafka":
        return self

    async def __anext__(self) -> Record:
        if self.records:
            return self.records.pop(0)
        await asyncio.Event().wait()  # like a real consumer: wait for new records
        raise StopAsyncIteration


async def test_valid_record_is_handled() -> None:
    handler = Handler()
    assert await WarningConsumer(SETTINGS, handler).process(FIXTURE)
    [warning] = handler.seen
    assert warning.fake_discount.id == "01a237a5-bf72-79bc-9023-802da7692534"


async def test_unreadable_record_is_skipped() -> None:
    handler = Handler()
    consumer = WarningConsumer(SETTINGS, handler)
    assert not await consumer.process(b"{not json")
    assert not await consumer.process(None)
    assert handler.calls == 0


async def test_failing_record_is_retried_then_skipped() -> None:
    handler = Handler(fail_times=99)
    assert not await WarningConsumer(SETTINGS, handler).process(FIXTURE)
    assert handler.calls == 3


async def test_transient_failure_recovers() -> None:
    handler = Handler(fail_times=1)
    assert await WarningConsumer(SETTINGS, handler).process(FIXTURE)
    assert handler.calls == 2


async def until(condition: object, attempts: int = 200) -> None:
    for _ in range(attempts):
        if callable(condition) and condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition not reached")


async def test_loop_commits_after_each_record_and_reconnects() -> None:
    down = FakeKafka(records=[], fail_start=True)
    up = FakeKafka(records=[Record(FIXTURE, 0), Record(b"junk", 1)])
    clients = iter([down, up])
    handler = Handler()
    consumer = WarningConsumer(SETTINGS, handler, consumer_factory=lambda _: next(clients))

    await consumer.start()
    await until(lambda: up.commits == 2)  # the junk record is committed too: never re-read
    await consumer.stop()

    assert down.stopped and up.stopped
    assert len(handler.seen) == 1


async def test_one_off_commands_do_not_join_the_consumer_group(settings: Settings) -> None:
    # A CLI run joining the group would force a rebalance on the running server.
    enabled = settings.model_copy(
        update={"kafka": settings.kafka.model_copy(update={"enabled": True})}
    )
    container = Container(enabled)
    await container.start()
    try:
        assert container._consumer is None
    finally:
        await container.stop()
