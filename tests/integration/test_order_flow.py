from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.dates import local_day_range_utc
from src.core.exceptions import BusinessRuleError, NotFoundError
from src.models import AuditLog
from src.services.order_service import OrderService
from src.services.user_service import ensure_default_admin
from tests.integration.test_order_service import (  # noqa: F401 (fixture)
    catalog,
    counter_order,
    pizza_item,
    product_item,
)


@pytest.fixture
def order(session, catalog):
    return counter_order(
        OrderService(session), catalog,
        [pizza_item(catalog.grande, [catalog.calabresa])],
    )


def test_status_follows_the_normal_flow(session, order):
    service = OrderService(session)
    assert [service.advance_status(order.id).status for _ in range(3)] == [
        "preparing", "ready", "delivered",
    ]


def test_delivered_order_cannot_advance_or_be_canceled(session, catalog, order):
    service = OrderService(session)
    for _ in range(3):
        service.advance_status(order.id)
    with pytest.raises(BusinessRuleError):
        service.advance_status(order.id)
    with pytest.raises(BusinessRuleError):
        service.cancel_order(order.id, "Cliente desistiu", catalog.user.id)


def test_cancel_requires_a_reason_and_is_audited(session, catalog, order):
    service = OrderService(session)
    with pytest.raises(BusinessRuleError):
        service.cancel_order(order.id, "   ", catalog.user.id)

    service.cancel_order(order.id, "Cliente desistiu", catalog.user.id)
    assert order.status == "canceled"
    assert order.cancel_reason == "Cliente desistiu"
    log = session.scalars(select(AuditLog)).one()
    assert (log.action, log.entity, log.entity_id, log.user_id) == (
        "cancel", "order", order.id, catalog.user.id,
    )
    with pytest.raises(BusinessRuleError):
        service.advance_status(order.id)
    with pytest.raises(BusinessRuleError):
        service.cancel_order(order.id, "De novo", catalog.user.id)


def test_update_replaces_items_and_recalculates(session, catalog, order):
    service = OrderService(session)
    service.update_order(
        order.id,
        created_by=catalog.user.id,
        order_type="counter",
        items=[
            pizza_item(catalog.grande, [catalog.mussarela], [catalog.borda]),
            product_item(catalog.guarana, quantity=2),
        ],
        notes="Sem cebola",
    )
    session.expire_all()
    order = service.get(order.id)
    assert [item.name for item in order.items] == ["Pizza Grande", "Guaraná 2L"]
    assert order.subtotal_cents == 5000 + 2000
    assert order.total_cents == 7000
    assert order.notes == "Sem cebola"


def test_only_received_orders_can_be_edited(session, catalog, order):
    service = OrderService(session)
    service.advance_status(order.id)
    with pytest.raises(BusinessRuleError):
        service.update_order(
            order.id,
            created_by=catalog.user.id,
            order_type="counter",
            items=[product_item(catalog.guarana)],
        )


def test_failed_update_keeps_the_original_order(session, catalog, order):
    service = OrderService(session)
    with pytest.raises(BusinessRuleError):
        service.update_order(
            order.id,
            created_by=catalog.user.id,
            order_type="counter",
            items=[pizza_item(catalog.broto, [catalog.camarao])],  # não vendida no Broto
        )
    assert order.total_cents == 5000
    assert [item.name for item in order.items] == ["Pizza Grande"]


def test_list_for_day_filters_by_day_and_status(session, catalog, order):
    service = OrderService(session)
    other = counter_order(service, catalog, [product_item(catalog.guarana)])
    service.advance_status(other.id)
    old = counter_order(service, catalog, [product_item(catalog.guarana)])
    start, _end = local_day_range_utc(date.today())
    old.created_at = start - timedelta(hours=1)
    session.flush()

    today = service.list_for_day(date.today())
    assert {o.id for o in today} == {order.id, other.id}
    assert [o.id for o in service.list_for_day(date.today(), "preparing")] == [other.id]
    assert [o.id for o in service.list_for_day(date.today() - timedelta(days=1))] == [old.id]


def test_unknown_order_is_reported(session):
    with pytest.raises(NotFoundError):
        OrderService(session).get(999)


def test_default_admin_is_created_once(session):
    first = ensure_default_admin(session)
    second = ensure_default_admin(session)
    assert first.id == second.id
    assert (first.username, first.role, first.active) == ("admin", "admin", True)


def test_local_day_range_covers_exactly_one_day():
    start, end = local_day_range_utc(date(2026, 11, 20))
    assert end - start == timedelta(days=1)
    assert isinstance(start, datetime) and start.tzinfo is None
