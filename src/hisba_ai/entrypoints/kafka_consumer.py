"""Kafka entry point: reads the ``warning-promotion`` topic and hands each warning to the use case.

At-least-once: the offset is committed only after a record is handled. A record that cannot be
parsed is logged and skipped (retrying would never fix it); a record whose handling keeps
failing (mail server down, ...) is retried ``max_attempts`` times and then skipped, so one bad
record never blocks the topic. The consumer reconnects by itself if Kafka is down, so the HTTP
API starts and works without Kafka.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from aiokafka import AIOKafkaConsumer
from aiokafka.errors import KafkaError
from pydantic import ValidationError

from hisba_ai.domain.warning import PromotionWarning
from hisba_ai.infrastructure.hisba_main.schemas import WarningPromotionMessageDto

logger = logging.getLogger(__name__)

type WarningHandler = Callable[[PromotionWarning], Awaitable[object]]


@dataclass(frozen=True, slots=True)
class ConsumerSettings:
    bootstrap_servers: str
    topic: str
    group_id: str
    auto_offset_reset: str = "earliest"
    max_attempts: int = 3
    retry_delay_seconds: float = 5.0


class _Record(Protocol):
    @property
    def value(self) -> bytes | None: ...

    @property
    def offset(self) -> int: ...


class _Consumer(Protocol):
    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def commit(self) -> None: ...

    def __aiter__(self) -> "_Consumer": ...

    async def __anext__(self) -> _Record: ...


type ConsumerFactory = Callable[[ConsumerSettings], _Consumer]


def aiokafka_consumer(s: ConsumerSettings) -> _Consumer:
    consumer: _Consumer = AIOKafkaConsumer(
        s.topic,
        bootstrap_servers=s.bootstrap_servers,
        group_id=s.group_id,
        enable_auto_commit=False,
        auto_offset_reset=s.auto_offset_reset,
        client_id="hisba-ai",
        # Rendering and mailing one report takes seconds; leave plenty of room between polls.
        max_poll_interval_ms=600_000,
    )
    return consumer


class WarningConsumer:
    def __init__(
        self,
        settings: ConsumerSettings,
        handle: WarningHandler,
        consumer_factory: ConsumerFactory = aiokafka_consumer,
    ) -> None:
        self._s = settings
        self._handle = handle
        self._factory = consumer_factory
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="warning-consumer")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _run(self) -> None:
        s = self._s
        while True:
            consumer = self._factory(s)
            try:
                await consumer.start()
                logger.info(
                    "kafka consumer started topic=%s group=%s servers=%s",
                    s.topic,
                    s.group_id,
                    s.bootstrap_servers,
                )
                async for record in consumer:
                    await self.process(record.value, offset=record.offset)
                    await consumer.commit()
            except KafkaError as e:
                logger.warning("kafka unavailable, retrying in %.0fs: %s", s.retry_delay_seconds, e)
            finally:
                await consumer.stop()
            await asyncio.sleep(s.retry_delay_seconds)

    async def process(self, value: bytes | None, *, offset: int = -1) -> bool:
        """Handle one record. Returns whether it was handled; never raises (except cancel)."""
        try:
            warning = WarningPromotionMessageDto.model_validate_json(value or b"").to_domain()
        except ValidationError as e:
            logger.error(
                "skipping unreadable warning record offset=%s errors=%s", offset, e.errors()[:3]
            )
            return False

        attempts = max(1, self._s.max_attempts)
        for attempt in range(1, attempts + 1):
            try:
                await self._handle(warning)
                return True
            except Exception:  # one record must never stop the consumer
                logger.exception(
                    "warning handling failed message=%s attempt=%d/%d",
                    warning.message_id,
                    attempt,
                    attempts,
                )
                if attempt < attempts:
                    await asyncio.sleep(self._s.retry_delay_seconds * attempt)
        logger.error(
            "giving up on warning message=%s fake_discount=%s (resend it from hisba-main)",
            warning.message_id,
            warning.fake_discount.id,
        )
        return False
