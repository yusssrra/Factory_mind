"""Logging, Prometheus metrics, optional Sentry."""
from __future__ import annotations

import json
import logging
import time

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from starlette.requests import Request
from starlette.responses import Response

from app.config import settings

REQUESTS = Counter("fm_http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("fm_http_request_seconds", "HTTP request latency", ["method", "route"],
                    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))
LLM_CALLS = Counter("fm_llm_calls_total", "LLM calls", ["provider", "kind", "outcome"])
LLM_LATENCY = Histogram("fm_llm_seconds", "LLM call latency", ["provider", "kind"], buckets=(0.1, 0.5, 1, 2, 5, 10, 30, 60))
ALERTS = Counter("fm_alerts_total", "Alerts raised", ["severity", "method"])
PREDICTIONS = Counter("fm_predictions_total", "Monitoring evaluations", ["anomaly_version", "rul_version"])
OPEN_ALERTS = Gauge("fm_open_alerts", "Open alerts")
JOBS = Counter("fm_jobs_total", "Background jobs", ["kind", "status"])


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        d = {"ts": self.formatTime(record), "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        if record.exc_info:
            d["exc"] = self.formatException(record.exc_info)
        return json.dumps(d)


def setup_logging() -> None:
    h = logging.StreamHandler()
    h.setFormatter(JsonFormatter() if settings.log_format == "json" else
                   logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers = [h]
    root.setLevel(logging.INFO)
    if settings.sentry_dsn:
        try:
            import sentry_sdk

            sentry_sdk.init(dsn=settings.sentry_dsn, traces_sample_rate=0.1)
        except ImportError:
            logging.getLogger(__name__).warning("SENTRY_DSN set but sentry-sdk not installed")


async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    path = getattr(route, "path", "unmatched")
    REQUESTS.labels(request.method, path, response.status_code).inc()
    LATENCY.labels(request.method, path).observe(time.perf_counter() - start)
    return response


def metrics_endpoint() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
