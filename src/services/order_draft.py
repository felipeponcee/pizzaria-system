"""Rascunho do pedido enquanto o atendente monta: itens, descrição e prévia de valores.

Funções puras (sem banco e sem telas): a tela carrega o cardápio uma vez com load_menu()
e usa este módulo para mostrar preços na hora. Quem grava e confere os valores de verdade
é o OrderService.
"""
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from src.core.exceptions import BusinessRuleError, ValidationError
from src.core.money import format_brl
from src.models import Order, OrderItem
from src.services.catalog_service import (
    AdditionalService,
    FlavorService,
    ProductService,
    SizeService,
)
from src.services.pricing import HalfAndHalfRule, OrderTotals, calculate_totals, pizza_unit_price


@dataclass(frozen=True)
class MenuSize:
    id: int
    name: str
    slices: int
    max_flavors: int


@dataclass(frozen=True)
class MenuFlavor:
    id: int
    name: str
    allows_half: bool
    prices: dict[int, int]  # size_id -> centavos


@dataclass(frozen=True)
class MenuAdditional:
    id: int
    name: str
    kind: str  # crust | extra
    price_cents: int


@dataclass(frozen=True)
class MenuProduct:
    id: int
    name: str
    category: str
    price_cents: int


@dataclass
class Menu:
    """Cópia do cardápio ativo, para a tela não depender de uma sessão aberta."""

    sizes: list[MenuSize] = field(default_factory=list)
    flavors: list[MenuFlavor] = field(default_factory=list)
    additionals: list[MenuAdditional] = field(default_factory=list)
    products: list[MenuProduct] = field(default_factory=list)

    def size(self, size_id: int) -> MenuSize:
        return _find(self.sizes, size_id, "Tamanho")

    def flavor(self, flavor_id: int) -> MenuFlavor:
        return _find(self.flavors, flavor_id, "Pizza")

    def additional(self, additional_id: int) -> MenuAdditional:
        return _find(self.additionals, additional_id, "Adicional")

    def product(self, product_id: int) -> MenuProduct:
        return _find(self.products, product_id, "Produto")


def _find(items, item_id: int, label: str):
    for item in items:
        if item.id == item_id:
            return item
    raise BusinessRuleError(f"{label} indisponível.")


def load_menu(session: Session) -> Menu:
    """Lê o cardápio ativo (somente itens ativos podem entrar em pedidos novos)."""
    categories = {c.id: c.name for c in ProductService(session).list_categories()}
    return Menu(
        sizes=[
            MenuSize(s.id, s.name, s.slices, s.max_flavors)
            for s in SizeService(session).list_all()
        ],
        flavors=[
            MenuFlavor(f.id, f.name, f.allows_half, {p.size_id: p.price_cents for p in f.prices})
            for f in FlavorService(session).list_all()
        ],
        additionals=[
            MenuAdditional(a.id, a.name, a.kind, a.price_cents)
            for a in AdditionalService(session).list_all()
        ],
        products=[
            MenuProduct(p.id, p.name, categories.get(p.category_id, ""), p.price_cents)
            for p in ProductService(session).list_all()
        ],
    )


@dataclass
class DraftItem:
    """Um item do rascunho. payload está no formato que o OrderService recebe."""

    payload: dict[str, Any]
    title: str
    details: list[str]
    unit_price_cents: int

    @property
    def quantity(self) -> int:
        return self.payload["quantity"]

    @property
    def line_total_cents(self) -> int:
        return self.unit_price_cents * self.quantity

    def label(self) -> str:
        """Texto de uma linha para listas: '2x Pizza Grande (½ Calabresa, ½ Mussarela)'."""
        extra = f" ({', '.join(self.details)})" if self.details else ""
        return f"{self.quantity}x {self.title}{extra}"


def fraction(count: int) -> str:
    return {1: "", 2: "½ ", 3: "⅓ ", 4: "¼ "}.get(count, f"1/{count} ")


def _check_quantity(quantity: int) -> None:
    if not 1 <= quantity <= 99:
        raise ValidationError("A quantidade deve estar entre 1 e 99.")


def pizza_draft(
    menu: Menu,
    size_id: int,
    flavor_ids: list[int],
    additional_ids: list[int] | None = None,
    quantity: int = 1,
    notes: str | None = None,
    rule: HalfAndHalfRule = HalfAndHalfRule.HIGHEST,
) -> DraftItem:
    """Monta uma pizza do rascunho com as mesmas regras do OrderService."""
    _check_quantity(quantity)
    additional_ids = list(additional_ids or [])
    size = menu.size(size_id)
    if not flavor_ids:
        raise ValidationError("Escolha pelo menos uma pizza.")
    if len(flavor_ids) > size.max_flavors:
        raise BusinessRuleError(
            f"O tamanho {size.name} aceita no máximo {size.max_flavors} sabor(es)."
        )
    flavors = [menu.flavor(flavor_id) for flavor_id in flavor_ids]
    if len(flavors) > 1:
        for flavor in flavors:
            if not flavor.allows_half:
                raise BusinessRuleError(f"A pizza '{flavor.name}' não aceita meio a meio.")
    prices = []
    for flavor in flavors:
        if size.id not in flavor.prices:
            raise BusinessRuleError(
                f"A pizza '{flavor.name}' não é vendida no tamanho {size.name}."
            )
        prices.append(flavor.prices[size.id])
    additionals = [menu.additional(additional_id) for additional_id in additional_ids]

    unit_price = pizza_unit_price(prices, rule) + sum(a.price_cents for a in additionals)
    details = [f"{fraction(len(flavors))}{flavor.name}" for flavor in flavors]
    details += [f"+ {additional.name}" for additional in additionals]
    return DraftItem(
        payload={
            "kind": "pizza",
            "size_id": size.id,
            "flavor_ids": list(flavor_ids),
            "additional_ids": additional_ids,
            "quantity": quantity,
            "notes": notes or None,
        },
        title=f"Pizza {size.name}",
        details=details,
        unit_price_cents=unit_price,
    )


def product_draft(
    menu: Menu, product_id: int, quantity: int = 1, notes: str | None = None
) -> DraftItem:
    _check_quantity(quantity)
    product = menu.product(product_id)
    return DraftItem(
        payload={
            "kind": "product",
            "product_id": product.id,
            "quantity": quantity,
            "notes": notes or None,
        },
        title=product.name,
        details=[],
        unit_price_cents=product.price_cents,
    )


def draft_from_order_item(item: OrderItem) -> DraftItem:
    """Converte um item gravado de volta em rascunho (para editar o pedido)."""
    if item.item_type == "pizza":
        payload = {
            "kind": "pizza",
            "size_id": item.size_id,
            "flavor_ids": [f.flavor_id for f in item.flavors],
            "additional_ids": [a.additional_id for a in item.additionals],
        }
    else:
        payload = {"kind": "product", "product_id": item.product_id}
    payload.update(quantity=item.quantity, notes=item.notes)
    return DraftItem(
        payload=payload,
        title=item.name,
        details=describe_item_details(item),
        unit_price_cents=item.unit_price_cents,
    )


def describe_item_details(item: OrderItem) -> list[str]:
    """Sabores e adicionais de um item gravado: ['½ Calabresa', '½ Mussarela', '+ Borda']."""
    details = [f"{fraction(len(item.flavors))}{f.name}" for f in item.flavors]
    details += [f"+ {a.name}" for a in item.additionals]
    return details


def draft_totals(
    items: list[DraftItem], discount_cents: int = 0, delivery_fee_cents: int = 0
) -> OrderTotals:
    return calculate_totals(
        [item.line_total_cents for item in items], discount_cents, delivery_fee_cents
    )


def summarize_order(order: Order, max_length: int = 60) -> str:
    """Resumo curto dos itens para a tabela: '2x Pizza Grande, 1x Guaraná 2L'."""
    text = ", ".join(f"{item.quantity}x {item.name}" for item in order.items)
    return text if len(text) <= max_length else text[: max_length - 1] + "…"


def flavor_choice_label(flavor: MenuFlavor, size_id: int) -> str:
    """Texto do sabor na lista de escolha, com o preço no tamanho escolhido."""
    price = flavor.prices.get(size_id)
    suffix = format_brl(price) if price is not None else "não vendida neste tamanho"
    return f"{flavor.name} — {suffix}"
