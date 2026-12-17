from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import Validation
from app.core.passwords import PasswordPolicy
from app.modules.access.domain.passwords import is_expired, validate_login, validate_new
from tools import check_password_compatibility as local


def test_lengths_and_layout():
    validate_login(" a ")
    for n in (12, 128):
        validate_new(" " + "x" * (n - 2) + " ", PasswordPolicy())
    for n in (11, 129):
        with pytest.raises(Validation):
            validate_new("x" * n, PasswordPolicy())
    for invalid in ("я", "λ", "\n", "\x00"):
        with pytest.raises(Validation):
            validate_login(invalid)


@pytest.mark.parametrize("key,c", [("lower", "a"), ("upper", "B"), ("digit", "7"), ("special", "!")])
def test_classes(key, c):
    policy = PasswordPolicy(**{"require_" + key: True})
    with pytest.raises(Validation):
        validate_new(" " * 12, policy)
    validate_new(" " * 11 + c, policy)


def test_expiry_boundary():
    now = datetime.now(UTC)
    assert not is_expired(now, now + timedelta(days=365), PasswordPolicy())
    assert is_expired(now, now + timedelta(days=1), PasswordPolicy(max_age_days=1))


@pytest.mark.parametrize("password,code", [(" ab ", 0), ("кириллица", 1)])
def test_local_check(monkeypatch, capsys, password, code):
    assert local.main() == 1
    monkeypatch.setattr(local.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(local, "getpass", lambda _: password)
    assert local.main() == code
    out, err = capsys.readouterr()
    assert password not in out + err
