"""Управление первоначальным и аварийным доступом из терминала владельца."""

import argparse
import sys
from getpass import getpass

from app.bootstrap.registry import wire
from app.core.db import SessionLocal
from app.core.errors import ServiceError
from app.modules.access.application.factors import owner_command


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("activate", "init-recovery", "recover"))
    command = parser.parse_args(argv).command
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit("Требуется интерактивный терминал")
    wire()
    key = password = ""
    if command == "recover":
        key = getpass("Аварийный ключ ")
        password = getpass("Новый пароль ")
        if not password or password != getpass("Повторите пароль "):
            raise SystemExit("Пароли не совпали")
    with SessionLocal() as db:
        try:
            result = owner_command(db, command, key, password)
        except ServiceError as error:
            raise SystemExit(error.message) from None
    print(*result, sep="\n")


if __name__ == "__main__":
    main()
