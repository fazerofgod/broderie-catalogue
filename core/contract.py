"""Contrat partagé entre l'application, le client et la clé (réelle ou simulée)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.i18n import tr

API_VERSION = 1
MAX_UPLOAD_DEFAULT = 4_194_304

MODE_USB = "usb_msc"
MODE_UPLOADING = "uploading"

STORAGE_SD, STORAGE_FLASH = "sd", "flash"    # support actif de la clé (/status « storage »), choisi à son démarrage
STORAGES = (STORAGE_SD, STORAGE_FLASH)

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}\.[Ee][Xx][Pp]\Z")
# Fichiers acceptés par la clé : le motif (.EXP) et ses compagnons (.INF palette des fils, .BMP aperçu).
# Le firmware de référence (firmware/t-dongle-s3) accepte INF/BMP ; d'autres clés peuvent les refuser :
# l'application les traite donc en « au mieux » (voir core.transfer).
COMPANION_EXTS = (".INF", ".BMP")
NAME_ANY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}\.(?:[Ee][Xx][Pp]|[Ii][Nn][Ff]|[Bb][Mm][Pp])\Z")
RESERVED_DOS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

# Codes d'erreur
FEATURE_RENAME = "rename"
FEATURE_REBOOT = "reboot"
FEATURE_DOWNLOAD = "download"        # lecture d'un fichier à distance (GET /file) : aperçus hors catalogue
FEATURE_OTA = "ota"                  # mise à jour du logiciel par le Wi-Fi (POST /ota)
FEATURE_CONFIG = "config"            # réglages d'énergie et d'écran (GET/POST /config)
FEATURE_SCREEN = "screen"            # écran : allumer/éteindre, identifier, fiche motif (POST /screen, /screen/info)

E_BAD_REQUEST = "bad_request"
E_UNAUTHORIZED = "unauthorized"
E_FORBIDDEN = "forbidden"
E_NOT_FOUND = "not_found"
E_METHOD = "method_not_allowed"
E_TIMEOUT = "request_timeout"
E_EXISTS = "exists"
E_USB_BUSY = "usb_busy"
E_IN_PROGRESS = "operation_in_progress"
E_LENGTH_REQUIRED = "length_required"
E_TOO_LARGE = "payload_too_large"
E_UNSUPPORTED = "unsupported_media_type"
E_INVALID_NAME = "invalid_name"
E_CHECKSUM = "checksum_mismatch"
E_INVALID_WIFI = "invalid_wifi"
E_INTERNAL = "internal_error"
E_SD_UNAVAILABLE = "sd_unavailable"
E_INSUFFICIENT = "insufficient_storage"
E_INVALID_IMAGE = "invalid_image"
E_INVALID_CONFIG = "invalid_config"

HTTP_STATUS_BY_CODE = {
    E_BAD_REQUEST: 400, E_UNAUTHORIZED: 401, E_FORBIDDEN: 403, E_NOT_FOUND: 404,
    E_METHOD: 405, E_TIMEOUT: 408, E_EXISTS: 409, E_USB_BUSY: 409, E_IN_PROGRESS: 409,
    E_LENGTH_REQUIRED: 411, E_TOO_LARGE: 413, E_UNSUPPORTED: 415, E_INVALID_NAME: 422,
    E_CHECKSUM: 422, E_INVALID_IMAGE: 422, E_INVALID_WIFI: 422, E_INVALID_CONFIG: 422, E_INTERNAL: 500, E_SD_UNAVAILABLE: 503,
    E_INSUFFICIENT: 507,
}

_HOST_LABEL = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")


@dataclass(frozen=True)
class SdInfo:
    present: bool
    total: int = 0
    free: int = 0


def _rssi(v) -> int | None:
    """dBm plausible (-120 à 0) ou None : une valeur fantaisiste n'est jamais affichée."""
    return v if isinstance(v, int) and not isinstance(v, bool) and -120 <= v < 0 else None


def _pos_int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _features(v) -> tuple[str, ...]:
    return tuple(x for x in v if isinstance(x, str)) if isinstance(v, list) else ()


@dataclass(frozen=True)
class KeyStatus:
    api: int
    online: bool
    mode: str
    network: str
    ip: str | None
    sd: SdInfo
    max_upload: int
    firmware: str = ""
    rssi: int | None = None         # signal Wi-Fi en dBm, si le firmware le mesure (champ facultatif)
    sleeping: bool | None = None    # veille anti-chauffe (écran éteint), si le firmware la signale
    sleep_after_s: int | None = None  # délai d'inactivité avant veille, en secondes
    features: tuple[str, ...] = ()  # capacités annoncées par le firmware (« rename », « reboot »…), absent sur les anciens
    ota_rollback: bool | None = None  # vrai : la mise à jour précédente a été annulée (retour arrière automatique)
    screen_on: bool | None = None   # écran allumé ? (champ facultatif)
    storage: str | None = None      # « sd » ou « flash » (mémoire interne) ; absent sur les firmwares < 1.7 (champ facultatif)

    @classmethod
    def from_json(cls, d: dict) -> "KeyStatus":
        sd = d.get("sd") or {}
        return cls(api=int(d["api"]), online=bool(d.get("online", True)),
                   mode=str(d.get("mode", MODE_USB)), network=str(d.get("network", "sta")),
                   ip=d.get("ip"),
                   sd=SdInfo(bool(sd.get("present")), int(sd.get("total", 0)), int(sd.get("free", 0))),
                   max_upload=int(d.get("max_upload", MAX_UPLOAD_DEFAULT)),
                   firmware=str(d.get("firmware", "")),
                   rssi=_rssi(d.get("rssi")),
                   sleeping=d["sleeping"] if isinstance(d.get("sleeping"), bool) else None,
                   sleep_after_s=_pos_int(d.get("sleep_after_s")),
                   features=_features(d.get("features")),
                   ota_rollback=d["ota_rollback"] if isinstance(d.get("ota_rollback"), bool) else None,
                   screen_on=d["screen_on"] if isinstance(d.get("screen_on"), bool) else None,
                   storage=d["storage"] if d.get("storage") in STORAGES else None)


# --- réglages d'énergie et d'écran (GET/POST /config) ----------------------------------------------------
CONFIG_FIELDS = ("sleep_after_s", "brightness", "dim_after_s", "dim_brightness", "screen_mode", "cpu_active_mhz",
                 "cpu_sleep_mhz", "wifi_ps_active", "wifi_ps_sleep", "tx_power_dbm", "led_mode")
PRESET_NAMES = ("reactive", "balanced", "cool")
TX_POWERS = (8.5, 11.0, 13.0, 15.0, 17.0, 19.5)
_INT_RANGES = {"sleep_after_s": (15, 3600), "brightness": (5, 100), "dim_after_s": (0, 600),
               "dim_brightness": (0, 50)}
_CHOICES = {"screen_mode": ("auto", "always_on", "off"), "cpu_active_mhz": (160, 240), "cpu_sleep_mhz": (80, 160),
            "wifi_ps_active": ("none", "min", "max"), "wifi_ps_sleep": ("none", "min", "max"),
            "led_mode": ("off", "status")}
_PRESET_VALUES = {
    "reactive": (300, 60, 0, 10, "auto", 240, 80, "none", "min", 19.5, "status"),
    "balanced": (60, 40, 20, 10, "auto", 240, 80, "none", "min", 19.5, "status"),
    "cool": (20, 25, 10, 5, "auto", 160, 80, "min", "max", 15.0, "off"),
}
PRESETS = {n: dict(zip(CONFIG_FIELDS, v)) for n, v in _PRESET_VALUES.items()}


def _is_int(v) -> bool:
    """Entier JSON, y compris écrit en flottant (50.0), comme `intIn` du firmware."""
    return isinstance(v, int) and not isinstance(v, bool) or isinstance(v, float) and v.is_integer()


def tx_power(v) -> float | None:
    """Valeur exacte de TX_POWERS à 0,001 près (comme le firmware), sinon None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return next((t for t in TX_POWERS if abs(v - t) < 0.001), None)


def validate_config_fields(fields: dict) -> str | None:
    """None si `fields` (corps partiel de POST /config) est valide, sinon un message en français."""
    for k, v in fields.items():
        if k == "preset":
            if v not in (*PRESET_NAMES, "custom"):
                return tr("Préréglage inconnu.")
        elif k in _INT_RANGES:
            lo, hi = _INT_RANGES[k]
            if not _is_int(v) or not lo <= v <= hi:
                return tr("{field} doit être un entier entre {lo} et {hi}.", field=k, lo=lo, hi=hi)
        elif k == "tx_power_dbm":
            if tx_power(v) is None:
                return tr("Puissance d'émission non prise en charge.")
        elif k in _CHOICES:
            if v not in _CHOICES[k]:
                return tr("Valeur invalide pour {field}.", field=k)
        else:
            return tr("Réglage inconnu : {field}.", field=k)
    return None


@dataclass(frozen=True)
class KeyConfig:
    preset: str = "balanced"
    sleep_after_s: int = 60
    brightness: int = 40
    dim_after_s: int = 20
    dim_brightness: int = 10
    screen_mode: str = "auto"
    cpu_active_mhz: int = 240
    cpu_sleep_mhz: int = 80
    wifi_ps_active: str = "none"
    wifi_ps_sleep: str = "min"
    tx_power_dbm: float = 19.5
    led_mode: str = "status"

    def validate(self) -> str | None:
        return validate_config_fields({"preset": self.preset, **self.fields()})

    def fields(self) -> dict:
        return {k: getattr(self, k) for k in CONFIG_FIELDS}

    @classmethod
    def from_json(cls, d: dict) -> "KeyConfig":
        """Tolérant : champ absent ou invalide -> valeur du préréglage équilibré (jamais d'exception)."""
        base = cls()
        d = d.get("config", d) if isinstance(d, dict) else {}
        d = d if isinstance(d, dict) else {}
        out = {k: d[k] for k in CONFIG_FIELDS if k in d and validate_config_fields({k: d[k]}) is None}
        if "tx_power_dbm" in out:
            out["tx_power_dbm"] = float(out["tx_power_dbm"])
        preset = d.get("preset")
        return cls(preset=preset if preset in (*PRESET_NAMES, "custom") else base.preset, **{
            k: out.get(k, getattr(base, k)) for k in CONFIG_FIELDS})


@dataclass(frozen=True)
class RemoteFile:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class UploadResult:
    name: str
    size: int
    sha256: str
    unchanged: bool
    usb_remounted: bool


@dataclass
class WifiConfig:
    ssid: str
    password: str = field(default="", repr=False)
    hostname: str = "bernina"


def _bad_name_msg() -> str:
    return tr("Nom invalide : 1 à 32 caractères (lettres, chiffres, _ ou -), "
              "commençant par une lettre ou un chiffre, extension .EXP.")


def validate_name(name: str) -> str | None:
    """Retourne None si valide, sinon un message d'erreur en français."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        return _bad_name_msg()
    if name.rsplit(".", 1)[0].upper() in RESERVED_DOS:
        return tr("Nom invalide : nom réservé par le système.")
    return None


def validate_file_name(name: str) -> str | None:
    """Comme `validate_name`, mais accepte aussi les compagnons .INF et .BMP (None si valide)."""
    if not isinstance(name, str) or not NAME_ANY_RE.match(name):
        return _bad_name_msg()      # même message que pour un nom .EXP invalide
    if name.rsplit(".", 1)[0].upper() in RESERVED_DOS:
        return tr("Nom invalide : nom réservé par le système.")
    return None


def is_companion_name(name: str) -> bool:
    return isinstance(name, str) and name[-4:].upper() in COMPANION_EXTS


def is_valid_name(name: str) -> bool:
    return validate_name(name) is None


def validate_hostname(host: str) -> str | None:
    if not isinstance(host, str) or not host:
        return tr("Nom d'hôte vide.")
    base = host[:-6] if host.lower().endswith(".local") else host
    if not base or len(base) > 63 or not _HOST_LABEL.match(base):
        return tr("Nom d'hôte invalide (lettres, chiffres et tirets, 63 caractères maximum).")
    return None


def validate_wifi(ssid: str, password: str, hostname: str) -> str | None:
    if not isinstance(ssid, str) or not (1 <= len(ssid.encode("utf-8")) <= 32):
        return tr("Le nom du réseau (SSID) doit faire de 1 à 32 octets.")
    if not isinstance(password, str):
        return tr("Mot de passe invalide.")
    if password:
        if not (8 <= len(password) <= 63) or not all(32 <= ord(c) <= 126 for c in password):
            return tr("Le mot de passe doit faire de 8 à 63 caractères ASCII imprimables (ou être vide).")
    return validate_hostname(hostname)
