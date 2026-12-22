"""Strukturiertes Logging (JSON in Produktion, lesbar in der Entwicklung)."""

import logging
import re

import structlog

_SECRET_QUERY = re.compile(r"((?:api_?key|token|apikey)=)[^&\s\"']+", re.IGNORECASE)


def _redact(_logger, _name, event_dict):
    for key, value in event_dict.items():
        if isinstance(value, str) and "=" in value:
            event_dict[key] = _SECRET_QUERY.sub(r"\1***", value)
    return event_dict


def configure_logging(level: str, json_logs: bool) -> None:
    logging.basicConfig(level=level, format="%(message)s")
    # httpx protokolliert vollständige URLs inklusive API-Schlüssel – deshalb stumm.
    for noisy in ("httpx", "httpcore", "httpx2", "websockets", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    renderer = structlog.processors.JSONRenderer() if json_logs else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            _redact,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level)),
        cache_logger_on_first_use=True,
    )


log = structlog.get_logger("atlas")
