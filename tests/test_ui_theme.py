"""Thème Jour/Nuit : horloge (limites), mode manuel, persistance, contrastes, QSS centralisé."""
from datetime import datetime, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from ui import style
from ui.theme import clock
from ui.theme import tokens as tk
from ui.theme.controller import AUTO, JOUR, KEY_THEME, NUIT, ThemeController


class FakeClock:
    def __init__(self, hh: int, mm: int = 0, ss: int = 0, us: int = 0) -> None:
        self.t = datetime(2026, 12, 3, hh, mm, ss, us)

    def now(self) -> datetime:
        return self.t


@pytest.mark.parametrize("h,m,s,day", [(0, 0, 0, False), (6, 59, 59, False), (7, 0, 0, True),
                                       (12, 0, 0, True), (18, 59, 59, True), (19, 0, 0, False),
                                       (23, 59, 59, False)])
def test_day_boundaries(h, m, s, day):
    assert clock.is_day(datetime(2026, 1, 1, h, m, s)) is day


def test_next_switch():
    assert clock.next_switch(datetime(2026, 1, 1, 6, 0)) == datetime(2026, 1, 1, 7, 0)
    assert clock.next_switch(datetime(2026, 1, 1, 7, 0)) == datetime(2026, 1, 1, 19, 0)
    assert clock.next_switch(datetime(2026, 1, 1, 18, 59, 59)) == datetime(2026, 1, 1, 19, 0)
    assert clock.next_switch(datetime(2026, 1, 1, 19, 0)) == datetime(2026, 1, 2, 7, 0)
    assert clock.next_switch(datetime(2026, 1, 1, 23, 59)) == datetime(2026, 1, 2, 7, 0)


def test_auto_switches_at_boundary_and_timer_targets_it(qapp, ctx):
    ck = FakeClock(18, 59, 59, 500_000)
    tc = ThemeController(ctx.settings, ck, qapp)
    seen = []
    tc.changed.connect(seen.append)
    assert tc.mode == AUTO and tc.effective == tk.MODE_JOUR
    assert tc._timer.isActive() and tc._timer.interval() <= 502        # prochain basculement
    ck.t = datetime(2026, 12, 3, 19, 0, 0)
    tc._timer.timeout.emit()                                           # la minuterie sonne
    assert tc.effective == tk.MODE_NUIT and seen == ["nuit"]
    assert tc.status_text() == "Mode Nuit (Auto)"
    ck.t = datetime(2026, 12, 4, 7, 0, 0)
    tc.refresh()
    assert tc.effective == tk.MODE_JOUR and seen == ["nuit", "jour"]


def test_recheck_on_wake_and_activation(qapp, ctx):
    ck = FakeClock(10)
    tc = ThemeController(ctx.settings, ck, qapp)
    ck.t = ck.t + timedelta(hours=10)            # l'ordinateur dort, la minuterie n'a pas sonné
    assert tc.effective == tk.MODE_JOUR
    tc._app_state(Qt.ApplicationState.ApplicationInactive)
    assert tc.effective == tk.MODE_JOUR
    tc._app_state(Qt.ApplicationState.ApplicationActive)
    assert tc.effective == tk.MODE_NUIT


def test_manual_mode_ignores_clock_and_persists(qapp, ctx):
    ck = FakeClock(12)
    tc = ThemeController(ctx.settings, ck, qapp)
    tc.set_mode(NUIT)
    assert tc.effective == tk.MODE_NUIT and tc.status_text() == "Mode Nuit (Manuel)"
    assert not tc._timer.isActive()                                    # pas de minuterie hors Auto
    assert ctx.settings.get(KEY_THEME) == NUIT
    ck.t = datetime(2026, 12, 3, 3)
    tc.refresh()
    assert tc.effective == tk.MODE_NUIT
    tc2 = ThemeController(ctx.settings, FakeClock(12), qapp)           # « redémarrage »
    assert tc2.mode == NUIT and tc2.effective == tk.MODE_NUIT
    tc2.set_mode(JOUR)
    assert ThemeController(ctx.settings, FakeClock(23), qapp).effective == tk.MODE_JOUR
    tc2.set_mode(AUTO)
    assert tc2.effective == tk.MODE_JOUR and tc2._timer.isActive()
    ctx.settings.set(KEY_THEME, "n'importe quoi")
    assert ThemeController(ctx.settings, FakeClock(12), qapp).mode == AUTO


def test_apply_sets_palette_color_scheme_and_global_qss(qapp, ctx):
    tc = ThemeController(ctx.settings, FakeClock(21), qapp)
    assert qapp.palette().color(qapp.palette().ColorRole.Window) == QColor(tk.NUIT.left_b)
    assert qapp.styleHints().colorScheme() in (Qt.ColorScheme.Dark, Qt.ColorScheme.Unknown)  # offscreen : inconnu
    assert "#MainToolbar" in qapp.styleSheet() or "MainToolbar" in qapp.styleSheet()
    tc.set_mode(JOUR)
    assert qapp.palette().color(qapp.palette().ColorRole.Window) == QColor(tk.JOUR.left_b)
    assert qapp.styleHints().colorScheme() in (Qt.ColorScheme.Light, Qt.ColorScheme.Unknown)


def _c(h: str) -> QColor:
    return QColor(h)


@pytest.mark.parametrize("t", [tk.NUIT, tk.JOUR], ids=["nuit", "jour"])
def test_contrast_text_and_controls(t):
    surfaces = [t.bar_a, t.bar_b, t.left_a, t.left_b, t.right_a, t.right_b, t.field, t.hover]
    for bg in surfaces:
        for fg in (t.text, t.text2, t.disabled, t.accent, t.danger, t.success, t.warning):
            if bg == t.hover and fg not in (t.text, t.text2):
                continue                      # le survol ne porte que du texte courant
            assert style.contrast_ratio(_c(fg), _c(bg)) >= 4.5, (t.name, fg, bg)
    # contrôles et focus : >= 3:1 contre les fonds sur lesquels ils se détachent
    for bg in [t.left_a, t.left_b, t.right_a, t.right_b, t.bar_a, t.bar_b, t.field]:
        assert style.contrast_ratio(_c(t.control_border), _c(bg)) >= 3.0, (t.name, "bordure", bg)
        assert style.contrast_ratio(_c(t.focus), _c(bg)) >= 3.0, (t.name, "focus", bg)
    assert style.contrast_ratio(_c(t.selection_text), _c(t.selection)) >= 4.5
    assert style.contrast_ratio(_c(t.text), _c(t.selection_inactive)) >= 4.5


def ratio(a: str, b: str) -> float:
    return style.contrast_ratio(_c(a), _c(b))


@pytest.mark.parametrize("t", [tk.NUIT, tk.JOUR], ids=["nuit", "jour"])
def test_contrast_of_badges_soft_selection_and_paper_text(t):
    """Jetons de la grille et des badges : texte >= 4,5 sur le fond sur lequel il est dessiné."""
    assert ratio(t.paper_text, t.paper) >= 4.5                 # pictos « indisponible » sur le papier
    assert ratio(tk.JOUR.warning, t.paper) >= 4.5              # pastille d'avertissement (teinte Jour) sur le papier
    assert ratio(t.text2, t.badge) >= 4.5 and ratio(t.warning, t.badge) >= 4.5      # badges de format
    assert ratio(t.accent, t.soft) >= 4.5                      # badge EXP (accent sur soft)
    assert ratio(t.text, t.soft) >= 4.5 and ratio(t.text2, t.soft) >= 4.5           # carte / élément sélectionné


def test_paper_is_light_in_both_themes_and_contours_are_visible_in_day():
    """La vignette reste sur un papier clair dans les deux thèmes ; en Jour contours et cœur >= 3:1 dessus."""
    for t in (tk.JOUR, tk.NUIT):
        assert style.contrast_ratio(_c(t.paper), _c("#000000")) > 15          # clair : fils lisibles
        assert ratio(t.paper_text, t.paper) >= 4.5
        assert ratio(tk.JOUR.heart, t.paper) >= 3                              # cœur dessiné en teinte Jour
    j = tk.JOUR
    for contour in (j.selection, j.focus, j.control_border, j.heart):
        assert ratio(contour, j.paper) >= 3, contour
    assert ratio(j.text, j.paper) >= 4.5 and ratio(j.text2, j.paper) >= 4.5


def test_night_focus_ring_on_paper_is_at_least_3_to_1():
    assert ratio(tk.NUIT.focus, tk.NUIT.paper) >= 3


def test_night_focus_ring_stands_out_from_the_dark_background():
    n = tk.NUIT
    assert ratio(n.focus, n.left_b) >= 3 and ratio(n.focus, n.bar_a) >= 3


def test_print_paper_palette_is_white_and_readable():
    assert tk.GRID_BG == "#ffffff"                              # impressions et PDF : toujours fond blanc
    assert ratio(tk.GRID_TEXT, tk.GRID_BG) >= 4.5 and ratio(tk.GRID_TEXT2, tk.GRID_BG) >= 4.5
    for removed in ("GRID_SELECTION_BG", "GRID_HOVER_BG", "GRID_SELECTION_BORDER", "GRID_FOCUS_RING",
                    "GRID_HEART", "GRID_SELECTION_BORDER_PX"):
        assert not hasattr(tk, removed), removed                 # constantes de grille retirées


HEX = __import__("re").compile(r"^#[0-9a-f]{6}$")


@pytest.mark.parametrize("t", [tk.NUIT, tk.JOUR], ids=["nuit", "jour"])
def test_token_properties(t):
    import dataclasses
    for f in dataclasses.fields(t):
        if f.name != "name":
            assert HEX.match(getattr(t, f.name)), (t.name, f.name)
    for needed in ("soft", "paper", "paper_text", "badge", "heart"):
        assert hasattr(t, needed)
    assert tk.TOKENS[t.name] is t and t.dark == (t.name == tk.MODE_NUIT)
    lum = lambda h: _c(h).lightnessF()          # noqa: E731
    if t.dark:
        assert lum(t.left_b) < 0.2 < 0.8 < lum(t.text)             # fond sombre, texte clair
    else:
        assert lum(t.left_b) > 0.8 > 0.2 > lum(t.text)             # fond clair, texte sombre
    assert lum(t.paper) > 0.9
    assert t.hover != t.left_b and t.selection != t.selection_inactive


def test_nuit_and_jour_have_the_same_token_names():
    import dataclasses
    assert [f.name for f in dataclasses.fields(tk.NUIT)] == [f.name for f in dataclasses.fields(tk.JOUR)]


def test_auto_follows_macos_scheme_with_clock_fallback(qapp, ctx):
    scheme = ["nuit"]
    tc = ThemeController(ctx.settings, FakeClock(12), qapp, system=lambda: scheme[0])
    assert tc.mode == AUTO and tc.effective == tk.MODE_NUIT          # macOS en sombre, midi : la nuit gagne
    seen = []
    tc.changed.connect(seen.append)
    scheme[0] = "jour"
    tc.refresh()
    assert tc.effective == tk.MODE_JOUR and seen == ["jour"]
    tc.set_mode(NUIT)                                               # manuel : le système est ignoré
    scheme[0] = "jour"
    tc.refresh()
    assert tc.effective == tk.MODE_NUIT
    tc.set_mode(AUTO)
    assert tc.effective == tk.MODE_JOUR
    # système muet (None) : repli sur l'horloge
    tc2 = ThemeController(ctx.settings, FakeClock(23), qapp, system=lambda: None)
    assert tc2.mode == AUTO and tc2.effective == tk.MODE_NUIT
    tc3 = ThemeController(ctx.settings, FakeClock(10), qapp, system=lambda: None)
    assert tc3.effective == tk.MODE_JOUR


@pytest.mark.parametrize("t", [tk.NUIT, tk.JOUR], ids=["nuit", "jour"])
def test_slider_groove_and_progress_have_3_to_1_contrast(t):
    from ui.theme.apply import build_qss
    qss = build_qss(t)
    assert f"QSlider::groove:horizontal {{ height: 4px; background: {t.control_border}" in qss
    assert f"QSlider::sub-page:horizontal {{ background: {t.text2}" in qss
    for bg in (t.bar_a, t.bar_b, t.left_b):
        assert ratio(t.control_border, bg) >= 3.0 and ratio(t.text2, bg) >= 3.0, (t.name, bg)
