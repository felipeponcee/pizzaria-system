"""Tela Pedidos: pedidos do dia, filtro por status, detalhe e ações (novo, editar, status, cancelar)."""
import logging
from datetime import date, timedelta
from tkinter import messagebox

import customtkinter as ctk

from src.app.current_user import current_user
from src.core.database import session_scope
from src.core.dates import utc_to_local
from src.core.exceptions import AppError
from src.core.money import format_brl
from src.models import Order
from src.services.order_draft import (
    describe_item_details,
    draft_from_order_item,
    load_menu,
    summarize_order,
)
from src.services.order_service import EDITABLE_STATUS, NEXT_STATUS, OrderService
from src.ui import theme
from src.ui.components.buttons import danger_button, primary_button, secondary_button
from src.ui.components.data_table import DataTable, TableRow
from src.ui.views.base_view import BaseView
from src.ui.views.order_editor import OrderEditor

logger = logging.getLogger(__name__)

ALL = "Todos"
COLUMNS = [
    ("Nº", 50), ("Hora", 60), ("Tipo", 80), ("Cliente", 140),
    ("Itens", 220), ("Total", 90), ("Status", 110),
]
WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def day_title(day: date, today: date) -> str:
    """'Hoje · 20/11/2026', 'Ontem · 19/11/2026' ou 'quarta · 18/11/2026'."""
    names = {today: "Hoje", today - timedelta(days=1): "Ontem"}
    return f"{names.get(day, WEEKDAYS[day.weekday()])} · {day:%d/%m/%Y}"


def order_row(order: Order) -> TableRow:
    return TableRow(
        order.id,
        [
            str(order.id),
            f"{utc_to_local(order.created_at):%H:%M}",
            theme.ORDER_TYPE_LABELS.get(order.order_type, order.order_type),
            order.customer_name or "-",
            summarize_order(order, 40),
            format_brl(order.total_cents),
            theme.STATUS_LABELS.get(order.status, order.status),
        ],
        order.status != "canceled",
    )


def order_detail(order: Order) -> list[tuple[str, str]]:
    """Linhas do painel de detalhe como (estilo, texto). Estilos: title, item, muted, total."""
    lines: list[tuple[str, str]] = [
        ("title", f"Pedido nº {order.id}"),
        ("muted", f"{theme.ORDER_TYPE_LABELS.get(order.order_type, '')} · "
                  f"{utc_to_local(order.created_at):%d/%m %H:%M}"),
    ]
    customer = " · ".join(filter(None, [order.customer_name, order.customer_phone]))
    if customer:
        lines.append(("item", customer))
    if order.delivery_address:
        lines.append(("item", order.delivery_address))
    lines.append(("space", ""))
    for item in order.items:
        lines.append(("item", f"{item.quantity}x {item.name} — "
                              f"{format_brl(item.unit_price_cents * item.quantity)}"))
        lines.extend(("muted", f"    {detail}") for detail in describe_item_details(item))
        if item.notes:
            lines.append(("muted", f"    Obs.: {item.notes}"))
    lines.append(("space", ""))
    lines.append(("item", f"Subtotal: {format_brl(order.subtotal_cents)}"))
    if order.discount_cents:
        lines.append(("item", f"Desconto: - {format_brl(order.discount_cents)}"))
    if order.delivery_fee_cents:
        lines.append(("item", f"Taxa de entrega: {format_brl(order.delivery_fee_cents)}"))
    lines.append(("total", f"Total: {format_brl(order.total_cents)}"))
    lines.append(("item", "Pagamento: "
                          + theme.PAYMENT_LABELS.get(order.payment_method, "a definir")))
    if order.notes:
        lines.append(("muted", f"Obs.: {order.notes}"))
    if order.cancel_reason:
        lines.append(("danger", f"Cancelado: {order.cancel_reason}"))
    return lines


def next_status_label(status: str) -> str | None:
    next_status = NEXT_STATUS.get(status)
    return theme.STATUS_LABELS[next_status] if next_status else None


class OrdersView(BaseView):
    title = "Pedidos"
    subtitle = "Criar e acompanhar pedidos"

    def build(self, parent: ctk.CTkFrame) -> None:
        self._day = date.today()
        self._statuses: dict[int, str] = {}
        self._details: dict[int, list[tuple[str, str]]] = {}

        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.pack(fill="x", padx=theme.PAD_M, pady=(theme.PAD_M, 0))
        secondary_button(top, "‹", lambda: self._move_day(-1), width=36).pack(side="left")
        self._day_label = ctk.CTkLabel(
            top, text="", width=170, font=theme.font(15, "bold"), text_color=theme.TEXT
        )
        self._day_label.pack(side="left", padx=theme.PAD_S)
        secondary_button(top, "›", lambda: self._move_day(1), width=36).pack(side="left")
        secondary_button(top, "Hoje", self._go_today, width=70).pack(
            side="left", padx=theme.PAD_S
        )
        primary_button(top, "Novo pedido", self._new, width=150).pack(side="right")

        self._filter = ctk.CTkSegmentedButton(
            parent, values=[ALL, *theme.STATUS_LABELS.values()], command=lambda _v: self.refresh(),
            selected_color=theme.PRIMARY, selected_hover_color=theme.PRIMARY_HOVER,
            font=theme.font(13),
        )
        self._filter.pack(fill="x", padx=theme.PAD_M, pady=theme.PAD_M)
        self._filter.set(ALL)

        body = ctk.CTkFrame(parent, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=theme.PAD_M)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self._table = DataTable(
            body, COLUMNS, on_select=self._on_select, on_double_click=lambda _id: self._edit()
        )
        self._table.grid(row=0, column=0, sticky="nsew")

        side = ctk.CTkFrame(
            body, width=320, fg_color=theme.BACKGROUND, corner_radius=theme.RADIUS
        )
        side.grid(row=0, column=1, sticky="ns", padx=(theme.PAD_M, 0))
        side.grid_propagate(False)
        side.pack_propagate(False)
        self._detail = ctk.CTkScrollableFrame(side, fg_color="transparent")
        self._detail.pack(fill="both", expand=True, padx=theme.PAD_S, pady=theme.PAD_S)

        actions = ctk.CTkFrame(side, fg_color="transparent")
        actions.pack(fill="x", padx=theme.PAD_M, pady=theme.PAD_M)
        self._advance_button = primary_button(actions, "Avançar", self._advance, width=290)
        self._advance_button.pack(fill="x")
        row = ctk.CTkFrame(actions, fg_color="transparent")
        row.pack(fill="x", pady=(theme.PAD_S, 0))
        self._edit_button = secondary_button(row, "Editar", self._edit, width=140)
        self._edit_button.pack(side="left")
        self._cancel_button = danger_button(row, "Cancelar pedido", self._cancel, width=140)
        self._cancel_button.pack(side="right")

        self._summary = ctk.CTkLabel(
            parent, text="", anchor="w", font=theme.font(13), text_color=theme.TEXT_MUTED
        )
        self._summary.pack(fill="x", padx=theme.PAD_M, pady=theme.PAD_S)
        self._on_select(None)

    def on_show(self) -> None:
        self.refresh()

    # ---- Dados ----
    def _status_filter(self) -> str | None:
        label = self._filter.get()
        codes = {text: code for code, text in theme.STATUS_LABELS.items()}
        return codes.get(label)

    def refresh(self) -> None:
        self._day_label.configure(text=day_title(self._day, date.today()))
        try:
            with session_scope() as session:
                orders = OrderService(session).list_for_day(self._day, self._status_filter())
                rows = [order_row(order) for order in orders]
                self._statuses = {order.id: order.status for order in orders}
                self._details = {order.id: order_detail(order) for order in orders}
                valid = [o for o in orders if o.status != "canceled"]
                total = sum(o.total_cents for o in valid)
        except Exception:
            logger.exception("Falha ao carregar os pedidos")
            messagebox.showerror("Erro", "Não foi possível carregar os pedidos.")
            return
        self._table.set_rows(rows)
        pedidos = "pedido" if len(valid) == 1 else "pedidos"
        self._summary.configure(
            text=f"{len(valid)} {pedidos} · {format_brl(total)} (sem cancelados)"
        )

    def _move_day(self, delta: int) -> None:
        self._day += timedelta(days=delta)
        self.refresh()

    def _go_today(self) -> None:
        self._day = date.today()
        self.refresh()

    # ---- Seleção e detalhe ----
    def _on_select(self, order_id: int | None) -> None:
        for child in self._detail.winfo_children():
            child.destroy()
        status = self._statuses.get(order_id) if order_id is not None else None
        if status is None:
            ctk.CTkLabel(
                self._detail, text="Selecione um pedido para ver os detalhes.",
                font=theme.font(13), text_color=theme.TEXT_MUTED, wraplength=280,
            ).pack(pady=theme.PAD_L)
            for button in (self._advance_button, self._edit_button, self._cancel_button):
                button.configure(state="disabled")
            self._advance_button.configure(text="Avançar")
            return

        badge = ctk.CTkLabel(
            self._detail, text=f"  {theme.STATUS_LABELS[status]}  ", corner_radius=8,
            fg_color=theme.STATUS_COLORS[status], text_color="#FFFFFF",
            font=theme.font(13, "bold"),
        )
        badge.pack(anchor="w", pady=(0, theme.PAD_S))
        styles = {
            "title": (theme.font(17, "bold"), theme.TEXT),
            "item": (theme.font(13), theme.TEXT),
            "muted": (theme.font(12), theme.TEXT_MUTED),
            "total": (theme.font(15, "bold"), theme.TEXT),
            "danger": (theme.font(13, "bold"), theme.DANGER),
        }
        for style, text in self._details[order_id]:
            if style == "space":
                ctk.CTkFrame(self._detail, height=1, fg_color=theme.BORDER).pack(
                    fill="x", pady=theme.PAD_S
                )
                continue
            font, color = styles[style]
            ctk.CTkLabel(
                self._detail, text=text, font=font, text_color=color, anchor="w",
                justify="left", wraplength=280,
            ).pack(fill="x")

        next_label = next_status_label(status)
        self._advance_button.configure(
            state="normal" if next_label else "disabled",
            text=f"Marcar como {next_label}" if next_label else "Pedido finalizado",
        )
        self._edit_button.configure(state="normal" if status == EDITABLE_STATUS else "disabled")
        self._cancel_button.configure(
            state="normal" if status not in ("delivered", "canceled") else "disabled"
        )

    # ---- Ações ----
    def _new(self) -> None:
        try:
            with session_scope() as session:
                menu = load_menu(session)
        except Exception:
            logger.exception("Falha ao carregar o cardápio")
            messagebox.showerror("Erro", "Não foi possível carregar o cardápio.")
            return
        if not menu.products and not (menu.sizes and menu.flavors):
            messagebox.showinfo(
                "Cardápio vazio",
                "Cadastre pizzas ou produtos na tela Produtos antes de criar pedidos.",
                parent=self.winfo_toplevel(),
            )
            return
        OrderEditor(self.winfo_toplevel(), "Novo pedido", menu, on_submit=self._create)

    def _create(self, data: dict) -> None:
        with session_scope() as session:
            order = OrderService(session).create_order(created_by=current_user().id, **data)
            order_id = order.id
        self._go_today()
        self._select_safely(order_id)

    def _edit(self) -> None:
        order_id = self._table.selected_id
        if order_id is None or self._statuses.get(order_id) != EDITABLE_STATUS:
            return
        try:
            with session_scope() as session:
                menu = load_menu(session)
                order = OrderService(session).get(order_id)
                items = [draft_from_order_item(item) for item in order.items]
                initial = {
                    "order_type": order.order_type,
                    "customer_name": order.customer_name,
                    "customer_phone": order.customer_phone,
                    "delivery_address": order.delivery_address,
                    "delivery_fee_cents": order.delivery_fee_cents,
                    "discount_cents": order.discount_cents,
                    "payment_method": order.payment_method,
                    "notes": order.notes,
                }
        except AppError as exc:
            messagebox.showerror("Erro", str(exc))
            self.refresh()
            return
        except Exception:
            logger.exception("Falha ao abrir o pedido para edição")
            messagebox.showerror("Erro", "Não foi possível abrir o pedido.")
            return
        OrderEditor(
            self.winfo_toplevel(), f"Editar pedido nº {order_id}", menu,
            on_submit=lambda data: self._update(order_id, data),
            initial=initial, items=items,
        )

    def _update(self, order_id: int, data: dict) -> None:
        with session_scope() as session:
            OrderService(session).update_order(order_id, created_by=current_user().id, **data)
        self._select_safely(order_id)

    def _advance(self) -> None:
        order_id = self._table.selected_id
        if order_id is None:
            return
        self._run(lambda service: service.advance_status(order_id))
        self._select_safely(order_id)

    def _cancel(self) -> None:
        order_id = self._table.selected_id
        if order_id is None:
            return
        dialog = ctk.CTkInputDialog(
            title="Cancelar pedido",
            text=f"Cancelar o pedido nº {order_id}?\n\nInforme o motivo (obrigatório):",
        )
        reason = dialog.get_input()
        if reason is None:
            return
        self._run(lambda service: service.cancel_order(order_id, reason, current_user().id))
        self._select_safely(order_id)

    def _run(self, action) -> None:
        try:
            with session_scope() as session:
                action(OrderService(session))
        except AppError as exc:
            messagebox.showwarning("Atenção", str(exc), parent=self.winfo_toplevel())
        except Exception:
            logger.exception("Falha ao atualizar o pedido")
            messagebox.showerror("Erro", "Não foi possível atualizar o pedido.")

    def _select_safely(self, order_id: int) -> None:
        """Recarrega a lista e volta a selecionar o pedido (se ele aparece no filtro atual)."""
        try:
            self.refresh()
            if order_id in self._statuses:
                self._table.select(order_id)
        except Exception:
            logger.exception("Falha ao atualizar a lista de pedidos")
