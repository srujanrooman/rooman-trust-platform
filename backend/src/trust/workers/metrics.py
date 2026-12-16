"""Internal-only Prometheus metrics exporter for Rooman Trust background workers."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class WorkerMetrics:
    """Thread-safe Prometheus metrics registry for the worker process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.up = 1
        self.rabbitmq_up = 0
        self.outbox_pending = 0
        self.outbox_stuck = 0
        self.queue_depth: dict[str, int] = {}
        self.jobs_completed: dict[str, int] = {}
        self.jobs_failed: dict[str, int] = {}
        self.jobs_retried: dict[str, int] = {}
        self.job_duration_sum: dict[str, float] = {}
        self.job_duration_count: dict[str, int] = {}

    def record_job(
        self, queue: str, *, success: bool, duration_s: float, retried: bool = False
    ) -> None:
        with self._lock:
            if success:
                self.jobs_completed[queue] = self.jobs_completed.get(queue, 0) + 1
            else:
                self.jobs_failed[queue] = self.jobs_failed.get(queue, 0) + 1
            if retried:
                self.jobs_retried[queue] = self.jobs_retried.get(queue, 0) + 1
            self.job_duration_sum[queue] = self.job_duration_sum.get(queue, 0.0) + max(
                0.0, duration_s
            )
            self.job_duration_count[queue] = self.job_duration_count.get(queue, 0) + 1

    def set_queue_depths(self, depths: dict[str, int], *, rabbitmq_up: bool) -> None:
        with self._lock:
            self.rabbitmq_up = 1 if rabbitmq_up else 0
            self.queue_depth = dict(depths)

    def set_outbox_stats(self, *, pending: int, stuck: int) -> None:
        with self._lock:
            self.outbox_pending = pending
            self.outbox_stuck = stuck

    def render(self) -> str:
        with self._lock:
            lines = [
                "# HELP trust_worker_up Whether the Rooman Trust worker is running.",
                "# TYPE trust_worker_up gauge",
                f"trust_worker_up {self.up}",
                "# HELP trust_worker_rabbitmq_up Whether the worker RabbitMQ channel is connected.",
                "# TYPE trust_worker_rabbitmq_up gauge",
                f"trust_worker_rabbitmq_up {self.rabbitmq_up}",
                "# HELP trust_worker_outbox_pending Unpublished outbox events across active tenants.",
                "# TYPE trust_worker_outbox_pending gauge",
                f"trust_worker_outbox_pending {self.outbox_pending}",
                "# HELP trust_worker_outbox_stuck Unpublished outbox events older than 5 minutes.",
                "# TYPE trust_worker_outbox_stuck gauge",
                f"trust_worker_outbox_stuck {self.outbox_stuck}",
                "# HELP trust_worker_queue_depth Ready messages in RabbitMQ queues.",
                "# TYPE trust_worker_queue_depth gauge",
            ]
            for q, val in sorted(self.queue_depth.items()):
                lines.append(f'trust_worker_queue_depth{{queue="{q}"}} {val}')
            lines += [
                "# HELP trust_worker_jobs_completed_total Total worker jobs completed.",
                "# TYPE trust_worker_jobs_completed_total counter",
            ]
            for q, val in sorted(self.jobs_completed.items()):
                lines.append(f'trust_worker_jobs_completed_total{{queue="{q}"}} {val}')
            lines += [
                "# HELP trust_worker_jobs_failed_total Total worker jobs failed.",
                "# TYPE trust_worker_jobs_failed_total counter",
            ]
            for q, val in sorted(self.jobs_failed.items()):
                lines.append(f'trust_worker_jobs_failed_total{{queue="{q}"}} {val}')
            lines += [
                "# HELP trust_worker_jobs_retried_total Total worker jobs retried.",
                "# TYPE trust_worker_jobs_retried_total counter",
            ]
            for q, val in sorted(self.jobs_retried.items()):
                lines.append(f'trust_worker_jobs_retried_total{{queue="{q}"}} {val}')
            lines += [
                "# HELP trust_worker_job_duration_seconds_sum Total job processing time in seconds.",
                "# TYPE trust_worker_job_duration_seconds_sum counter",
            ]
            for q, fval in sorted(self.job_duration_sum.items()):
                lines.append(f'trust_worker_job_duration_seconds_sum{{queue="{q}"}} {fval:.6f}')
            lines += [
                "# HELP trust_worker_job_duration_seconds_count Total timed job executions.",
                "# TYPE trust_worker_job_duration_seconds_count counter",
            ]
            for q, val in sorted(self.job_duration_count.items()):
                lines.append(f'trust_worker_job_duration_seconds_count{{queue="{q}"}} {val}')
            return "\n".join(lines) + "\n"


def start_metrics_server(
    registry: WorkerMetrics,
    *,
    host: str = "0.0.0.0",  # noqa: S104
    port: int = 9100,
) -> ThreadingHTTPServer:
    """Start daemon HTTP server exposing /metrics for internal Prometheus scraping."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path != "/metrics":
                self.send_response(404)
                self.end_headers()
                return
            body = registry.render().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return None

    server = ThreadingHTTPServer((host, port), Handler)
    thread = threading.Thread(target=server.serve_forever, name="worker-metrics", daemon=True)
    thread.start()
    return server
