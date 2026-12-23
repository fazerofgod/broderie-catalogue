"""Partage de motifs : feuille native macOS (pyobjc), copie dans le presse-papiers, export .zip.

Les dossiers sources ne sont jamais modifiés : lecture seule, écriture uniquement vers un .zip choisi
hors des dossiers sources (source_guard) via un fichier temporaire puis `os.replace`.

API à brancher dans un menu contextuel :
    build_share_menu(parent_menu, ctx, card_ids, on_done=toast.say, parent=widget, anchor_global=pos)
"""
from __future__ import annotations

import errno
import os
import re
import sqlite3
import subprocess
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

from PySide6.QtCore import QMimeData, QPoint, QTimer, QUrl
from PySide6.QtGui import QActionGroup, QCursor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QProgressDialog, QWidget

from core.i18n import tr, trn
from core import mail_share, source_guard
from core.formats.registry import machine_format
from core.repos import MotifRepo
from core.repos.families import FamilyRepo
from core.transfer import find_companions
from ui import dialogs, popin

try:                                    # import paresseux et protégé : absent hors macOS ou sans pyobjc
    if sys.platform != "darwin":
        raise ImportError("macOS uniquement")
    import AppKit
    import objc
    NATIVE_AVAILABLE = True
except Exception:  # noqa: BLE001 - toute erreur d'import = partage natif indisponible
    AppKit = objc = None
    NATIVE_AVAILABLE = False

def native_unavailable_reason() -> str:
    return tr("Partage macOS indisponible")


MAX_NATIVE_FILES = 20
MAX_NATIVE_BYTES = 25 * 1024 * 1024
EAGER_LIMIT = 50                        # au-delà, l'état des actions n'est pas pré-calculé (menu réactif)

FORMAT_EXP = "exp"                      # EXP + compagnons .INF/.BMP ; à défaut, meilleur format disponible
FORMAT_ALL = "all"
SIZE_CARD = None                        # taille de la carte telle qu'affichée
SIZE_ALL = "all"                        # toutes les tailles de la famille ; sinon : card_id (int) d'une taille


def format_choices() -> tuple:
    return ((FORMAT_EXP, tr("EXP + compagnons")), ("pes", "PES"), ("jef", "JEF"), (FORMAT_ALL, tr("Tous les formats")))


_FORMAT_RANK = ["exp", "pes", "jef", "dst", "hus", "vp3", "xxx", "sew", "pec"]


class ShareError(Exception):
    """Erreur de partage ; le message est en français et affichable tel quel."""


@dataclass
class ShareChoice:
    format: str | None = None             # None : format par défaut de la machine (réglage)
    size: str | int | None = SIZE_CARD


SESSION = ShareChoice()                 # choix par défaut mémorisé pour la session


def session_format(ctx) -> str:
    """Format choisi pour la session, sinon celui de la machine (Paramètres > Machine)."""
    return SESSION.format or _machine(ctx)


def _machine(ctx) -> str:
    settings = getattr(ctx, "settings", None)            # contextes partiels (outils, tests) : EXP
    return machine_format(settings) if settings is not None else FORMAT_EXP


def reset_session() -> None:
    SESSION.format, SESSION.size = None, SIZE_CARD


# --- résolution des fichiers --------------------------------------------------------------------------
@dataclass(frozen=True)
class ShareGroup:
    name: str                           # dossier du .zip : une carte
    files: tuple[Path, ...]


@dataclass
class ShareSet:
    files: list[Path] = field(default_factory=list)       # uniques, ordre stable
    missing: list[str] = field(default_factory=list)      # fichiers/cartes introuvables (jamais d'exception)
    total_size: int = 0
    groups: list[ShareGroup] = field(default_factory=list)
    title: str = ""                                       # titre de la carte si une seule

    def __bool__(self) -> bool:
        return bool(self.files)


def _rank(fmt: str) -> tuple[int, str]:
    return (_FORMAT_RANK.index(fmt) if fmt in _FORMAT_RANK else len(_FORMAT_RANK), fmt)


def _existing(m) -> Path | None:
    for c in m.paths:
        if not c.missing and os.path.isfile(c.abs_path):
            return Path(c.abs_path)
    return None


def _unit_of(db, card_id: int) -> int | None:
    try:
        r = db.connection().execute("SELECT unit_id FROM pattern WHERE id=?", (card_id,)).fetchone()
    except sqlite3.Error:
        return None
    return int(r["unit_id"]) if r and r["unit_id"] is not None else None


def sizes_of_card(db, card_id: int):
    """Tailles de la famille de la carte (liste vide si hors famille ou en cas d'erreur)."""
    unit = _unit_of(db, card_id)
    if unit is None:
        return []
    try:
        return FamilyRepo(db).sizes_of(unit)
    except sqlite3.Error:
        return []


def _cards_for(db, card_id: int, size_choice) -> list[int]:
    if size_choice is None:
        return [card_id]
    sizes = sizes_of_card(db, card_id)
    ids = [s.card_id for s in sizes]
    if size_choice == SIZE_ALL:
        return ids or [card_id]
    if isinstance(size_choice, int) and size_choice in ids:
        return [size_choice]
    return [card_id]


def _safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s).strip().strip(".")
    return s or "motif"


def _unique(name: str, used: set[str]) -> str:
    out, n = name, 2
    while out.casefold() in used:
        out, n = f"{name} ({n})", n + 1
    used.add(out.casefold())
    return out


def resolve_files(ctx, card_ids: Iterable[int], format_choice: str = FORMAT_EXP,
                  size_choice: str | int | None = SIZE_CARD) -> ShareSet:
    """Fichiers à partager. Lecture seule ; fichiers absents du disque listés dans `missing`."""
    out = ShareSet()
    fmt_choice = (format_choice or FORMAT_EXP).lower()
    try:
        repo = MotifRepo(ctx.db)
    except Exception as exc:  # noqa: BLE001
        out.missing.append(tr("Catalogue illisible : {err}", err=exc))
        return out
    seen: set[str] = set()
    used_dirs: set[str] = set()
    cards: list[int] = []
    for cid in dict.fromkeys(card_ids):
        try:
            cards.extend(c for c in _cards_for(ctx.db, repo.card_of(cid), size_choice) if c not in cards)
        except sqlite3.Error:
            out.missing.append(tr("Motif n°{id} (catalogue illisible)", id=cid))
    for card in cards:
        try:
            variants = repo.variants(card)
        except sqlite3.Error:
            variants = []
        if not variants:
            out.missing.append(tr("Motif n°{id} introuvable", id=card))
            continue
        title = variants[0].title
        found: dict[str, list[Path]] = {}
        absent: dict[str, list[str]] = {}
        for v in variants:
            f = (v.format or "").lower()
            p = _existing(v)
            if p is not None:
                found.setdefault(f, []).append(p)
            else:
                shown = os.path.basename(v.paths[0].abs_path) if v.paths else f"{title}.{f}"
                absent.setdefault(f, []).append(shown)
        if fmt_choice == FORMAT_ALL:
            chosen = sorted(set(found) | set(absent), key=_rank)
        elif fmt_choice == FORMAT_EXP:
            chosen = ["exp"] if "exp" in found else sorted(found, key=_rank)[:1]
            if not chosen and "exp" in absent:
                chosen = ["exp"]
            elif "exp" not in found:
                out.missing.extend(absent.get("exp", []))      # repli signalé : l'EXP est introuvable
        else:
            chosen = [fmt_choice]
        files: list[Path] = []
        got_any = False
        for f in chosen:
            if f not in found:
                out.missing.extend(absent[f] if f in absent else [tr("{title} : aucun fichier {fmt}", title=title, fmt=f.upper())])
                continue
            got_any = True
            out.missing.extend(absent.get(f, []))
            for p in found[f]:
                files.append(p)
                if f == "exp":
                    files.extend(Path(c.source_path) for c in find_companions(str(p)))
        if not got_any and not chosen:
            out.missing.append(tr("{title} : aucun fichier disponible", title=title))
        files = list(dict.fromkeys(files))
        if not files:
            continue
        if len(cards) == 1 and len(out.groups) == 0:
            out.title = title
        label = title
        sizes = [s for s in (sizes_of_card(ctx.db, card) if len(cards) > 1 else []) if s.card_id == card]
        if sizes and sizes[0].size_label:
            label = f"{title} {sizes[0].size_label}"
        out.groups.append(ShareGroup(_unique(_safe_name(label), used_dirs), tuple(files)))
        for p in files:
            if str(p) not in seen:
                seen.add(str(p))
                out.files.append(p)
                try:
                    out.total_size += p.stat().st_size
                except OSError:
                    pass
    if len(out.groups) != 1:
        out.title = ""
    return out


def default_zip_name(s: ShareSet) -> str:
    return f"{_safe_name(s.title)}.zip" if s.title else tr("Motifs ({n}).zip", n=len(s.groups) or len(s.files))


# --- export .zip --------------------------------------------------------------------------------------
@dataclass
class ZipReport:
    path: str
    count: int = 0
    size: int = 0
    skipped: list[str] = field(default_factory=list)
    cancelled: bool = False


def write_zip(groups: Sequence[ShareGroup], dest: str | os.PathLike,
              cancel=None, progress: Callable[[int, int, str], None] | None = None) -> ZipReport:
    """Écrit `dest` de façon atomique (.part puis os.replace). Un dossier par groupe, noms d'origine.

    `cancel` : threading.Event ; annulation = aucun fichier final. Lève ShareError (message français).
    """
    dest = os.fspath(dest)
    try:
        source_guard.assert_writable(dest)
    except source_guard.SourceWriteRefused as exc:
        raise ShareError(str(exc)) from exc
    total = sum(len(g.files) for g in groups)
    tmp = os.path.join(os.path.dirname(dest) or ".", f".{os.path.basename(dest)}.{os.getpid()}.part")
    rep = ZipReport(dest)
    done = 0
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for g in groups:
                names: set[str] = set()
                for p in g.files:
                    if cancel is not None and cancel.is_set():
                        rep.cancelled = True
                        break
                    done += 1
                    if progress:
                        progress(done, total, p.name)
                    try:
                        info = zipfile.ZipInfo.from_file(p, f"{g.name}/{_unique(p.name, names)}")
                        info.compress_type = zipfile.ZIP_DEFLATED
                        with open(p, "rb") as src, zf.open(info, "w") as dst:
                            while chunk := src.read(1 << 20):
                                if cancel is not None and cancel.is_set():
                                    rep.cancelled = True
                                    break
                                dst.write(chunk)
                        if rep.cancelled:
                            break
                    except FileNotFoundError:
                        rep.skipped.append(p.name)
                        continue
                    rep.count += 1
                if rep.cancelled:
                    break
        if rep.cancelled:
            return rep
        if rep.count == 0:
            raise ShareError(tr("Fichier introuvable : aucun des fichiers à exporter n'existe plus sur le disque."))
        rep.size = os.path.getsize(tmp)
        os.replace(tmp, dest)
        return rep
    except ShareError:
        raise
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise ShareError(tr("Disque plein : l'archive n'a pas pu être écrite.")) from exc
        raise ShareError(tr("Écriture impossible : {err}", err=exc.strerror or exc)) from exc
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# --- presse-papiers -----------------------------------------------------------------------------------
def copy_to_clipboard(files: Sequence[Path]) -> None:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in files])
    QApplication.clipboard().setMimeData(mime)


# --- feuille native macOS -----------------------------------------------------------------------------
def make_nsurls(files: Sequence[Path]) -> list:
    return [AppKit.NSURL.fileURLWithPath_(str(p)) for p in files]


def _native_view(widget: QWidget):
    """NSView de la fenêtre Qt (None si la plateforme Qt n'est pas cocoa)."""
    if not NATIVE_AVAILABLE or QGuiApplication.platformName() != "cocoa":
        return None
    return objc.objc_object(c_void_p=int(widget.window().winId()))


_KEEP: list = []                        # le picker doit survivre à l'appel (popover asynchrone)


def _present_picker(urls: list, view, rect) -> None:
    picker = AppKit.NSSharingServicePicker.alloc().initWithItems_(urls)
    _KEEP[:] = [picker]
    picker.showRelativeToRect_ofView_preferredEdge_(rect, view, AppKit.NSMinYEdge)


def native_share(widget: QWidget, files: Sequence[Path], global_pos: QPoint | None = None) -> bool:
    """Ouvre la feuille de partage macOS ancrée au point `global_pos`. False si indisponible."""
    if not NATIVE_AVAILABLE or not files:
        return False
    view = _native_view(widget)
    if view is None:
        return False
    win = widget.window()
    pt = win.mapFromGlobal(global_pos) if global_pos is not None else win.rect().center()
    rect = AppKit.NSMakeRect(pt.x(), pt.y(), 1, 1)      # la vue Qt (QNSView) est retournée : y depuis le haut
    _present_picker(make_nsurls(files), view, rect)
    return True


# --- services macOS directs (Mail, AirDrop, Messages) ---------------------------------------------------
MAIL_BUNDLE = "com.apple.mail"


def _service(kind: str):
    """NSSharingService du service `kind` (« mail », « airdrop », « messages ») ; None hors macOS."""
    if not NATIVE_AVAILABLE:
        return None
    name = {"mail": AppKit.NSSharingServiceNameComposeEmail, "airdrop": AppKit.NSSharingServiceNameSendViaAirDrop,
            "messages": AppKit.NSSharingServiceNameComposeMessage}[kind]
    return AppKit.NSSharingService.sharingServiceNamed_(name)


def service_available(kind: str) -> bool:
    try:
        return _service(kind) is not None
    except Exception:  # noqa: BLE001 - service inconnu de cette version de macOS
        return False


def perform_service(kind: str, files: Sequence[Path], subj: str = "", text: str = "") -> bool:
    """Ouvre directement le service macOS avec les fichiers (et l'objet, le texte pour un e-mail) ; False s'il refuse."""
    svc = _service(kind)
    items = make_nsurls(files) + ([text] if text else []) if svc is not None else []
    if svc is None or not svc.canPerformWithItems_(items):
        return False
    if subj:
        svc.setSubject_(subj)
    _KEEP[:] = [svc]                    # comme le picker : vivant jusqu'à la fin de l'envoi
    svc.performWithItems_(items)
    return True


def default_mail_is_apple_mail() -> bool:
    """La messagerie par défaut du Mac (lien mailto:) est-elle l'app Mail ?"""
    if not NATIVE_AVAILABLE:
        return False
    url = AppKit.NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(AppKit.NSURL.URLWithString_("mailto:"))
    return url is not None and str(url.path()).endswith("/Mail.app")


def open_in_apple_mail(files: Sequence[Path]) -> bool:
    """Nouveau message de l'app Mail avec les fichiers joints, même si une autre messagerie est celle par défaut."""
    try:
        return subprocess.run(["open", "-b", MAIL_BUNDLE, *map(str, files)], timeout=15, capture_output=True, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def reveal_in_finder(files: Sequence[Path]) -> None:
    """Fenêtre du Finder avec les fichiers sélectionnés (à glisser dans un message web)."""
    if NATIVE_AVAILABLE:
        AppKit.NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_(make_nsurls(files))
    else:
        subprocess.run(["open", "-R", str(files[0])], timeout=15, capture_output=True, check=False)


# --- dialogue « trop de fichiers » ---------------------------------------------------------------------
def _ask_zip_instead(parent, n: int, size: int) -> str | None:
    """'zip' | 'native' | None (annuler)."""
    box = QMessageBox(QMessageBox.Icon.Question, tr("Beaucoup de fichiers"),
                      tr("Vous partagez {n} fichiers ({size} Mo).", n=n, size=f"{size / 1048576:.1f}"),
                      QMessageBox.StandardButton.NoButton, parent)
    box.setInformativeText(tr("Une archive .zip est plus pratique pour un tel volume. "
                              "Voulez-vous l'exporter en .zip plutôt que d'ouvrir le partage macOS ?"))
    box.addButton(tr("Exporter en .zip…"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(tr("Partager quand même"), QMessageBox.ButtonRole.ActionRole)
    box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(dialogs._by_role(box, QMessageBox.ButtonRole.AcceptRole))
    box.setEscapeButton(dialogs._by_role(box, QMessageBox.ButtonRole.RejectRole))
    popin.embed(box)
    box.exec()
    b = box.clickedButton()                 # rôle et non `is` : voir ui.dialogs._accepted
    role = box.buttonRole(b) if b is not None else None
    return {QMessageBox.ButtonRole.AcceptRole: "zip", QMessageBox.ButtonRole.ActionRole: "native"}.get(role)


# --- contrôleur et menu -------------------------------------------------------------------------------
_LIVE: set = set()                      # contrôleurs avec une tâche en cours (le menu peut être détruit)



class ShareController:
    def __init__(self, ctx, card_ids: Sequence[int], on_done: Callable[[str], None] | None = None,
                 parent: QWidget | None = None, anchor_global: QPoint | None = None) -> None:
        self.ctx, self.card_ids = ctx, list(card_ids)
        self.on_done = on_done or (lambda text: None)
        self.parent = parent
        self.anchor = anchor_global
        self.busy = False

    def resolve(self) -> ShareSet:
        return resolve_files(self.ctx, self.card_ids, session_format(self.ctx), SESSION.size)

    def _widget(self) -> QWidget | None:
        return self.parent or QApplication.activeWindow()

    def _missing_note(self, s: ShareSet) -> str:
        return f" ({trn(len(s.missing), '{n} fichier introuvable', '{n} fichiers introuvables')})" if s.missing else ""

    def _nothing(self, s: ShareSet) -> None:
        text = (tr("Aucun fichier à partager : fichiers introuvables sur le disque.") if s.missing
                else tr("Aucun fichier à partager : sélection vide."))
        self.on_done(text)

    # --- actions -----------------------------------------------------------------------------------
    def share_native(self) -> None:
        s = self.resolve()
        if not s.files:
            return self._nothing(s)
        if len(s.files) > MAX_NATIVE_FILES or s.total_size > MAX_NATIVE_BYTES:
            choice = _ask_zip_instead(self._widget(), len(s.files), s.total_size)
            if choice is None:
                return
            if choice == "zip":
                return self.export_zip(s)
        w = self._widget()
        if w is None or not native_share(w, s.files, self.anchor or QCursor.pos()):
            self.on_done(native_unavailable_reason() + ".")

    def send_mail(self) -> None:
        """« Envoyer par e-mail » avec la messagerie des réglages (Général › Partage)."""
        s = self.resolve()
        if not s.files:
            return self._nothing(s)
        n = max(len(s.groups), 1)
        app = mail_share.mail_app(getattr(self.ctx, "settings", None))
        subj, text = mail_share.subject(s.title, n), mail_share.body(s.title, n, [p.suffix for p in s.files])
        if app in mail_share.WEBMAIL:
            QDesktopServices.openUrl(QUrl(mail_share.webmail_url(app, subj, text)))
            reveal_in_finder(s.files)
            return self.on_done(tr("Message ouvert dans le navigateur : glissez-y les fichiers sélectionnés dans le Finder."))
        if app == mail_share.DEFAULT or default_mail_is_apple_mail():
            ok = perform_service("mail", s.files, subj, text)    # objet et texte remplis
        else:
            ok = open_in_apple_mail(s.files)                      # App Mail demandée alors qu'une autre est par défaut
        self.on_done(trn(len(s.files), "Nouveau message avec {n} pièce jointe", "Nouveau message avec {n} pièces jointes")
                     + self._missing_note(s) if ok else tr("La messagerie n'a pas pu être ouverte."))

    def send_service(self, kind: str) -> None:
        """AirDrop ou Messages directement, sans passer par la feuille de partage."""
        s = self.resolve()
        if not s.files:
            return self._nothing(s)
        if not perform_service(kind, s.files):
            self.on_done(native_unavailable_reason() + ".")

    def copy_files(self) -> None:
        s = self.resolve()
        if not s.files:
            return self._nothing(s)
        copy_to_clipboard(s.files)
        self.on_done(trn(len(s.files), "{n} fichier copié", "{n} fichiers copiés") + self._missing_note(s))

    def export_zip(self, s: ShareSet | None = None, dest: str | None = None) -> bool:
        if self.busy:
            return False
        s = s or self.resolve()
        if not s.files:
            self._nothing(s)
            return False
        if dest is None:
            base = Path.home() / "Downloads"
            dest = dialogs.pick_save_file(self._widget(), tr("Exporter en .zip"),
                                          str((base if base.is_dir() else Path.home()) / default_zip_name(s)),
                                          tr("Archives zip (*.zip)"), "zip")
        if not dest:
            return False
        if not dest.lower().endswith(".zip"):
            dest += ".zip"
        try:
            source_guard.assert_writable(dest)
        except source_guard.SourceWriteRefused as exc:
            self.on_done(tr("Export refusé : dossier source protégé."))
            dialogs.notify(self._widget(), tr("Export refusé"), str(exc))
            return False
        total = len(s.files)
        dlg = QProgressDialog(tr("Création de l'archive…"), tr("Annuler"), 0, max(total, 1), self._widget())
        dlg.setWindowTitle(tr("Exporter en .zip"))
        dlg.setMinimumDuration(400)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        self.busy = True
        _LIVE.add(self)
        groups = list(s.groups)
        worker = self.ctx.runner.submit(
            lambda tc: write_zip(groups, dest, tc.cancel, lambda d, t, n: tc.progress(d, t, n)),
            on_result=lambda rep: self._zip_done(rep, dlg, s),
            on_error=lambda msg: self._zip_failed(msg, dlg),
            on_progress=lambda d, t, n: (dlg.setMaximum(max(t, 1)), dlg.setValue(d), dlg.setLabelText(n)))
        dlg.canceled.connect(lambda: worker.cancel() if worker is not None else None)
        return True

    def _finish(self, dlg) -> None:
        self.busy = False
        _LIVE.discard(self)
        dlg.reset()
        dlg.deleteLater()

    def _zip_done(self, rep: ZipReport, dlg, s: ShareSet) -> None:
        self._finish(dlg)
        if rep.cancelled:
            self.on_done(tr("Export annulé."))
            return
        note = f", {trn(len(rep.skipped), '{n} fichier introuvable', '{n} fichiers introuvables')}" if rep.skipped else ""
        self.on_done(tr("Export terminé : {name} ({count}{note}) dans {folder}", name=os.path.basename(rep.path),
                        count=trn(rep.count, "{n} fichier", "{n} fichiers"), note=note,
                        folder=os.path.dirname(rep.path)))

    def _zip_failed(self, msg: str, dlg) -> None:
        self._finish(dlg)
        self.on_done(tr("Export impossible : {err}", err=msg))
        dialogs.notify(self._widget(), tr("Export impossible"), msg)


def build_share_menu(parent_menu: QMenu, ctx, card_ids: Sequence[int],
                     on_done: Callable[[str], None] | None = None, *, parent: QWidget | None = None,
                     anchor_global: QPoint | None = None, title: str | None = None, quick: bool = False) -> QMenu:
    """Ajoute le sous-menu « Partager » (ou `title`) à `parent_menu` et le retourne ; `quick` : « Envoyer par e-mail » et
    « AirDrop… » posés aussi directement dans `parent_menu`, avant le sous-menu.

    ctx : objet avec `.db` (Database) et `.runner` (TaskRunner), p. ex. AppContext.
    card_ids : identifiants de cartes (clic droit sur la sélection).
    on_done(text) : message à afficher (p. ex. `toast.say`) ; reçoit succès, annulation et erreurs.
    parent : fenêtre/vue qui porte la feuille native et les dialogues (défaut : fenêtre active).
    anchor_global : point écran du clic droit (défaut : position du curseur à la construction du menu).
    """
    anchor = anchor_global if anchor_global is not None else QCursor.pos()
    ctrl = ShareController(ctx, card_ids, on_done, parent or parent_menu.parentWidget(), anchor)
    quick_acts = []
    if quick:
        quick_acts = [parent_menu.addAction(tr("Envoyer par e-mail")), parent_menu.addAction(tr("AirDrop…"))]
        quick_acts[0].triggered.connect(lambda: QTimer.singleShot(0, ctrl.send_mail))
        quick_acts[1].triggered.connect(lambda: QTimer.singleShot(0, lambda: ctrl.send_service("airdrop")))
    menu = parent_menu.addMenu(title or tr("Partager"))
    menu.setToolTipsVisible(True)
    menu._share_controller = ctrl                   # type: ignore[attr-defined]  # durée de vie = menu
    menu._quick_actions = quick_acts                # type: ignore[attr-defined]  # pour poser leurs icônes
    if not quick:
        act_mail = menu.addAction(tr("Envoyer par e-mail"))
        act_mail.triggered.connect(lambda: QTimer.singleShot(0, ctrl.send_mail))
        quick_acts = [act_mail]
    act_messages = menu.addAction(tr("Messages…"))
    act_messages.triggered.connect(lambda: QTimer.singleShot(0, lambda: ctrl.send_service("messages")))
    act_native = menu.addAction(tr("Partager…"))
    act_copy = menu.addAction(tr("Copier les fichiers"))
    act_zip = menu.addAction(tr("Exporter en .zip…"))
    menu.addSeparator()
    act_native.triggered.connect(lambda: QTimer.singleShot(0, ctrl.share_native))
    act_copy.triggered.connect(ctrl.copy_files)
    act_zip.triggered.connect(lambda: ctrl.export_zip())

    fmt_menu = menu.addMenu(tr("Format"))
    fmt_group = QActionGroup(fmt_menu)
    current, machine = session_format(ctx), _machine(ctx)
    choices = list(format_choices())
    if machine not in dict(choices):
        choices.insert(-1, (machine, machine.upper()))
    for key, label in choices:
        a = fmt_menu.addAction(label + (tr(" (machine)") if key == machine != FORMAT_EXP else ""))
        a.setCheckable(True)
        a.setChecked(current == key)
        fmt_group.addAction(a)
        a.triggered.connect(lambda _c=False, k=key: _set_choice(fmt=k, refresh=refresh))

    ids = list(card_ids)
    sizes = []
    if ids and len(ids) <= EAGER_LIMIT:
        for cid in ids:
            try:
                cand = sizes_of_card(ctx.db, MotifRepo(ctx.db).card_of(cid))
            except Exception:  # noqa: BLE001
                cand = []
            if len(cand) > 1:
                sizes = cand if len(ids) == 1 else sizes or cand
    if len(sizes) > 1:
        size_menu = menu.addMenu(tr("Taille"))
        size_group = QActionGroup(size_menu)
        entries: list[tuple[str, object]] = [(tr("Taille affichée"), SIZE_CARD)]
        if len(ids) == 1:
            entries = [(_size_label(s), s.card_id) for s in sizes]
        entries.append((tr("Toutes les tailles"), SIZE_ALL))
        for label, key in entries:
            a = size_menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(SESSION.size == key or (key == SIZE_CARD and isinstance(SESSION.size, int)
                                                 and len(ids) > 1))
            size_group.addAction(a)
            a.triggered.connect(lambda _c=False, k=key: _set_choice(size=k, refresh=refresh))
        if not any(a.isChecked() for a in size_group.actions()):
            size_group.actions()[0].setChecked(True)

    def refresh() -> None:
        s = ctrl.resolve() if len(ids) <= EAGER_LIMIT else None
        reason = ""
        if s is not None and not s.files:
            reason = (tr("Fichiers introuvables sur le disque") if s.missing else tr("Aucun fichier disponible pour ce choix"))
        for a in (act_copy, act_zip, *quick_acts[:1]):           # l'e-mail marche aussi sans pyobjc (App Mail, navigateur)
            a.setEnabled(not reason)
            a.setToolTip(reason)
        for a, kind in [(act_messages, "messages")] + ([(quick_acts[1], "airdrop")] if quick else []):
            ok = service_available(kind)
            a.setEnabled(ok and not reason)
            a.setToolTip(reason if ok and reason else "" if ok else native_unavailable_reason())
        native_ok = NATIVE_AVAILABLE
        act_native.setEnabled(native_ok and not reason)
        act_native.setToolTip(reason if native_ok and reason else "" if native_ok else native_unavailable_reason())
        if not native_ok and not reason:
            act_native.setStatusTip(native_unavailable_reason())

    refresh()
    return menu


def _size_label(s) -> str:
    dims = f"{s.w_mm:.0f} × {s.h_mm:.0f} mm" if s.w_mm is not None and s.h_mm is not None else ""
    return " — ".join(x for x in (s.size_label, dims) if x) or tr("Taille unique")


def _set_choice(fmt: str | None = None, size=None, refresh: Callable[[], None] | None = None) -> None:
    if fmt is not None:
        SESSION.format = fmt
    else:
        SESSION.size = size
    if refresh:
        refresh()
