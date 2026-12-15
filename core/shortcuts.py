"""Registre central des raccourcis clavier (sans Qt) : actions, défauts, personnalisation, conflits.

Les séquences sont au format portable de Qt (« Ctrl+F », « Ctrl+Alt+S », « Ctrl+Return ») : sur macOS,
« Ctrl » est la touche ⌘ et « Meta » la touche ⌃. Une séquence vide ('') = action sans raccourci.

Réglage GLOBAL `shortcuts` : {id: séquence}, seulement les ÉCARTS par rapport aux défauts.

Usage (UI) :
    reg = Shortcuts(ctx.settings)
    reg.actions()                    -> list[ShortcutDef]   (ordre d'affichage, groupé par `group`)
    reg.set("find", "Ctrl+Shift+F")  -> list[ShortcutDef]   conflits ([] = appliqué ; sinon NON appliqué)
    reg.set("find", seq, force=True) -> applique et libère les raccourcis en conflit
    reg.reset("find") / reg.reset()  -> retour au défaut (une action / toutes)
    reg.conflicts(seq, scope, exclude_id) -> list[ShortcutDef]
    reg.sequences("send")            -> ['Ctrl+Return', 'Ctrl+Enter'] (actuelle + variantes si défaut)
    reg.add_listener(fn)             -> `fn()` après toute modification
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from core.i18n import tr

KEY_SHORTCUTS = "shortcuts"

MAIN, PREVIEW = "main", "preview"          # domaines de conflit : fenêtre principale (grille comprise) ; aperçu



@dataclass(frozen=True)
class ShortcutDef:
    id: str
    label: str
    group: str
    default: str
    current: str
    scope: str = MAIN
    aliases: tuple[str, ...] = ()           # variantes équivalentes du défaut (ex. Ctrl+Enter du pavé numérique)

    @property
    def customized(self) -> bool:
        return self.current != self.default


@dataclass(frozen=True)
class _Base:
    id: str
    label: str
    group: str
    default: str
    scope: str = MAIN
    aliases: tuple[str, ...] = ()


# Relevé de ui/main_window.py (`_build_actions`) et des dialogues. L'id des actions de la fenêtre est le nom
# de l'attribut sans « act_ » (act_find -> « find »).
def _base() -> tuple[_Base, ...]:
    """Table des actions, construite à chaque appel : les libellés suivent la langue courante (ids inchangés)."""
    G_FILES, G_VIEW, G_EDIT, G_SEND, G_PANELS, G_APP = (
        tr("Fichiers et dossiers"), tr("Affichage"), tr("Sélection et recherche"), tr("Envoi et machine"), tr("Panneaux"),
        tr("Application"))
    return (
        _Base("add", tr("Ajouter un dossier"), G_FILES, "Ctrl+O"),
        _Base("reindex", tr("Rescanner les dossiers"), G_FILES, "Ctrl+R"),
        _Base("reindex_all", tr("Tout réanalyser"), G_FILES, "Ctrl+Alt+R"),
        _Base("reveal", tr("Voir la source"), G_FILES, "Ctrl+Shift+O"),
        _Base("usb", tr("Copier sur clé USB"), G_FILES, "Ctrl+Shift+U"),
        _Base("pdf", tr("Enregistrer en PDF"), G_FILES, "Ctrl+Shift+E"),
        _Base("print", tr("Imprimer le catalogue"), G_FILES, "Ctrl+P"),
        _Base("view_folders", tr("Affichage Dossiers"), G_VIEW, "Ctrl+1"),
        _Base("view_list", tr("Affichage Grille"), G_VIEW, "Ctrl+2"),
        _Base("parent", tr("Dossier parent"), G_VIEW, "Ctrl+Up"),
        _Base("zoom_out", tr("Zoom arrière"), G_VIEW, "Ctrl+-"),
        _Base("zoom_in", tr("Zoom avant"), G_VIEW, "Ctrl+=", aliases=("Ctrl++",)),
        _Base("zoom_reset", tr("Taille par défaut"), G_VIEW, "Ctrl+0"),
        _Base("preview", tr("Grand aperçu"), G_VIEW, "Space"),                    # WidgetShortcut sur la grille
        _Base("find", tr("Rechercher"), G_EDIT, "Ctrl+F"),
        _Base("clear", tr("Effacer les filtres"), G_EDIT, "Ctrl+Shift+F"),
        _Base("select_all", tr("Tout sélectionner dans la grille"), G_EDIT, "Ctrl+A"),
        _Base("fav", tr("Ajouter aux favoris"), G_EDIT, "Ctrl+D"),
        _Base("delete", tr("Supprimer les motifs…"), G_EDIT, "Ctrl+Backspace"),             # WidgetShortcut sur la grille
        _Base("validate", tr("Valider et suivant"), G_EDIT, "Alt+Return", aliases=("Alt+Enter",)),
        _Base("skip", tr("Passer (À valider)"), G_EDIT, "Alt+Shift+Return", aliases=("Alt+Shift+Enter",)),
        _Base("send", tr("Envoyer vers la machine"), G_SEND, "Ctrl+Return", aliases=("Ctrl+Enter",)),
        _Base("left", tr("Panneau gauche"), G_PANELS, "Ctrl+Meta+S"),
        _Base("right", tr("Panneau droit"), G_PANELS, "Ctrl+Alt+I"),
        _Base("tab_1", tr("Onglet Propriétés"), G_PANELS, "Ctrl+Alt+1"),
        _Base("tab_2", tr("Onglet Favoris"), G_PANELS, "Ctrl+Alt+2"),
        _Base("tab_3", tr("Onglet Activité"), G_PANELS, "Ctrl+Alt+3"),
        _Base("tab_4", tr("Onglet Clé USB"), G_PANELS, "Ctrl+Alt+4"),
        _Base("settings", tr("Paramètres…"), G_APP, "Ctrl+,"),
        _Base("shortcuts_help", tr("Aide-mémoire des raccourcis"), G_APP, "Ctrl+/"),
        _Base("quit", tr("Quitter"), G_APP, "Ctrl+Q"),
        _Base("preview_rotate_left", tr("Aperçu : tourner à gauche"), G_VIEW, "Ctrl+[", PREVIEW),
        _Base("preview_rotate_right", tr("Aperçu : tourner à droite"), G_VIEW, "Ctrl+]", PREVIEW),
    )


def _by_id() -> dict[str, _Base]:
    return {b.id: b for b in _base()}


_MODS = ("Ctrl", "Alt", "Shift", "Meta")
_MOD_ALIAS = {"cmd": "Ctrl", "command": "Ctrl", "control": "Ctrl", "ctrl": "Ctrl", "opt": "Alt", "option": "Alt",
              "alt": "Alt", "shift": "Shift", "meta": "Meta"}
_KEY_ALIAS = {"enter": "Enter", "return": "Return", "esc": "Escape", "del": "Delete", "space": "Space",
              "spacebar": "Space"}


def normalize(seq: str | None) -> str:
    """Forme canonique d'une séquence (ordre des modificateurs, alias, casse) ; '' si vide.
    « Cmd+shift+f » et « Shift+Ctrl+F » donnent le même résultat. Enter est conservé distinct de Return
    pour l'enregistrement mais traité comme équivalent à Return pour les conflits (`_canon`)."""
    seq = (seq or "").strip()
    if not seq:
        return ""
    plus = seq.endswith("++")              # touche « + » : « Ctrl++ »
    parts = [p.strip() for p in (seq[:-2] if plus else seq).split("+") if p.strip()]
    if plus:
        parts.append("+")
    if not parts:
        return ""
    mods = {_MOD_ALIAS[p.lower()] for p in parts[:-1] if p.lower() in _MOD_ALIAS}
    last = parts[-1]
    key = _KEY_ALIAS.get(last.lower(), last.upper() if len(last) == 1 else last[:1].upper() + last[1:])
    return "+".join([m for m in _MODS if m in mods] + [key])


def _canon(seq: str) -> str:
    """Comparaison de conflit : Enter (pavé numérique) et Return sont une même touche pour l'utilisateur."""
    n = normalize(seq)
    return n[:-5] + "Return" if n.endswith("Enter") else n


class Shortcuts:
    """Registre lié aux réglages globaux (`get/set`). Sans Qt : testable seul."""

    def __init__(self, settings) -> None:
        self._settings = settings
        self._listeners: list[Callable[[], None]] = []

    # --- lecture ---------------------------------------------------------------------------------------------
    def _overrides(self) -> dict[str, str]:
        raw = self._settings.get(KEY_SHORTCUTS) if self._settings is not None else None
        if not isinstance(raw, dict):
            return {}
        ids = _by_id()
        return {k: normalize(v) for k, v in raw.items() if k in ids and isinstance(v, str)}

    def _def(self, b: _Base, ov: dict[str, str]) -> ShortcutDef:
        cur = ov[b.id] if b.id in ov else normalize(b.default)
        return ShortcutDef(b.id, b.label, b.group, normalize(b.default), cur, b.scope, b.aliases)

    def actions(self) -> list[ShortcutDef]:
        ov = self._overrides()
        return [self._def(b, ov) for b in _base()]

    def get(self, action_id: str) -> ShortcutDef | None:
        b = _by_id().get(action_id)
        return self._def(b, self._overrides()) if b else None

    def sequences(self, action_id: str) -> list[str]:
        """Séquences à poser sur la QAction : la courante ; si c'est le défaut, ses variantes aussi."""
        d = self.get(action_id)
        if d is None or not d.current:
            return []
        return [d.current, *(normalize(a) for a in d.aliases)] if not d.customized else [d.current]

    def conflicts(self, seq: str, scope: str | None = None, exclude_id: str | None = None) -> list[ShortcutDef]:
        """Actions ayant déjà cette séquence (ou une variante) dans le même domaine. `scope` None : tous."""
        want = _canon(seq)
        if not want:
            return []
        out = []
        for d in self.actions():
            if d.id == exclude_id or (scope is not None and d.scope != scope):
                continue
            mine = {_canon(d.current)} | ({_canon(a) for a in d.aliases} if not d.customized else set())
            if want in mine:
                out.append(d)
        return out

    # --- écriture --------------------------------------------------------------------------------------------
    def _save(self, ov: dict[str, str]) -> None:
        by_id = _by_id()
        diff = {k: v for k, v in ov.items() if v != normalize(by_id[k].default)}
        self._settings.set(KEY_SHORTCUTS, diff or None)
        for fn in list(self._listeners):
            try:
                fn()
            except Exception:  # noqa: BLE001 - un écouteur défaillant ne bloque pas les autres
                pass

    def set(self, action_id: str, seq: str, force: bool = False) -> list[ShortcutDef]:
        """Assigne `seq` (« » = aucun raccourci). Retourne les conflits ; s'il y en a et que `force` est faux,
        RIEN n'est modifié. Avec `force`, les actions en conflit perdent leur raccourci. Id inconnu : ValueError."""
        b = _by_id().get(action_id)
        if b is None:
            raise ValueError(f"Action inconnue : {action_id}")
        seq = normalize(seq)
        found = self.conflicts(seq, b.scope, action_id)
        if found and not force:
            return found
        ov = self._overrides()
        for d in found:
            ov[d.id] = ""
        ov[action_id] = seq
        self._save(ov)
        return []

    def reset(self, action_id: str | None = None) -> None:
        """Rétablit le défaut d'une action, ou de toutes (None)."""
        if action_id is None:
            ov: dict[str, str] = {}
        else:
            if action_id not in _by_id():
                raise ValueError(f"Action inconnue : {action_id}")
            ov = self._overrides()
            ov.pop(action_id, None)
        self._save(ov)

    def add_listener(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)
