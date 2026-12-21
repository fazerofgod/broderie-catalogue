import subprocess

import pytest

from core import keychain


class Run:
    def __init__(self, out="", code=0):
        self.calls, self.out, self.code = [], out, code

    def __call__(self, args, **kw):
        self.calls.append((args, kw))
        return subprocess.CompletedProcess(args, self.code, self.out, "")


@pytest.fixture
def run(monkeypatch):
    r = Run()
    monkeypatch.setattr(keychain.sys, "platform", "darwin")
    monkeypatch.setattr(keychain.subprocess, "run", r)
    return r


def test_get(run):
    run.out = "sekret\n"
    assert keychain.get_secret("acc") == "sekret"
    args, kw = run.calls[0]
    assert args == ["security", "find-generic-password", "-s", "BroderieCatalogue", "-a", "acc", "-w"] and kw["timeout"]


def test_get_echec_ou_absent(run):
    run.code = 44
    assert keychain.get_secret("acc") is None


def test_set_valeur_hors_argv(run):
    keychain.set_secret("acc", 'a"b\\c')
    args, kw = run.calls[0]
    assert args == ["security", "-i"]                                     # la valeur n'est pas dans la ligne de commande
    assert kw["input"] == 'add-generic-password -U -s BroderieCatalogue -a acc -w "a\\"b\\\\c"\n'


def test_set_refuse_saut_de_ligne_ou_vide(run):
    keychain.set_secret("acc", "a\nb")
    keychain.set_secret("acc", "")
    assert run.calls == []


def test_delete(run):
    keychain.delete_secret("acc")
    assert run.calls[0][0] == ["security", "delete-generic-password", "-s", "BroderieCatalogue", "-a", "acc"]


def test_non_darwin_et_erreur(monkeypatch):
    monkeypatch.setattr(keychain.subprocess, "run", lambda *a, **k: pytest.fail("sous-processus"))
    monkeypatch.setattr(keychain.sys, "platform", "linux")
    assert keychain.get_secret("a") is None
    keychain.set_secret("a", "v")
    keychain.delete_secret("a")
    monkeypatch.setattr(keychain.sys, "platform", "darwin")
    monkeypatch.setattr(keychain.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("security", 1)))
    assert keychain.get_secret("a") is None


def test_valeur_jamais_journalisee(run, caplog):
    keychain.set_secret("acc", "TOPSECRET")
    run.out = "TOPSECRET"
    keychain.get_secret("acc")
    assert "TOPSECRET" not in caplog.text
