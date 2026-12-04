"""Configuration des journaux : fichier rotatif + console. Aucun secret."""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from core import paths

_KEYS = r"[\w-]*(?:password|passwd|token|authorization|secret)[\w-]*"
# clé (éventuellement entre guillemets) puis « : » ou « = » puis valeur entre guillemets (dict repr,
# JSON avec espaces) ou nue (avec schéma Bearer/Basic éventuel).
_KV_RE = re.compile(
    r"(?i)(?P<k>[\"']?" + _KEYS + r"[\"']?\s*[:=]\s*)"
    r"(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|(?:(?:Bearer|Basic)\s+)?[^\s\"',;}\]]+)")
_BEARER_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[^\s\"',;}\]]+")
_SECRET_RE = _KV_RE         # compatibilité


def redact(text: str) -> str:
    text = _KV_RE.sub(lambda m: m.group("k") + "***", text)
    return _BEARER_RE.sub(lambda m: m.group(1) + " ***", text)


class RedactFilter(logging.Filter):
    """Masque les valeurs sensibles : clés password/token/authorization (texte, dict repr,
    JSON), jetons Bearer et traces d'exception."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        record.msg = redact(msg)
        record.args = ()
        if record.exc_info:
            try:
                trace = logging.Formatter().formatException(record.exc_info)
            except Exception:  # noqa: BLE001
                trace = "(trace illisible)"
            record.exc_text = trace
            record.exc_info = None
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


def setup_logging(level: int = logging.INFO, console: bool = True) -> logging.Logger:
    paths.logs_dir().mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("broderie")
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = RotatingFileHandler(paths.logs_dir() / "app.log", maxBytes=1_000_000,
                             backupCount=3, encoding="utf-8")
    handlers: list[logging.Handler] = [fh]
    if console:
        handlers.append(logging.StreamHandler())
    for h in handlers:
        h.setFormatter(fmt)
        h.addFilter(RedactFilter())
        root.addHandler(h)
    root.propagate = False
    return root


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"broderie.{name}")
