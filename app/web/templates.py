from app.statements.banks import BANKS, BANK_ICONS
from fastapi.templating import Jinja2Templates

from app.core.account_settings import shared_panel_name
from app.core.config import SETTINGS, UI_DIR
from app.statements.validation import format_money


def panel_name_context(_request):
    return {"panel_name": shared_panel_name()}


templates = Jinja2Templates(
    directory=str(UI_DIR),
    context_processors=[panel_name_context],
)
templates.env.filters["money"] = format_money
templates.env.globals["settings"] = SETTINGS

templates.env.globals["banks"] = BANKS
templates.env.globals["bank_icons"] = BANK_ICONS
