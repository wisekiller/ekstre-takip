"""Shared delay calculation for retries after a failed attempt."""


def retry_delay(attempt: int, *, initial: int = 60, maximum: int = 3600) -> int:
    """Return seconds to wait after a one-based attempt, capped before exponentiation."""
    exponent = min(max(attempt - 1, 0), maximum.bit_length())
    return min(maximum, initial * 2**exponent)
