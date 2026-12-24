"""ASGI giriş noktası. Eksik pakette veri katmanını ve işçileri başlatma."""

from app.core.defaults import MissingDefaultsError, load_defaults

try:
    load_defaults()
except MissingDefaultsError as error:
    import logging

    logging.getLogger(__name__).error("%s", error)
    from app.web.unavailable import app
else:
    from app.web.application import app
