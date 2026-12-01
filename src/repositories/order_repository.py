"""Acesso aos pedidos."""
from datetime import datetime

from sqlalchemy import select

from src.models import Order
from src.repositories.base import Repository


class OrderRepository(Repository[Order]):
    model = Order

    def order_by(self) -> tuple:
        return (Order.created_at.desc(), Order.id.desc())

    def list_between(
        self, start: datetime, end: datetime, status: str | None = None
    ) -> list[Order]:
        """Pedidos criados em [start, end), do mais recente para o mais antigo."""
        stmt = (
            select(Order)
            .where(Order.created_at >= start, Order.created_at < end)
            .order_by(*self.order_by())
        )
        if status is not None:
            stmt = stmt.where(Order.status == status)
        return list(self.session.scalars(stmt))
