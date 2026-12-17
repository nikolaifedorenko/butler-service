from datetime import datetime


def interval(now: datetime) -> int:
    return int(now.timestamp()) // 30


def valid_code(code: str) -> bool:
    return len(code) == 6 and code.isascii() and code.isdigit()
