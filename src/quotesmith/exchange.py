"""Exchange interface. Implement this to connect a real venue or a simulator."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from .models import Order, OrderRequest, Snapshot


class ExchangeError(Exception):
    """Error returned by an exchange adapter. ``code`` is a short machine label."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


class Exchange(ABC):
    @abstractmethod
    async def view(self) -> Snapshot:
        """Return account state, market book, recent orders, and recent fills."""

    @abstractmethod
    async def submit(self, request: OrderRequest, lifetime_ms: int = 30_000) -> Order:
        """Place an order and return the accepted order record."""

    @abstractmethod
    async def cancel(self, order_id: str, lifetime_ms: int = 30_000) -> Order:
        """Cancel a live order. Raise ExchangeError if the venue refuses."""

    def has_pending_request(self) -> bool:
        """True if an earlier submit timed out and its result is unknown."""
        return False

    async def recover_original(self) -> Any | None:
        """Return the original result of an uncertain request, if one exists."""
        return None

    def close(self) -> None:
        """Release network or file resources."""
