"""Prometheus-style metrics, from scratch (Phase 9, ADR 026).

Counter, Gauge and Histogram primitives in a `MetricRegistry`
rendered in the Prometheus text exposition format (v0.0.4):

    # HELP name help text
    # TYPE name counter
    name{label="value"} 1.0

Histograms emit cumulative ``_bucket{le=...}`` lines (plus ``+Inf``),
``_sum`` and ``_count``. Label values are escaped (backslash,
quote, newline) per the format spec. Thread-safe: one lock per
registry; increments are cheap.

No dependency: the format is a short, well-specified text format and
this is a few dozen lines - a metrics client library would add a
dependency for string formatting.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

__all__ = [
    "DEFAULT_LATENCY_BUCKETS_MS",
    "Counter",
    "Gauge",
    "Histogram",
    "MetricRegistry",
]

# Millisecond latency buckets (seconds-scale search + sub-second queries).
DEFAULT_LATENCY_BUCKETS_MS: tuple[float, ...] = (
    5.0,
    10.0,
    25.0,
    50.0,
    100.0,
    250.0,
    500.0,
    1000.0,
    2500.0,
    5000.0,
    10000.0,
)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _label_string(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    pairs = ",".join(f'{name}="{_escape(value)}"' for name, value in sorted(labels.items()))
    return "{" + pairs + "}"


@dataclass(slots=True)
class Counter:
    """Monotonically increasing count with labels."""

    name: str
    help: str
    _values: dict[tuple[tuple[str, str], ...], float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        if amount < 0:
            raise ValueError("counters only increase")
        key = tuple(sorted(labels.items()))
        with self._lock:
            self._values[key] = self._values.get(key, 0.0) + amount

    def value(self, **labels: str) -> float:
        with self._lock:
            return self._values.get(tuple(sorted(labels.items())), 0.0)

    def total(self) -> float:
        """Sum over every label combination."""
        with self._lock:
            return float(sum(self._values.values()))

    def snapshot(self) -> list[tuple[dict[str, str], float]]:
        """(label combination, value) pairs, copied."""
        with self._lock:
            return [(dict(key), value) for key, value in self._values.items()]

    def lines(self) -> Iterable[str]:
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} counter"
        with self._lock:
            snapshot = dict(self._values)
        for labels, value in sorted(snapshot.items()):
            yield f"{self.name}{_label_string(dict(labels))} {value}"


@dataclass(slots=True)
class Gauge:
    """A value that can go up and down (queue depth, cache hit rate...)."""

    name: str
    help: str
    _values: dict[tuple[tuple[str, str], ...], float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def set(self, value: float, **labels: str) -> None:
        key = tuple(sorted(labels.items()))
        with self._lock:
            self._values[key] = float(value)

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        key = tuple(sorted(labels.items()))
        with self._lock:
            self._values[key] = self._values.get(key, 0.0) + amount

    def dec(self, amount: float = 1.0, **labels: str) -> None:
        self.inc(-amount, **labels)

    def value(self, **labels: str) -> float:
        with self._lock:
            return self._values.get(tuple(sorted(labels.items())), 0.0)

    def lines(self) -> Iterable[str]:
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} gauge"
        with self._lock:
            snapshot = dict(self._values)
        for labels, value in sorted(snapshot.items()):
            yield f"{self.name}{_label_string(dict(labels))} {value}"


@dataclass(slots=True)
class Histogram:
    """Cumulative-bucket histogram (latency in milliseconds)."""

    name: str
    help: str
    buckets: tuple[float, ...]
    _counts: dict[tuple[tuple[str, str], ...], list[int]] = field(default_factory=dict)
    _sums: dict[tuple[tuple[str, str], ...], float] = field(default_factory=dict)
    _totals: dict[tuple[tuple[str, str], ...], int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        if tuple(sorted(self.buckets)) != self.buckets or not self.buckets:
            raise ValueError("buckets must be non-empty and sorted ascending")

    def observe(self, value_ms: float, **labels: str) -> None:
        if value_ms < 0:
            raise ValueError("observations must be >= 0")
        key = tuple(sorted(labels.items()))
        with self._lock:
            counts = self._counts.setdefault(key, [0] * len(self.buckets))
            for position, bound in enumerate(self.buckets):
                if value_ms <= bound:
                    counts[position] += 1
            self._sums[key] = self._sums.get(key, 0.0) + value_ms
            self._totals[key] = self._totals.get(key, 0) + 1

    def count(self, **labels: str) -> int:
        with self._lock:
            return self._totals.get(tuple(sorted(labels.items())), 0)

    def lines(self) -> Iterable[str]:
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} histogram"
        with self._lock:
            counts = {key: list(value) for key, value in self._counts.items()}
            sums = dict(self._sums)
            totals = dict(self._totals)
        for key in sorted(totals):
            labels = dict(key)
            running = 0
            for position, bound in enumerate(self.buckets):
                running = counts[key][position]
                bucket_labels = _label_string({**labels, "le": str(bound)})
                yield f"{self.name}_bucket{bucket_labels} {running}"
            yield f"{self.name}_bucket{_label_string({**labels, 'le': '+Inf'})} {totals[key]}"
            yield f"{self.name}_sum{_label_string(labels)} {sums[key]}"
            yield f"{self.name}_count{_label_string(labels)} {totals[key]}"


class MetricRegistry:
    """Named metric families, rendered together as one exposition."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, Counter] = {}
        self._gauges: dict[str, Gauge] = {}
        self._histograms: dict[str, Histogram] = {}

    def counter(self, name: str, help_text: str) -> Counter:
        with self._lock:
            if name not in self._counters:
                self._counters[name] = Counter(name=name, help=help_text)
            return self._counters[name]

    def gauge(self, name: str, help_text: str) -> Gauge:
        with self._lock:
            if name not in self._gauges:
                self._gauges[name] = Gauge(name=name, help=help_text)
            return self._gauges[name]

    def histogram(
        self, name: str, help_text: str, buckets: Sequence[float] = DEFAULT_LATENCY_BUCKETS_MS
    ) -> Histogram:
        with self._lock:
            if name not in self._histograms:
                self._histograms[name] = Histogram(
                    name=name, help=help_text, buckets=tuple(buckets)
                )
            return self._histograms[name]

    def render(self) -> str:
        """The full exposition text.

        Counters first, then gauges, then histograms; name order within
        each kind (Prometheus does not require any family order).
        """
        lines: list[str] = []
        for name in sorted(self._counters):
            lines.extend(self._counters[name].lines())
        for name in sorted(self._gauges):
            lines.extend(self._gauges[name].lines())
        for name in sorted(self._histograms):
            lines.extend(self._histograms[name].lines())
        return "\n".join(lines) + "\n"


# The process-wide registry (tests reset it through `reset_metrics`).
_METRICS = MetricRegistry()


def metrics() -> MetricRegistry:
    """The process-wide metric registry."""
    return _METRICS


def reset_metrics() -> None:
    """Drop every metric family (tests only)."""
    global _METRICS
    _METRICS = MetricRegistry()
