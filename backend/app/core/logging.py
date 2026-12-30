import logging
import re
import sys

_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(https?://api\.telegram\.org/bot)[^/\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{20,}\b"), "[REDACTED_TELEGRAM_TOKEN]"),
    (re.compile(r"(postgres(?:ql)?(?:\+\w+)?://[^:\s]+:)([^@\s]+)(@)"), r"\1[REDACTED]\3"),
    (re.compile(r"(auth_code=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(state=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(access_token[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}]+"), r"\1[REDACTED]"),
    (re.compile(r"(appIdHash[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}]+"), r"\1[REDACTED]"),
    (re.compile(r"(Authorization[\"']?\s*[:=]\s*[\"']?)[^\"'\r\n]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(X-Risk-Auth-Token[\"']?\s*[:=]\s*[\"']?)[^\"'\r\n]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(X-Scheduler-Secret[\"']?\s*[:=]\s*[\"']?)[^\"'\r\n]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(X-Telegram-Bot-Api-Secret-Token[\"']?\s*[:=]\s*[\"']?)[^\"'\r\n]+", re.IGNORECASE), r"\1[REDACTED]"),
)


def redact_sensitive_text(text: str) -> str:
    out = text
    for pat, repl in _REDACT_PATTERNS:
        out = pat.sub(repl, out)
    return out


class SensitiveDataRedactionFilter(logging.Filter):
    """Redact OAuth codes, states, tokens, and secrets from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)
        redacted = redact_sensitive_text(msg)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


class RedactingFormatter(logging.Formatter):
    """Ensure both formatted log lines and exception tracebacks are redacted."""

    def formatException(self, ei) -> str:
        return redact_sensitive_text(super().formatException(ei))

    def format(self, record: logging.LogRecord) -> str:
        return redact_sensitive_text(super().format(record))


def setup_logging(log_level: str = "INFO") -> None:
    """Configure standard Python logging with consistent formatting and secret redaction."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    formatter = RedactingFormatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    redact_filter = SensitiveDataRedactionFilter()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    handler.addFilter(redact_filter)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    for logger_name in ("uvicorn.access", "httpx", "httpcore"):
        lg = logging.getLogger(logger_name)
        lg.addFilter(redact_filter)
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a module-level logger."""
    return logging.getLogger(name)
