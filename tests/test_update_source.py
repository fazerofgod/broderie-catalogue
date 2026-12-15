"""Mise à jour en mode sources (archive ou checkout git) et bouton unique « Mettre à jour »."""
import io
import os
import subprocess
import tarfile

import pytest

from core import update_helper, updater
from core.updater import UpdateInfo

DEAD_PID = 999999


def _info(**kw):
    d = dict(version="9.9.9", tag="v9.9.9", prerelease=False, notes="", html_url="https://github.com/o/r/x")
    d.update(kw)
    return UpdateInfo(**d)


def _archive(path, version="9.9.9", extra=None):
    files = {"main.py": "print('neuf')", "core/neuf.py": "", "packaging/app.conf": f'VERSION="{version}"\n'}
    files.update(extra or {})
    with tarfile.open(path, "w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            ti = tarfile.TarInfo(name if name.startswith("/") or ".." in name else f"BroderieCatalogue-{version}/{name}")
            ti.size = len(data)
            tar.addfile(ti, io.BytesIO(data))
    return path


def _root(tmp_path):
    root = tmp_path / "app"
    for rel, text in {"main.py": "print('ancien')", "core/ancien.py": "", ".venv/garde": "venv",
                      "local.txt": "à moi", "packaging/app.conf": 'VERSION="1.0.0"\n'}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def test_archive_update_replaces_code_and_keeps_local_files(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "failure_file", lambda: tmp_path / "fail.txt")
    root = _root(tmp_path)
    arc = _archive(tmp_path / "src.tar.gz")
    plan = updater.install_source(_info(), arc, root, pid=DEAD_PID, spawn=False)
    assert (root / "main.py").read_text() == "print('ancien')"           # rien ne bouge avant la fermeture
    assert update_helper.run(plan, io.StringIO())
    assert (root / "main.py").read_text() == "print('neuf')" and (root / "core" / "neuf.py").exists()
    assert not (root / "core" / "ancien.py").exists()
    assert (root / ".venv" / "garde").read_text() == "venv" and (root / "local.txt").read_text() == "à moi"
    assert sorted(p.name for p in root.iterdir() if p.name.startswith(".update")) == []
    assert not arc.exists() and not os.path.exists(plan["sdir"]) and not (tmp_path / "fail.txt").exists()


def test_swap_rolls_back_when_a_rename_fails(tmp_path, monkeypatch):
    root = _root(tmp_path)
    staged = tmp_path / "staged"
    for rel in ("core/neuf.py", "main.py"):
        (staged / rel).parent.mkdir(parents=True, exist_ok=True)
        (staged / rel).write_text("neuf")
    real = os.rename

    def flaky(src, dst):
        if str(src).endswith(os.sep + "main.py") and str(src).startswith(str(staged)):
            raise OSError(13, "refusé")
        real(src, dst)

    monkeypatch.setattr(os, "rename", flaky)
    with pytest.raises(OSError):
        update_helper.swap_tree(str(root), str(staged), str(tmp_path / "bak"))
    assert (root / "main.py").read_text() == "print('ancien')" and (root / "core" / "ancien.py").exists()
    assert not (root / "core" / "neuf.py").exists() and not (tmp_path / "bak").exists()


def test_helper_failure_is_reported_once(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "failure_file", lambda: tmp_path / "fail.txt")
    plan = {"mode": "git", "pid": DEAD_PID, "root": str(tmp_path), "ref": "0" * 40, "fail": str(tmp_path / "fail.txt")}
    assert not update_helper.run(plan, io.StringIO())                   # pas un dépôt : git échoue
    assert "git merge" in updater.pop_failure() and updater.pop_failure() is None


@pytest.mark.parametrize("extra,version", [({}, "8.0.0"), ({"../evade.py": "x"}, "9.9.9")])
def test_archive_refused_wrong_version_or_unsafe(tmp_path, extra, version):
    root = _root(tmp_path)
    arc = _archive(tmp_path / "src.tar.gz", version, extra)
    with pytest.raises(updater.UpdateError):
        updater.install_source(_info(), arc, root, pid=DEAD_PID, spawn=False)
    assert not (tmp_path / "evade.py").exists()
    assert [p.name for p in root.iterdir() if p.name.startswith(".update")] == []


def _git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                   capture_output=True)


def test_git_update_fast_forwards_after_exit_and_refuses_local_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "failure_file", lambda: tmp_path / "fail.txt")
    origin, root = tmp_path / "origin", tmp_path / "clone"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    (origin / "main.py").write_text("v1")
    _git(origin, "add", ".")
    _git(origin, "commit", "-qm", "v1")
    _git(tmp_path, "clone", "-q", str(origin), str(root))
    (origin / "main.py").write_text("v2")
    _git(origin, "commit", "-qam", "v2")
    _git(origin, "tag", "v9.9.9")
    (root / "main.py").write_text("modifié")
    with pytest.raises(updater.UpdateError, match="non enregistrées"):
        updater.install_source(_info(), None, root, pid=DEAD_PID, spawn=False)
    _git(root, "checkout", "-q", "main.py")
    plan = updater.install_source(_info(), None, root, pid=DEAD_PID, spawn=False)
    assert (root / "main.py").read_text() == "v1"
    assert update_helper.run(plan, io.StringIO()) and (root / "main.py").read_text() == "v2"


def test_one_click_downloads_then_installs(qtbot, ctx, monkeypatch):
    from ui.update_service import UpdateService
    monkeypatch.setattr(UpdateService, "mode", property(lambda s: "archive"))
    calls = []
    monkeypatch.setattr(updater, "download_source", lambda info, d, p, c: calls.append("download") or "/tmp/s.tar.gz")
    monkeypatch.setattr(updater, "install_source", lambda info, arc, **kw: calls.append(("install", arc)))
    svc = UpdateService(ctx.runner, ctx.settings, current="1.0.0")
    info = _info(source_url="https://github.com/o/r/s.tar.gz", source_sha256="a" * 64)
    assert svc.can_auto(info)
    with qtbot.waitSignal(svc.restart_required, timeout=5000):
        assert svc.update_now(info)
    assert calls == ["download", ("install", "/tmp/s.tar.gz")]
    assert not svc.can_auto(_info(source_url="https://github.com/o/r/s.tar.gz"))       # sans empreinte : non
