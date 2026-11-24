"""Production entry point: `uvicorn hacall.main:app`."""
import logging

from hacall.api import create_app
from hacall.bot import Deps
from hacall.ha import HAClient
from hacall.push import FirebasePusher
from hacall.settings import load_settings
from hacall.store import Store

logging.basicConfig(level=logging.INFO)  # uvicorn only configures its own loggers
log = logging.getLogger(__name__)


async def build_deps() -> Deps:
    settings = load_settings()
    log.info("Codice di associazione app: %s", settings.pairing_code)
    store = await Store.open(settings.data_dir / "hacall.db")
    try:
        pusher = FirebasePusher(settings.firebase_credentials_path)
    except Exception as e:  # missing/invalid credentials: the app still serves, test calls get 503
        log.error("Firebase push unavailable: %s", e)
        pusher = None
    return Deps(settings=settings, store=store, ha=HAClient(settings.ha_url, settings.ha_token), pusher=pusher)


app = create_app(build_deps)
