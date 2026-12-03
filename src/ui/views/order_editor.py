"""Janela para montar (ou editar) um pedido: itens à esquerda, dados e totais à direita."""
import logging
from collections.abc import Callable
from typing import Any

import customtkinter as ctk

from src.core.exceptions import AppError, ValidationError
from src.core.money import format_brl
from src.services.order_draft import (
    DraftItem,
    Menu,
    draft_totals,
    flavor_choice_label,
    pizza_draft,
    product_draft,
)
from src.ui import theme
from src.ui.components.buttons import danger_button, primary_button, secondary_button
from src.ui.components.form_fields import Field, convert_value, format_initial

logger = logging.getLogger(__name__)

NO_PAYMENT = "A definir"
FEE_FIELD = Field("fee", "Taxa de entrega", kind="money", required=False)
DISCOUNT_FIELD = Field("discount", "Desconto", kind="money", required=False)
QUANTITY_FIELD = Field("quantity", "Quantidade", kind="int")


def size_label(size) -> str:
    return f"{size.name} ({size.slices} fatias)"


def product_label(product) -> str:
    prefix = f"{product.category} · " if product.category else ""
    return f"{prefix}{product.name} — {format_brl(product.price_cents)}"


class OrderEditor(ctk.CTkToplevel):
    """Monta o rascunho e, ao salvar, chama on_submit(dados no formato do OrderService).

    Se on_submit levantar AppError, a mensagem aparece na janela e ela continua aberta.
    """

    def __init__(
        self,
        master,
        title: str,
        menu: Menu,
        on_submit: Callable[[dict[str, Any]], None],
        initial: dict[str, Any] | None = None,
        items: list[DraftItem] | None = None,
    ) -> None:
        super().__init__(master)
        self.title(title)
        self.geometry("1120x790")
        self.minsize(1000, 760)
        self.configure(fg_color=theme.BACKGROUND)
        self._menu = menu
        self._on_submit = on_submit
        self._items: list[DraftItem] = list(items or [])
        self._flavor_boxes: dict[int, ctk.CTkCheckBox] = {}
        self._additional_boxes: dict[int, ctk.CTkCheckBox] = {}
        self._size_by_label = {size_label(s): s for s in menu.sizes}
        self._product_by_label = {product_label(p): p for p in menu.products}

        self.grid_columnconfigure(0, weight=5, uniform="cols")
        self.grid_columnconfigure(1, weight=4, uniform="cols")
        self.grid_rowconfigure(0, weight=1)

        self._build_order_panel()  # antes: o painel de itens já usa os totais e o erro
        self._build_item_panel()
        self._load_initial(initial or {})
        self._render_items()

        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(50, self._show)

    # ------------------------------------------------------------------ esquerda
    def _build_item_panel(self) -> None:
        panel = self._card(0)
        self._section_title(panel, "Adicionar itens")
        tabs = ctk.CTkTabview(
            panel, fg_color="transparent",
            segmented_button_selected_color=theme.PRIMARY,
            segmented_button_selected_hover_color=theme.PRIMARY_HOVER,
        )
        tabs.pack(fill="both", expand=True, padx=theme.PAD_M, pady=(0, theme.PAD_M))
        self._build_pizza_tab(tabs.add("Pizza"))
        self._build_product_tab(tabs.add("Bebidas e outros"))

    def _build_pizza_tab(self, tab: ctk.CTkFrame) -> None:
        if not self._menu.sizes or not self._menu.flavors:
            self._muted(tab, "Cadastre tamanhos e pizzas em Produtos para vender pizzas.")
            self._size_button = None
            return

        self._label(tab, "Tamanho")
        self._size_button = ctk.CTkSegmentedButton(
            tab, values=list(self._size_by_label), command=lambda _v: self._render_flavors(),
            selected_color=theme.PRIMARY, selected_hover_color=theme.PRIMARY_HOVER,
            font=theme.font(13), dynamic_resizing=False,
        )
        self._size_button.pack(fill="x")
        self._size_button.set(next(iter(self._size_by_label)))

        self._flavors_title = self._label(tab, "Sabores")
        self._flavor_list = ctk.CTkScrollableFrame(tab, height=180, fg_color=theme.SURFACE)
        self._flavor_list.pack(fill="both", expand=True)

        if self._menu.additionals:
            self._label(tab, "Borda e adicionais (opcional)")
            extras = ctk.CTkFrame(tab, fg_color="transparent")
            extras.pack(fill="x")
            for index, additional in enumerate(self._menu.additionals):
                box = ctk.CTkCheckBox(
                    extras, text=f"{additional.name} (+ {format_brl(additional.price_cents)})",
                    font=theme.font(13), command=self._update_pizza_price,
                    fg_color=theme.PRIMARY, hover_color=theme.PRIMARY_HOVER,
                )
                box.grid(row=index // 2, column=index % 2, sticky="w", padx=(0, theme.PAD_L), pady=2)
                self._additional_boxes[additional.id] = box

        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(fill="x", pady=(theme.PAD_M, 0))
        self._pizza_qty = self._small_entry(row, "Qtd.", "1", width=60)
        self._pizza_notes = self._small_entry(row, "Observação", "", width=260)

        bottom = ctk.CTkFrame(tab, fg_color="transparent")
        bottom.pack(fill="x", pady=(theme.PAD_M, 0))
        self._pizza_price = ctk.CTkLabel(
            bottom, text="", font=theme.font(15, "bold"), text_color=theme.TEXT
        )
        self._pizza_price.pack(side="left")
        primary_button(bottom, "Adicionar pizza", self._add_pizza, width=160).pack(side="right")
        self._render_flavors()

    def _build_product_tab(self, tab: ctk.CTkFrame) -> None:
        if not self._menu.products:
            self._muted(tab, "Nenhum produto ativo. Cadastre bebidas e outros em Produtos.")
            self._product_box = None
            return
        self._label(tab, "Produto")
        self._product_box = ctk.CTkComboBox(
            tab, values=list(self._product_by_label), state="readonly", height=36,
            font=theme.font(14),
        )
        self._product_box.pack(fill="x")
        self._product_box.set(next(iter(self._product_by_label)))
        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(fill="x", pady=(theme.PAD_M, 0))
        self._product_qty = self._small_entry(row, "Qtd.", "1", width=60)
        self._product_notes = self._small_entry(row, "Observação", "", width=260)
        primary_button(tab, "Adicionar produto", self._add_product, width=170).pack(
            anchor="e", pady=(theme.PAD_M, 0)
        )

    def _selected_size(self):
        return self._size_by_label[self._size_button.get()]

    def _render_flavors(self) -> None:
        size = self._selected_size()
        checked = {fid for fid, box in self._flavor_boxes.items() if box.get()}
        for box in self._flavor_boxes.values():
            box.destroy()
        self._flavor_boxes.clear()
        plural = "sabor" if size.max_flavors == 1 else "sabores"
        self._flavors_title.configure(text=f"Sabores (até {size.max_flavors} {plural})")
        for flavor in self._menu.flavors:
            sold = size.id in flavor.prices
            text = flavor_choice_label(flavor, size.id)
            if not flavor.allows_half:
                text += "  · só inteira"
            box = ctk.CTkCheckBox(
                self._flavor_list, text=text, font=theme.font(13),
                command=lambda fid=flavor.id: self._toggle_flavor(fid),
                fg_color=theme.PRIMARY, hover_color=theme.PRIMARY_HOVER,
                state="normal" if sold else "disabled",
            )
            box.pack(anchor="w", pady=2)
            if sold and flavor.id in checked:
                box.select()
            self._flavor_boxes[flavor.id] = box
        self._trim_flavors(size)
        self._update_pizza_price()

    def _checked_flavors(self) -> list[int]:
        return [fid for fid, box in self._flavor_boxes.items() if box.get()]

    def _trim_flavors(self, size) -> None:
        """Ao trocar para um tamanho menor, mantém só os primeiros sabores permitidos."""
        for fid in self._checked_flavors()[size.max_flavors:]:
            self._flavor_boxes[fid].deselect()

    def _toggle_flavor(self, flavor_id: int) -> None:
        size = self._selected_size()
        checked = self._checked_flavors()
        if len(checked) > size.max_flavors:
            if size.max_flavors == 1:
                for fid in checked:
                    if fid != flavor_id:
                        self._flavor_boxes[fid].deselect()
            else:
                self._flavor_boxes[flavor_id].deselect()
                self._show_error(f"O tamanho {size.name} aceita até {size.max_flavors} sabores.")
                return
        self._update_pizza_price()

    def _pizza_from_form(self) -> DraftItem:
        quantity = convert_value(QUANTITY_FIELD, self._pizza_qty.get())
        return pizza_draft(
            self._menu,
            self._selected_size().id,
            self._checked_flavors(),
            [aid for aid, box in self._additional_boxes.items() if box.get()],
            quantity=quantity,
            notes=self._pizza_notes.get().strip() or None,
        )

    def _update_pizza_price(self) -> None:
        self._show_error("")
        if not self._checked_flavors():
            self._pizza_price.configure(text="Escolha os sabores", text_color=theme.TEXT_MUTED)
            return
        try:
            item = self._pizza_from_form()
        except AppError as exc:
            self._pizza_price.configure(text=str(exc), text_color=theme.DANGER)
            return
        self._pizza_price.configure(
            text=f"Valor: {format_brl(item.line_total_cents)}", text_color=theme.TEXT
        )

    def _add_pizza(self) -> None:
        self._add(self._pizza_from_form, self._reset_pizza_form)

    def _reset_pizza_form(self) -> None:
        for box in [*self._flavor_boxes.values(), *self._additional_boxes.values()]:
            box.deselect()
        self._set_entry(self._pizza_qty, "1")
        self._set_entry(self._pizza_notes, "")
        self._update_pizza_price()

    def _add_product(self) -> None:
        def build() -> DraftItem:
            product = self._product_by_label[self._product_box.get()]
            quantity = convert_value(QUANTITY_FIELD, self._product_qty.get())
            notes = self._product_notes.get().strip() or None
            return product_draft(self._menu, product.id, quantity, notes)

        def reset() -> None:
            self._set_entry(self._product_qty, "1")
            self._set_entry(self._product_notes, "")

        self._add(build, reset)

    def _add(self, build: Callable[[], DraftItem], reset: Callable[[], None]) -> None:
        try:
            item = build()
        except AppError as exc:
            self._show_error(str(exc))
            return
        self._items.append(item)
        reset()
        self._render_items()

    # ------------------------------------------------------------------ direita
    def _build_order_panel(self) -> None:
        panel = self._card(1)
        self._section_title(panel, "Pedido")
        body = ctk.CTkFrame(panel, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=theme.PAD_L, pady=(0, theme.PAD_L))

        # Rodapé primeiro (side="bottom"): botões e totais sempre visíveis
        buttons = ctk.CTkFrame(body, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", pady=(theme.PAD_S, 0))
        primary_button(buttons, "Salvar pedido", self._submit, width=160).pack(side="right")
        secondary_button(buttons, "Fechar", self.destroy).pack(side="right", padx=theme.PAD_S)
        self._error = ctk.CTkLabel(
            body, text="", anchor="w", justify="left", text_color=theme.DANGER,
            font=theme.font(13), wraplength=440,
        )
        self._error.pack(side="bottom", fill="x")
        self._totals = ctk.CTkLabel(
            body, text="", justify="right", anchor="e", font=theme.font(14),
            text_color=theme.TEXT,
        )
        self._totals.pack(side="bottom", fill="x", pady=(theme.PAD_S, 0))

        # Dados do pedido logo acima dos totais; a lista de itens fica com o espaço que sobrar
        form = ctk.CTkFrame(body, fg_color="transparent")
        form.pack(side="bottom", fill="x")
        self._item_list = ctk.CTkScrollableFrame(body, height=80, fg_color=theme.BACKGROUND)
        self._item_list.pack(fill="both", expand=True)
        body = form

        self._type_button = ctk.CTkSegmentedButton(
            body, values=list(theme.ORDER_TYPE_LABELS.values()),
            command=lambda _v: self._on_type_change(),
            selected_color=theme.PRIMARY, selected_hover_color=theme.PRIMARY_HOVER,
            font=theme.font(14),
        )
        self._type_button.pack(fill="x", pady=(theme.PAD_M, 0))
        self._type_button.set(theme.ORDER_TYPE_LABELS["counter"])

        people = ctk.CTkFrame(body, fg_color="transparent")
        people.pack(fill="x")
        self._name = self._small_entry(people, "Cliente", "", width=200)
        self._phone = self._small_entry(people, "Telefone", "", width=140)

        self._delivery = ctk.CTkFrame(body, fg_color="transparent")
        self._address = self._small_entry(self._delivery, "Endereço de entrega", "", width=250)
        self._fee = self._small_entry(self._delivery, "Taxa", "", width=90)
        self._fee.bind("<KeyRelease>", lambda _e: self._update_totals())

        money = ctk.CTkFrame(body, fg_color="transparent")
        money.pack(fill="x")
        self._money_frame = money
        self._discount = self._small_entry(money, "Desconto", "", width=90)
        self._discount.bind("<KeyRelease>", lambda _e: self._update_totals())
        holder = ctk.CTkFrame(money, fg_color="transparent")
        holder.pack(side="left", padx=(theme.PAD_S, 0))
        self._label(holder, "Pagamento")
        self._payment = ctk.CTkComboBox(
            holder, values=[NO_PAYMENT, *theme.PAYMENT_LABELS.values()], state="readonly",
            width=200, height=34, font=theme.font(13),
        )
        self._payment.pack()
        self._payment.set(NO_PAYMENT)

        notes_row = ctk.CTkFrame(body, fg_color="transparent")
        notes_row.pack(fill="x")
        self._notes = self._small_entry(notes_row, "Observações do pedido", "", width=440)

    def _is_delivery(self) -> bool:
        return self._type_button.get() == theme.ORDER_TYPE_LABELS["delivery"]

    def _on_type_change(self) -> None:
        if self._is_delivery():
            self._delivery.pack(fill="x", before=self._money_frame)
        else:
            self._delivery.pack_forget()
        self._update_totals()

    def _render_items(self) -> None:
        for child in self._item_list.winfo_children():
            child.destroy()
        if not self._items:
            self._muted(self._item_list, "Nenhum item ainda. Adicione pizzas e bebidas ao lado.")
        for index, item in enumerate(self._items):
            row = ctk.CTkFrame(self._item_list, fg_color=theme.SURFACE, corner_radius=8)
            row.pack(fill="x", pady=2)
            row.grid_columnconfigure(0, weight=1)
            text = item.label()
            if item.payload.get("notes"):
                text += f"\nObs.: {item.payload['notes']}"
            ctk.CTkLabel(
                row, text=text, anchor="w", justify="left", font=theme.font(13),
                text_color=theme.TEXT, wraplength=300,
            ).grid(row=0, column=0, sticky="ew", padx=theme.PAD_S, pady=theme.PAD_S)
            ctk.CTkLabel(
                row, text=format_brl(item.line_total_cents), font=theme.font(13, "bold"),
                text_color=theme.TEXT,
            ).grid(row=0, column=1, padx=theme.PAD_S)
            danger_button(row, "✕", lambda i=index: self._remove(i), width=32).grid(
                row=0, column=2, padx=(0, theme.PAD_S)
            )
        self._update_totals()

    def _remove(self, index: int) -> None:
        del self._items[index]
        self._render_items()

    def _money(self, field: Field, entry: ctk.CTkEntry) -> int:
        return convert_value(field, entry.get()) or 0

    def _update_totals(self) -> None:
        try:
            fee = self._money(FEE_FIELD, self._fee) if self._is_delivery() else 0
            discount = self._money(DISCOUNT_FIELD, self._discount)
            totals = draft_totals(self._items, discount, fee)
        except AppError as exc:
            self._totals.configure(text=str(exc), text_color=theme.DANGER)
            return
        lines = [f"Subtotal: {format_brl(totals.subtotal_cents)}"]
        if totals.discount_cents:
            lines.append(f"Desconto: - {format_brl(totals.discount_cents)}")
        if totals.delivery_fee_cents:
            lines.append(f"Taxa de entrega: {format_brl(totals.delivery_fee_cents)}")
        lines.append(f"Total: {format_brl(totals.total_cents)}")
        self._totals.configure(text="\n".join(lines), text_color=theme.TEXT)

    # ------------------------------------------------------------------ salvar
    def collect(self) -> dict[str, Any]:
        """Dados do formulário no formato do OrderService (sem created_by)."""
        if not self._items:
            raise ValidationError("Adicione pelo menos um item ao pedido.")
        delivery = self._is_delivery()
        payment_codes = {label: code for code, label in theme.PAYMENT_LABELS.items()}
        return {
            "order_type": "delivery" if delivery else "counter",
            "items": [item.payload for item in self._items],
            "customer_name": self._name.get().strip() or None,
            "customer_phone": self._phone.get().strip() or None,
            "delivery_address": (self._address.get().strip() or None) if delivery else None,
            "delivery_fee_cents": self._money(FEE_FIELD, self._fee) if delivery else 0,
            "discount_cents": self._money(DISCOUNT_FIELD, self._discount),
            "payment_method": payment_codes.get(self._payment.get()),
            "notes": self._notes.get().strip() or None,
        }

    def _submit(self) -> None:
        try:
            self._on_submit(self.collect())
        except AppError as exc:
            self._show_error(str(exc))
            return
        except Exception as exc:
            logger.exception("Erro inesperado ao salvar o pedido")
            self._show_error(
                f"Erro inesperado ({type(exc).__name__}). Consulte o arquivo de log."
            )
            return
        self.destroy()

    def _load_initial(self, initial: dict[str, Any]) -> None:
        if not initial:
            return
        self._type_button.set(theme.ORDER_TYPE_LABELS[initial.get("order_type", "counter")])
        self._set_entry(self._name, initial.get("customer_name") or "")
        self._set_entry(self._phone, initial.get("customer_phone") or "")
        self._set_entry(self._address, initial.get("delivery_address") or "")
        self._set_entry(self._fee, format_initial(FEE_FIELD, initial.get("delivery_fee_cents") or None))
        self._set_entry(
            self._discount, format_initial(DISCOUNT_FIELD, initial.get("discount_cents") or None)
        )
        self._payment.set(theme.PAYMENT_LABELS.get(initial.get("payment_method"), NO_PAYMENT))
        self._set_entry(self._notes, initial.get("notes") or "")
        self._on_type_change()

    # ------------------------------------------------------------------ apoio
    def _card(self, column: int) -> ctk.CTkFrame:
        card = ctk.CTkFrame(
            self, fg_color=theme.SURFACE, corner_radius=theme.RADIUS,
            border_width=1, border_color=theme.BORDER,
        )
        padx = (theme.PAD_L, theme.PAD_S) if column == 0 else (theme.PAD_S, theme.PAD_L)
        card.grid(row=0, column=column, sticky="nsew", padx=padx, pady=theme.PAD_L)
        return card

    def _section_title(self, parent, text: str) -> None:
        ctk.CTkLabel(
            parent, text=text, font=theme.font(18, "bold"), text_color=theme.TEXT, anchor="w"
        ).pack(fill="x", padx=theme.PAD_L, pady=(theme.PAD_M, theme.PAD_S))

    def _label(self, parent, text: str) -> ctk.CTkLabel:
        label = ctk.CTkLabel(
            parent, text=text, anchor="w", font=theme.font(13, "bold"), text_color=theme.TEXT
        )
        label.pack(fill="x", pady=(theme.PAD_S, 2))
        return label

    def _muted(self, parent, text: str) -> None:
        ctk.CTkLabel(
            parent, text=text, font=theme.font(13), text_color=theme.TEXT_MUTED,
            wraplength=380, justify="left",
        ).pack(pady=theme.PAD_M)

    def _small_entry(self, parent, label: str, value: str, width: int) -> ctk.CTkEntry:
        holder = ctk.CTkFrame(parent, fg_color="transparent")
        holder.pack(side="left", padx=(0, theme.PAD_S), anchor="nw")
        self._label(holder, label)
        entry = ctk.CTkEntry(holder, width=width, height=34, font=theme.font(13))
        entry.pack()
        entry.insert(0, value)
        return entry

    @staticmethod
    def _set_entry(entry: ctk.CTkEntry, value: str) -> None:
        entry.delete(0, "end")
        entry.insert(0, value)

    def _show_error(self, text: str) -> None:
        self._error.configure(text=text)

    def _show(self) -> None:
        """Centraliza sobre a janela principal e bloqueia a janela de trás."""
        self.update_idletasks()
        parent = self.master.winfo_toplevel()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.transient(parent)
        self.wait_visibility()
        self.grab_set()
