"""Redis-backed queue (Phase 8, ADR 022).

Satisfies the same `Queue` contract as `InMemoryQueue`; the atomicity
of a claim lives in Redis itself (``ZPOPMIN``), so two workers can
never receive the same job:

- ``<prefix>:ready``     ZSET  score = -priority * 1e12 + seq (FIFO)
- ``<prefix>:delayed``   ZSET  score = available_at epoch (retry waits)
- ``<prefix>:claims``    ZSET  score = claim deadline (visibility reaper)
- ``<prefix>:job:<id>``  STRING  the Job as JSON
- ``<prefix>:idem:<key>`` STRING  idempotency key -> live job id
- ``<prefix>:status:<s>`` SET   job ids per status (stats/list)
- ``<prefix>:created``   ZSET  job id by created epoch (newest first)
- ``<prefix>:seq``       STRING  monotonic claim-order counter

Promotion moves delayed jobs whose retry window elapsed into ready
before every claim; the reaper moves expired claims back to ready.
Everything that must be atomic (claim, promote, reap) runs in Lua
scripts executed by Redis, not read-modify-write from Python.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from atlas.jobs.models import Job, JobStatus, utcnow

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from atlas.jobs.backoff import BackoffPolicy
    from atlas.jobs.queue import QueueStats

__all__ = ["RedisQueue"]

_CLAIM_SCRIPT = """
-- KEYS: ready, claims. ARGV: prefix, worker, deadline, now_iso, wanted types...
local ready, claims, prefix = KEYS[1], KEYS[2], ARGV[1]
local worker, deadline, now_iso = ARGV[2], ARGV[3], ARGV[4]
local wanted = {}
for i = 5, #ARGV do wanted[ARGV[i]] = true end
local function is_wanted(t)
  if next(wanted) == nil then return true end
  return wanted[t] == true
end
-- Bounded scan: a queue full of unwanted types must not spin forever.
-- Unwanted jobs are set aside and restored with their exact scores at
-- the end, so the scan cannot pop the same job twice.
local restore = {}
local function restore_all()
  for _, pair in ipairs(restore) do
    redis.call('ZADD', ready, pair[1], pair[2])
  end
end
local claimed = nil
for _ = 1, 100 do
  local entry = redis.call('ZPOPMIN', ready)
  if #entry == 0 then break end
  local job_id, score = entry[1], entry[2]
  local key = prefix .. ':job:' .. job_id
  local raw = redis.call('GET', key)
  if raw then
    local job = cjson.decode(raw)
    if is_wanted(job.job_type) then
      redis.call('ZADD', claims, deadline, job_id)
      redis.call('SREM', prefix .. ':status:' .. job.status, job_id)
      job.status = 'running'
      job.worker_id = worker
      job.attempts = job.attempts + 1
      job.updated_at = now_iso
      redis.call('SET', key, cjson.encode(job))
      redis.call('SADD', prefix .. ':status:running', job_id)
      claimed = cjson.encode(job)
      break
    end
    table.insert(restore, {score, job_id})
  end
end
restore_all()
return claimed
"""

_PROMOTE_SCRIPT = """
local delayed, ready, seq = KEYS[1], KEYS[2], KEYS[3]
local now, limit = tonumber(ARGV[1]), tonumber(ARGV[2])
local due = redis.call('ZRANGEBYSCORE', delayed, '-inf', now, 'LIMIT', 0, limit)
for _, job_id in ipairs(due) do
  redis.call('ZREM', delayed, job_id)
  local priority = tonumber(redis.call('GET', ARGV[3] .. ':priority:' .. job_id) or '0')
  local s = redis.call('INCR', seq)
  redis.call('ZADD', ready, -priority * 1000000000000 + s, job_id)
end
return #due
"""

_REAP_SCRIPT = """
local claims, ready, seq, delayed = KEYS[1], KEYS[2], KEYS[3], KEYS[4]
local now, limit, prefix = tonumber(ARGV[1]), tonumber(ARGV[2]), ARGV[3]
local expired = redis.call('ZRANGEBYSCORE', claims, '-inf', now, 'LIMIT', 0, limit)
local requeued = 0
for _, job_id in ipairs(expired) do
  redis.call('ZREM', claims, job_id)
  local key = prefix .. ':job:' .. job_id
  local raw = redis.call('GET', key)
  if raw then
    local job = cjson.decode(raw)
    if job.status == 'running' then
      redis.call('SREM', prefix .. ':status:running', job_id)
      job.status = 'queued'
      job.worker_id = nil
      redis.call('SET', key, cjson.encode(job))
      redis.call('SADD', prefix .. ':status:queued', job_id)
      local priority = tonumber(redis.call('GET', prefix .. ':priority:' .. job_id) or '0')
      local s = redis.call('INCR', seq)
      redis.call('ZADD', ready, -priority * 1000000000000 + s, job_id)
      requeued = requeued + 1
    end
  end
end
return requeued
"""


class RedisQueue:
    """Redis implementation of the `Queue` contract (ADR 022)."""

    def __init__(self, client: Any, *, prefix: str = "atlas:jobs") -> None:
        self._redis = client
        self._prefix = prefix
        self._claim = self._redis.register_script(_CLAIM_SCRIPT)
        self._promote = self._redis.register_script(_PROMOTE_SCRIPT)
        self._reap = self._redis.register_script(_REAP_SCRIPT)

    @property
    def client(self) -> Any:
        """The underlying Redis client (metrics, worker heartbeats)."""
        return self._redis

    @property
    def prefix(self) -> str:
        return self._prefix

    def _key(self, suffix: str) -> str:
        return f"{self._prefix}:{suffix}"

    # -- serialization ----------------------------------------------------
    @staticmethod
    def _to_json(job: Job) -> str:
        data = {
            "id": job.id,
            "job_type": job.job_type,
            "payload": job.payload,
            "status": job.status.value,
            "attempts": job.attempts,
            "max_attempts": job.max_attempts,
            "idempotency_key": job.idempotency_key,
            "priority": job.priority,
            "created_at": job.created_at.isoformat(),
            "updated_at": job.updated_at.isoformat(),
            "available_at": job.available_at.isoformat(),
            "worker_id": job.worker_id,
            "error": job.error,
        }
        return json.dumps(data, sort_keys=True)

    @staticmethod
    def _from_json(raw: str | bytes) -> Job:
        from datetime import datetime

        data = json.loads(raw)
        return Job(
            id=data["id"],
            job_type=data["job_type"],
            payload=data["payload"],
            status=JobStatus(data["status"]),
            attempts=int(data["attempts"]),
            max_attempts=int(data["max_attempts"]),
            idempotency_key=data["idempotency_key"],
            priority=int(data["priority"]),
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
            available_at=datetime.fromisoformat(data["available_at"]),
            worker_id=data["worker_id"],
            error=data["error"],
        )

    @staticmethod
    def _text(value: str | bytes) -> str:
        """Redis replies are bytes unless decode_responses=True."""
        return value if isinstance(value, str) else value.decode()

    def _load(self, job_id: str) -> Job | None:
        raw = self._redis.get(self._key(f"job:{job_id}"))
        return None if raw is None else self._from_json(raw)

    def _save(self, job: Job, previous: JobStatus | None) -> None:
        pipe = self._redis.pipeline()
        pipe.set(self._key(f"job:{job.id}"), self._to_json(job))
        if previous is not None and previous != job.status:
            pipe.srem(self._key(f"status:{previous.value}"), job.id)
        pipe.sadd(self._key(f"status:{job.status.value}"), job.id)
        pipe.execute()

    def _push_ready(self, job: Job) -> None:
        seq = self._redis.incr(self._key("seq"))
        # redis-py zadd takes {member: score}
        self._redis.zadd(self._key("ready"), {job.id: -job.priority * 1_000_000_000_000 + seq})

    # -- producer ---------------------------------------------------------
    def enqueue(
        self,
        job_type: str,
        payload: Mapping[str, object],
        *,
        idempotency_key: str | None = None,
        priority: int = 0,
        max_attempts: int = 3,
    ) -> Job:
        if idempotency_key is not None:
            existing_id = self._redis.get(self._key(f"idem:{idempotency_key}"))
            if existing_id is not None:
                existing = self._load(self._text(existing_id))
                if existing is not None and not existing.terminal:
                    return existing
        job = Job.create(
            job_type,
            dict(payload),
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
            priority=priority,
        )
        self._save(job, None)
        self._redis.zadd(self._key("created"), {job.id: job.created_at.timestamp()})
        self._redis.set(self._key(f"priority:{job.id}"), job.priority)
        if idempotency_key is not None:
            self._redis.set(self._key(f"idem:{idempotency_key}"), job.id)
        self._push_ready(job)
        return job

    # -- consumer ---------------------------------------------------------
    def dequeue(
        self,
        *,
        worker_id: str,
        visibility_timeout: float,
        job_types: Sequence[str] | None = None,
    ) -> Job | None:
        if visibility_timeout <= 0:
            raise ValueError(f"visibility_timeout must be positive, got {visibility_timeout}")
        from datetime import timedelta

        self._promote(
            keys=[self._key("delayed"), self._key("ready"), self._key("seq")],
            args=[utcnow().timestamp(), 100, self._prefix],
        )
        deadline = (utcnow() + timedelta(seconds=visibility_timeout)).timestamp()
        raw = self._claim(
            keys=[self._key("ready"), self._key("claims")],
            args=[
                self._prefix,
                worker_id,
                deadline,
                utcnow().isoformat(),
                *(job_types or ()),
            ],
        )
        return None if raw is None else self._from_json(raw)

    def ack(self, job: Job) -> Job:
        current = self._require_running(job.id)
        done = current.with_(status=JobStatus.SUCCEEDED, worker_id=None)
        self._save(done, JobStatus.RUNNING)
        self._redis.zrem(self._key("claims"), job.id)
        if current.idempotency_key is not None:
            self._redis.delete(self._key(f"idem:{current.idempotency_key}"))
        return done

    def fail(self, job: Job, error: str, *, backoff: BackoffPolicy) -> Job:
        from datetime import timedelta

        current = self._require_running(job.id)
        self._redis.zrem(self._key("claims"), job.id)
        if current.attempts >= current.max_attempts:
            dead = current.with_(status=JobStatus.DEAD, worker_id=None, error=error)
            self._save(dead, JobStatus.RUNNING)
            if current.idempotency_key is not None:
                self._redis.delete(self._key(f"idem:{current.idempotency_key}"))
            return dead
        delay = backoff.delay_for_attempt(current.attempts)
        available = utcnow() + timedelta(seconds=delay)
        retrying = current.with_(
            status=JobStatus.FAILED, worker_id=None, error=error, available_at=available
        )
        self._save(retrying, JobStatus.RUNNING)
        self._redis.zadd(self._key("delayed"), {job.id: available.timestamp()})
        return retrying

    def extend(self, job: Job, visibility_timeout: float) -> None:
        from datetime import timedelta

        score = self._redis.zscore(self._key("claims"), job.id)
        if score is None:
            raise ValueError(f"job {job.id} is not claimed")
        self._redis.zadd(
            self._key("claims"),
            {job.id: (utcnow() + timedelta(seconds=visibility_timeout)).timestamp()},
        )

    def requeue_expired(self, *, now: datetime | None = None) -> int:
        moment = utcnow() if now is None else now
        return int(
            self._reap(
                keys=[
                    self._key("claims"),
                    self._key("ready"),
                    self._key("seq"),
                    self._key("delayed"),
                ],
                args=[moment.timestamp(), 100, self._prefix],
            )
        )

    # -- inspection -------------------------------------------------------
    def get(self, job_id: str) -> Job | None:
        return self._load(job_id)

    def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        job_type: str | None = None,
        limit: int = 100,
    ) -> list[Job]:
        ids = (
            self._redis.zrevrange(self._key("created"), 0, -1)
            if status is None
            else self._redis.smembers(self._key(f"status:{status.value}"))
        )
        jobs: list[Job] = []
        for raw_id in ids:
            job = self._load(self._text(raw_id))
            if job is not None and (job_type is None or job.job_type == job_type):
                jobs.append(job)
                if len(jobs) >= limit:
                    break
        jobs.sort(key=lambda job: (job.created_at, job.id), reverse=True)
        return jobs[:limit]

    def dead_letters(self, limit: int = 100) -> list[Job]:
        return self.list_jobs(status=JobStatus.DEAD, limit=limit)

    def retry_dead(self, job_id: str) -> Job | None:
        job = self._load(job_id)
        if job is None or job.status != JobStatus.DEAD:
            return None
        revived = job.with_(status=JobStatus.QUEUED, attempts=0, error=None, worker_id=None)
        self._save(revived, JobStatus.DEAD)
        if revived.idempotency_key is not None:
            self._redis.set(self._key(f"idem:{revived.idempotency_key}"), revived.id)
        self._push_ready(revived)
        return revived

    def purge(self, *, status: JobStatus | None = None) -> int:
        jobs = self.list_jobs(status=status, limit=1_000_000)
        for job in jobs:
            pipe = self._redis.pipeline()
            pipe.delete(self._key(f"job:{job.id}"))
            pipe.delete(self._key(f"priority:{job.id}"))
            pipe.srem(self._key(f"status:{job.status.value}"), job.id)
            pipe.zrem(self._key("created"), job.id)
            pipe.zrem(self._key("ready"), job.id)
            pipe.zrem(self._key("delayed"), job.id)
            pipe.zrem(self._key("claims"), job.id)
            if job.idempotency_key is not None:
                pipe.delete(self._key(f"idem:{job.idempotency_key}"))
            pipe.execute()
        return len(jobs)

    def stats(self) -> QueueStats:
        from atlas.jobs.queue import QueueStats

        def count(status: JobStatus) -> int:
            return int(self._redis.scard(self._key(f"status:{status.value}")))

        return QueueStats(
            queued=count(JobStatus.QUEUED),
            running=count(JobStatus.RUNNING),
            failed=count(JobStatus.FAILED),
            succeeded=count(JobStatus.SUCCEEDED),
            dead=count(JobStatus.DEAD),
        )

    def set_paused(self, paused: bool) -> None:
        if paused:
            self._redis.set(self._key("paused"), "1")
        else:
            self._redis.delete(self._key("paused"))

    def is_paused(self) -> bool:
        return bool(self._redis.exists(self._key("paused")))

    def close(self) -> None:
        self._redis.close()

    def _require_running(self, job_id: str) -> Job:
        job = self._load(job_id)
        if job is None:
            raise KeyError(f"unknown job {job_id}")
        if job.status != JobStatus.RUNNING:
            raise ValueError(f"job {job.id} is not running (status {job.status})")
        return job
