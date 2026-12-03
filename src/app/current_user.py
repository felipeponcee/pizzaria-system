"""Usuário que está usando o sistema agora. A Fase 12 (login) passa a definir este valor."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CurrentUser:
    id: int
    name: str


_current: CurrentUser | None = None


def set_current_user(user_id: int, name: str) -> None:
    global _current
    _current = CurrentUser(user_id, name)


def current_user() -> CurrentUser:
    if _current is None:
        raise RuntimeError("Nenhum usuário definido. Chame set_current_user() ao iniciar.")
    return _current
