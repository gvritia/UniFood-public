from collections import Counter
from threading import Lock
from time import monotonic
from prometheus_client import Counter as PromCounter, Histogram

http_requests = PromCounter("unifood_http_requests_total", "HTTP responses", ["method", "route", "status"])
http_duration = Histogram("unifood_http_duration_seconds", "HTTP request duration", ["method", "route"])


class RequestMetrics:
    """Small process-local snapshot for the admin panel and live demo."""

    def __init__(self):
        self.started_at = monotonic()
        self._lock = Lock()
        self._statuses = Counter()
        self._total_duration_ms = 0.0

    def record(self, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self._statuses[f"{status_code // 100}xx"] += 1
            self._total_duration_ms += duration_ms

    def snapshot(self) -> dict:
        with self._lock:
            total = sum(self._statuses.values())
            return {
                "uptime_seconds": round(monotonic() - self.started_at, 1),
                "requests_total": total,
                "responses_by_class": dict(self._statuses),
                "average_duration_ms": round(self._total_duration_ms / total, 1) if total else 0.0,
            }


request_metrics = RequestMetrics()
