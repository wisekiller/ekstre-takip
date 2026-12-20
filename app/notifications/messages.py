from sqlmodel import select

from app.persistence.models import Statement
from app.statements.validation import (
    bank_name_is_unknown,
    format_date_display,
    format_money,
    normalize_bank_name,
    statement_warning_list,
)


def _review_notice(statement):
    uid = (statement.mail_uid or "").rsplit("|", 1)[-1]
    name = f"UID {uid}" if bank_name_is_unknown(statement.bank_name) and uid.isdigit() else normalize_bank_name(statement.bank_name)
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
            f"💳 Yeni ekstre eklendi\n\n{normalize_bank_name(statement.bank_name)}\n"
            f"Hesap kesim tarihi: {format_date_display(statement.statement_date)}\n"
            f"Son ödeme tarihi: {format_date_display(statement.due_date)}\n"
            f"Toplam borç: {format_money(statement.total_debt)}"
        )
    if previous and previous.next_statement_date and statement.statement_date:
        if previous.next_statement_date != statement.statement_date:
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
        f"💳 {normalize_bank_name(statement.bank_name)}\n"
        f"Hesap kesim tarihi: {format_date_display(statement.statement_date)}\n"
        f"Son ödeme tarihi: {format_date_display(statement.due_date)}\n"
        f"Toplam borç: {format_money(statement.total_debt)}"
    )


def due_reminder_message(session, day):
    statements = session.exec(
        select(Statement).where(Statement.is_paid == False, Statement.due_date == day.isoformat())
        .order_by(Statement.id)
    ).all()
    entries = [
        f"{normalize_bank_name(statement.bank_name)}\nSon ödeme tarihi: {format_date_display(statement.due_date)} (bugün)\n"
        f"Toplam borç: {format_money(statement.total_debt)}"
        for statement in statements
        if not statement_warning_list(statement) and not bank_name_is_unknown(statement.bank_name)
    ]
    if entries:
        return f"⏰ Kredi kartı ödeme hatırlatması ({len(entries)})\n\n" + "\n\n".join(entries)
    return None


def build_delayed_mail_message(warnings: list[dict], *, test: bool = False) -> str:
    lines = "\n".join(f"• {item['bank_name']} — beklenen kesim: {item['next_statement_date']}" for item in warnings)
    title = "🧪 Geciken ekstre testi" if test else "⚠️ Geciken ekstre mailleri"
    return f"{title}\n\n{lines}\n\nEkstreler beklenen hesap kesim tarihinden üç gün sonra hâlâ ulaşmadı."
