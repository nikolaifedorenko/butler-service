"""Проверка контракта на ограниченных фрагментах JS и OpenAPI без БД."""
from __future__ import annotations

import sys
from types import SimpleNamespace

from tools import check_api_contract


def _check(monkeypatch, tmp_path, capsys, source, paths, *, verbose=False):
    (tmp_path / "app.js").write_text(source, encoding="utf-8")
    monkeypatch.setattr(check_api_contract, "JS_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["check_api_contract.py", *(["--verbose"] if verbose else [])])
    schema = {"paths": paths}
    monkeypatch.setitem(sys.modules, "app.main", SimpleNamespace(app=SimpleNamespace(openapi=lambda: schema)))
    status = check_api_contract.main()
    return status, capsys.readouterr().out


def test_implicit_get_rejects_post_only_route(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        api('/api/tasks', { silent: true });
        setConfig({ method: 'POST' });
    """, {"/api/tasks": {"post": {}}})
    assert status == 1
    assert "GET    /api/tasks" in output


def test_dynamic_task_id_does_not_match_static_aliases(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        api(`/api/tasks/${id}`);
    """, {"/api/tasks/assignees": {"get": {}}, "/api/tasks/rules": {"get": {}}})
    assert status == 1
    assert "GET    /api/tasks/{}" in output


def test_static_route_uses_own_method_not_dynamic_route(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        api('/api/tasks/rules', { method: 'DELETE' });
    """, {"/api/tasks/rules": {"get": {}}, "/api/tasks/{id}": {"delete": {}}})
    assert status == 1
    assert "DELETE /api/tasks/rules" in output


def test_known_query_key_is_checked_for_its_method(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        api(`/api/stays/guests?detials=${details}`);
    """, {"/api/stays/guests": {"get": {
        "parameters": [{"in": "query", "name": "details"}],
    }}})
    assert status == 1
    assert "detials" in output


def test_download_suffix_matches_both_report_formats(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        downloadBlob(`/api/night/reports/${id}/export.${fmt}`, 'night');
    """, {
        "/api/night/reports/{report_id}/export.docx": {"get": {}},
        "/api/night/reports/{report_id}/export.pdf": {"get": {}},
    }, verbose=True)
    assert status == 0
    assert "/export.docx" not in output
    assert "/export.pdf" not in output


def test_conditional_method_follows_corresponding_path(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        api(editing ? `/api/tasks/${id}` : '/api/tasks', {
            method: editing ? 'GET' : 'POST',
        });
    """, {"/api/tasks": {"post": {}}, "/api/tasks/{task_id}": {"put": {}}})
    assert status == 1
    assert "GET    /api/tasks/{}" in output


def test_indirect_url_keeps_path_check(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const endpoint = '/api/removed';
        api(endpoint, options);
    """, {})
    assert status == 1
    assert "/api/removed" in output


def test_real_call_inside_template_ignores_comments_and_uses_upload_method(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        // api('/api/removed');
        html`<button @click=${() => multipartApi('/api/attachments', fd)}>Save</button>`;
    """, {"/api/attachments": {"post": {}}})
    assert status == 0, output


def test_task_mutation_checks_method_and_template_path(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        async function mutate(path, method, body) { await api(path, { method, body }); }
        mutate(`/api/tasks/${id}`, 'PATCH', { revision });
        mutate(`/api/tasks/${id}/comments`, 'DELETE', { text });
    """, {
        "/api/tasks/{task_id}": {"patch": {}},
        "/api/tasks/{task_id}/comments": {"post": {}},
    }, verbose=True)
    assert status == 1
    assert "DELETE /api/tasks/{}/comments" in output
    assert "PATCH  /api/tasks/{task_id}" not in output


def test_dynamic_mutation_method_is_not_assumed_to_be_get(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        mutate(`/api/tasks/${id}`, method, data);
        mutate(`/api/tasks/${id}/comments`);
    """, {
        "/api/tasks/{task_id}": {"patch": {}},
        "/api/tasks/{task_id}/comments": {"post": {}},
    }, verbose=True)
    assert status == 0
    assert "Вызовов без определённого пути или метода: 2" in output
    assert "POST   /api/tasks/{task_id}/comments" in output
