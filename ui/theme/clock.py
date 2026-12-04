"""Horloge injectable et règle jour/nuit : jour de 7h00 (inclus) à 19h00 (exclu)."""
from __future__ import annotations

from datetime import datetime, time, timedelta

DAY_START = time(7, 0)
NIGHT_START = time(19, 0)


class SystemClock:
    def now(self) -> datetime:
        return datetime.now()


def is_day(now: datetime) -> bool:
    return DAY_START <= now.time() < NIGHT_START


def next_switch(now: datetime) -> datetime:
    """Prochain instant de basculement jour/nuit, strictement après `now`."""
    for day in (now.date(), now.date() + timedelta(days=1)):
        for t in (DAY_START, NIGHT_START):
            cand = datetime.combine(day, t)
            if cand > now:
                return cand
    raise AssertionError("inatteignable")      # pragma: no cover


def millis_until_switch(now: datetime) -> int:
    return max(1, int((next_switch(now) - now).total_seconds() * 1000) + 1)
