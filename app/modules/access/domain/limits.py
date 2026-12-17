from datetime import datetime, timedelta


def active(expires: datetime, last: datetime, idle: int | None, now: datetime) -> bool:
    return expires > now and (idle is None or last + timedelta(minutes=idle) > now)
