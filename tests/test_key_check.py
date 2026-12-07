from __future__ import annotations

from scripts import key_check


def test_key_check_write(key, capsys):
    assert key_check.main([key.url, "--write"]) == 0, capsys.readouterr().out
    assert not [f for f in key.root.rglob("*") if "ZZTEST" in f.name]


def test_key_check_injoignable():
    assert key_check.main(["http://127.0.0.1:1"]) == 2


def test_key_check_usb_busy_persistant(key, monkeypatch):
    # La clé reste occupée par la machine : on réessaie puis on échoue proprement, sans attendre.
    monkeypatch.setattr(key_check.time, "sleep", lambda s: None)
    key.config.fault = "usb_busy"
    assert key_check.main([key.url, "--write"]) == 1
