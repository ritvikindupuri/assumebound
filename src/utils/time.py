"""Datetime helpers shared by audit hashing and session expiry."""
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any


def to_naive_utc(value: datetime) -> datetime:
    """Return a naive UTC datetime."""
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def epoch_seconds(value: datetime) -> int:
    """Absolute epoch seconds, treating naive values as UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp())


def timestamp_millis(value: datetime) -> int:
    """Epoch milliseconds for an audit-log timestamp."""
    return epoch_seconds(value) * 1000 + int(value.microsecond / 1000)


def hash_timestamp(millis: int) -> str:
    """ISO timestamp embedded in an audit entry hash.

    The logger and the offline verifier both call this so a stored entry
    recomputes the same digest.
    """
    return datetime.fromtimestamp(int(millis) / 1000).isoformat()


def coerce_millis(value: Any) -> int:
    """Accept int, DynamoDB Decimal, or a numeric/ISO string."""
    if isinstance(value, datetime):
        return timestamp_millis(value)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
                return int(text)
            if text and all(ch.isdigit() or ch in ".-" for ch in text):
                return int(Decimal(text))
        except Exception:
            pass
        return timestamp_millis(datetime.fromisoformat(text))
    if isinstance(value, Decimal):
        return int(value)
    return int(value)
