"""Ekstre değişikliklerini ekstre ile aynı işlemde sakla."""

import json

from sqlalchemy import func
from sqlmodel import select

from app.persistence.models import StatementChange
from app.statements.validation import format_datetime_display, safe_json_list

PAGE_SIZE = 5


def record_changes(session, statement, before, after):
    changes = [
        {"field": label, "old": before[label], "new": value}
        for label, value in after.items()
        if before[label] != value
    ]
    if changes:
        session.add(
            StatementChange(
                statement_id=statement.id, changes=json.dumps(changes, ensure_ascii=False)
            )
        )
    return len(changes)


def change_count(session, statement_id):
    return session.exec(
        select(func.count(StatementChange.id)).where(StatementChange.statement_id == statement_id)
    ).one()


def history_page(session, statement_id, page, oldest):
    count = change_count(session, statement_id)
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    offset = (page - 1) * PAGE_SIZE
    order = StatementChange.id.asc() if oldest else StatementChange.id.desc()
    rows = session.exec(
        select(StatementChange)
        .where(StatementChange.statement_id == statement_id)
        .order_by(order)
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    return {
        "total": count,
        "page": page,
        "pages": pages,
        "offset": offset,
        "entries": [
            {
                "date": format_datetime_display(row.created_at) if row.created_at else None,
                "changes": safe_json_list(row.changes),
            }
            for row in rows
        ],
    }
