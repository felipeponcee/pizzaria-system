from datetime import date

from src.services.order_service import NEXT_STATUS
from src.ui.views.order_editor import size_label
from src.ui.views.orders_view import day_title, next_status_label


def test_day_title_uses_today_and_yesterday():
    today = date(2026, 11, 20)
    assert day_title(today, today) == "Hoje · 20/11/2026"
    assert day_title(date(2026, 11, 19), today) == "Ontem · 19/11/2026"
    assert day_title(date(2026, 11, 18), today) == "quarta · 18/11/2026"


def test_next_status_label_follows_the_flow():
    assert next_status_label("received") == "Em preparação"
    assert next_status_label("ready") == "Entregue"
    assert next_status_label("delivered") is None
    assert next_status_label("canceled") is None
    assert "canceled" not in NEXT_STATUS.values()


def test_size_label_shows_slices():
    class Size:
        name, slices = "Grande", 8

    assert size_label(Size) == "Grande (8 fatias)"
