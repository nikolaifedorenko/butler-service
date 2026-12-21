"""Сверка опубликованных ответов с HTTP-контрактами приложения."""
from __future__ import annotations

from tests.stays.conftest import occupancy_client  # noqa: F401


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
    ref = responses["503"]["content"]["application/json"]["schema"]["$ref"]
    schemas = app_stack["app"].openapi()["components"]["schemas"]
    assert schemas[ref.removeprefix("#/components/schemas/")] == main.HealthOut.model_json_schema(mode="serialization")
    for response in (normal, failure):
        assert main.HealthOut.model_validate_json(response.content, strict=True).model_dump() == response.json()
    assert "detail for tests" not in failure.text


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
            assert contract["200"]["headers"]["Content-Disposition"]["schema"]["type"] == "string"
            expected = f'attachment; filename="night-{report.date.isoformat()}.{ext}"'
            assert response.headers["content-disposition"] == expected
        monkeypatch.setattr(shift, "docx_to_pdf", lambda *_args, **_kw: (None, "PDF недоступен"))
        failure = employee_client.get(routes["pdf"].format(report_id=report.id))
        assert failure.status_code == 422 and failure.json() == {"detail": "PDF недоступен"}
        assert "application/json" in paths[routes["pdf"]]["get"]["responses"]["422"]["content"]


def test_field_error_items_match_documented_request_issue(app_stack, employee_client):
    """У ошибки типа есть только обязательные поля, у границы числа ещё и контекст."""
    contract = app_stack["app"].openapi()
    issue = contract["components"]["schemas"]["RequestIssue"]
    required = {"type", "loc", "msg", "input"}
    assert set(issue["required"]) == required
    assert set(issue["properties"]) == required | {"ctx"}
    for revision, context in [("bad", None), (0, {"ge": 1})]:
        response = employee_client.patch("/api/tasks/1", json={"revision": revision})
        _json_error(contract, "patch", "/api/tasks/{task_id}", 422, response)
        item = response.json()["detail"][0]
        assert set(item) == (required if context is None else required | {"ctx"})
        assert item.get("ctx") == context
        assert item["input"] == revision


def test_selfcheck_documents_both_access_variants(app_stack, client, admin_client):
    """У /api/selfcheck два описанных варианта ответа: краткий без прав администратора и полный ему."""
    operation = app_stack["app"].openapi()["paths"]["/api/selfcheck"]["get"]
    variants = operation["responses"]["200"]["content"]["application/json"]["schema"]["anyOf"]
    assert len(variants) == 2
    schemas = app_stack["app"].openapi()["components"]["schemas"]
    documented = [set(schemas[v["$ref"].rsplit("/", 1)[1]]["properties"]) for v in variants]
    anon = client.get("/api/selfcheck").json()
    admin = admin_client.get("/api/selfcheck").json()
    assert set(anon) != set(admin)
    assert set(anon) in documented and set(admin) in documented


def test_selfcheck_failure_keeps_schema_details_for_admin_only(monkeypatch, client, employee_client, admin_client):
    from app import main

    full = {"ok": False, "app": "Сервис", "hint": "Проверьте миграции",
            "missing": ["test_table.internal_column"], "missing_indexes": 0, "tables_expected": 2, "tables_found": 1}
    monkeypatch.setattr(main, "schema_report", lambda: full)
    public = client.get("/api/selfcheck")
    staff = employee_client.get("/api/selfcheck")
    admin = admin_client.get("/api/selfcheck")
    assert public.status_code == staff.status_code == admin.status_code == 200
    assert admin.json() == full
    assert public.json() == staff.json() == {
        "ok": False, "app": full["app"], "hint": full["hint"],
        "details": "перечень расхождений доступен администратору",
    }


def _json_error(contract, method, path, status, response):
    """Сопоставляем реальный ответ с моделью именно той операции, которой отправлен запрос."""
    from app.core.schemas import ErrorOut, ValidationErrorOut

    assert response.status_code == status, response.text
    responses = contract["paths"][path][method]["responses"]
    assert str(status) in responses, (method, path, status)
    assert response.headers["content-type"] == "application/json"
    schema = responses[str(status)]["content"]["application/json"]["schema"]
    expected = ValidationErrorOut if status == 422 else ErrorOut
    assert schema["$ref"] == f"#/components/schemas/{expected.__name__}"
    parsed = expected.model_validate_json(response.content, strict=True)
    assert parsed.model_dump(exclude_unset=True) == response.json()


def test_task_create_comment_and_rules_errors_match_openapi(app_stack, manager_client, employee_client, admin_client):
    from tests.tasks.test_tasks_api import account, create

    contract = app_stack["app"].openapi()
    _, owner = account(employee_client)
    response = create(manager_client, owner)
    assert response.is_success, response.text
    url = f"/api/tasks/{response.json()['id']}/comments"
    path = "/api/tasks/{task_id}/comments"
    for text, shape in ((" ", str), ("", list)):
        error = employee_client.post(url, json={"text": text})
        _json_error(contract, "post", path, 422, error)
        assert isinstance(error.json()["detail"], shape)
    _json_error(contract, "post", path, 404, employee_client.post("/api/tasks/0/comments", json={"text": "Нет задачи"}))
    _json_error(contract, "post", "/api/tasks", 422, create(manager_client, owner, title="  "))
    missing = create(admin_client, owner, source={"kind": "reservation", "reservation_id": 10**9})
    _json_error(contract, "post", "/api/tasks", 404, missing)
    _json_error(contract, "get", "/api/tasks", 403, employee_client.get("/api/tasks?scope=team"))
    _json_error(contract, "get", "/api/tasks/{task_id}", 404, manager_client.get("/api/tasks/0"))
    _json_error(contract, "get", "/api/tasks/assignees", 403, employee_client.get("/api/tasks/assignees"))
    _json_error(contract, "get", "/api/tasks/rules", 403, employee_client.get("/api/tasks/rules"))
    rules = {"rules": [{"from_role": "admin", "to_role": "employee"}]}
    _json_error(contract, "put", "/api/tasks/rules", 422, admin_client.put("/api/tasks/rules", json=rules))


def test_statement_files_match_declared_types_and_filenames(app_stack, admin_client, employee_client, monkeypatch):
    from io import BytesIO
    from zipfile import ZipFile

    from app.modules.docs.application import statements
    from app.modules.exchange.application.documents import DOCX_MEDIA_TYPE
    from tests.tasks.test_tasks_api import account

    contract = app_stack["app"].openapi()
    _, owner = account(employee_client)
    data = {"type": "vacation_paid", "employee_id": owner, "date_from": "2026-05-02", "date_to": "2026-05-04"}
    url = "/api/docs/render"
    sample = "/api/docs/sample"
    monkeypatch.setattr(statements, "docx_to_pdf", lambda *_: (b"%PDF-1.7", ""))
    for path, method, response, filename, media in [
        (sample, "get", admin_client.get(sample, params={"type": data["type"]}), "sample_vacation_paid.docx", DOCX_MEDIA_TYPE),
        (url, "post", admin_client.post(url, json=data), f"vacation_paid_2026-05-02_{owner}.docx", DOCX_MEDIA_TYPE),
        (url, "post", admin_client.post(url, json={**data, "format": "pdf"}), f"vacation_paid_2026-05-02_{owner}.pdf",
         "application/pdf"),
    ]:
        assert response.status_code == 200
        declared = contract["paths"][path][method]["responses"]["200"]
        assert response.headers["content-type"] == media
        assert response.headers["content-disposition"] == f'attachment; filename="{filename}"'
        assert declared["headers"]["Content-Disposition"]["schema"]["type"] == "string"
        assert declared["content"][media]["schema"] == {"type": "string", "format": "binary"}
        if media == DOCX_MEDIA_TYPE:
            with ZipFile(BytesIO(response.content)) as archive:
                assert archive.read("word/document.xml")
        else:
            assert response.content.startswith(b"%PDF-")
    monkeypatch.setattr(statements, "docx_to_pdf", lambda *_: (None, "Недоступен конвертер"))
    _json_error(contract, "post", url, 501, admin_client.post(url, json={**data, "format": "pdf"}))
    _json_error(contract, "post", url, 404, admin_client.post(url, json={**data, "employee_id": 0}))
    _json_error(contract, "post", url, 422, admin_client.post(url, json={**data, "date_to": "2026-05-01"}))
    _json_error(contract, "get", sample, 422, admin_client.get(sample, params={"type": "!"}))
    _json_error(contract, "get", sample, 403, employee_client.get(sample, params={"type": data["type"]}))


def test_statement_catalog_errors_and_attachment_size_limit(app_stack, admin_client, employee_client, monkeypatch):
    from app.modules.docs.application import statements

    contract = app_stack["app"].openapi()
    kinds = "/api/docs/kinds"
    item = kinds + "/{kind_id}"
    templates = "/api/docs/templates"
    _json_error(contract, "get", kinds, 403, employee_client.get(kinds))
    duplicate = {"code": "vacation_paid", "name": "Отпуск"}
    _json_error(contract, "post", kinds, 409, admin_client.post(kinds, json=duplicate))
    _json_error(contract, "post", kinds, 422, admin_client.post(kinds, json={**duplicate, "name": " "}))
    _json_error(contract, "put", item, 404, admin_client.put(kinds + "/0", json={"name": "Заявление"}))
    _json_error(contract, "delete", item, 404, admin_client.delete(kinds + "/0"))
    _json_error(contract, "delete", templates, 422, admin_client.delete(templates, params={"type": "!"}))
    monkeypatch.setattr(statements, "TEMPLATE_MAX_BYTES", 8)
    upload = admin_client.post(templates, params={"type": "vacation_paid"}, files={"file": ("test.docx", b"123456789")})
    _json_error(contract, "post", templates, 413, upload)


def test_protected_apis_describe_authentication_failure(app_stack, client):
    contract = app_stack["app"].openapi()
    for path, method, response in [
        ("/api/tasks", "get", client.get("/api/tasks")),
        ("/api/tasks/rules", "get", client.get("/api/tasks/rules")),
        ("/api/docs/kinds", "get", client.get("/api/docs/kinds")),
        ("/api/docs/print", "post", client.post("/api/docs/print", json={"body": "Печать"})),
    ]:
        _json_error(contract, method, path, 401, response)


def test_print_csrf_error_is_json_despite_html_success(app_stack, employee_client, monkeypatch):
    from app.core import observability

    contract = app_stack["app"].openapi()
    path = "/api/docs/print"
    monkeypatch.setattr(observability.settings, "csrf_enabled", True)
    response = employee_client.post(path, json={"body": "Печать"})
    _json_error(contract, "post", path, 403, response)
    assert "CSRF" in response.json()["detail"]
    responses = contract["paths"][path]["post"]["responses"]
    assert set(responses["200"]["content"]) == {"text/html"}
    for status in ("401", "403"):
        assert set(responses[status]["content"]) == {"application/json"}


def test_form_redirects_match_declared_location(app_stack, client):
    path = "/api/auth/login-form"
    methods = app_stack["app"].openapi()["paths"][path]
    for method, response in [
        ("get", client.get(path, follow_redirects=False)),
        ("post", client.post(path, data={}, follow_redirects=False)),
    ]:
        assert response.status_code == 303 and response.headers["location"].startswith("/")
        responses = methods[method]["responses"]
        assert "307" not in responses
        assert responses["303"]["headers"]["Location"]["schema"]["type"] == "string"


def test_board_export_headers_binary_formats_and_conversion_error(app_stack, manager_role_client, monkeypatch):
    from app.modules.exchange.application import chessboard

    contract = app_stack["app"].openapi()
    path = "/api/stays/board/units/export"
    query = {"first": "2029-02-01", "last": "2029-02-28"}
    expected = contract["paths"][path]["get"]["responses"]["200"]
    context = manager_role_client.get("/api/auth/context").json()["auth_context"]
    monkeypatch.setattr(chessboard, "to_pdf", lambda *_: b"%PDF-1.7")
    for fmt, prefix, media in [
        ("xlsx", b"PK", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("pdf", b"%PDF", "application/pdf"),
    ]:
        result = manager_role_client.get(path, params={**query, "format": fmt})
        assert result.status_code == 200 and result.content.startswith(prefix)
        assert result.headers["content-type"] == media
        assert result.headers["content-disposition"] == f'attachment; filename="shakhmatka_2029-02.{fmt}"'
        assert result.headers["x-butler-auth-context"] == context
        assert result.headers["cache-control"] == "no-store"
        assert expected["content"][media]["schema"] == {"type": "string", "format": "binary"}
        for name in ("Content-Disposition", "Cache-Control", "X-Butler-Auth-Context"):
            assert expected["headers"][name]["schema"]["type"] == "string"

    def unavailable(*_):
        raise chessboard.PdfUnavailable("Нет конвертера")

    monkeypatch.setattr(chessboard, "to_pdf", unavailable)
    failure = manager_role_client.get(path, params={**query, "format": "pdf", "for_print": "true"})
    _json_error(contract, "get", path, 502, failure)
    assert "XLSX" in failure.json()["detail"]
    _json_error(contract, "get", path, 422, manager_role_client.get(path, params={**query, "last": "2029-02-27"}))


def test_fund_upload_validation_forms_and_size_limit(app_stack, admin_client, monkeypatch):
    from app.modules.fund.application import fund_xlsx

    contract = app_stack["app"].openapi()
    for path in ("/api/stays/fund/import", "/api/stays/fund/import/preview", "/api/stays/fund/reset"):
        responses = contract["paths"][path]["post"]["responses"]
        missing = admin_client.post(path)
        assert missing.status_code == 422 and isinstance(missing.json()["detail"], list)
        schema = responses["422"]["content"]["application/json"]["schema"]
        field_error, file_error = schema["anyOf"]
        assert field_error["$ref"] == "#/components/schemas/ValidationErrorOut"
        assert "ValidationErrorOut" in contract["components"]["schemas"]
        assert file_error["required"] == ["errors"]
        items = file_error["properties"]["errors"]["items"]
        assert set(items["required"]) == {"sheet", "row", "message"}
        assert items["properties"]["row"]["type"] == "integer"
        assert items["properties"]["sheet"]["type"] == items["properties"]["message"]["type"] == "string"
        with monkeypatch.context() as patch:
            patch.setattr(fund_xlsx, "MAX_FILE_BYTES", 8)
            too_big = admin_client.post(path, data={"valid_from": "2030-02-01"},
                                        files={"file": ("sample.xlsx", b"123456789")})
        _json_error(contract, "post", path, 413, too_big)
        assert responses["409"]["content"]["application/json"]["schema"]["$ref"] == "#/components/schemas/ErrorOut"


def test_documented_operations_require_login_and_permission(app_stack, client, occupancy_client):
    contract = app_stack["app"].openapi()
    for method, path in (
        ("delete", "/api/stays/coverage/{line_id}"),
        ("get", "/api/night/reports/{report_id}/dispatches"),
        ("get", "/api/shift-types/{type_id}/revisions"),
        ("get", "/api/stays/coverage/replacements"),
        ("get", "/api/stays/guests/{gid}/stays"),
        ("patch", "/api/stays/blocks/{bid}/nights"),
        ("post", "/api/stays/groups"),
        ("put", "/api/access/groups/{group_id}"),
    ):
        url = "/".join("0" if part.startswith("{") else part for part in path.split("/"))
        for status, caller in ((401, client), (403, occupancy_client)):
            _json_error(contract, method, path, status, caller.request(method, url))


def test_login_error_contract(app_stack, client, monkeypatch, db):
    from uuid import uuid4

    from app.core.identity import User
    from app.core.security import hash_password
    from app.modules.access.application import auth

    contract = app_stack["app"].openapi()
    path = "/api/auth/login"
    data = {"username": uuid4().hex, "password": uuid4().hex}
    user = User(username=data["username"], password_hash=hash_password(data["password"]), is_active=False)
    db.add(user)
    db.commit()
    try:
        _json_error(contract, "post", path, 403, client.post(path, json=data))
        with monkeypatch.context() as patch:
            patch.setattr(auth, "_record_failure", lambda *_: None)
            _json_error(contract, "post", path, 401, client.post(path, json={**data, "password": ""}))
        from app.modules.access.adapters.auth import SqlAuthStore

        monkeypatch.setattr(SqlAuthStore, "attempt_limits", lambda self: (0, 50))
        _json_error(contract, "post", path, 429, client.post(path, json=data))
    finally:
        db.delete(user)
        db.commit()


def test_ancillary_contract_missing_resources_and_duplicate_group(app_stack, manager_client, employee_client, admin_client):
    from uuid import uuid4

    contract = app_stack["app"].openapi()
    for caller, path in (
        (employee_client, "/api/night/reports/{report_id}/dispatches"),
        (admin_client, "/api/shift-types/{type_id}/revisions"),
        (manager_client, "/api/stays/guests/{gid}/stays"),
    ):
        url = path.format(report_id=0, type_id=0, gid=0)
        _json_error(contract, "get", path, 404, caller.get(url))
    groups = "/api/access/groups"
    path = groups + "/{group_id}"
    first = {"name": uuid4().hex}
    _json_error(contract, "put", path, 404, admin_client.put(groups + "/0", json=first))
    ids = []
    try:
        for data in (first, {"name": uuid4().hex}):
            ids.append(admin_client.post(groups, json=data).json()["id"])
        _json_error(contract, "put", path, 409, admin_client.put(f"{groups}/{ids[1]}", json=first))
    finally:
        for gid in ids:
            admin_client.delete(f"{groups}/{gid}")


def test_coverage_error_contract(app_stack, manager_client):
    contract = app_stack["app"].openapi()
    path = "/api/stays/coverage/{line_id}"
    missing = manager_client.delete(path.format(line_id=0))
    _json_error(contract, "delete", path, 422, missing)
    assert missing.json()["detail"] == "Строка покрытия не найдена"
    _json_error(contract, "delete", path, 422, manager_client.delete(path.format(line_id="bad")))
    path = "/api/stays/coverage/replacements"
    invalid = manager_client.get(path, params={"first": "2031-02-02", "last": "2031-02-01"})
    _json_error(contract, "get", path, 422, invalid)
    assert isinstance(invalid.json()["detail"], str)
    _json_error(contract, "get", path, 422, manager_client.get(path))


def test_print_context_requires_session_contract(app_stack, client):
    path = "/api/auth/context"
    _json_error(app_stack["app"].openapi(), "get", path, 401, client.get(path))


def test_board_export_requires_session_contract(app_stack, client):
    path = "/api/stays/board/units/export"
    query = {"first": "2029-02-01", "last": "2029-02-28", "format": "pdf", "for_print": "true"}
    response = client.get(path, params=query)
    _json_error(app_stack["app"].openapi(), "get", path, 401, response)
    assert "x-butler-auth-context" not in response.headers
    assert "content-disposition" not in response.headers


def test_board_export_requires_permission_contract(app_stack, employee_client, monkeypatch):
    from app.core import permissions

    monkeypatch.setattr(permissions, "principal_permissions", lambda *_: set())
    path = "/api/stays/board/units/export"
    response = employee_client.get(path, params={"first": "2029-02-01", "last": "2029-02-28"})
    _json_error(app_stack["app"].openapi(), "get", path, 403, response)
    assert "x-butler-auth-context" not in response.headers
    assert "content-disposition" not in response.headers
