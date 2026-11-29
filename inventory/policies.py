"""Replenishment strategies with a shared order-request interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True, slots=True)
class ReplenishmentPolicy(ABC):
    """Request units to arrive the next morning from closing stock."""

    threshold: int
    name: ClassVar[str]

    @abstractmethod
    def order(self, ending_stock: int) -> int:
        """Return the number of units to order."""


@dataclass(frozen=True, slots=True)
class FixedQuantity(ReplenishmentPolicy):
    """Order a fixed quantity when stock is strictly below the threshold."""

    quantity: int
    name: ClassVar[str] = "fixed_quantity"

    def order(self, ending_stock: int) -> int:
        """Request the fixed order quantity or zero."""
        return self.quantity if ending_stock < self.threshold else 0


@dataclass(frozen=True, slots=True)
class OrderUpTo(ReplenishmentPolicy):
    """Order up to the target when stock is strictly below the threshold."""

    target: int
    name: ClassVar[str] = "order_up_to"

    def order(self, ending_stock: int) -> int:
        """Request the shortfall to the target or zero."""
        return self.target - ending_stock if ending_stock < self.threshold else 0
