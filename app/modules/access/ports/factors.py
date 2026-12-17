from typing import Protocol

from .auth import AuthStore


class FactorStore(AuthStore, Protocol):
    def consume_step(self, user_id: int, step: int) -> bool: ...
