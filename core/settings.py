"""Réglages : globaux (JSON hors bibliothèque) et par bibliothèque (table `setting`), via une façade.

`RoutedSettings` garde l'interface `get/set` de `SettingsRepo` : le code existant continue d'utiliser
`ctx.settings` ; chaque clé est routée selon `GLOBAL_KEYS`. Toute clé inconnue reste propre à la
bibliothèque (comportement historique). Sans Qt.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any

from core.logging_setup import get_logger
from core.repositories import SettingsRepo

log = get_logger("settings")

# Clés communes à toutes les bibliothèques : apparence, fenêtre, machine/simulateur, cache, démarrage.
GLOBAL_KEYS = frozenset({
    "theme_mode", "ui_language", "sidebar_blocks", "window_geometry", "window_splits", "window_panels",
    "grid_zoom", "view_mode",
    "dongle_mode", "dongle_url", "key_hostname", "share_mail_app", "fake_mode", "simulator", "machine_image",
    "long_machine_names", "hoop_templates", "machine_pinned", "machine_format",
    "onboarding_done", "thumb_cache_limit_mb", "startup_hide_if_ok",
    "autotag_enabled", "autotag_sensitivity", "autotag_model_notice", "deps_auto_install",
    "nuancier_open", "nuancier_brand", "nuancier_texture",   # tiroir « Nuancier » (état, marque, texture)
    "nuancier_view", "nuancier_split",        # tiroir « Nuancier » : liste/grille ; largeurs des colonnes
    "watch_folders",                          # surveillance des dossiers sources (défaut : activée)
    "hoops_owned", "hoops_custom",            # « Mes cerceaux » : possédés, personnalisés (voir core.hoops)
    "notify_enabled", "notify_send_done", "notify_convert_done", "notify_new_patterns", "notify_key_update",   # notifications macOS
    "key_last_firmware",                      # dernière version du logiciel vue sur la clé configurée
    "key_update_announced",                   # dernière version du logiciel de la clé annoncée (une seule fois)
    "shortcuts",                              # raccourcis clavier personnalisés (écarts seulement, core.shortcuts)
    "sidebar_order", "library_rows",          # ordre des blocs de la barre latérale et des lignes de la bibliothèque
    "send_colors_step", "spool_sort", "spool_default_brand", "spool_view", "spool_square_size",           # étape « couleurs » de l'envoi ; tri du gestionnaire de bobines
    "update_auto_check", "update_channel", "update_last_check", "update_skipped_version", "update_test_version",   # mises à jour (GitHub Releases)
    "backup_auto", "backup_dir", "backup_keep", "backup_last",                              # sauvegarde planifiée
    "ui_density", "ui_text_size", "reduce_animations", "settings_section",
    "explore_sites", "explore_favorites", "explore_methods", "explore_download_dir",   # Explorer (sites, favoris, méthodes)
    "explore_detail_ttl_h", "explore_card_fields", "catalogue_card_fields", "explore_history_days",
    "explore_lists", "explore_list_overrides",   # listes de sources (abonnements) et état coché de leurs sites
    "nas_collection_url",                     # collection partagée du NAS (adresse http(s) ou volume monté)
    "key_drop_warning_off",                   # avertissement « glisser des fichiers vers la clé » masqué
    "embroidery_speed_spm", "embroidery_color_change_s", "embroidery_trim_s",   # temps de broderie (design_check)
    "hide_tooltips", "hide_alert_bubble",      # Réglages : infobulles et bulle d'alertes masquées (None = affichées)     # Réglages : densité, texte, animations, dernière section
})
# Propres à la bibliothèque (documentées ici, routage par défaut) : grouping_version (état du
# regroupement des motifs de CETTE base).
LIBRARY_KEYS = frozenset({"grouping_version"})

MIGRATION_MARKER = "_migrated_from_db"
_MISSING = object()


def is_global(key: str) -> bool:
    return key in GLOBAL_KEYS


class GlobalSettings:
    """Fichier JSON (écriture atomique), mêmes `get/set` que `SettingsRepo`, thread-safe."""

    def __init__(self, path: str | os.PathLike) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            log.warning("Réglages globaux illisibles : réinitialisés")
            try:
                os.replace(self.path, self.path.with_suffix(".corrupt"))
            except OSError:
                pass
            return {}
        return data if isinstance(data, dict) else {}

    def _flush(self) -> None:
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.error("Réglages globaux non enregistrés (%s)", type(exc).__name__)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return copy.deepcopy(self._data[key]) if key in self._data else default

    def has(self, key: str) -> bool:
        with self._lock:
            return key in self._data

    def set(self, key: str, value: Any) -> None:
        SettingsRepo._check(key)
        value = json.loads(json.dumps(value, ensure_ascii=False))      # même sémantique que la base
        with self._lock:
            if key in self._data and self._data[key] == value:
                return
            self._data[key] = value
            self._flush()


class RoutedSettings:
    """Façade `get/set` : clés globales → `GlobalSettings`, les autres → dépôt de la bibliothèque
    courante (remplaçable par `rebind` lors d'un changement de bibliothèque)."""

    def __init__(self, global_settings: GlobalSettings, repo: SettingsRepo) -> None:
        self.globals = global_settings
        self._repo = repo

    @property
    def library(self) -> SettingsRepo:
        return self._repo

    def rebind(self, repo: SettingsRepo) -> None:
        self._repo = repo

    def get(self, key: str, default: Any = None) -> Any:
        if key in GLOBAL_KEYS:
            return self.globals.get(key, default)
        return self._repo.get(key, default)

    def set(self, key: str, value: Any) -> None:
        if key in GLOBAL_KEYS:
            self.globals.set(key, value)
        else:
            self._repo.set(key, value)

    def migrate_from_repo(self, repo: SettingsRepo | None = None, keys=GLOBAL_KEYS, marker: str = MIGRATION_MARKER) -> int:
        """Premier lancement : copie les clés globales `keys` présentes dans la base (sans les effacer de
        celle-ci) vers le JSON global. Une seule fois par `marker`. Retourne le nombre copié."""
        if self.globals.has(marker):
            return 0
        repo = repo or self._repo
        n = 0
        for key in sorted(keys):
            try:
                value = repo.get(key, _MISSING)
            except Exception:  # noqa: BLE001 - base illisible : rien à migrer
                break
            if value is not _MISSING and not self.globals.has(key):
                self.globals.set(key, value)
                n += 1
        self.globals.set(marker, True)
        return n
