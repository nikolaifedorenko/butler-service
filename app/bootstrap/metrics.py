"""Метрики состояния для Prometheus: очередь задач и сервис PDF (дополнение к метрикам запросов из
core/observability.py). Считаются при каждом чтении /metrics; сбой источника не роняет остальное."""
from __future__ import annotations

import logging

log = logging.getLogger("uvicorn.error")


class StateCollector:
    """Подключается к реестру prometheus_client: collect() вызывается при каждом скрейпе."""

    def collect(self):
        from prometheus_client.core import GaugeMetricFamily

        from app.core.db import SessionLocal
        from app.core.time import now
        from app.modules.exchange.application import documents
        from app.modules.jobs.adapters.monitoring import SqlQueueMonitor
        from app.modules.jobs.application import stats

        lag = GaugeMetricFamily("tt_jobs_schedule_lag_seconds",
                                "На сколько секунд просрочено расписание задачи (0 — в срок)", labels=["job"])
        depth = GaugeMetricFamily("tt_jobs_queue", "Незавершённых задач по статусам", labels=["status"])
        wait = GaugeMetricFamily("tt_jobs_oldest_ready_wait_seconds",
                                 "Секунд ожидания самой старой задачи, готовой к запуску")
        failed = GaugeMetricFamily("tt_jobs_failed_24h", "Задач, окончательно проваленных за сутки")
        overdue = GaugeMetricFamily("tt_jobs_overdue", "Расписаний, просроченных настолько, что воркер, вероятно, стоит")
        try:
            with SessionLocal() as db:
                monitor = SqlQueueMonitor(db)
                moment = now()
                health = stats.schedule_health(monitor, now=moment)
                for name, seconds in health.lags.items():
                    lag.add_metric([name], seconds)
                active = stats.active_queue(monitor, now=moment)
                depth.add_metric(["queued"], active.queued)
                depth.add_metric(["running"], active.running)
                wait.add_metric([], active.oldest_ready_wait_seconds)
                failed.add_metric([], stats.failed_since(monitor, now=moment))
                overdue.add_metric([], len(health.overdue))
        except Exception:                                # метрики не должны ронять скрейп
            log.exception("metrics: не удалось прочитать состояние очереди")
        yield from (lag, depth, wait, failed, overdue)

        pdf = GaugeMetricFamily("tt_pdf_available", "Сервис PDF (Gotenberg) отвечает: 1 — да, 0 — нет")
        try:
            pdf.add_metric([], 0 if documents.pdf_error() else 1)
        except Exception:
            pdf.add_metric([], 0)
        yield pdf


def register() -> None:
    from app.core import observability

    observability.register_collector(StateCollector())
