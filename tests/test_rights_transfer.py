from dataclasses import replace

import pytest

from app.core.errors import Validation
from app.modules.access.domain.transfer import Participant, TransferRequest, TransferSnapshot, preview

KEY = "stays.view"
req = TransferRequest(5, 7, "transfer", (KEY,))
source = Participant(
    5,
    "A",
    True,
    "employee",
    1,
    0,
    (KEY, "stays.occupancy"),
    {},
    {},
    {},
    (KEY, "stays.occupancy"),
    (KEY, "stays.occupancy"),
)
recipient = replace(
    source, id=7, base=(), effective=(), inherited=(), groups={3: {KEY: "deny"}}, personal={KEY: "deny"}
)
snap = TransferSnapshot(
    replace(source, id=1, role="admin"), source, recipient, (KEY,), {"board.read": (KEY, "stays.occupancy")}
)


def test_transfer_matrix(app_stack):
    result = preview(req, snap)
    assert set(result.confirmations) == {"user:7:stays.view", "group:3:stays.view"}
    assert result.source_after == {KEY: "deny"} and result.recipient_after == {KEY: "allow"}
    assert preview(replace(req, action="copy"), snap).source_after == {}
    personal = replace(source, base=(), inherited=(), personal={KEY: "allow"})
    assert preview(req, replace(snap, source=personal)).source_after == {}
    allowed = replace(recipient, groups={}, personal={}, base=(KEY,), inherited=(KEY,), effective=(KEY,))
    assert preview(req, replace(snap, recipient=allowed)).recipient_after == {}
    assert (
        preview(req, replace(snap, recipient=replace(allowed, effective=(), personal={KEY: "deny"}))).recipient_after
        == {}
    )


def test_alternative_access(app_stack):
    assert preview(req, snap).remaining["board.read"] == ["stays.occupancy"]


@pytest.mark.parametrize("keys", [(), (KEY, KEY), ("bad",), ("access.manage",), ("cars.view",)])
def test_invalid_selection(app_stack, keys):
    with pytest.raises(Validation):
        preview(replace(req, keys=keys), snap)


def test_alternatives_match_permission_dependencies():
    import ast
    from pathlib import Path

    from app.core.permission_catalog import ACTION_KEYS

    actions = set()
    for path in Path("app/modules").glob("*/interface/*.py"):
        for call in ast.walk(ast.parse(path.read_text())):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                    and call.func.id == "require_perm" and len(call.args) > 1):
                actions.add(frozenset(ast.literal_eval(arg) for arg in call.args))
    assert actions == {frozenset(keys) for keys in ACTION_KEYS.values()}
