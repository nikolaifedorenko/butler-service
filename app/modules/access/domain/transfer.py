from dataclasses import dataclass
from typing import Literal

from app.core.errors import Validation


@dataclass(frozen=True)
class TransferRequest:
    source_id: int
    recipient_id: int
    action: Literal["copy", "transfer"]
    keys: tuple[str, ...]


@dataclass(frozen=True)
class Participant:
    id: int
    name: str
    active: bool
    role: str
    rank: int
    max_assignable_rank: int
    base: tuple[str, ...]
    overrides: dict[str, str]
    groups: dict[int, dict[str, str]]
    personal: dict[str, str]
    inherited: tuple[str, ...]
    effective: tuple[str, ...]

    def decisions(self, key: str) -> dict[str, str]:
        layers = {f"role:{self.role}": self.overrides}
        layers.update({f"group:{gid}": grants for gid, grants in self.groups.items()})
        layers[f"user:{self.id}"] = self.personal
        result = {"base": "allow"} if key in self.base else {}
        result.update({label: grants[key] for label, grants in layers.items() if key in grants})
        return result


@dataclass(frozen=True)
class TransferSnapshot:
    operator: Participant
    source: Participant
    recipient: Participant
    grantable: tuple[str, ...]
    actions: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class TransferPreview:
    source: Participant
    recipient: Participant
    source_after: dict[str, str]
    recipient_after: dict[str, str]
    source_effective: list[str]
    recipient_effective: list[str]
    origins: dict[str, dict[str, dict[str, str]]]
    confirmations: list[str]
    remaining: dict[str, list[str]]


def preview(request: TransferRequest, snapshot: TransferSnapshot) -> TransferPreview:
    src, dst = snapshot.source, snapshot.recipient
    keys = set(request.keys)
    if (
        not keys
        or len(keys) != len(request.keys)
        or "access.manage" in keys
        or not keys.issubset(snapshot.grantable)
        or not keys.issubset(src.effective)
    ):
        raise Validation("Выберите действующие разрешения без повторов")
    left, right = src.personal.copy(), dst.personal.copy()
    confirmations = []
    origins = {}
    effective = set(src.effective)
    for key in request.keys:
        origins[key] = {"source": src.decisions(key), "recipient": dst.decisions(key)}
        if request.action == "transfer":
            effective.remove(key)
            left.pop(key, None)
            if key in src.inherited:
                left[key] = "deny"
        if key not in dst.effective:
            right.pop(key, None)
            if key not in dst.inherited:
                right[key] = "allow"
            for label, effect in dst.decisions(key).items():
                if effect == "deny" and (label.startswith("user:") or key not in dst.inherited):
                    confirmations.append(f"{label}:{key}")
    remaining = {
        action: sorted(effective.intersection(paths))
        for action, paths in snapshot.actions.items()
        if keys.intersection(paths) and effective.intersection(paths)
    }
    return TransferPreview(
        src,
        dst,
        left,
        right,
        sorted(effective),
        sorted(set(dst.effective) | keys),
        origins,
        sorted(confirmations),
        remaining,
    )
