import pytest

from src.core.exceptions import BusinessRuleError, ValidationError
from src.services.order_draft import (
    Menu,
    MenuAdditional,
    MenuFlavor,
    MenuProduct,
    MenuSize,
    draft_totals,
    pizza_draft,
    product_draft,
)
from src.services.pricing import HalfAndHalfRule

MENU = Menu(
    sizes=[MenuSize(1, "Broto", 4, 1), MenuSize(2, "Grande", 8, 2)],
    flavors=[
        MenuFlavor(1, "Calabresa", True, {1: 3000, 2: 5000}),
        MenuFlavor(2, "Mussarela", True, {1: 2500, 2: 4000}),
        MenuFlavor(3, "Camarão", False, {2: 7000}),
    ],
    additionals=[MenuAdditional(1, "Borda de catupiry", "crust", 1000)],
    products=[MenuProduct(1, "Guaraná 2L", "Bebidas", 1000)],
)


def test_half_and_half_uses_the_most_expensive_flavor_plus_additionals():
    item = pizza_draft(MENU, 2, [2, 1], [1], quantity=2)
    assert item.unit_price_cents == 6000
    assert item.line_total_cents == 12000
    assert item.details == ["½ Mussarela", "½ Calabresa", "+ Borda de catupiry"]
    assert item.label() == "2x Pizza Grande (½ Mussarela, ½ Calabresa, + Borda de catupiry)"
    assert item.payload == {
        "kind": "pizza", "size_id": 2, "flavor_ids": [2, 1], "additional_ids": [1],
        "quantity": 2, "notes": None,
    }


def test_average_rule_is_respected():
    item = pizza_draft(MENU, 2, [2, 1], rule=HalfAndHalfRule.AVERAGE)
    assert item.unit_price_cents == 4500


@pytest.mark.parametrize(
    ("size_id", "flavor_ids", "error"),
    [
        (1, [1, 2], BusinessRuleError),  # Broto aceita 1 sabor
        (2, [1, 3], BusinessRuleError),  # Camarão não aceita meio a meio
        (1, [3], BusinessRuleError),  # Camarão não é vendido no Broto
        (2, [], ValidationError),
    ],
)
def test_pizza_rules_match_the_order_service(size_id, flavor_ids, error):
    with pytest.raises(error):
        pizza_draft(MENU, size_id, flavor_ids)


def test_invalid_quantity_is_rejected():
    with pytest.raises(ValidationError):
        product_draft(MENU, 1, quantity=0)


def test_totals_with_discount_and_delivery_fee():
    items = [pizza_draft(MENU, 2, [1]), product_draft(MENU, 1, quantity=2)]
    totals = draft_totals(items, discount_cents=500, delivery_fee_cents=800)
    assert (totals.subtotal_cents, totals.total_cents) == (7000, 7300)
