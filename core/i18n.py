"""Internationalisation : la clé est la chaîne FRANÇAISE source ; le catalogue anglais est `core.locales.en`.

Langue figée pour le processus (`set_language` dans main.py avant l'import de l'interface). Sans Qt obligatoire.
"""
from __future__ import annotations

import re
import subprocess
import sys

from core.logging_setup import get_logger

log = get_logger("i18n")

LANGUAGES = ("fr", "en")
_lang = "fr"
_missing: set[str] = set()


def set_language(code: str) -> None:
    global _lang
    _lang = code if code in LANGUAGES else "fr"


def language() -> str:
    return _lang


def _system_languages() -> list[str]:
    """Langues préférées du système, par ordre de préférence (jamais d'exception)."""
    try:
        from PySide6.QtCore import QLocale
        langs = list(QLocale.system().uiLanguages())
        if langs:
            return langs
    except Exception:  # noqa: BLE001 - Qt absent ou inutilisable : repli sur `defaults`
        pass
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True,
                                 text=True, timeout=3, check=False).stdout
            return [p.strip(' ",()') for p in out.split(",") if p.strip(' ",()')]
        except (OSError, subprocess.SubprocessError):
            pass
    return []


def resolve(pref: str | None) -> str:
    """`auto|fr|en` → `fr|en` ; auto : première langue du système (fr* → fr, sinon en)."""
    if pref in LANGUAGES:
        return pref
    langs = _system_languages()
    return "fr" if langs and langs[0].lower().replace("_", "-").startswith("fr") else "en"


def _lookup(text: str) -> str:
    if _lang != "en":
        return text
    from core.locales.en import EN
    found = EN.get(text)
    if found is None:
        if text not in _missing:
            _missing.add(text)
            log.debug("Traduction manquante : %r", text)
        return text
    return found


# Typographie française : espace insécable avant « : ; ? ! ». U+00A0 partout (U+202F fine s'affiche en carré dans certaines polices).
_FR_PUNCT = re.compile(r" ([:;?!])(?!=)")


def tr(text: str, /, **kw) -> str:                  # / : un gabarit peut contenir {text}
    out = _lookup(text)
    if _lang == "fr":                               # sur le gabarit, avant format : les valeurs injectées restent intactes
        out = _FR_PUNCT.sub("\u00a0\\1", out)
    return out.format(**kw) if kw else out


def trn(n: int, one: str, many: str, /, **kw) -> str:
    """Pluriel : fr singulier si n ≤ 1, en singulier si n == 1 ; `{n}` disponible dans les gabarits."""
    single = n <= 1 if _lang == "fr" else n == 1
    return tr(one if single else many, n=n, **kw)


def missing() -> set[str]:
    """Clés demandées en anglais sans traduction (dev)."""
    return set(_missing)
