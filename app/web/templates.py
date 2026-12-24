from fastapi.templating import Jinja2Templates

from app.core.account_settings import shared_panel_name
from app.core.config import SETTINGS, UI_DIR
from app.statements.bank_logos import bank_icon
from app.statements.banks import bank_names
from app.statements.validation import format_money


def panel_name_context(_request):
    return {"panel_name": shared_panel_name()}


templates = Jinja2Templates(
    directory=str(UI_DIR),
    context_processors=[panel_name_context],
)
templates.env.filters["money"] = format_money
templates.env.globals["settings"] = SETTINGS

templates.env.globals["bank_names"] = bank_names
templates.env.globals["bank_icon"] = bank_icon
