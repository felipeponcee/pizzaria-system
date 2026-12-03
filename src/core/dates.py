"""Conversão de datas: o SQLite grava CURRENT_TIMESTAMP em UTC; a tela mostra horário local."""
from datetime import date, datetime, time, timedelta, timezone


def utc_to_local(value: datetime) -> datetime:
    """Converte um datetime UTC sem fuso (como vem do banco) para o horário local do PC."""
    return value.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def local_day_range_utc(day: date) -> tuple[datetime, datetime]:
    """Início e fim (exclusivo) do dia local, em UTC sem fuso, para filtrar no banco."""

    def to_utc(moment: datetime) -> datetime:
        return moment.astimezone().astimezone(timezone.utc).replace(tzinfo=None)

    start = datetime.combine(day, time.min)
    return to_utc(start), to_utc(start + timedelta(days=1))
