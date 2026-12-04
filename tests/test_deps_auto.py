"""Dépendances : inventaire, requirements.txt, installation automatique (source), contrôle (figé)."""
import os
import subprocess
import sys

import pytest

from core import deps
from ui import deps_dialog, startup
from ui.onboarding.wizard import PAGE_DEPS, OnboardingWizard

REQ = """\
# commentaire
PySide6==6.7.3
numpy==2.5.5   # inline
Pillow>=10
pyobjc-framework-Cocoa==13.1 ; sys_platform == "darwin"
fakewin==1.0 ; sys_platform == "win32"
fakearch==2.0 ; platform_machine == "no-such-arch"
-e ./local
"""


def ok(cond):
    return lambda: bool(cond() if callable(cond) else cond)


@pytest.fixture
def req_file(tmp_path):
    p = tmp_path / "requirements.txt"
    p.write_text(REQ, encoding="utf-8")
    return p


@pytest.fixture(autouse=True)
def _guard(monkeypatch):
    monkeypatch.delenv(deps.ENV_GUARD, raising=False)


class FakePopen:
    """Remplace subprocess.Popen : enregistre la commande, rejoue des lignes de journal."""
    calls: list = []
    code = 0

    def __init__(self, cmd, **kw):
        FakePopen.calls.append(list(cmd))
        self.returncode = FakePopen.code
        self.stdout = type("S", (), {"__iter__": lambda s: iter(["Collecting x\n", "Installing y\n"]),
                                     "close": lambda s: None})()

    def wait(self, timeout=None):
        return self.returncode

    def terminate(self):
        pass

    def kill(self):
        pass


@pytest.fixture
def pip(monkeypatch):
    FakePopen.calls = []
    FakePopen.code = 0
    monkeypatch.setattr("core.deps.subprocess.Popen", FakePopen)
    return FakePopen


def plan_of(**kw):
    return deps.Plan(**kw)


# --- inventaire --------------------------------------------------------------------
def test_inventory_required_and_optional(monkeypatch):
    assert [p for p, _ in deps.DEPENDENCIES] == ["PySide6", "pyembroidery", "Pillow", "numpy", "requests"]
    assert [p for p, _ in deps.OPTIONAL_DEPENDENCIES] == ["onnxruntime", "pyobjc-framework-Cocoa"]
    st = {s.package: s for s in deps.check()}
    assert all(st[p].required for p, _ in deps.DEPENDENCIES)
    assert not st["onnxruntime"].required
    monkeypatch.setattr(deps.sys, "platform", "linux")
    assert "pyobjc-framework-Cocoa" not in {s.package for s in deps.check()}      # macOS seulement


def test_model_status_checks_presence_and_readability(tmp_path, monkeypatch):
    from core import vision
    d = tmp_path / "siglip"
    d.mkdir()
    monkeypatch.setattr(vision, "model_dir", lambda: d)
    s = deps.check_model()
    assert not s.installed and not s.required and vision.MODEL_FILE in s.error
    for n in (vision.MODEL_FILE, "labels.npz", "labels.json"):
        (d / n).write_bytes(b"x")
    assert deps.check_model().installed
    os.chmod(d / "labels.json", 0)
    try:
        if os.access(d / "labels.json", os.R_OK):          # exécuté en root : illisible impossible
            pytest.skip("root")
        assert not deps.check_model().installed
    finally:
        os.chmod(d / "labels.json", 0o644)


# --- requirements.txt + versions ----------------------------------------------------
def test_parse_requirements_with_markers(req_file):
    reqs = {r.name: r for r in deps.parse_requirements(req_file)}
    assert set(reqs) == {"PySide6", "numpy", "Pillow", "pyobjc-framework-Cocoa", "fakewin", "fakearch"}
    assert reqs["numpy"].pinned == "2.5.5" and reqs["Pillow"].pinned is None
    assert reqs["pyobjc-framework-Cocoa"].applies is (sys.platform == "darwin")
    assert not reqs["fakewin"].applies and not reqs["fakearch"].applies
    pins = deps.pinned_versions(req_file)
    assert pins == {"pyside6": "6.7.3", "numpy": "2.5.5",
                    **({"pyobjc-framework-cocoa": "13.1"} if sys.platform == "darwin" else {})}


def test_parse_requirements_fallback_without_packaging(req_file, monkeypatch):
    monkeypatch.setattr(deps, "_packaging", lambda: None)
    pins = deps.pinned_versions(req_file)
    assert pins["numpy"] == "2.5.5" and "fakewin" not in pins and "fakearch" not in pins


def test_pinned_specs_never_bare_names(req_file):
    assert deps.pinned_specs(["numpy", "pyside6"], req_file) == ["numpy==2.5.5", "PySide6==6.7.3"]
    assert deps.pinned_specs(["fakewin"], req_file) == ["fakewin"]      # marqueur faux : non épinglé ici


def test_version_mismatch_is_outdated(req_file, monkeypatch):
    real = deps.md.version
    monkeypatch.setattr(deps.md, "version", lambda n: "2.0.0" if n == "numpy" else real(n))
    st = {s.package: s for s in deps.check(requirements=req_file)}
    assert st["numpy"].outdated and st["numpy"].expected == "2.5.5" and st["numpy"].version == "2.0.0"
    assert not st["PySide6"].outdated or st["PySide6"].version != "6.7.3"
    p = deps.plan(req_file)
    assert ("numpy", "2.0.0", "2.5.5") in p.outdated and "numpy" in p.outdated_required
    assert p.needs_install and p.blocks and "numpy" in p.to_install


def test_plan_optional_only_does_not_block():
    p = plan_of(optional_missing=["onnxruntime"])
    assert p.needs_install and not p.blocks
    assert not plan_of(model_missing="absent").needs_install          # pip ne peut pas le corriger


# --- installation : commande ---------------------------------------------------------
def test_install_none_uses_requirements_file(pip, req_file):
    lines = []
    assert deps.install(None, lines.append, requirements=req_file) == 0
    assert pip.calls == [[sys.executable, "-m", "pip", "install", "-r", str(req_file)]]
    assert lines == ["Collecting x", "Installing y"]
    assert deps.install_command()[-1] == str(deps.requirements_path())


def test_install_names_become_pinned_specs(pip, req_file):
    deps.install(["numpy"], requirements=req_file)
    assert pip.calls[0][4:] == ["numpy==2.5.5"]


def test_frozen_install_always_refused(monkeypatch, pip):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with pytest.raises(RuntimeError):
        deps.install(None)
    assert pip.calls == []


# --- service + fenêtre (mode source) -----------------------------------------------------
def test_service_success_proposes_restart(qtbot, ctx, pip):
    assert ctx.deps.auto_enabled
    states = []
    ctx.deps.state_changed.connect(states.append)
    assert ctx.deps.start()
    assert not ctx.deps.start()                                  # une seule installation à la fois
    qtbot.waitUntil(ok(lambda: ctx.deps.restart_needed), timeout=5000)
    assert pip.calls == [deps.install_command()]
    assert "Collecting x" in ctx.deps.lines and "Installation terminée." in ctx.deps.lines
    assert states[0] == "running" and states[-1] == "done"


def test_launch_dialog_installs_then_offers_restart(qtbot, ctx, pip, monkeypatch):
    monkeypatch.setattr(deps, "plan", lambda *a: plan_of(optional_missing=["onnxruntime"]))
    got = []
    deps_dialog.begin(ctx, None, on_dialog=got.append)
    qtbot.waitUntil(ok(lambda: got), timeout=5000)
    dlg = got[0]
    qtbot.addWidget(dlg)
    assert dlg.windowModality().name != "ApplicationModal"        # optionnel : non bloquant
    qtbot.waitUntil(ok(lambda: dlg.restart_btn.isVisibleTo(dlg)), timeout=5000)
    assert "Composants installés" in dlg.title.text() and "Collecting x" in dlg.journal.toPlainText()
    restarted = []
    monkeypatch.setattr(deps, "restart", lambda argv=None: restarted.append(argv))
    dlg.restart_btn.click()
    assert len(restarted) == 1 and os.environ[deps.ENV_GUARD] == "1"
    assert ctx._closed                                            # contexte fermé proprement avant la relance
    monkeypatch.delenv(deps.ENV_GUARD, raising=False)


def test_required_missing_makes_dialog_modal(qtbot, ctx, pip, monkeypatch):
    monkeypatch.setattr(deps, "plan", lambda *a: plan_of(required_missing=["numpy"]))
    got = []
    deps_dialog.begin(ctx, None, on_dialog=got.append)
    qtbot.waitUntil(ok(lambda: got), timeout=5000)
    qtbot.addWidget(got[0])
    assert got[0].windowModality().name == "ApplicationModal"
    qtbot.waitUntil(ok(lambda: ctx.deps.state == "done"), timeout=5000)


def test_launch_failure_shows_message_and_retry(qtbot, ctx, pip, monkeypatch):
    pip.code = 1
    monkeypatch.setattr(deps, "plan", lambda *a: plan_of(optional_missing=["onnxruntime"]))
    got = []
    deps_dialog.begin(ctx, None, on_dialog=got.append)
    qtbot.waitUntil(ok(lambda: got), timeout=5000)
    dlg = got[0]
    qtbot.addWidget(dlg)
    qtbot.waitUntil(ok(lambda: dlg.retry_btn.isVisibleTo(dlg)), timeout=5000)
    assert "échoué" in dlg.title.text() and "-m pip install -r" in dlg.detail.text()
    assert not dlg.restart_btn.isVisibleTo(dlg)
    pip.code = 0
    dlg.retry_btn.click()
    qtbot.waitUntil(ok(lambda: dlg.restart_btn.isVisibleTo(dlg)), timeout=5000)
    assert len(pip.calls) == 2


def test_auto_setting_disabled_means_no_install(qtbot, ctx, pip, monkeypatch):
    ctx.settings.set(deps.KEY_AUTO_INSTALL, False)
    assert not ctx.deps.auto_enabled
    monkeypatch.setattr(deps, "plan", lambda *a: plan_of(required_missing=["numpy"]))
    got = []
    deps_dialog.begin(ctx, None, on_dialog=got.append)
    qtbot.wait(300)
    assert got == [] and pip.calls == []


def test_already_tried_guard_prevents_repeat(qtbot, ctx, pip, monkeypatch):
    monkeypatch.setenv(deps.ENV_GUARD, "1")
    monkeypatch.setattr(deps, "plan", lambda *a: plan_of(required_missing=["numpy"]))
    got = []
    deps_dialog.begin(ctx, None, on_dialog=got.append)
    qtbot.wait(300)
    assert got == [] and pip.calls == []


def test_nothing_to_install_is_silent(qtbot, ctx, pip, monkeypatch):
    monkeypatch.setattr(deps, "plan", lambda *a: plan_of(model_missing="absent"))
    got = []
    deps_dialog.begin(ctx, None, on_dialog=got.append)
    qtbot.wait(300)
    assert got == [] and pip.calls == []


def test_settings_switch_is_global_and_default_on(qtbot, ctx):
    from core import settings
    from ui.widgets.general_settings import GeneralSettings
    assert deps.KEY_AUTO_INSTALL in settings.GLOBAL_KEYS
    g = GeneralSettings(ctx)
    qtbot.addWidget(g)
    assert g.deps_auto_switch.isChecked()
    g.deps_auto_switch.setChecked(False)
    assert ctx.settings.get(deps.KEY_AUTO_INSTALL) is False


# --- main.py : avant Qt ----------------------------------------------------------------
@pytest.fixture
def msgs(monkeypatch):
    out = {"alerts": [], "notes": [], "restarts": []}
    monkeypatch.setattr(deps, "alert", out["alerts"].append)
    monkeypatch.setattr(deps, "notify", out["notes"].append)
    monkeypatch.setattr(deps, "restart", lambda argv=None: out["restarts"].append(1))
    return out


def test_preflight_noop_when_everything_is_importable(msgs, pip):
    assert deps.preflight() is None and pip.calls == [] and msgs["alerts"] == []


def test_preflight_installs_then_restarts_once(msgs, pip, monkeypatch):
    monkeypatch.setattr(deps, "_import_available", lambda m: m != "PySide6")
    assert deps.preflight() == 0
    assert pip.calls == [deps.install_command()]
    assert msgs["restarts"] == [1] and os.environ[deps.ENV_GUARD] == "1"
    assert msgs["notes"][0].startswith("Installation des composants")


def test_preflight_loop_guard(msgs, pip, monkeypatch):
    monkeypatch.setattr(deps, "_import_available", lambda m: m != "PySide6")
    monkeypatch.setenv(deps.ENV_GUARD, "1")
    assert deps.preflight() == 1
    assert pip.calls == [] and msgs["restarts"] == [] and "-m pip install -r" in msgs["alerts"][0]


def test_preflight_failure_shows_manual_command(msgs, pip, monkeypatch):
    monkeypatch.setattr(deps, "_import_available", lambda m: m != "PySide6")
    pip.code = 1
    assert deps.preflight() == 1
    assert msgs["restarts"] == [] and deps.manual_command() in msgs["alerts"][0]


def test_notify_uses_osascript_without_console(monkeypatch):
    seen = []
    monkeypatch.setattr(deps, "has_console", lambda: False)
    monkeypatch.setattr(deps, "_osascript", seen.append)
    deps.notify("Installation des composants…")
    assert "display notification" in seen[0] and "Installation des composants" in seen[0]
    seen.clear()
    monkeypatch.setattr(deps, "has_console", lambda: True)
    deps.notify("x")
    assert seen == []


def test_main_calls_preflight_first(monkeypatch):
    import main
    monkeypatch.setattr(deps, "preflight", lambda: 7)
    assert main.main(["main.py"]) == 7


# --- mode figé ------------------------------------------------------------------------------
@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)


def fake_check(missing_required=(), missing_optional=()):
    def check(*a, **k):
        out = [deps.DepStatus(p, m, p not in missing_required, None, "absent" if p in missing_required else None)
               for p, m in deps.DEPENDENCIES]
        out += [deps.DepStatus(p, m, p not in missing_optional, None, None, False)
                for p, m in deps.OPTIONAL_DEPENDENCIES]
        return out
    return check


def test_frozen_required_missing_alerts_without_crash(frozen, msgs, pip, monkeypatch):
    monkeypatch.setattr(deps, "check", fake_check(missing_required=["numpy"]))
    assert deps.preflight() == 1
    assert "incomplète ou endommagée" in msgs["alerts"][0] and "numpy" in msgs["alerts"][0]
    assert pip.calls == [] and msgs["restarts"] == []


def test_frozen_optional_missing_is_only_a_note(frozen, msgs, pip, monkeypatch):
    monkeypatch.setattr(deps, "check", fake_check(missing_optional=["onnxruntime"]))
    monkeypatch.setattr(deps, "check_model", lambda: deps.DepStatus("m", "m", True, None, None, False))
    monkeypatch.setattr(deps, "macos_problem", lambda: None)
    assert deps.preflight() is None and msgs["alerts"] == []
    required, notes = deps.frozen_problems()
    assert required == [] and any("Reconnaissance visuelle indisponible" in n for n in notes)
    snap = startup.Snapshot(folders=("/x",), patterns=1, notes=tuple(notes), frozen=True)
    checks = startup.run_checks(snap)
    row = next(c for c in checks if c.id == "optional")
    assert row.kind == "info" and not row.blocking and "composant absent de cette version" in row.detail


def test_frozen_startup_check_blocks_with_clear_message():
    snap = startup.Snapshot(folders=("/x",), missing=("numpy (absent)",), frozen=True)
    c = next(c for c in startup.run_checks(snap) if c.id == "deps")
    assert not c.ok and c.blocking and "reconstruisez-la ou réinstallez-la" in c.detail


def test_frozen_never_installs_anywhere(frozen, qtbot, ctx, pip, monkeypatch):
    monkeypatch.setattr(deps, "plan", lambda *a: plan_of(required_missing=["numpy"]))
    assert not ctx.deps.auto_enabled and not ctx.deps.start()
    got = []
    deps_dialog.begin(ctx, None, on_dialog=got.append)
    qtbot.wait(300)
    assert got == [] and pip.calls == []


def test_frozen_macos_below_bundle_minimum(frozen, msgs, monkeypatch):
    monkeypatch.setattr(deps, "check", fake_check())
    monkeypatch.setattr(deps, "check_model", lambda: deps.DepStatus("m", "m", True, None, None, False))
    monkeypatch.setattr(deps, "bundle_min_macos", lambda: "11.0")
    monkeypatch.setattr(deps.platform, "mac_ver", lambda: ("10.15.7", ("", "", ""), ""))
    assert deps.preflight() == 1 and "macOS 11.0" in msgs["alerts"][0] and "10.15.7" in msgs["alerts"][0]
    monkeypatch.setattr(deps.platform, "mac_ver", lambda: ("11.7.10", ("", "", ""), ""))
    assert deps.macos_problem() is None


def test_bundle_min_macos_reads_info_plist(tmp_path, monkeypatch):
    import plistlib
    contents = tmp_path / "App.app" / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    with open(contents / "Info.plist", "wb") as fh:
        plistlib.dump({"LSMinimumSystemVersion": "11.0"}, fh)
    exe = contents / "MacOS" / "app"
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(exe))
    assert deps.bundle_min_macos() == "11.0"


# --- page Composants ---------------------------------------------------------------------------
def statuses(missing=()):
    return [deps.DepStatus(p, m, p not in missing, None if p in missing else "1.0")
            for p, m in deps.DEPENDENCIES]


def test_page_starts_installing_on_display(qtbot, ctx, monkeypatch):
    state = {"missing": ["numpy"], "calls": []}
    monkeypatch.setattr(deps, "check", lambda *a: statuses(state["missing"]))

    def fake_install(packages, callback=None, cancel=None):
        state["calls"].append(packages)
        callback("Collecting numpy")
        state["missing"] = []
        return 0

    monkeypatch.setattr(deps, "install", fake_install)
    w = OnboardingWizard(ctx)
    qtbot.addWidget(w)
    w.show()
    page = w.page(PAGE_DEPS)
    qtbot.waitUntil(ok(lambda: "Installation terminée." in page.journal.toPlainText()), timeout=5000)
    assert state["calls"] == [None]                                # -r requirements.txt, jamais de nom nu
    qtbot.waitUntil(ok(lambda: all(page.table.item(r, 2).text() == "Installé" for r in range(5))), timeout=5000)
    assert page.table.item(0, 3).text() == "Requis"


def test_page_no_auto_start_when_setting_off(qtbot, ctx, monkeypatch):
    ctx.settings.set(deps.KEY_AUTO_INSTALL, False)
    monkeypatch.setattr(deps, "check", lambda *a: statuses(["numpy"]))
    monkeypatch.setattr(deps, "install", lambda *a, **k: pytest.fail("installation automatique"))
    w = OnboardingWizard(ctx)
    qtbot.addWidget(w)
    w.show()
    page = w.page(PAGE_DEPS)
    qtbot.waitUntil(page.install_btn.isEnabled, timeout=3000)
    qtbot.wait(200)
    assert not ctx.deps.running


# --- intégration réelle (lente, désactivée par défaut) --------------------------------------------
@pytest.mark.slow
@pytest.mark.skipif(not os.environ.get("RUN_SLOW"), reason="RUN_SLOW=1 pour activer (crée un venv)")
def test_real_venv_dry_run_command(tmp_path):
    venv = tmp_path / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, timeout=300)
    py = venv / "bin" / "python"
    req = tmp_path / "requirements.txt"
    req.write_text("# vide\n", encoding="utf-8")
    cmd = deps.install_command(req)
    cmd[0] = str(py)
    r = subprocess.run([*cmd, "--dry-run", "--no-index"], capture_output=True, text=True, timeout=120)
    assert "no such option" not in r.stderr and "Usage" not in r.stderr, r.stderr
