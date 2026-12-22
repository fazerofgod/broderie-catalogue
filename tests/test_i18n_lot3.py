"""Lot 3 : ui/ racine et onboarding traduits à l'usage (fixture lang_en)."""
from __future__ import annotations

from types import SimpleNamespace

from ui import folder_query, link, notify, printing, startup, style, workshop_sheet
# Imports au chargement (langue fr) : un premier import sous lang_en figerait les constantes de module en anglais.
from ui.actions import describe_report


def test_describe_report_en(lang_en):
    rep = SimpleNamespace(ok=2, failed=1, results=[], cancelled=True)
    assert describe_report(rep) == "2 files copied, 1 failure, copy cancelled."


def test_count_text_en(lang_en):
    assert folder_query.count_text(1, 2) == "1 design · 2 folders"


def test_startup_checks_en(lang_en):
    snap = startup.Snapshot(folders=(), missing=(), patterns=0)
    labels = {c.id: (c.label, c.detail) for c in startup.run_checks(snap)}
    assert labels["folders"] == ("Source folders", "No active folder")
    assert labels["catalog"] == ("Catalog", "To analyse")


def test_space_text_en_and_short(lang_en):
    st = link.LinkState(kind=link.READY, label=link.tr("Connectée"), free=58 * 1024 * 1024)
    assert st.summary == "Connected · 58 MB free" and st.short == "Connected · 58 MB"


def test_space_text_short_fr():
    st = link.LinkState(kind=link.READY, label="Connectée", free=58 * 1024 * 1024)
    assert st.short == "Connectée · 58 Mo"


def test_nbsp_en_leaves_spaces(lang_en):
    assert style.nbsp("Name : « x » ?") == "Name : « x » ?"


def test_nbsp_fr_unchanged():
    assert style.nbsp("Nom : x") == "Nom : x"


def test_workshop_hoop_text_en(lang_en):
    assert workshop_sheet.hoop_text(None, None)[0] == "Unknown dimensions"


def test_printing_points_en(lang_en):
    assert printing.points_text(SimpleNamespace(stitch_count=12345)) == "12,345 stitches"


def test_notify_new_patterns_title_en(lang_en, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "notify", lambda *a, **k: sent.append(a))
    bridge = notify.NotifyBridge.__new__(notify.NotifyBridge)
    notify.NotifyBridge._new_patterns(bridge, 3)
    assert sent[0][:2] == ("New Designs", "3 new designs added to the catalog.")
