"""Decide how many units to order at the end of a day."""


class ReplenishmentPolicy:
    """A rule with a stock threshold and an order quantity or target."""

    def __init__(self, threshold: int, amount: int):
        self.threshold = threshold
        self.amount = amount

    def order(self, closing_stock: int) -> int:
        """Return the number of units to order for tomorrow."""
        raise NotImplementedError("Each policy must define how it orders")


class FixedQuantity(ReplenishmentPolicy):
    """Order a fixed amount when closing stock is below the threshold."""

    name = "fixed_quantity"

    def order(self, closing_stock: int) -> int:
        """Return the fixed order quantity or zero."""
        if closing_stock < self.threshold:
            return self.amount
        return 0


class OrderUpTo(ReplenishmentPolicy):
    """Bring stock up to a target when closing stock is below the threshold."""

    name = "order_up_to"

    def order(self, closing_stock: int) -> int:
        """Return the shortfall to the target or zero."""
        if closing_stock < self.threshold:
            return self.amount - closing_stock
        return 0
