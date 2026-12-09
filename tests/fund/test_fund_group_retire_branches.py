"""Ветви групп в черновике фонда (fund/application/fund_draft_edit.py,
fund/interface/fund_api.py): переименование и вывод группы из состава — через API."""
from __future__ import annotations

from tests.stays.helpers import API, FundDraft, uniq


def test_draft_group_update_and_retire(manager_role_client):
    draft = FundDraft(manager_role_client)
    created = draft.call("POST", "groups", title="Группа " + uniq())
    gid = created["id"]
    draft.call("PUT", f"groups/{gid}", title="Группа переименована " + uniq())
    draft.call("DELETE", f"groups/{gid}")
    draft.publish()
