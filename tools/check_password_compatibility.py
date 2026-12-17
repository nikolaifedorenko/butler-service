import sys
import warnings
from getpass import GetPassWarning, getpass

from app.core.errors import Validation
from app.modules.access.domain.passwords import validate_login


def main() -> int:
    if not sys.stdin.isatty():
        print("Нужен интерактивный терминал")
        return 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            validate_login(getpass("Текущий пароль: "))
    except (Validation, GetPassWarning, EOFError):
        print("Не удалось проверить пароль или найдены недопустимые символы")
        return 1
    print("Алфавит совместим")
    return 0


if __name__ == "__main__":
    sys.exit(main())
