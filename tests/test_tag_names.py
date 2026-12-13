"""Noms de tags/familles : stockés en français, affichés dans la langue de l'interface."""
import json

import pytest

from core import autotags, tag_names
from core.repos.tag_families import TagFamilyRepo
from core.tag_names import canonical_name, display_name
from core.textutil import fold_text
from ui import dialogs
from ui.state import CatalogueState
from ui.widgets.classify_panel import FAMILY_FALLBACK, HIGH_LEVEL, STYLE_FAMILY
from ui.widgets.tags_panel import TagsPanel


def _labels():
    return json.loads(autotags.labels_path().read_text(encoding="utf-8"))["labels"]


def test_every_label_has_an_english_name():
    assert all(lab.get("en", "").strip() for lab in _labels())


def test_house_families_and_high_level_tags_are_translated(ctx, lang_en):
    fr_en = tag_names._tables()[0]
    house = {v[1] for v in autotags._HOUSE.values()}
    fams = {f.name for f in TagFamilyRepo(ctx.db).list()}
    for name in house | fams | set(HIGH_LEVEL) | {STYLE_FAMILY, FAMILY_FALLBACK}:
        assert fold_text(name) in fr_en, name


def test_display_name_follows_ui_language(lang_en):
    assert display_name("Lapin") == "Rabbit" and display_name("Animaux") == "Animals"
    assert display_name("Mon tag") == "Mon tag" and display_name("Lapin blanc") == "Lapin blanc"
    assert display_name("lapin") == "Rabbit"


def test_display_name_unchanged_in_french():
    assert display_name("Lapin") == "Lapin" and display_name("Animaux") == "Animaux"


def test_canonical_name_only_in_english_ui():
    assert canonical_name("Face") == "Face" and canonical_name("rabbit") == "rabbit"     # « Face » est aussi français


def test_canonical_name_no_collision(lang_en):
    assert canonical_name("rabbit") == "Lapin" and canonical_name("  RABBIT ".strip()) == "Lapin"
    assert canonical_name("Rabbit") == "Lapin" and canonical_name("santa claus") == "Père Noël"
    assert canonical_name("Mon tag") == "Mon tag" and canonical_name("Lapin") == "Lapin"
    seen: dict[str, set[str]] = {}
    for lab in _labels():
        seen.setdefault(fold_text(lab["en"]), set()).add(autotags._FR_OVERRIDE.get(lab["key"], lab["fr"]))
    assert all(len(v) == 1 for v in seen.values()), {k: v for k, v in seen.items() if len(v) > 1}
    assert all(canonical_name(lab["en"]) == autotags._FR_OVERRIDE.get(lab["key"], lab["fr"]) for lab in _labels())


def test_search_matches_english_label():
    autotags._vocab.cache_clear()
    autotags._search_index.cache_clear()
    forms = autotags._search_index()[1]["christmas ornament"]
    assert "christmas bauble" in forms


@pytest.fixture
def panel(qtbot, ctx, monkeypatch):
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)
    monkeypatch.setattr(dialogs, "question", lambda *a, **k: False)
    state = CatalogueState(ctx)
    fam = TagFamilyRepo(ctx.db).by_name("Animaux")
    state.tags.create("Lapin", family_id=fam.id)
    p = TagsPanel(ctx, state)
    qtbot.addWidget(p)
    p.empty_btn.setChecked(True)
    return p


def test_tags_panel_shows_english_and_filters_on_both_names(panel, lang_en):
    panel.refresh()
    texts = [panel.tree.topLevelItem(i).text(0) for i in range(panel.tree.topLevelItemCount())]
    assert any(t.startswith("Animals  (") for t in texts)
    animals = next(panel.tree.topLevelItem(i) for i in range(panel.tree.topLevelItemCount())
                   if panel.tree.topLevelItem(i).text(0).startswith("Animals"))
    assert any(animals.child(i).text(0).startswith("Rabbit") for i in range(animals.childCount()))
    for q in ("rabbit", "lapin"):
        panel.search.setText(q)
        assert not animals.isHidden() and any(not animals.child(i).isHidden() for i in range(animals.childCount()))


def test_typing_english_name_reuses_french_tag(panel, lang_en):
    before = len(panel._state.tags.list())
    tag = panel.create("rabbit")
    assert tag is None                                 # « Lapin » existe : TagExists, dialogue refusé
    assert len(panel._state.tags.list()) == before


def test_rename_with_trailing_space_keeps_french_name(panel, lang_en):
    lapin = next(t for t in panel._state.tags.list() if t.name == "Lapin")
    panel.rename_interactive(lapin.id, "Rabbit ")             # inchangé à l'espace près : rien n'est écrit
    panel.rename_interactive(lapin.id, "Rabbit  ")
    assert panel._state.tags.get(lapin.id).name == "Lapin"


def test_merge_dialog_disambiguates_same_english_name(panel, lang_en, monkeypatch):
    from ui.widgets import tags_panel as tp
    fille = panel._state.tags.create("Fille")
    fillette = panel._state.tags.create("Fillette")
    seen = {}

    def pick(_parent, _title, _label, items, *_a):
        seen["items"] = items
        return next(i for i in items if "Fillette" in i), True

    monkeypatch.setattr(tp.QInputDialog, "getItem", pick)
    assert panel._choose_tag(exclude=set()) == fillette.id
    assert "Girl (Fille)" in seen["items"] and fille.id != fillette.id


def test_tag_editor_english_typing_finds_french_tag_without_create_row(qtbot, lang_en):
    from ui.widgets.tag_editor import TagInput
    ed = TagInput()
    qtbot.addWidget(ed)
    T = type("T", (), {"id": 1, "name": "Lapin", "count": 2, "family_id": None})()
    ed.set_data([T], [], {}, [])
    rows = ed.suggestions("rabbit")
    assert rows == [("Rabbit  (2)", "Lapin", None, "used")]
