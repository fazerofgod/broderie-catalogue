"""Thèmes Atelier de jour / feutré : mode manuel, apparence système, persistance, contrastes, QSS centralisé."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from ui import style
from ui.theme import tokens as tk
from ui.theme.controller import AUTO, JOUR, KEY_THEME, NUIT, ThemeController


def test_default_is_day_and_unknown_value_falls_back_to_day(qapp, ctx):
    tc = ThemeController(ctx.settings, qapp)
    assert tc.mode == JOUR and tc.effective == tk.MODE_JOUR and tc.status_text() == "Atelier de jour"
    ctx.settings.set(KEY_THEME, "n'importe quoi")
    assert ThemeController(ctx.settings, qapp).mode == JOUR


def test_manual_mode_persists_and_status_text(qapp, ctx):
    tc = ThemeController(ctx.settings, qapp)
    tc.set_mode(NUIT)
    assert tc.effective == tk.MODE_NUIT and tc.status_text() == "Atelier feutré"
    assert ctx.settings.get(KEY_THEME) == NUIT
    assert ThemeController(ctx.settings, qapp).effective == tk.MODE_NUIT          # « redémarrage »
    tc.set_mode(AUTO)
    assert tc.status_text() == "Système (Atelier de jour)"          # apparence inconnue (offscreen) : jour


def test_recheck_on_activation(qapp, ctx):
    scheme = ["jour"]
    ctx.settings.set(KEY_THEME, AUTO)
    tc = ThemeController(ctx.settings, qapp, system=lambda: scheme[0])
    scheme[0] = "nuit"
    tc._app_state(Qt.ApplicationState.ApplicationInactive)
    assert tc.effective == tk.MODE_JOUR
    tc._app_state(Qt.ApplicationState.ApplicationActive)
    assert tc.effective == tk.MODE_NUIT and tc.status_text() == "Système (Atelier feutré)"


def test_apply_sets_palette_color_scheme_and_global_qss(qapp, ctx):
    ctx.settings.set(KEY_THEME, NUIT)
    tc = ThemeController(ctx.settings, qapp)
    assert qapp.palette().color(qapp.palette().ColorRole.Window) == QColor(tk.NUIT.left_b)
    assert qapp.styleHints().colorScheme() in (Qt.ColorScheme.Dark, Qt.ColorScheme.Unknown)  # offscreen : inconnu
    assert "MainToolbar" not in qapp.styleSheet()
    tc.set_mode(JOUR)
    assert qapp.palette().color(qapp.palette().ColorRole.Window) == QColor(tk.JOUR.left_b)
    assert qapp.styleHints().colorScheme() in (Qt.ColorScheme.Light, Qt.ColorScheme.Unknown)


def _c(h: str) -> QColor:
    return QColor(h)


@pytest.mark.parametrize("t", [tk.NUIT, tk.JOUR], ids=["nuit", "jour"])
def test_contrast_text_and_controls(t):
    surfaces = [t.bar_a, t.bar_b, t.left_a, t.left_b, t.right_a, t.right_b, t.field, t.hover]
    for bg in surfaces:
        assert style.contrast_ratio(_c(t.disabled), _c(bg)) >= 3.0, (t.name, "disabled", bg)
        for fg in (t.text, t.text2, t.accent, t.danger, t.success, t.warning):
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


@pytest.mark.parametrize("t", [tk.NUIT, tk.JOUR], ids=["nuit", "jour"])
def test_contrast_of_new_tokens(t):
    assert ratio(t.origin_text, t.origin_badge) >= 4.5
    assert ratio(t.badge_text, t.badge) >= 4.5
    assert ratio(t.text2, t.hover) >= 4.5
    assert ratio(t.accent, t.soft) >= 4.5
    assert ratio(t.danger, t.danger_soft) >= 4.5 and ratio(t.warning, t.warning_soft) >= 4.5
    assert ratio(t.success, t.success_soft) >= 4.5
    assert ratio(t.control_border, t.input_bg) >= 3.0
    assert ratio(t.text, t.surface_raised) >= 4.5 and ratio(t.text2, t.surface_raised) >= 4.5
    assert ratio(t.handle, t.control_border) >= 3.0      # poignée sur piste OFF
    assert t.thumb_bg == t.paper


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


def test_tile_focus_ring_stands_out_from_the_grid_background():
    for t in (tk.NUIT, tk.JOUR):
        assert ratio(t.focus, t.left_b) >= 3, t.name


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
    assert lum(t.paper) > 0.85
    assert t.hover != t.left_b and t.selection != t.selection_inactive


def test_nuit_and_jour_have_the_same_token_names():
    import dataclasses
    assert [f.name for f in dataclasses.fields(tk.NUIT)] == [f.name for f in dataclasses.fields(tk.JOUR)]


def test_auto_follows_macos_scheme_and_falls_back_to_day(qapp, ctx):
    scheme = ["nuit"]
    ctx.settings.set(KEY_THEME, AUTO)
    tc = ThemeController(ctx.settings, qapp, system=lambda: scheme[0])
    assert tc.mode == AUTO and tc.effective == tk.MODE_NUIT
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
    tc2 = ThemeController(ctx.settings, qapp, system=lambda: None)   # apparence inconnue : jour
    assert tc2.mode == AUTO and tc2.effective == tk.MODE_JOUR


@pytest.mark.parametrize("t", [tk.NUIT, tk.JOUR], ids=["nuit", "jour"])
def test_slider_groove_and_progress_have_3_to_1_contrast(t):
    from ui.theme.apply import build_qss
    qss = build_qss(t)
    assert f"QSlider::groove:horizontal {{ height: 4px; background: {t.control_border}" in qss
    assert f"QSlider::sub-page:horizontal {{ background: {t.text2}" in qss
    for bg in (t.bar_a, t.bar_b, t.left_b):
        assert ratio(t.control_border, bg) >= 3.0 and ratio(t.text2, bg) >= 3.0, (t.name, bg)


def test_no_blue_focus_border_on_items_and_active_bar(qapp, ctx):
    ThemeController(ctx.settings, qapp)
    qss = qapp.styleSheet()
    assert "::item:focus" not in qss
    assert 'QLabel[block="true"]' in qss


@pytest.mark.parametrize("t", [tk.JOUR, tk.NUIT])
def test_slider_handle_is_round_and_not_clipped(t):
    from ui.theme.apply import build_qss
    qss = build_qss(t)
    assert "QSlider:horizontal { min-height: 20px; }" in qss
    assert "width: 12px;\n    height: 12px; margin: -6px 0; border-radius: 8px;" in qss     # (12 + 2*2) / 2 = 8 : ronde


# --- infobulle maison, listes déroulantes, micro-animations (polish) --------------------------------
@pytest.fixture
def fx(qapp):
    from ui import anim
    from ui.widgets import micro_fx, tooltip
    tooltip.install(qapp)
    micro_fx.install(qapp)
    yield tooltip._filter
    tooltip.uninstall()
    micro_fx.uninstall()
    anim.set_enabled(None)


def _themed(qapp, tokens):
    from ui.theme.apply import apply_theme
    apply_theme(qapp, tokens)


@pytest.mark.parametrize("tokens", [tk.JOUR, tk.NUIT])
def test_tooltip_palette_contrast(qapp, tokens):
    _themed(qapp, tokens)
    pal = qapp.palette()
    bg, fg = pal.color(QPalette.ColorRole.ToolTipBase), pal.color(QPalette.ColorRole.ToolTipText)
    assert style.contrast_ratio(fg, bg) >= 4.5


def test_tooltip_bubble_below_centered_and_flips(qtbot, qapp, fx):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QPushButton, QWidget
    _themed(qapp, tk.JOUR)
    host = QWidget()
    qtbot.addWidget(host)
    b = QPushButton("Action", host)
    b.setGeometry(200, 20, 80, 28)
    host.resize(500, 120)
    host.show()
    fx.show_text(QPoint(0, 0), "Une infobulle <b>riche</b>", b)
    bub = fx.bubble
    assert bub.isVisible() and bub.windowOpacity() == 1.0           # animations coupées hors écran réel
    anchor = QRect_global(b)
    body_top = bub.y() + 8                                          # marge d'ombre (SHADOW_PX)
    assert body_top - anchor.bottom() in range(5, 9)                # ~6 px sous l'élément
    body_w, _h = bub.body_size()
    assert abs((bub.x() + 8 + body_w // 2) - anchor.center().x()) <= 1
    fx.hide()
    assert not bub.isVisible()
    area = QGuiApplication.primaryScreen().availableGeometry()      # plus de place en bas : au-dessus
    host.move(100, area.bottom() - 60)
    fx.show_text(QPoint(0, 0), "Au-dessus", b)
    assert bub.y() + 8 + bub.body_size()[1] <= QRect_global(b).top()
    fx.hide()


def QRect_global(w):
    from PySide6.QtCore import QRect
    return QRect(w.mapToGlobal(w.rect().topLeft()), w.size())


def test_tooltip_width_capped_and_text_kept(qtbot, qapp, fx):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QPushButton
    b = QPushButton("x")
    qtbot.addWidget(b)
    b.setToolTip("mot " * 200)
    b.show()
    fx.show_text(QPoint(0, 0), b.toolTip(), b)
    assert fx.bubble.body_size()[0] <= 320 and fx.bubble.body_size()[1] > 40     # retour à la ligne
    assert b.toolTip() == "mot " * 200                                # chaîne inchangée (VoiceOver)
    fx.hide()


def test_tooltip_resolves_widget_parent_and_view_item(qtbot, qapp, fx):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QWidget
    host = QWidget()
    qtbot.addWidget(host)
    host.setToolTip("parent")
    child = QLabel("enfant", host)
    lst = QListWidget(host)
    lst.move(0, 40)
    it = QListWidgetItem("a", lst)
    it.setToolTip("item tip")
    host.resize(300, 200)
    host.show()
    text, w, _r = fx._resolve(child, QPoint(2, 2))
    assert text == "parent" and w is host                            # remonte au parent comme Qt
    vis = lst.visualRect(lst.indexFromItem(it))
    text, w, rect = fx._resolve(lst.viewport(), vis.center())
    assert text == "item tip" and w is lst.viewport() and rect == vis  # ancré sur l'item (visualRect)


def test_tooltip_show_text_falls_back_without_filter(qapp):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QToolTip, QWidget
    from ui.widgets import tooltip
    assert not tooltip.installed()
    w = QWidget()
    w.show()
    tooltip.show_text(QPoint(10, 10), "natif", w)
    assert QToolTip.text() == "natif"
    tooltip.hide_text()


def test_style_opens_combo_popup_downwards(qtbot, qapp, fx):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QComboBox, QStyle, QWidget
    _themed(qapp, tk.JOUR)
    host = QWidget()
    qtbot.addWidget(host)
    cb = QComboBox(host)
    assert cb.style().styleHint(QStyle.StyleHint.SH_ComboBox_Popup, None, cb) == 0     # via le QSS combobox-popup: 0
    cb.addItems(["a", "b", "c"])
    cb.move(20, 20)
    host.resize(300, 200)
    host.show()
    cb.setCurrentIndex(2)                                           # élément courant en bas : popup pas recentré dessus
    cb.showPopup()
    container = cb.view().window()
    assert container.y() >= cb.mapToGlobal(QPoint(0, cb.height())).y() - 2
    cb.hidePopup()


def test_anim_helpers_apply_final_state_when_disabled(qtbot, qapp):
    from PySide6.QtWidgets import QLabel
    from ui import anim
    anim.set_enabled(False)
    try:
        lab = QLabel("1")
        qtbot.addWidget(lab)
        lab.show()
        anim.pulse(lab)
        assert lab.graphicsEffect() is None                         # aucune trace d'effet
        called = []
        anim.fade_out(lab, on_done=lambda: called.append(1))
        assert called == [1] and lab.graphicsEffect() is None
        seen = []
        anim.press(lab, seen.append, True)
        assert seen == [1.0]
        anim.press(lab, seen.append, False)
        assert seen[-1] == 0.0
    finally:
        anim.set_enabled(None)


def test_anim_helpers_clean_up_effects_when_enabled(qtbot, qapp):
    from PySide6.QtWidgets import QLabel
    from ui import anim
    anim.set_enabled(True)
    try:
        lab = QLabel("1")
        qtbot.addWidget(lab)
        lab.show()
        anim.pulse(lab)
        assert lab.graphicsEffect() is not None
        qtbot.waitUntil(lambda: lab.graphicsEffect() is None, timeout=2000)
        done = []
        anim.fade_out(lab, anim.QUICK, lambda: done.append(1))
        qtbot.waitUntil(lambda: bool(done), timeout=2000)
        assert lab.graphicsEffect() is None
    finally:
        anim.set_enabled(None)


def test_button_veil_follows_hover_and_press(qtbot, qapp, fx):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QPushButton
    from ui.widgets.micro_fx import _Veil
    _themed(qapp, tk.JOUR)
    b = QPushButton("Ok")
    qtbot.addWidget(b)
    b.show()
    QApplication.sendEvent(b, QEvent(QEvent.Type.Enter))
    v = b.findChild(_Veil)
    assert v is not None and v.hover == 1.0                         # état final immédiat sans animation
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QPointF
    qtbot.mousePress(b, Qt.MouseButton.LeftButton)
    assert v.press == 1.0
    qtbot.mouseRelease(b, Qt.MouseButton.LeftButton)
    assert v.press == 0.0
    QApplication.sendEvent(b, QEvent(QEvent.Type.Leave))
    assert v.hover == 0.0
    b.setProperty("split", "main")                                  # boutons composites : pas de voile
    from ui.widgets.micro_fx import _eligible
    assert not _eligible(b)


def test_a11y_announce_is_harmless_offscreen_and_toast_calls_it(qtbot, monkeypatch):
    from ui import a11y, anim
    from PySide6.QtWidgets import QWidget
    from ui.widgets.toast import Toast
    a11y.announce("bonjour")                                   # ne lève rien hors macOS réel
    anim.refresh_async()                                       # garde offscreen : ne lance rien
    host = QWidget()
    qtbot.addWidget(host)
    got = []
    monkeypatch.setattr(a11y, "announce", got.append)
    Toast(host).say("Envoyé")
    assert got == ["Envoyé"]


def test_nbsp_french_typography():
    n, f = " ", " "
    assert style.nbsp("Attention : erreur") == f"Attention{n}: erreur"
    assert style.nbsp("Vraiment ?") == f"Vraiment{f}?"
    assert style.nbsp("Fini ! Oui ; non") == f"Fini{f}! Oui{f}; non"
    assert style.nbsp("130 × 180 mm") == f"130 × 180{n}mm"
    assert style.nbsp("64 Mo, 12 %, 5 pts, 3 Ko/s") == f"64{n}Mo, 12{n}%, 5{n}pts, 3{n}Ko/s"
    assert style.nbsp("« Rose »") == f"«{n}Rose{n}»"
    assert style.nbsp("12 motifs, 3 mmx") == "12 motifs, 3 mmx"            # « mmx » n'est pas une unité
    done = f"Déjà{n}: 64{n}Mo{f}?"
    assert style.nbsp(done) == done and style.nbsp("12:30 ok") == "12:30 ok"


@pytest.mark.parametrize("t", [tk.NUIT, tk.JOUR], ids=["nuit", "jour"])
def test_dark_paper_keeps_pictograms_readable(t):
    assert ratio(tk.ON_COLOR, t.paper_dark) >= 4.5            # texte de remplacement / pictos
    assert ratio(tk.NUIT.warning, t.paper_dark) >= 4.5 and ratio(tk.NUIT.heart, t.paper_dark) >= 3
    assert ratio(tk.NUIT.success, t.paper_dark) >= 3 and ratio(tk.NUIT.danger, t.paper_dark) >= 3


@pytest.mark.parametrize("t", [tk.JOUR, tk.NUIT], ids=["jour", "nuit"])
def test_secondary_label_effective_color_is_readable(qtbot, qapp, t):
    from ui.theme.apply import apply_theme
    apply_theme(qapp, t)
    lab = style.secondary_label("Aide")
    qtbot.addWidget(lab)
    lab.show()
    fg = lab.palette().color(lab.foregroundRole())
    assert fg.alpha() == 255                                 # PlaceholderText serait rendu à ~50 % d'alpha
    assert style.contrast_ratio(style.composite(fg, _c(t.left_b)), _c(t.left_b)) >= 4.5


def test_illustration_pixmap_recolors_and_keeps_ratio(qapp, tmp_path, monkeypatch):
    from ui.theme import illustrations
    (tmp_path / "assets" / "illustrations").mkdir(parents=True)
    (tmp_path / "assets" / "illustrations" / "carre.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10" width="20" height="10">'
        '<rect width="20" height="10" fill="currentColor"/></svg>')
    monkeypatch.setattr(illustrations, "resource_path", lambda *p: tmp_path.joinpath(*p))
    px = illustrations.pixmap("carre", 40, color="#ff0000", dpr=1.0)
    assert (px.width(), px.height()) == (40, 20)
    assert px.toImage().pixelColor(20, 10) == QColor("#ff0000")
    assert illustrations.pixmap("absent", 40).isNull()


def test_logo_mark_pixmap_loads(qapp):
    from ui.theme.illustrations import BRANDING, pixmap
    px = pixmap("logo-mark", 64, color="#123456", folder=BRANDING, dpr=1.0)
    assert not px.isNull() and px.width() == 64
    from ui.theme.illustrations import logo
    img = logo(64, tk.JOUR, dpr=1.0).toImage()
    c = img.pixelColor(32, 20)                                        # aiguille centrale : dégradé de marque
    assert c.alpha() == 255 and c.hsvSaturation() > 100
    assert logo(64, tk.NUIT, dpr=1.0).toImage().pixelColor(32, 20) == c   # même logo quel que soit le thème


def test_splash_builds_and_finishes(qapp, qtbot):
    from ui import splash
    s = splash.create(tk.JOUR)
    s.show()
    assert not s.pixmap().isNull()
    splash.finish(s)                                   # hors écran : animations coupées, fermeture immédiate
    assert not s.isVisible()


def test_splash_shows_version(qapp, monkeypatch):
    from ui import splash
    img = lambda v: splash.create(tk.JOUR, v).pixmap().toImage()          # noqa: E731
    bottom = lambda i: i.copy(0, round(234 * i.devicePixelRatio()), i.width(), round(18 * i.devicePixelRatio()))   # noqa: E731
    assert bottom(img("1.2.3")) != bottom(img("9.8.7"))                   # le numéro est dessiné sous la barre
    monkeypatch.setattr(splash, "current_version", lambda: "1.2.3")
    assert bottom(img(None)) == bottom(img("1.2.3"))                       # par défaut : la version en cours
