import logging
import sys


def setup_logging():
    """Log to stdout for `docker compose logs`.

    opentelemetry-instrument has already attached its export handler to the
    root logger, so add to the handlers here: basicConfig would do nothing, and
    basicConfig(force=True) would remove the handler that ships logs to Loki.
    """
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(console)

    # These log every connection step and HTTP request at INFO
    for noisy in ("pika", "httpx", "httpx2", "httpcore", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
