"""Ветви сборщика метрик (bootstrap/metrics.py): сбой чтения очереди не роняет
скрейп — семейства метрик отдаются; сбой проверки PDF — метрика доступности 0."""
from __future__ import annotations

import logging


def _pdf_family(samples):
    return next(family for family in samples if family.name == "tt_pdf_available")


def test_collect_survives_queue_read_failure(monkeypatch, caplog):
    from app.bootstrap import metrics
    from app.modules.exchange.application import documents
    from app.modules.jobs.application import stats

    def boom(*args, **kwargs):
        raise RuntimeError("база лежит")

    monkeypatch.setattr(stats, "schedule_health", boom)
    monkeypatch.setattr(documents, "pdf_error", lambda: None)
    with caplog.at_level(logging.ERROR, logger="uvicorn.error"):
        samples = list(metrics.StateCollector().collect())
    assert any("не удалось прочитать" in record.message for record in caplog.records)
    assert samples and _pdf_family(samples).samples


def test_collect_marks_pdf_unavailable_on_failure(monkeypatch):
    from app.bootstrap import metrics
    from app.modules.exchange.application import documents

    def boom():
        raise RuntimeError("сервис PDF не отвечает")

    monkeypatch.setattr(documents, "pdf_error", boom)
    samples = list(metrics.StateCollector().collect())
    assert all(sample.value == 0 for sample in _pdf_family(samples).samples)
