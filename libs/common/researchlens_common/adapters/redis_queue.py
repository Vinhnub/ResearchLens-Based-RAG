from __future__ import annotations

import os
import socket
import uuid

import redis
from redis.exceptions import ResponseError

from researchlens_common.ports import JobQueuePort
from researchlens_common.schemas.events import IngestionJobMessage


class RedisStreamJobQueue(JobQueuePort):
    """Redis Streams job queue with consumer groups, ACK, retry backoff, and DLQ."""

    def __init__(
        self,
        *,
        redis_url: str = "redis://redis:6379/0",
        stream_name: str = "stream:ingestion",
        group_name: str = "ingestion-workers",
        dlq_stream: str = "dlq:ingestion",
        consumer_name: str | None = None,
        max_retries: int = 3,
        block_ms: int = 500,
        client: redis.Redis | None = None,
    ) -> None:
        self._stream = stream_name
        self._group = group_name
        self._dlq = dlq_stream
        self._consumer = consumer_name or f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self._max_retries = max_retries
        self._block_ms = block_ms
        self._client = client or redis.Redis.from_url(redis_url, decode_responses=True)
        self._inflight: dict[str, tuple[str, int]] = {}
        self._ensure_group()

    def _ensure_group(self) -> None:
        try:
            self._client.xgroup_create(self._stream, self._group, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def ping(self) -> bool:
        return bool(self._client.ping())

    def close(self) -> None:
        self._client.close()

    def publish(self, message: IngestionJobMessage) -> None:
        self._client.xadd(
            self._stream,
            {
                "job_id": message.job_id,
                "payload": message.model_dump_json(),
                "attempt": "1",
            },
        )

    def consume_next(self) -> IngestionJobMessage | None:
        return self._read_one(block=None)

    def consume_blocking(self, block_ms: int | None = None) -> IngestionJobMessage | None:
        timeout = self._block_ms if block_ms is None else block_ms
        return self._read_one(block=timeout)

    def _read_one(self, *, block: int | None) -> IngestionJobMessage | None:
        entries = self._client.xreadgroup(
            groupname=self._group,
            consumername=self._consumer,
            streams={self._stream: ">"},
            count=1,
            block=block,
        )
        if not entries:
            return None

        _, messages = entries[0]
        if not messages:
            return None

        entry_id, fields = messages[0]
        message = IngestionJobMessage.model_validate_json(fields["payload"])
        attempt = int(fields.get("attempt", "1"))
        self._inflight[message.job_id] = (entry_id, attempt)
        return message

    def ack(self, job_id: str) -> bool:
        info = self._inflight.pop(job_id, None)
        if info is None:
            return False
        entry_id, _ = info
        self._client.xack(self._stream, self._group, entry_id)
        return True

    def nack(self, message: IngestionJobMessage, error: str) -> str:
        info = self._inflight.pop(message.job_id, None)
        attempt = 1
        if info is not None:
            entry_id, attempt = info
            self._client.xack(self._stream, self._group, entry_id)

        if attempt < self._max_retries:
            self._client.xadd(
                self._stream,
                {
                    "job_id": message.job_id,
                    "payload": message.model_dump_json(),
                    "attempt": str(attempt + 1),
                    "last_error": error[:1000],
                },
            )
            return "retried"

        self._client.xadd(
            self._dlq,
            {
                "job_id": message.job_id,
                "payload": message.model_dump_json(),
                "attempts": str(attempt),
                "last_error": error[:1000],
            },
        )
        return "dlq"

    def pending_count(self) -> int:
        info = self._client.xpending(self._stream, self._group)
        pending_pel = int(info.get("pending", 0)) if isinstance(info, dict) else 0
        groups = self._client.xinfo_groups(self._stream)
        lag = 0
        for g in groups:
            if g.get("name") == self._group:
                lag = int(g.get("lag") or 0)
                break
        return pending_pel + lag

    def dlq_count(self) -> int:
        return int(self._client.xlen(self._dlq))

    def list_dlq(self, count: int = 20) -> list[dict[str, str]]:
        entries = self._client.xrange(self._dlq, min="-", max="+", count=count)
        return [{"entry_id": entry_id, **fields} for entry_id, fields in entries]
