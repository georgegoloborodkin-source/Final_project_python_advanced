"""Convert monetary inputs and format results using integer euro cents."""

from decimal import Decimal, ROUND_HALF_UP


def to_cents(amount: Decimal) -> int:
    """Convert a finite amount in euros with no fractional cents."""
    if not amount.is_finite() or not 0 <= amount <= Decimal("92233720368547758.07"):
        raise ValueError("must be a finite non-negative amount in range for SQLite cents")
    whole_cents = amount.quantize(Decimal("0.01"))
    if amount != whole_cents:
        raise ValueError("must be expressible in whole cents")
    return int(whole_cents * 100)


def rounded(value: Decimal, places: int) -> str:
    """Format a decimal with a fixed number of places and half-up rounding."""
    return format(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), "f")


def euros(cents: int, runs: int = 1) -> str:
    """Format cents as euros, optionally averaged across several runs."""
    return rounded(Decimal(cents) / (100 * runs), 2)
