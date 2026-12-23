"""Envoi par e-mail (messagerie des réglages), AirDrop et Messages directs."""
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from PySide6.QtWidgets import QMenu

from core import mail_share as M
from tests.test_share import FakeRunner, card, corpus, qapp  # noqa: F401  (fixtures)
from ui import share


class Settings(dict):
    def set(self, k, v):
        self[k] = v


def ctx_with(corpus, app=None):  # noqa: F811
    st = Settings({M.KEY_MAIL_APP: app} if app else {})
    return SimpleNamespace(db=corpus.ctx.db, runner=FakeRunner(), settings=st)


def test_mail_app_defaults_to_apple_mail():
    assert M.mail_app(None) == M.mail_app(Settings()) == M.mail_app(Settings({M.KEY_MAIL_APP: "pigeon"})) == M.MAIL
    assert M.mail_app(Settings({M.KEY_MAIL_APP: M.GMAIL})) == M.GMAIL


def test_subject_body_and_webmail_links():
    assert M.subject("Rose", 1) == "Motif de broderie : Rose" and M.subject("", 3) == "3 motifs de broderie"
    text = M.body("Rose", 1, [".exp", ".INF", ".bmp", ".exp"])
    assert "le motif « Rose »" in text and "(EXP, INF, BMP)" in text
    g = urlsplit(M.webmail_url(M.GMAIL, "Objet é", "Texte\nlà"))
    assert g.netloc == "mail.google.com" and parse_qs(g.query) == {"view": ["cm"], "fs": ["1"], "su": ["Objet é"], "body": ["Texte\nlà"]}
    o = urlsplit(M.webmail_url(M.OUTLOOK, "S", "B"))
    assert o.netloc == "outlook.live.com" and parse_qs(o.query) == {"subject": ["S"], "body": ["B"]}


@pytest.fixture
def calls(monkeypatch):
    log = []
    monkeypatch.setattr(share, "perform_service", lambda kind, files, subj="", text="": log.append((kind, [f.name for f in files], subj, text)) or True)
    monkeypatch.setattr(share, "open_in_apple_mail", lambda files: log.append(("open-mail", [f.name for f in files])) or True)
    monkeypatch.setattr(share, "reveal_in_finder", lambda files: log.append(("reveal", [f.name for f in files])))
    monkeypatch.setattr(share.QDesktopServices, "openUrl", lambda url: log.append(("url", url.toString())) or True)
    return log


@pytest.mark.parametrize("app, apple_default, first", [
    (M.MAIL, True, "mail"), (M.MAIL, False, "open-mail"), (M.DEFAULT, False, "mail"), (M.GMAIL, True, "url")])
def test_send_mail_follows_setting(corpus, calls, monkeypatch, app, apple_default, first):  # noqa: F811
    monkeypatch.setattr(share, "default_mail_is_apple_mail", lambda: apple_default)
    msgs = []
    share.ShareController(ctx_with(corpus, app), [card(corpus, "rose")], msgs.append).send_mail()
    assert calls[0][0] == first
    if first == "mail":
        _k, files, subj, text = calls[0]
        assert sorted(files) == ["Rose.bmp", "Rose.exp", "Rose.inf"] and subj == "Motif de broderie : Rose" and "EXP" in text
        assert msgs == ["Nouveau message avec 3 pièces jointes"]
    elif first == "url":
        assert "mail.google.com" in calls[0][1] and calls[1][0] == "reveal" and "navigateur" in msgs[0]
    else:
        assert sorted(calls[0][1]) == ["Rose.bmp", "Rose.exp", "Rose.inf"]


def test_send_mail_failure_message(corpus, monkeypatch):  # noqa: F811
    monkeypatch.setattr(share, "default_mail_is_apple_mail", lambda: False)
    monkeypatch.setattr(share, "open_in_apple_mail", lambda files: False)
    msgs = []
    share.ShareController(ctx_with(corpus), [card(corpus, "rose")], msgs.append).send_mail()
    assert msgs == ["La messagerie n'a pas pu être ouverte."]


def test_airdrop_direct(corpus, calls):  # noqa: F811
    share.ShareController(ctx_with(corpus), [card(corpus, "rose")]).send_service("airdrop")
    assert calls[0][0] == "airdrop" and len(calls[0][1]) == 3


_KEEP = []


def test_quick_entries_in_parent_menu(corpus, monkeypatch):  # noqa: F811
    monkeypatch.setattr(share, "service_available", lambda kind: True)
    parent = QMenu()
    _KEEP.append(parent)
    more = share.build_share_menu(parent, ctx_with(corpus), [card(corpus, "rose")], title="Autres partages", quick=True)
    assert [a.text() for a in parent.actions()] == ["Envoyer par e-mail", "AirDrop…", "Autres partages"]
    assert all(a.isEnabled() for a in parent.actions())
    assert [a.text() for a in more.actions()][:2] == ["Messages…", "Partager…"]
    holder = QMenu()
    _KEEP.append(holder)
    plain = share.build_share_menu(holder, ctx_with(corpus), [card(corpus, "rose")])
    assert [a.text() for a in plain.actions()][:3] == ["Envoyer par e-mail", "Messages…", "Partager…"]


def test_airdrop_disabled_without_macos_services(corpus, monkeypatch):  # noqa: F811
    monkeypatch.setattr(share, "service_available", lambda kind: False)
    parent = QMenu()
    _KEEP.append(parent)
    share.build_share_menu(parent, ctx_with(corpus), [card(corpus, "rose")], quick=True)
    a = {x.text(): x for x in parent.actions()}
    assert a["Envoyer par e-mail"].isEnabled() and not a["AirDrop…"].isEnabled()
    assert a["AirDrop…"].toolTip() == "Partage macOS indisponible"


def test_settings_choice_is_saved(corpus):  # noqa: F811
    from ui.widgets.settings.general import ShareOptions
    ctx = ctx_with(corpus, M.OUTLOOK)
    w = ShareOptions(ctx)
    assert w.mail_box.currentData() == M.OUTLOOK and w.mail_box.count() == 4
    w.mail_box.setCurrentIndex(w.mail_box.findData(M.GMAIL))
    assert ctx.settings[M.KEY_MAIL_APP] == M.GMAIL
    w.reset()
    assert ctx.settings[M.KEY_MAIL_APP] == M.MAIL
