"""Сверка опубликованных ответов с HTTP-контрактами приложения."""
from __future__ import annotations


def test_health_documents_503_and_returns_same_fields(client, app_stack, monkeypatch):
    from app import main

    responses = app_stack["app"].openapi()["paths"]["/api/health"]["get"]["responses"]
    normal = client.get("/api/health")

    def unavailable():
        raise ConnectionError("detail for tests")

    monkeypatch.setattr(main, "SessionLocal", unavailable)
    failure = client.get("/api/health")
    assert normal.status_code == 200 and normal.json()["ok"] is True
    assert failure.status_code == 503 and failure.json()["ok"] is False
    assert failure.json()["db"] == "error: ConnectionError"
    assert failure.json().keys() == normal.json().keys()
    assert responses["200"]["content"] == responses["503"]["content"]


def test_task_patch_documents_both_validation_shapes(app_stack, client, manager_client, employee_client):
    from tests.tasks.test_tasks_api import account, create

    contract = app_stack["app"].openapi()
    responses = contract["paths"]["/api/tasks/{task_id}"]["patch"]["responses"]
    _, owner = account(employee_client)
    created = create(manager_client, owner)
    assert created.is_success, created.text
    task = created.json()
    url = f"/api/tasks/{task['id']}"
    replies = [
        (401, client.patch(url, json={"revision": task["revision"], "status": "done"})),
        (403, manager_client.patch(url, json={"revision": task["revision"], "status": "done"})),
        (404, manager_client.patch("/api/tasks/0", json={"revision": task["revision"], "status": "done"})),
        (409, employee_client.patch(url, json={"revision": task["revision"] + 1, "status": "done"})),
    ]
    for status, response in replies:
        assert response.status_code == status and isinstance(response.json()["detail"], str)
        assert "application/json" in responses[str(status)]["content"]
    rule_error = employee_client.patch(url, json={"revision": task["revision"]})
    field_error = employee_client.patch(url, json={"revision": "bad"})
    assert rule_error.status_code == field_error.status_code == 422
    assert isinstance(rule_error.json()["detail"], str)
    assert field_error.json()["detail"][0]["loc"] == ["body", "revision"]
    schema = responses["422"]["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[1]
    choices = contract["components"]["schemas"][schema]["properties"]["detail"]["anyOf"]
    assert {item["type"] for item in choices} == {"array", "string"}


def test_night_export_documents_binary_and_pdf_failure(app_stack, employee_client, open_shift, monkeypatch):
    from app.modules.exchange.application.documents import DOCX_MEDIA_TYPE
    from app.modules.night.application import shift

    paths = app_stack["app"].openapi()["paths"]
    routes = {ext: f"/api/night/reports/{{report_id}}/export.{ext}" for ext in ("docx", "pdf")}
    monkeypatch.setattr(shift, "docx_to_pdf", lambda *_args, **_kw: (b"%PDF fixture", ""))
    with open_shift() as report:
        for ext, media_type in (("docx", DOCX_MEDIA_TYPE), ("pdf", "application/pdf")):
            contract = paths[routes[ext]]["get"]["responses"]
            response = employee_client.get(routes[ext].format(report_id=report.id))
            assert response.status_code == 200 and response.headers["content-type"] == media_type
            assert contract["200"]["content"][media_type]["schema"]["format"] == "binary"
        monkeypatch.setattr(shift, "docx_to_pdf", lambda *_args, **_kw: (None, "PDF недоступен"))
        failure = employee_client.get(routes["pdf"].format(report_id=report.id))
        assert failure.status_code == 422 and failure.json() == {"detail": "PDF недоступен"}
        assert "application/json" in paths[routes["pdf"]]["get"]["responses"]["422"]["content"]
