"""Проверка контракта на ограниченных фрагментах JS и OpenAPI без БД."""
from __future__ import annotations

import sys
from types import SimpleNamespace

from tools import check_api_contract


def _check(monkeypatch, tmp_path, capsys, source, paths, *, verbose=False):
    js = tmp_path / "js"
    js.mkdir(exist_ok=True)
    (js / "app.js").write_text(source, encoding="utf-8")
    monkeypatch.setattr(check_api_contract, "JS_DIR", js)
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


def test_fund_helpers_match_operation_and_check_preview_key(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        fundWrite(draft, unit ? 'PUT' : 'POST',
            unit ? `/api/fund/units/${unit.id}` : '/api/fund/units', body);
        fundWrite(draft, 'DELETE', `/api/fund/units/${unit.id}`);
        fundPostFile('/api/fund/reset?preview=1', { file: file() });
    """, {
        "/api/fund/units": {"post": {}},
        "/api/fund/units/{uid}": {"put": {}, "delete": {}},
        "/api/fund/reset": {"post": {}},
    }, verbose=True)
    assert status == 1
    assert "неизвестные параметры: preview" in output
    assert "Проверяемых вызовов: 4" in output
    assert "маршрут или метод отсутствует" not in output


def test_preview_form_and_dictionary_deletion_check_actual_methods(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        previewThenSave({ url: g ? `/api/guests/${g.id}` : '/api/guests',
            method: g ? 'PUT' : 'POST', body, out: () => find(m) });
        staysConfirmDelete('/api/labels', record.id, 'метку', rerender);
    """, {
        "/api/guests": {"post": {}},
        "/api/guests/{gid}": {"patch": {}},
        "/api/labels": {"get": {}},
        "/api/labels/{lid}": {"delete": {}},
    }, verbose=True)
    assert status == 1
    assert "PUT    /api/guests/{}" in output
    assert "Проверяемых вызовов: 3" in output
    assert "DELETE /api/labels" not in output


def test_unknown_options_and_different_conditions_do_not_invent_operations(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        previewThenSave({ url: '/api/items', method: 'POST', ...overrides });
        previewThenSave({ url: '/api/items', method: 'POST', [key]: value });
        previewThenSave({ url, method });
        fundWrite(draft, edit ? 'PUT' : 'POST', record ? '/api/one' : '/api/items');
        fundWrite(draft, method, '/api/items');
    """, {"/api/items": {"get": {}}, "/api/one": {"get": {}}}, verbose=True)
    assert status == 0
    assert "Проверяемых вызовов: 0" in output
    assert "Вызовов без определённого пути или метода: 5" in output


def test_mixed_path_keeps_error_and_reports_dynamic_alternative(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        /* api(path); */
        html`<p>${api(ok ? '/api/known' : dynamic(), {method: 'POST'})}</p>`;
    """, {"/api/known": {"get": {}}}, verbose=True)
    assert status == 1
    assert "POST   /api/known" in output
    assert "Вызовов без определённого пути или метода: 1" in output
    assert "app.js:3" in output and "ветвь 2" in output and "путь" in output


def test_method_alternatives_report_each_branch_once_per_call(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        api('/api/x', {method: ok ? before : after});
        api('/api/x', {method: ok ? 'POST' : after});
    """, {"/api/x": {"post": {}}}, verbose=True)
    assert status == 0
    assert "Вызовов без определённого пути или метода: 2" in output
    assert "app.js:2" in output and "app.js:3" in output
    assert output.count("ветвь 1") == 1
    assert output.count("ветвь 2") == 2
    assert "Проверяемых вызовов: 1" in output


def test_literal_constant_checks_method_and_query(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const CONFIG = '/api/task-push/config?bad=1';
        function load() { return api(CONFIG); }
        function update() {
            const sub = '/api/task-push/subscription';
            return api(sub, {method: 'DELETE'});
        }
    """, {"/api/task-push/config": {"get": {}}, "/api/task-push/subscription": {"put": {}}})
    assert status == 1
    assert "неизвестные параметры: bad" in output
    assert "DELETE /api/task-push/subscription" in output


def test_shadowed_and_out_of_scope_names_are_not_resolved(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const CONFIG = '/api/items';
        function load(CONFIG) { return api(CONFIG); }
        { const LOCAL = '/api/items'; }
        api(LOCAL);
        const endpoint = '/api/items' + suffix;
        api(endpoint);
    """, {"/api/items": {"post": {}}}, verbose=True)
    assert status == 0
    assert "Вызовов без определённого пути или метода: 3" in output


def test_native_forms_check_action_and_default_get(monkeypatch, tmp_path, capsys):
    (tmp_path / "index.html").write_text("""
        <!-- <form action="/api/comment"> -->
        <FORM ACTION='/api/auth/login-form' METHOD="post"></FORM>
        <form action="/api/search"></form>
        <form action="/api/ignored" method="dialog"></form>
        <form action="/public"></form>
    """, encoding="utf-8")
    status, output = _check(monkeypatch, tmp_path, capsys, "", {
        "/api/auth/login-form": {"get": {}}, "/api/search": {"post": {}},
    })
    assert status == 1
    assert "POST   /api/auth/login-form" in output
    assert "GET    /api/search" in output
    assert "Проверяемых вызовов: 2" in output


def test_for_initializer_does_not_escape_loop(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        for (const target = '/api/loop'; running; ) { break; }
        api(target);
    """, {"/api/loop": {"post": {}}})
    assert status == 0
    assert "Вызовов без определённого пути или метода: 1" in output


def test_native_form_preserves_query_only_on_post(monkeypatch, tmp_path, capsys):
    (tmp_path / "index.html").write_text("""
        <form action="/api/search?replaced=1"></form>
        <form action="/api/save?kept=1" method="post"></form>
    """, encoding="utf-8")
    status, output = _check(monkeypatch, tmp_path, capsys, "", {
        "/api/search": {"get": {}}, "/api/save": {"post": {}},
    })
    assert status == 1
    assert "replaced" not in output
    assert "неизвестные параметры: kept" in output


def test_wrapper_query_keys_are_checked_per_operation(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        previewThenSave({url: '/api/save?old=1', method: 'PUT'});
        fundWrite(d, 'DELETE', '/api/units/1');
        fundWrite(d, 'POST', '/api/units', body);
    """, {
        "/api/save": {"put": {"parameters": [{"in": "query", "name": "old"}]}},
        "/api/units/{id}": {"delete": {}},
        "/api/units": {"post": {}},
    })
    assert status == 1
    assert "неизвестные параметры: preview" in output
    assert "неизвестные параметры: draft_id, rev" in output
    assert "POST   /api/units" not in output


def test_local_builders_keep_method_pairs_and_query(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const url = () => (st.id ? `/api/blocks/${st.id}` : '/api/blocks');
        const method = () => (st.id ? 'PUT' : 'POST');
        api(`${url()}?preview=1`, {method: method()});
        api(url(), {method: method()});
        api('/api/blocks/' + result.id);
    """, {"/api/blocks": {"post": {}}, "/api/blocks/{id}": {"put": {}}}, verbose=True)
    assert status == 1
    assert output.count("неизвестные параметры: preview") == 2
    assert "GET    /api/blocks/{}" in output
    assert "Проверяемых вызовов: 5" in output


def test_scoped_urls_preserve_missing_branch_and_shadow(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const path = '/api/items';
        function load(path) { api(path); }
        function edit() { const path = ok ? '/api/item' : external(); api(path, {method:'PUT'}); }
        api(path);
    """, {"/api/items": {"get": {}}, "/api/item": {"get": {}}}, verbose=True)
    assert status == 1
    assert "PUT    /api/item" in output
    assert "app.js:3 api — не удалось определить путь" in output
    assert "app.js:4 api — ветвь 2" in output
    assert "Проверяемых вызовов: 2" in output


def test_local_query_variants_retain_base_keys(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const base = `/api/guests/${id}/family`;
        api(base + (active === guest.id ? '' : `?focus_id=${active}`));
        const del = `/api/blocks/${id}?version=${v}`;
        api(`${del}&preview=1`, {method:'DELETE'});
    """, {"/api/guests/{id}/family": {"get": {}}, "/api/blocks/{id}": {"delete": {}}})
    assert status == 1
    assert "неизвестные параметры: focus_id" in output
    assert "неизвестные параметры: preview, version" in output
    assert "Проверяемых вызовов: 3" in output


def test_verbose_distinguishes_forwarding_windows_and_response(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        function mutate(path, method, body) { api(path, {method, body}); }
        window.open('', '_blank');
        const url = URL.createObjectURL(blob);
        window.open(url, '_blank');
        downloadBlob(r.backup_url, r.backup);
        window.open(remote);
    """, {}, verbose=True)
    assert status == 0
    assert "Вызовов без определённого пути или метода: 1" in output
    assert "app.js:2 api — обёртка mutate" in output
    assert output.count("локальное окно") == 2
    assert "app.js:6 downloadBlob — backup_url" in output
    assert "app.js:7 open — не удалось" in output


def test_arrow_and_destructuring_do_not_borrow_outer_address(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const path = '/api/outer';
        items.map(path => api(path));
        function run({path}) { api(path); }
        { const path = dynamic(); api(path); }
        { api(path); const path = '/api/later'; }
    """, {"/api/outer": {"post": {}}, "/api/later": {"post": {}}}, verbose=True)
    assert status == 0
    assert "Вызовов без определённого пути или метода: 4" in output


def test_lease_builder_and_partial_paths(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const lease = id => `/api/reservations/${id}/edit-lease`;
        const path = lease(id);
        api(path, {method:'DELETE'});
        api(lease(rid));
        api('/api/items/' + dynamic());
    """, {"/api/reservations/{id}/edit-lease": {"post": {}}, "/api/items": {"get": {}}}, verbose=True)
    assert status == 1
    assert "DELETE /api/reservations/{}/edit-lease" in output
    assert "GET    /api/reservations/{}/edit-lease" in output
    assert "app.js:6 api — не удалось определить путь" in output


def test_access_and_dictionary_wrappers_validate_caller_urls(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        matrixModal({url: `/api/groups/${id}/grants`});
        matrixModal({url: dynamic()});
        const col = (result, kind, url, title, ph) => { api(url, {method:'POST'}); };
        html`${col(deps, 'dep', '/api/deps', 'title', 'ph')}`;
    """, {"/api/groups/{id}/grants": {"get": {}}, "/api/deps": {"get": {}},
          "/api/deps/{id}": {"get": {}}}, verbose=True)
    assert status == 1
    assert "PUT    /api/groups/{}/grants" in output
    assert "POST   /api/deps" in output
    assert "DELETE /api/deps/{}" in output
    assert "PUT    /api/deps/{}" in output
    assert "app.js:3 matrixModal — не удалось" in output


def test_board_export_and_conditional_map_keep_unknown_alternatives(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const exportPath = (format, forPrint = false) => {
            const params = new URLSearchParams(boardParams);
            return '/api/export?' + params;
        };
        downloadBlob(exportPath(format), name);
        const paths = { mine: can('read') && '/api/mine', other: remote() };
        api(paths[key]);
    """, {"/api/export": {"post": {}}, "/api/mine": {"post": {}}}, verbose=True)
    assert status == 1
    assert "GET    /api/export" in output
    assert "GET    /api/mine" in output
    assert "app.js:8 api — ветвь 2" in output


def test_indirect_wrapper_templates_and_unrelated_dynamic_calls(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        function fundWrite(draft, method, url) {
            api(`${url}?${new URLSearchParams(target)}`, {method});
            api(otherUrl);
        }
        function staysConfirmDelete(url, id) { api(`${url}/${id}`, {method:'DELETE'}); }
    """, {}, verbose=True)
    assert status == 0
    assert "app.js:3 api — обёртка fundWrite" in output
    assert "app.js:4 api — не удалось" in output
    assert "app.js:6 api — обёртка staysConfirmDelete" in output


def test_imported_lease_builder_checks_actual_export(monkeypatch, tmp_path, capsys):
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "stays_edit_lease.js").write_text(
        "export const reservationEditLeasePath = id => `/api/lease/${id}`;", encoding="utf-8",
    )
    status, output = _check(monkeypatch, tmp_path, capsys, """
        import { reservationEditLeasePath } from './stays_edit_lease.js';
        api(reservationEditLeasePath(rid));
    """, {"/api/lease/{id}": {"post": {}}})
    assert status == 1
    assert "GET    /api/lease/{}" in output


def test_outer_url_survives_arrow_parameter_but_not_destructuring(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const url = '/api/x';
        tasks.map(url => api(url));
        api(url);
        function read(opts) { const {id, url} = opts; api(url, {method:'DELETE'}); }
    """, {"/api/x": {"post": {}}}, verbose=True)
    assert status == 1
    assert "GET    /api/x" in output
    assert "DELETE /api/x" not in output
    assert "Вызовов без определённого пути или метода: 2" in output


def test_import_does_not_truncate_dynamic_suffix(monkeypatch, tmp_path, capsys):
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "stays_edit_lease.js").write_text(
        "export const reservationEditLeasePath = id => `/api/lease/${id}` + suffix;", encoding="utf-8",
    )
    status, output = _check(monkeypatch, tmp_path, capsys, """
        import { reservationEditLeasePath } from './stays_edit_lease.js';
        api(reservationEditLeasePath(rid));
    """, {"/api/lease/{id}": {"post": {}}}, verbose=True)
    assert status == 0
    assert "app.js:3 api — не удалось" in output


def test_secondary_declarations_and_function_scoped_var_hide_outer_url(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const url = '/api/a';
        function f() { const x = make(1, 2), url = dynamic(); api(url); }
        function g() { if (enabled) { var url = dynamic(); } api(url); }
        function h() { let x, {url} = opts; api(url); }
        function k() { const id = 1, url = dynamic()
            api(url); }
        function j() { api(url); const {url} = opts }
        api(url, {method: 'POST'});
    """, {"/api/a": {"post": {}}}, verbose=True)
    assert status == 0
    assert "Проверяемых вызовов: 1" in output
    assert "Вызовов без определённого пути или метода: 5" in output
    for line in (3, 4, 5, 7, 8):
        assert f"app.js:{line} api — не удалось определить путь" in output


def test_shadowed_condition_does_not_pair_unrelated_path_and_method(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const u = flag ? '/api/a' : '/api/b';
        function f(flag) { api(u, {method: flag ? 'GET' : 'POST'}); }
        function g(flag) { const verb = flag ? 'GET' : 'POST'; api(u, {method: verb}); }
    """, {"/api/a": {"get": {}}, "/api/b": {"post": {}}}, verbose=True)
    assert status == 0
    assert "Проверяемых вызовов: 0" in output
    for line in (3, 4):
        assert f"app.js:{line} api — условия" in output


def test_map_condition_is_bound_where_object_was_created(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const u = {key: flag ? '/api/a' : '/api/b', fixed: '/api/c'};
        function f(flag) { api(u[k], {method: flag ? 'GET' : 'POST'}); }
    """, {"/api/a": {"get": {}}, "/api/b": {"post": {}},
          "/api/c": {"get": {}, "post": {}}}, verbose=True)
    assert status == 0
    assert "Проверяемых вызовов: 2" in output
    assert "app.js:3 api — ветвь 1 — условия" in output


def test_arrow_parameter_is_distinct_from_caller_condition(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const u = flag => flag ? '/api/a' : '/api/b';
        api(u(other), {method: flag ? 'GET' : 'POST'});
        const path = u(other);
        api(path, {method: flag ? 'GET' : 'POST'});
    """, {"/api/a": {"get": {}}, "/api/b": {"post": {}}}, verbose=True)
    assert status == 0
    assert "Проверяемых вызовов: 0" in output
    for line in (3, 5):
        assert f"app.js:{line} api — условия" in output


def test_local_function_hides_outer_builder_throughout_block(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const url = () => '/api/a';
        function f() {
            api(url());
            function url() { return dynamic(); }
            api(url());
        }
        api(url(), {method:'POST'});
    """, {"/api/a": {"post": {}}}, verbose=True)
    assert status == 0
    assert "Проверяемых вызовов: 1" in output
    for line in (4, 6):
        assert f"app.js:{line} api — не удалось определить путь" in output


def test_function_declaration_after_line_break_hides_outer_builder(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const url = () => '/api/a';
        function f() {
            api(url())
            function url() { return dynamic(); }
            api(url());
        }
        function g() {
            api(url());
            void x
            function url() { return dynamic(); }
            api(url());
        }
    """, {"/api/a": {"post": {}}}, verbose=True)
    assert status == 0
    assert "Проверяемых вызовов: 0" in output
    for line in (4, 6, 9, 12):
        assert f"app.js:{line} api — не удалось определить путь" in output


def test_named_function_expression_hides_builder_only_inside_body(monkeypatch, tmp_path, capsys):
    status, output = _check(monkeypatch, tmp_path, capsys, """
        const url = () => '/api/a';
        const other = function url() { api(url()); };
        api(url(), {method:'POST'});
    """, {"/api/a": {"post": {}}}, verbose=True)
    assert status == 0
    assert "Проверяемых вызовов: 1" in output
    assert "app.js:3 api — не удалось определить путь" in output
    assert "app.js:4" not in output
