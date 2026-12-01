"""Pedidos: criação, edição, andamento (status) e cancelamento.

Valida contra o cardápio, calcula valores e grava o histórico (nomes e preços copiados).
"""
import logging
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from src.core.dates import local_day_range_utc
from src.core.exceptions import BusinessRuleError, NotFoundError
from src.models import (
    Additional,
    AuditLog,
    Customer,
    Flavor,
    Order,
    OrderItem,
    OrderItemAdditional,
    OrderItemFlavor,
    Product,
    Size,
    User,
)
from src.models.constants import ORDER_STATUSES
from src.repositories.order_repository import OrderRepository
from src.schemas.base import check_text, validate_or_raise
from src.schemas.order import OrderIn, OrderItemIn
from src.services.pricing import HalfAndHalfRule, calculate_totals, pizza_unit_price

logger = logging.getLogger(__name__)

# Andamento normal do pedido. "canceled" é alcançado só por cancel_order().
NEXT_STATUS = {"received": "preparing", "preparing": "ready", "ready": "delivered"}
FINAL_STATUSES = frozenset({"delivered", "canceled"})
EDITABLE_STATUS = "received"


class OrderService:
    def __init__(
        self, session: Session, half_rule: HalfAndHalfRule = HalfAndHalfRule.HIGHEST
    ) -> None:
        self.session = session
        self.half_rule = half_rule
        self.repo = OrderRepository(session)

    # ---- Consultas ----
    def get(self, order_id: int) -> Order:
        order = self.repo.get(order_id)
        if order is None:
            raise NotFoundError("Pedido não encontrado.")
        return order

    def list_for_day(self, day: date, status: str | None = None) -> list[Order]:
        """Pedidos do dia (horário local do PC), do mais recente para o mais antigo."""
        if status is not None and status not in ORDER_STATUSES:
            raise BusinessRuleError("Status de pedido inválido.")
        start, end = local_day_range_utc(day)
        return self.repo.list_between(start, end, status)

    # ---- Criação e edição ----
    def create_order(self, **data: Any) -> Order:
        """Cria o pedido completo em uma única transação, com nomes e preços copiados."""
        dto = self._validate(data)
        order = Order(created_by=dto.created_by, status="received")
        self._fill(order, dto)
        self.session.add(order)
        self.session.flush()
        logger.info("Pedido criado: id=%s total=%s centavos", order.id, order.total_cents)
        return order

    def update_order(self, order_id: int, **data: Any) -> Order:
        """Substitui itens e dados do pedido. Só enquanto ele ainda não foi para o preparo."""
        dto = self._validate(data)
        order = self.get(order_id)
        if order.status != EDITABLE_STATUS:
            raise BusinessRuleError(
                "Só é possível editar pedidos com status Recebido. "
                "Depois que o preparo começa, cancele e faça um novo pedido."
            )
        self._fill(order, dto)
        self.session.flush()
        logger.info("Pedido alterado: id=%s total=%s centavos", order.id, order.total_cents)
        return order

    # ---- Andamento ----
    def advance_status(self, order_id: int) -> Order:
        """Leva o pedido para a próxima etapa: Recebido → Em preparação → Pronto → Entregue."""
        order = self.get(order_id)
        next_status = NEXT_STATUS.get(order.status)
        if next_status is None:
            raise BusinessRuleError("Este pedido já foi finalizado ou cancelado.")
        previous, order.status = order.status, next_status
        self.session.flush()
        logger.info("Pedido %s: %s -> %s", order.id, previous, next_status)
        return order

    def cancel_order(self, order_id: int, reason: str, user_id: int) -> Order:
        """Cancela com motivo obrigatório e registra no log de auditoria."""
        try:
            reason = check_text((reason or "").strip(), "motivo do cancelamento", 300)
        except ValueError as exc:
            raise BusinessRuleError(str(exc)) from None
        order = self.get(order_id)
        if order.status == "canceled":
            raise BusinessRuleError("Este pedido já está cancelado.")
        if order.status == "delivered":
            raise BusinessRuleError("Pedido já entregue não pode ser cancelado.")
        order.status = "canceled"
        order.cancel_reason = reason
        self.session.add(
            AuditLog(
                user_id=user_id, action="cancel", entity="order",
                entity_id=order.id, details=reason,
            )
        )
        self.session.flush()
        logger.info("Pedido cancelado: id=%s", order.id)
        return order

    # ---- Internos ----
    def _validate(self, data: dict[str, Any]) -> OrderIn:
        dto = validate_or_raise(OrderIn, **data)
        self._get_active(User, dto.created_by, "Usuário")
        if dto.customer_id is not None and self.session.get(Customer, dto.customer_id) is None:
            raise BusinessRuleError("Cliente não encontrado.")
        return dto

    def _fill(self, order: Order, dto: OrderIn) -> None:
        """Monta itens e totais e copia os dados do formulário para o pedido."""
        items = [self._build_item(item) for item in dto.items]
        totals = calculate_totals(
            [item.unit_price_cents * item.quantity for item in items],
            dto.discount_cents,
            dto.delivery_fee_cents,
        )
        order.order_type = dto.order_type
        order.customer_id = dto.customer_id
        order.address_id = dto.address_id
        order.customer_name = dto.customer_name
        order.customer_phone = dto.customer_phone
        order.delivery_address = dto.delivery_address if dto.order_type == "delivery" else None
        order.subtotal_cents = totals.subtotal_cents
        order.discount_cents = totals.discount_cents
        order.delivery_fee_cents = totals.delivery_fee_cents
        order.total_cents = totals.total_cents
        order.payment_method = dto.payment_method
        order.notes = dto.notes
        order.items = items

    def _get_active(self, model, entity_id: int | None, label: str):
        entity = self.session.get(model, entity_id)
        if entity is None or not entity.active:
            raise BusinessRuleError(f"{label} indisponível.")
        return entity

    def _build_item(self, dto: OrderItemIn) -> OrderItem:
        if dto.kind == "pizza":
            return self._build_pizza(dto)
        return self._build_product(dto)

    def _build_product(self, dto: OrderItemIn) -> OrderItem:
        product = self._get_active(Product, dto.product_id, "Produto")
        return OrderItem(
            item_type="product",
            product_id=product.id,
            name=product.name,
            quantity=dto.quantity,
            unit_price_cents=product.price_cents,
            notes=dto.notes,
        )

    def _build_pizza(self, dto: OrderItemIn) -> OrderItem:
        size = self._get_active(Size, dto.size_id, "Tamanho")
        flavors = [self._get_active(Flavor, flavor_id, "Pizza") for flavor_id in dto.flavor_ids]
        if len(flavors) > 1:
            for flavor in flavors:
                if not flavor.allows_half:
                    raise BusinessRuleError(f"A pizza '{flavor.name}' não aceita meio a meio.")
        if len(flavors) > size.max_flavors:
            raise BusinessRuleError(
                f"O tamanho {size.name} aceita no máximo {size.max_flavors} sabor(es)."
            )

        flavor_rows = []
        for flavor in flavors:
            price = next((p.price_cents for p in flavor.prices if p.size_id == size.id), None)
            if price is None:
                raise BusinessRuleError(
                    f"A pizza '{flavor.name}' não é vendida no tamanho {size.name}."
                )
            flavor_rows.append(
                OrderItemFlavor(flavor_id=flavor.id, name=flavor.name, price_cents=price)
            )

        additional_rows = []
        for additional_id in dto.additional_ids:
            additional = self._get_active(Additional, additional_id, "Adicional")
            additional_rows.append(
                OrderItemAdditional(
                    additional_id=additional.id,
                    name=additional.name,
                    price_cents=additional.price_cents,
                )
            )

        unit_price = pizza_unit_price(
            [row.price_cents for row in flavor_rows], self.half_rule
        ) + sum(row.price_cents for row in additional_rows)
        return OrderItem(
            item_type="pizza",
            size_id=size.id,
            name=f"Pizza {size.name}",
            quantity=dto.quantity,
            unit_price_cents=unit_price,
            notes=dto.notes,
            flavors=flavor_rows,
            additionals=additional_rows,
        )
