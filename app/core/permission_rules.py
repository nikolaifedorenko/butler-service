from .permission_catalog import _ADMIN_ONLY_KEYS, ALL_KEYS


def resolve(
    base: set[str], role: dict[str, str], groups: list[dict[str, str]], personal: dict[str, str], *, admin: bool
) -> set[str]:
    result = base.copy()
    for layer in ([role], groups, [personal]):
        result.update(k for grants in layer for k, v in grants.items() if v == "allow")
        result.difference_update(k for grants in layer for k, v in grants.items() if v == "deny")
    if admin:
        result.add("access.manage")
    else:
        result.difference_update(_ADMIN_ONLY_KEYS)
    return result.intersection(ALL_KEYS)
