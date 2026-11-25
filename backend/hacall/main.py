"""Production entry point: `uvicorn hacall.main:app`."""
import logging
import re
import sys
from datetime import datetime

from loguru import logger

from hacall.api import create_app
from hacall import voice
from hacall.bot import Deps
from hacall.ha import HAClient
from hacall.push import FirebasePusher
from hacall.settings import load_settings
from hacall.store import Store

logging.basicConfig(level=logging.INFO)  # uvicorn only configures its own loggers
log = logging.getLogger(__name__)
logger.remove()  # pipecat logs through loguru at DEBUG by default
logger.add(sys.stderr, level="INFO")

_TOKEN_RE = re.compile(r"token=[^&\s\"']+")


class RedactTokens(logging.Filter):
    """Hide call tokens that uvicorn logs as part of WebSocket/request URLs."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if "token=" in msg:
            record.msg, record.args = _TOKEN_RE.sub("token=***", msg), None
        return True


for _name in ("uvicorn.error", "uvicorn.access"):
    logging.getLogger(_name).addFilter(RedactTokens())


async def build_deps() -> Deps:
    settings = load_settings()
    if settings.debug:
        logger.remove()
        logger.add(sys.stderr, level="DEBUG")
    log.info("Codice di associazione app: %s", settings.pairing_code)
    now = datetime.now().astimezone()  # quiet hours use local time: a UTC clock here means a missing TZ
    log.info("Ora locale: %s (%s)", now.isoformat(timespec="minutes"), now.tzname())
    await voice.check_gemini_models(settings)
    store = await Store.open(settings.data_dir / "hacall.db")
    try:
        pusher = FirebasePusher(settings.firebase_credentials_path)
    except Exception as e:  # missing/invalid credentials: the app still serves, test calls get 503
        log.error("Firebase push unavailable: %s", e)
        pusher = None
    return Deps(settings=settings, store=store, ha=HAClient(settings.ha_url, settings.ha_token), pusher=pusher)


app = create_app(build_deps)
