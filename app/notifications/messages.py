import json
from datetime import timedelta

from sqlalchemy.orm import object_session
from sqlmodel import select

from app.core.config import DEFAULTS
from app.persistence.card_owners import active_card_owners
from app.persistence.models import AppSetting, Statement
from app.statements.validation import (
    bank_name_is_unknown,
    card_label,
    format_date_display,
    format_money,
    statement_needs_review,
    statement_warning_list,
)


def _statement_label(statement):
    # Bildirim ekstreyle birlikte kaydedilir. Yeni eşleme henüz commit edilmemiş olabilir.
    owners = active_card_owners(object_session(statement))
    return card_label(statement.bank_name, statement.card_last_4, owners)


def _review_notice(statement):
    uid = (statement.mail_uid or "").rsplit("|", 1)[-1]
    name = (
        f"UID {uid}"
        if bank_name_is_unknown(statement.bank_name) and uid.isdigit()
        else _statement_label(statement)
    )
    if statement.total_debt is not None and statement.total_debt < 0:
        return f"💳 {name}\n⚠️ Kontrol Gerekli"
    return f"💳 {name}\n⚠️ Eksik Veri"


def new_statement_notification(
    statement: Statement, warnings: list[str] | None = None, *, previous: Statement | None = None
):
    if warnings is None:
        warnings = statement_warning_list(statement)
    needs_review = bank_name_is_unknown(statement.bank_name) or bool(warnings)
    if needs_review:
        message = _review_notice(statement)
    else:
        message = (
            f"💳 Yeni ekstre eklendi\n\n{_statement_label(statement)}\n"
            f"Hesap kesim tarihi: {format_date_display(statement.statement_date)}\n"
            f"Son ödeme tarihi: {format_date_display(statement.due_date)}\n"
            f"Toplam borç: {format_money(statement.total_debt)}"
        )
    if (previous and previous.next_statement_date and statement.statement_date) and (
        previous.next_statement_date != statement.statement_date
    ):
        message += (
            "\n\n⚠️ Hesap kesim tarihi kontrolü\n"
            f"Beklenen tarih: {format_date_display(previous.next_statement_date)}\n"
            f"Yeni ekstre tarihi: {format_date_display(statement.statement_date)}"
        )
    return f"statement:{statement.notification_id}:created", message


def scan_notification_entry(statement, needs_review):
    if needs_review:
        return _review_notice(statement)
    return (
        f"💳 {_statement_label(statement)}\n"
        f"Hesap kesim tarihi: {format_date_display(statement.statement_date)}\n"
        f"Son ödeme tarihi: {format_date_display(statement.due_date)}\n"
        f"Toplam borç: {format_money(statement.total_debt)}"
    )


REMINDER_DAYS = {
    7: "7 gün önce",
    3: "3 gün önce",
    1: "1 gün önce",
    0: "Son ödeme günü",
    -1: "1 gün sonra",
}


def reminder_days(session):
    setting = session.get(AppSetting, "telegram_reminder_days")
    if setting:
        try:
            days = json.loads(setting.value)
            if isinstance(days, list) and all(type(n) is int and n in REMINDER_DAYS for n in days):
                return [n for n in REMINDER_DAYS if n in days]
        except (TypeError, ValueError):
            pass
    return list(DEFAULTS["TELEGRAM_REMINDER_DAYS"])


def due_reminder_message(session, day):
    # Kuyruk oluşturulurken ve teslimden hemen önce aynı tercihlerle yeniden hesapla.
    labels = {7: "7 gün kaldı", 3: "3 gün kaldı", 1: "yarın", 0: "bugün", -1: "dün"}
    dates = {(day + timedelta(days=n)).isoformat(): labels[n] for n in reminder_days(session)}
    if not dates:
        return None
    statements = session.exec(
        select(Statement)
        .where(
            Statement.is_paid.is_(False),
            Statement.due_date.in_(dates.keys()),
            Statement.total_debt_kurus > 0,
        )
        .order_by(Statement.due_date, Statement.id)
    ).all()
    eligible = [row for row in statements if not statement_needs_review(row)]
    if not eligible:
        return None
    owners = active_card_owners()
    entries = [
        f"{card_label(statement.bank_name, statement.card_last_4, owners)}\nSon ödeme tarihi: {format_date_display(statement.due_date)} ({dates[statement.due_date]})\n"
        f"Toplam borç: {format_money(statement.total_debt)}"
        for statement in eligible
    ]
    message = f"⏰ Kredi kartı ödeme hatırlatması ({len(entries)})\n\n" + "\n\n".join(entries)
    if len(entries) > 1:
        message += "\n\nEkstre toplamı: " + format_money(sum(row.total_debt for row in eligible))
    return message


def build_delayed_mail_message(warnings: list[dict]) -> str:
    lines = "\n".join(
        f"• {item['bank_name']} — beklenen kesim: {item['next_statement_date']}"
        for item in warnings
    )
    return f"⚠️ Geciken ekstre mailleri\n\n{lines}\n\nEkstreler beklenen hesap kesim tarihinden üç gün sonra hâlâ ulaşmadı."
