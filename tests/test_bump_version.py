"""tools/bump_version.py: --check ловит правку оболочки без новой
версии, а ключ вместо версии (`--help`) не записывается в index.html и sw.js."""
from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def tool(tmp_path, monkeypatch):
    shutil.copytree(ROOT / "static", tmp_path / "static")
    spec = importlib.util.spec_from_file_location("bump_version", ROOT / "tools" / "bump_version.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    print_page = tmp_path / "print_page.py"
    shutil.copyfile(mod.PRINT_PAGE, print_page)
    monkeypatch.setattr(mod, "INDEX", tmp_path / "static" / "index.html")
    monkeypatch.setattr(mod, "SW", tmp_path / "static" / "sw.js")
    monkeypatch.setattr(mod, "ASSETS_DIR", tmp_path / "static")
    monkeypatch.setattr(mod, "PRINT_PAGE", print_page)
    return mod


def test_check_catches_js_change_without_bump(tool):
    assert tool.check() == 0
    app_js = tool.ASSETS_DIR / "js" / "app.js"
    app_js.write_text(app_js.read_text(encoding="utf-8") + "\n// правка\n", encoding="utf-8")
    assert tool.check() == 1
    assert tool.bump("2099-01-01a") == 0
    assert tool.check() == 0


def test_flag_is_not_written_as_version(tool, monkeypatch):
    before = tool.SW.read_text(encoding="utf-8")
    for flag in ("--help", "-x"):
        monkeypatch.setattr("sys.argv", ["bump_version.py", flag])
        tool.main()
    assert tool.SW.read_text(encoding="utf-8") == before


def test_new_module_script_is_added_by_bump(tool):
    """Шаг 5.4: файл раздела нового модуля попадает в index.html без ручной правки."""
    (tool.ASSETS_DIR / "js" / "modules" / "zz_probe.js").write_text("'use strict';\n", encoding="utf-8")
    assert tool.check() == 1
    assert tool.bump("2099-01-01a") == 0
    assert '<script type="module" src="/static/js/modules/zz_probe.js"></script>' in \
        tool.INDEX.read_text(encoding="utf-8")
    assert tool.check() == 0


def test_module_scripts_have_no_version_query(tool):
    """Модуль, подключённый с ?v=, — другой модуль, чем тот же файл по import без запроса: код выполнился бы дважды."""
    tool.bump("2099-01-01a")
    index = tool.INDEX.read_text(encoding="utf-8")
    assert 'type="module" src="/static/js/core.js"' in index and 'type="module" src="/static/js/app.js"' in index
    assert '<script type="module" src="/static/js/core.js?' not in index
    assert index.count('src="/static/js/bootstrap.js"') == 1
    assert index.index('/static/js/app.js') < index.index('/static/js/bootstrap.js') < index.index('/static/js/modules/')
    assert 'ui/theme.js?v=2099-01-01a' in index                  # обычный скрипт версионируется
    shell = tool.SW.read_text(encoding="utf-8")
    assert shell.count("'/static/js/bootstrap.js',") == 1
    assert "'/static/js/core.js'," in shell and "'/static/css/tokens.css?v=2099-01-01a'" in shell


def test_static_version_bump_keeps_print_child_key_in_sync(tool):
    assert tool.bump("2099-01-01a") == 0
    path = "/static/js/print-page.js?v=2099-01-01a"
    shell = tool.SW.read_text(encoding="utf-8")
    assert f"'{path}'" in shell
    assert "'/static/js/print-page.js'" not in shell
    spec = importlib.util.spec_from_file_location("bumped_print_page", tool.PRINT_PAGE)
    renderer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(renderer)
    assert f'<script src="{path}" defer></script>' in renderer.print_page(renderer.PrintIn(body=""))
    assert tool.check() == 0


@pytest.mark.parametrize("suffix", ["&extra=1", "#child", "/extra", "?again"])
def test_check_rejects_trailing_print_child_url(tool, suffix):
    source = tool.PRINT_PAGE.read_text(encoding="utf-8")
    url = tool.shell_url(tool.PRINT_CHILD, tool.current_versions()["index.html"][0])
    assert source.count(url) == 1
    tool.PRINT_PAGE.write_text(source.replace(url, url + suffix), encoding="utf-8")
    assert tool.check() == 1
