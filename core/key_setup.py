"""Préparation d'une clé T-Dongle-S3 depuis l'app : flash du firmware, Wi-Fi déposé sur la carte, éjection.

Le Wi-Fi passe par la carte SD (fichier BERNINA.CFG lu puis supprimé par la clé) : pas besoin de
faire rejoindre au Mac le point d'accès de la clé.
"""
from __future__ import annotations

import errno
import json
import os
import plistlib
import re
import shutil
import subprocess
from collections import deque
from pathlib import Path
from typing import Callable

from core import contract as c, paths
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("key_setup")

MEDIA_NAME = "CLE BERNINA"                  # productID USB du firmware (storage.cpp)
WIFI_FILE = "BERNINA.CFG"                   # WIFI_FILE dans app.h
FIRMWARE_REL = Path("firmware") / "t-dongle-s3" / "BerninaKey"       # même chemin dans le .app (PY_DATA)


def app_root() -> Path:
    """Racine du projet, ou dossier de ressources du .app (PyInstaller) : app.h et les binaires y sont embarqués."""
    return paths.resource_root()


def sketch_dir() -> Path:
    return app_root() / FIRMWARE_REL


def build_dir() -> Path:
    return sketch_dir() / "build" / "esp32.esp32.esp32s3"


ROOT = app_root()
SKETCH = sketch_dir()
BUILD = build_dir()
# Une app lancée depuis le Finder n'a pas le PATH du terminal (Homebrew).
TOOL_PATH = os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin"])

Run = Callable[..., subprocess.CompletedProcess]


class SetupError(Exception):
    """Message en français, affichable tel quel."""


def _run(args: list[str], timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


# --- carte de la clé, vue par le Mac --------------------------------------------------------------
def _plist(args: list[str], run: Run) -> dict:
    r = run(args)
    if r.returncode != 0:
        return {}
    try:
        return plistlib.loads(r.stdout.encode())
    except Exception:  # noqa: BLE001 - sortie inattendue : traitée comme « rien trouvé »
        return {}


def find_key_volumes(volumes: Path = Path("/Volumes"), run: Run = _run) -> list[Path]:
    """Volumes montés dont le disque USB parent est la clé Broderie."""
    found = []
    for v in sorted(volumes.iterdir()) if volumes.is_dir() else []:
        info = _plist(["diskutil", "info", "-plist", str(v)], run)
        parent = info.get("ParentWholeDisk")
        if info.get("BusProtocol") != "USB" or not parent:
            continue
        if _plist(["diskutil", "info", "-plist", parent], run).get("MediaName") == MEDIA_NAME:
            found.append(v)
    return found


def write_wifi_config(volume: Path, ssid: str, password: str, hostname: str) -> Path:
    """Écrit BERNINA.CFG (même JSON que POST /wifi) à la racine de la carte."""
    msg = c.validate_wifi(ssid, password, hostname)
    if msg:
        raise SetupError(msg)
    path = volume / WIFI_FILE
    data = json.dumps({"ssid": ssid, "password": password, "hostname": hostname}).encode()
    try:
        # Spotlight indexe le contenu des volumes : on le coupe (et il gênait les envois : usb_busy).
        (volume / ".metadata_never_index").touch()
        with open(path, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except OSError as exc:
        reason = {errno.EROFS: tr("la carte est en lecture seule (verrou de l'adaptateur SD, ou carte protégée)"),
                  errno.ENOSPC: tr("la carte est pleine"),
                  errno.ENOENT: tr("la clé a été débranchée"),
                  errno.ENXIO: tr("la clé a été débranchée"),
                  errno.EIO: tr("erreur de lecture/écriture de la carte (carte abîmée ou mal insérée)"),
                  errno.EACCES: tr("macOS refuse l'écriture sur la carte")}.get(exc.errno, exc.strerror or str(exc))
        raise SetupError(tr("Impossible d'écrire sur la carte de la clé : {reason}.", reason=reason)) from exc
    return path


def eject(volume: Path, run: Run = _run) -> None:
    try:
        r = run(["diskutil", "eject", str(volume)], timeout=60)
    except subprocess.TimeoutExpired:
        r = subprocess.CompletedProcess([], 1)
    if r.returncode != 0:
        raise SetupError(tr("Le Mac n'a pas pu éjecter la clé : fermez les fenêtres qui l'utilisent, "
                            "puis réessayez."))


def eject_if_mounted(run: Run = _run) -> bool:
    """Éjecte la carte de la clé si le Mac l'a montée (elle bloquerait l'écriture par Wi-Fi). Jamais d'erreur :
    True si au moins un volume a été éjecté."""
    done = False
    try:
        vols = find_key_volumes(run=run)
    except Exception:       # noqa: BLE001 - diskutil absent/cassé : l'envoi continue
        return False
    for v in vols:
        try:
            eject(v, run)
            done = True
        except (SetupError, OSError):
            pass
    return done


# --- flash ---------------------------------------------------------------------------------------
def tool(name: str) -> str | None:
    return shutil.which(name, path=TOOL_PATH)


def serial_ports(dev: Path = Path("/dev")) -> list[str]:
    """Ports série USB : la clé n'en a un qu'en mode téléchargement (BOOT maintenu au branchement)."""
    return sorted(str(p) for p in dev.glob("cu.usbmodem*"))


# Erreurs connues d'esptool → explication (la première qui correspond gagne).
def _esptool_errors() -> tuple:
    return (
        (r"Resource busy|could not exclusively lock|Errno 16",
         tr("Le port de la clé est déjà utilisé par un autre programme (moniteur série, Arduino IDE, autre fenêtre "
            "de l'app…) : fermez-le puis réessayez.")),
        (r"Permission denied|Errno 13", tr("macOS refuse l'accès au port de la clé : débranchez-la et rebranchez-la.")),
        (r"No such file or directory|could not open port|Errno 2|Errno 6|Device not configured",
         tr("La clé a disparu pendant l'opération : vérifiez le câble, puis rebranchez-la en maintenant BOOT.")),
        (r"No serial data received|Failed to connect|Wrong boot mode|Invalid head of packet",
         tr("La clé ne répond pas en mode installation : débranchez-la, maintenez BOOT en la rebranchant, puis "
            "réessayez.")),
        (r"Chip is ESP32(?!-S3)|This chip is ESP32(?!-S3)|Unexpected chip|wrong chip",
         tr("Ce n'est pas une clé ESP32-S3 (T-Dongle-S3) : vérifiez la carte branchée.")),
        (r"[Tt]imed out|[Tt]imeout", tr("La clé a cessé de répondre : utilisez un autre câble ou un port USB du Mac "
                                        "(sans hub), puis réessayez.")),
    )


def explain_esptool(output: str, fallback: str) -> str:
    for pattern, message in _esptool_errors():
        if re.search(pattern, output):
            return message
    return fallback


def _tail(lines, n: int = 3) -> str:
    """Dernières lignes utiles d'un outil, pour le message (« Détail : … ») et le journal."""
    useful = [ln for ln in lines if ln.strip() and not PERCENT.search(ln)]
    return " / ".join(useful[-n:])[:300]


USB_PRODUCT = "Cle Broderie"               # USB.productName() du firmware (storage.cpp)
BOOT, APP, NONE = "boot", "app", "none"


def usb_state(run: Run = _run) -> str:
    """BOOT : clé en mode installation (port série) ; APP : logiciel Broderie démarré (vu même sans carte SD) ;
    NONE : pas de clé branchée (ou un autre logiciel)."""
    if serial_ports():
        return BOOT
    try:
        out = run(["ioreg", "-p", "IOUSB", "-l", "-w0"]).stdout
    except (OSError, subprocess.SubprocessError):
        return NONE
    return APP if re.search(rf'"(USB Product Name|kUSBProductString)" = "{USB_PRODUCT}"', out) else NONE


def bcd_firmware(bcd: int) -> str | None:
    """bcdDevice BCD (0xMmP : majeur, mineur, correctif) -> « tdongle-M.m.p » ; 0x0100 et moins : logiciel qui
    n'annonce pas sa version (<= 1.4) -> None."""
    if bcd < 0x0150:
        return None
    return f"tdongle-{(bcd >> 8) & 0xFF}.{(bcd >> 4) & 0xF}.{bcd & 0xF}"


def usb_firmware(run: Run = _run) -> str | None:
    """Version annoncée dans le descripteur USB de la clé « Cle Broderie » (VID 0x303A / PID 0x1001), lue par ioreg."""
    try:
        out = run(["ioreg", "-p", "IOUSB", "-l", "-w0"]).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for block in re.split(r"\+-o ", out):
        if (re.search(rf'"(USB Product Name|kUSBProductString)" = "{USB_PRODUCT}"', block)
                and re.search(r'"idVendor" = 12346\b', block) and re.search(r'"idProduct" = 4097\b', block)):
            m = re.search(r'"bcdDevice" = (\d+)', block)
            return bcd_firmware(int(m.group(1))) if m else None
    return None


def identify(port: str, run: Run = _run) -> dict:
    """Interroge la puce (lecture seule). Lève SetupError si ce n'est pas un ESP32-S3."""
    esptool = tool("esptool")
    if not esptool:
        raise SetupError(tr("esptool est introuvable : installez-le avec « brew install esptool »."))
    try:
        r = run([esptool, "--chip", "esp32s3", "-p", port, "flash-id"], timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise SetupError(tr("La clé ne répond pas (60 s) : débranchez-la, maintenez BOOT en la rebranchant, "
                            "puis réessayez.")) from exc
    out = r.stdout + r.stderr
    chip = re.search(r"Chip (?:type|is):?\s*(ESP32-S3[^\n(]*)", out)
    if r.returncode != 0 or not chip:
        log.warning("Identification de la clé impossible sur %s : %s", port, _tail(out.splitlines()))
        raise SetupError(explain_esptool(out, tr("Aucune clé ESP32-S3 ne répond sur {port}. Débranchez-la, "
                                                 "maintenez BOOT en la rebranchant, puis réessayez.", port=port)))
    mac = re.search(r"MAC:\s*([0-9a-fA-F:]{17})", out)
    size = re.search(r"flash size:\s*(\S+)", out, re.I)
    return {"port": port, "chip": chip.group(1).strip(), "mac": mac.group(1) if mac else "?",
            "flash": size.group(1) if size else "?"}


def expected_firmware(sketch: Path = SKETCH) -> str | None:
    """Version du firmware fourni avec l'app (FIRMWARE_VERSION dans app.h)."""
    try:
        m = re.search(r'#define FIRMWARE_VERSION "([^"]+)"', (sketch / "app.h").read_text())
    except OSError:
        return None
    return m.group(1) if m else None


def firmware_files(build: Path = BUILD) -> list[str]:
    """Arguments de write-flash d'après flash_args (sans la partition NVS : le Wi-Fi est conservé)."""
    args_file = build / "flash_args"
    if not args_file.is_file():
        raise SetupError(tr("Firmware non compilé : lancez « scripts/key_tool.sh build » "
                            "(ou « Compiler » dans l'app)."))
    lines = args_file.read_text().split("\n")
    out = lines[0].split()
    for line in lines[1:]:
        if line.strip():
            offset, name = line.split(maxsplit=1)
            if not (build / name).is_file():
                raise SetupError(tr("Fichier de firmware manquant : {name}.", name=name))
            out += [offset, str(build / name)]
    return out


def firmware_stale(sketch: Path = SKETCH, build: Path = BUILD) -> bool:
    """Vrai si une source est plus récente que le binaire (ou s'il n'existe pas). Faux sans sources (.app) :
    il n'y a rien à compiler, le binaire embarqué est utilisé tel quel."""
    if not sketch.is_dir() or not any(p.suffix in (".ino", ".cpp") for p in sketch.iterdir()):
        return False
    app = build / "BerninaKey.ino.bin"
    if not app.is_file():
        return True
    srcs = [p for p in sketch.iterdir() if p.suffix in (".ino", ".cpp", ".h", ".yaml")]
    return max(p.stat().st_mtime for p in srcs) > app.stat().st_mtime


def _stream(args: list[str], on_line: Callable[[str], None], cancel=None) -> int:
    """Lance un outil et passe chaque ligne (\\r ou \\n) à on_line ; annulable."""
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    buf = b""
    try:
        while chunk := proc.stdout.read(256):
            if cancel is not None and cancel.is_set():
                proc.terminate()
                break
            buf += chunk
            *lines, buf = re.split(rb"[\r\n]", buf)
            for line in lines:
                if line.strip():
                    on_line(line.decode(errors="replace").strip())
    finally:
        rc = proc.wait()
    return rc


def build_firmware(on_line: Callable[[str], None], cancel=None) -> None:
    if not any(p.suffix == ".ino" for p in SKETCH.glob("*.ino")):
        raise SetupError(tr("Les sources du logiciel de la clé ne sont pas dans cette application : impossible "
                            "de le recompiler ici."))
    cli = tool("arduino-cli")
    if not cli:
        raise SetupError(tr("arduino-cli est introuvable : installez-le avec « brew install arduino-cli »."))
    # Dossier vidé à chaque fois : arduino-cli reste bloqué (résolution des bibliothèques) s'il le réutilise.
    obj = SKETCH / "build" / "obj"
    shutil.rmtree(obj, ignore_errors=True)
    lines: deque[str] = deque(maxlen=60)

    def keep(text: str) -> None:
        lines.append(text)
        on_line(text)

    rc = _stream([cli, "compile", "--profile", "tdongle", "--build-path", str(obj),
                  "--export-binaries", str(SKETCH)], keep, cancel)
    if cancel is not None and cancel.is_set():
        raise SetupError(tr("Préparation du logiciel interrompue."))
    if rc != 0:
        log.warning("Compilation du firmware en échec :\n%s", "\n".join(lines))
        errors = [ln for ln in lines if "error" in ln.lower()]
        detail = (errors[0] if errors else _tail(lines))[:200]
        hint = (tr(" Vérifiez la connexion Internet (première préparation : téléchargement des outils).")
                if re.search(r"download|network|dial tcp|no such host", " ".join(lines), re.I) else "")
        raise SetupError(tr("La préparation du logiciel a échoué.{hint} Détail : {detail}", hint=hint, detail=detail))


PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s?%")


def flash(port: str, progress: Callable[[int], None], on_line: Callable[[str], None] = lambda _l: None,
          cancel=None, build: Path = BUILD) -> None:
    """Écrit le firmware sur le port déjà identifié par identify()."""
    esptool = tool("esptool")
    if not esptool:
        raise SetupError(tr("esptool est introuvable : installez-le avec « brew install esptool »."))
    files = firmware_files(build)

    lines: deque[str] = deque(maxlen=40)

    def line(text: str) -> None:
        lines.append(text)
        m = PERCENT.search(text)
        if m and "Writing" in text:
            progress(min(100, int(float(m.group(1)))))
        on_line(text)

    try:
        # watchdog-reset : la relance par RTS laisse la clé en mode installation tant que BOOT a servi au
        # branchement (vu sur la T-Dongle-S3) ; le chien de garde la fait démarrer sur le logiciel, sans débrancher.
        rc = _stream([esptool, "--chip", "esp32s3", "-p", port, "--after", "watchdog-reset", "write-flash"]
                     + files, line, cancel)
    except OSError as exc:
        raise SetupError(tr("Impossible de lancer esptool : {error}", error=exc)) from exc
    if cancel is not None and cancel.is_set():
        raise SetupError(tr("Installation interrompue : la clé n'a plus de logiciel complet. Rebranchez-la en "
                            "maintenant BOOT et relancez l'installation avant de l'utiliser."))
    if rc != 0:
        out = "\n".join(lines)
        log.warning("Installation du firmware en échec sur %s :\n%s", port, out)
        raise SetupError(explain_esptool(out, tr("L'installation a échoué : rebranchez la clé en maintenant BOOT et "
                                                 "réessayez."))
                         + tr(" La clé n'a peut-être plus de logiciel complet : relancez l'installation. "
                              "Détail : {detail}", detail=_tail(lines)))


def not_found_hint() -> str:
    """Pourquoi la clé n'est pas sur le réseau, d'après ce que le Mac voit en USB."""
    if serial_ports():
        return tr("La clé est branchée en mode installation (bouton BOOT) : elle n'a pas de Wi-Fi dans ce "
                  "mode. Ouvrez « Configurer une nouvelle clé » et installez le logiciel, ou rebranchez-la "
                  "sans appuyer sur BOOT.")
    if find_key_volumes():
        return tr("La clé est branchée sur ce Mac mais ne répond pas sur le réseau : son Wi-Fi n'est pas "
                  "configuré ou incorrect (écran « CONFIG WIFI »). Faites l'étape 2 de « Préparer une "
                  "nouvelle clé ». La clé ne capte que le 2,4 GHz : vérifiez que votre box diffuse ce réseau en "
                  "2,4 GHz et que le mot de passe est exact.")
    return tr("Aucune clé trouvée. Vérifiez qu'elle est alimentée, que son écran affiche le nom de votre "
              "réseau, et que ce Mac est sur le même Wi-Fi. Attention : la clé ne capte que le 2,4 GHz : vérifiez "
              "que votre box diffuse ce réseau en 2,4 GHz et que le mot de passe est exact (l'écran de la clé "
              "affiche « CONFIG WIFI » si elle n'a pas pu se connecter).")
