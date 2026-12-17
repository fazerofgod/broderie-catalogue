"""Double-clic sur la barre de titre native (macOS) : appelle un rappel au lieu de l'action système (Zoom / Réduire).

La barre de titre appartient à AppKit : ses clics n'atteignent jamais Qt. Un moniteur d'événements local d'AppKit
intercepte le double-clic dans sa zone vide (hors boutons Fermer / Réduire / Plein écran) et le consomme.
"""
from __future__ import annotations

import sys


def in_titlebar(x: float, y: float, content_top: float, buttons: list[tuple[float, float, float, float]]) -> bool:
    """Point (repère de la fenêtre AppKit, origine en bas) au-dessus de la zone de contenu et hors des boutons."""
    if y < content_top:
        return False
    return not any(bx <= x <= bx + bw and by <= y <= by + bh for bx, by, bw, bh in buttons)


def install(win, callback):
    """Installe le moniteur pour la fenêtre Qt `win` ; renvoie un jeton pour `remove`, ou None (hors macOS, sans pyobjc)."""
    from PySide6.QtGui import QGuiApplication
    if sys.platform != "darwin" or QGuiApplication.platformName() != "cocoa":
        return None                              # offscreen, etc. : winId() n'est pas une NSView (pyobjc planterait)
    try:
        import AppKit
        import objc
        nswin = objc.objc_object(c_void_p=int(win.winId())).window()
    except Exception:  # noqa: BLE001 - pyobjc absent ou fenêtre non native : comportement système conservé
        return None
    if nswin is None:
        return None
    kinds = (AppKit.NSWindowCloseButton, AppKit.NSWindowMiniaturizeButton, AppKit.NSWindowZoomButton)

    def handler(ev):
        try:
            if ev.clickCount() != 2 or ev.window() != nswin or win.isFullScreen():
                return ev
            loc, content = ev.locationInWindow(), nswin.contentLayoutRect()
            rects = []
            for k in kinds:
                b = nswin.standardWindowButton_(k)
                if b is not None and not b.isHidden():
                    r = b.convertRect_toView_(b.bounds(), None)
                    rects.append((r.origin.x, r.origin.y, r.size.width, r.size.height))
            if not in_titlebar(loc.x, loc.y, content.origin.y + content.size.height, rects):
                return ev
            callback()
            return None                          # consommé : pas de Zoom / Réduire du système en plus
        except Exception:  # noqa: BLE001 - jamais bloquer les clics de la fenêtre
            return ev

    return AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(AppKit.NSEventMaskLeftMouseDown, handler)


def remove(token) -> None:
    if token is None:
        return
    try:
        import AppKit
        AppKit.NSEvent.removeMonitor_(token)
    except Exception:  # noqa: BLE001 - fermeture de l'application
        pass
