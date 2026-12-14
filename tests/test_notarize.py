"""packaging/notarize.sh : signature Developer ID et notarisation, avec de faux outils Apple (aucun réseau)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NOTARIZE = ROOT / "packaging" / "notarize.sh"

ACCEPTED = """<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>id</key><string>abc-123</string><key>status</key><string>Accepted</string></dict></plist>"""
INVALID = ACCEPTED.replace("Accepted", "Invalid")


@pytest.fixture
def tools(tmp_path):
    """Dossier de faux outils placé en tête du PATH ; chaque appel est noté dans calls.log."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "calls.log"

    def make(name, body=""):
        f = bin_ / name
        f.write_text(f'#!/bin/bash\necho "{name} $*" >> "{log}"\n{body}\n')
        f.chmod(0o755)

    make.bin, make.log = bin_, log
    return make


def run(fn_call, tools, env=None):
    cmd = f'source "{NOTARIZE}"; {fn_call}'
    e = {"PATH": f"{tools.bin}:/usr/bin:/bin:/usr/sbin", "HOME": str(tools.bin.parent)}
    e.update(env or {})
    return subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=e)


def calls(tools) -> list[str]:
    return tools.log.read_text().splitlines() if tools.log.exists() else []


def test_developer_id_found_or_overridden(tools):
    tools("security", 'cat <<EOF\n  1) AAAA "Apple Development: Jean (X1)"\n'
                      '  2) BBBB "Developer ID Application: Jean Dupont (ABCDE12345)"\n     2 valid identities found\nEOF')
    assert run("developer_id", tools).stdout.strip() == "Developer ID Application: Jean Dupont (ABCDE12345)"
    out = run("developer_id", tools, {"DEVELOPER_ID": "Developer ID Application: Autre (Z)"}).stdout.strip()
    assert out == "Developer ID Application: Autre (Z)"


def test_developer_id_absent(tools):
    tools("security", 'echo "     0 valid identities found"')
    assert run("developer_id", tools).stdout.strip() == ""


def test_notarize_accepted_and_refused(tools, tmp_path):
    dmg = tmp_path / "x.dmg"
    dmg.write_bytes(b"x")
    tools("xcrun", f"cat <<'EOF'\n{ACCEPTED}\nEOF")
    r = run(f'notarize "{dmg}"', tools)
    assert r.returncode == 0 and "acceptée" in r.stdout
    assert any("notarytool submit" in c and "--keychain-profile broderie-notary" in c and "--wait" in c
               for c in calls(tools))

    tools("xcrun", f'if [[ "$2" == "log" ]]; then echo "The binary is not signed with a valid Developer ID"; '
                   f"else cat <<'EOF'\n{INVALID}\nEOF\nfi")
    r = run(f'notarize "{dmg}"', tools)
    assert r.returncode == 1
    assert "refusée (statut : Invalid)" in r.stderr and "not signed with a valid Developer ID" in r.stderr


def test_sign_developer_id_uses_hardened_runtime_inside_out(tools, tmp_path):
    app = tmp_path / "Demo.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Frameworks").mkdir()
    shutil.copy("/usr/bin/true", app / "Contents" / "MacOS" / "Demo")              # vrai binaire Mach-O
    shutil.copy("/usr/bin/true", app / "Contents" / "Frameworks" / "libx.dylib")
    (app / "Contents" / "Info.plist").write_text("<plist/>")                        # pas du code : ignoré
    tools("codesign")
    ent = ROOT / "packaging" / "entitlements.plist"
    r = run(f'sign_developer_id "{app}" "Developer ID Application: X (T)" "{ent}"', tools)
    assert r.returncode == 0, r.stderr
    signs = [c for c in calls(tools) if c.startswith("codesign --force")]
    assert len(signs) == 3 and signs[-1].endswith(f"{app}")                          # le bundle en dernier
    assert all("--options runtime" in c and "--timestamp" in c and f"--entitlements {ent}" in c for c in signs)
    assert not any("Info.plist" in c for c in signs)


def test_entitlements_are_minimal_and_valid():
    ent = ROOT / "packaging" / "entitlements.plist"
    subprocess.run(["plutil", "-lint", str(ent)], check=True, capture_output=True)
    text = ent.read_text()
    assert "allow-unsigned-executable-memory" in text and "disable-library-validation" in text
    assert "app-sandbox" not in text and "get-task-allow" not in text      # get-task-allow : refusé par Apple


def test_build_script_wires_notarization():
    build = (ROOT / "packaging" / "build_app.sh").read_text(encoding="utf-8")
    assert 'source "$HERE/notarize.sh"' in build
    assert "notarize_app \"$APP\" \"$BUILD\" || exit 1" in build            # refus d'Apple = build en échec
    assert 'notarize "$dmg" || exit 1' in build and 'stapler staple "$dmg"' in build
    # Sous Rosetta (build Intel), xcrun/notarytool n'existent qu'en arm64 : relais natif obligatoire.
    assert "strip xcrun; do" in build
    command = (ROOT / "build_BroderieCatalogue.command").read_text(encoding="utf-8")
    assert "spctl -a -t open --context context:primary-signature" in command


@pytest.mark.parametrize("script", ["packaging/notarize.sh", "packaging/setup_notarization.sh",
                                    "packaging/build_app.sh", "build_BroderieCatalogue.command",
                                    "config_DeveloperID_BroderieCatalogue.command"])
def test_scripts_parse(script):
    subprocess.run(["bash", "-n", str(ROOT / script)], check=True)


def test_build_stages_quarantine_script_nfo_and_purges_old_dmgs(tmp_path):
    """Image : script de quarantaine renommé, .nfo créé une seule fois ; build : anciennes images purgées."""
    build = (ROOT / "packaging" / "build_app.sh").read_text(encoding="utf-8")
    assert '"$stage/signature_Apple_BroderieCatalogue.command"' in build and "Preparer_" not in build
    assert '[[ -f "$nfo" ]] || cat > "$nfo"' in build and 'cp "$nfo" "$stage/"' in build
    command = (ROOT / "build_BroderieCatalogue.command").read_text(encoding="utf-8")
    start = command.index("find dist -name .DS_Store")
    purge = command[start:command.index('echo "======== Apple Silicon')]
    dist = tmp_path / "dist"
    dist.mkdir()
    for n in ("Broderie Catalogue v0.6.0 (Intel).dmg", "Broderie Catalogue v0.7.0 (Intel).dmg",
              "Broderie Catalogue v0.7.0 (Apple Silicon).dmg", "BroderieCatalogue.nfo", ".DS_Store"):
        (dist / n).write_text("x")
    subprocess.run(["bash", "-c", 'APP_NAME="Broderie Catalogue"; VERSION=0.7.0\n' + purge], cwd=tmp_path, check=True)
    assert sorted(p.name for p in dist.iterdir()) == [
        "Broderie Catalogue v0.7.0 (Apple Silicon).dmg", "Broderie Catalogue v0.7.0 (Intel).dmg", "BroderieCatalogue.nfo"]
