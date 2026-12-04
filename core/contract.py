"""Contrat partagé entre l'application, le client et la clé (réelle ou simulée)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

API_VERSION = 1
MAX_UPLOAD_DEFAULT = 4_194_304

MODE_USB = "usb_msc"
MODE_UPLOADING = "uploading"

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}\.[Ee][Xx][Pp]\Z")
# Fichiers acceptés par la clé : le motif (.EXP) et ses compagnons (.INF palette des fils, .BMP aperçu).
# Le firmware réel n'est pas connu : l'application traite INF/BMP en « au mieux » (voir core.transfer).
COMPANION_EXTS = (".INF", ".BMP")
NAME_ANY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}\.(?:[Ee][Xx][Pp]|[Ii][Nn][Ff]|[Bb][Mm][Pp])\Z")
RESERVED_DOS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

# Codes d'erreur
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

HTTP_STATUS_BY_CODE = {
    E_BAD_REQUEST: 400, E_UNAUTHORIZED: 401, E_FORBIDDEN: 403, E_NOT_FOUND: 404,
    E_METHOD: 405, E_TIMEOUT: 408, E_EXISTS: 409, E_USB_BUSY: 409, E_IN_PROGRESS: 409,
    E_LENGTH_REQUIRED: 411, E_TOO_LARGE: 413, E_UNSUPPORTED: 415, E_INVALID_NAME: 422,
    E_CHECKSUM: 422, E_INVALID_WIFI: 422, E_INTERNAL: 500, E_SD_UNAVAILABLE: 503,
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

    @classmethod
    def from_json(cls, d: dict) -> "KeyStatus":
        sd = d.get("sd") or {}
        return cls(api=int(d["api"]), online=bool(d.get("online", True)),
                   mode=str(d.get("mode", MODE_USB)), network=str(d.get("network", "sta")),
                   ip=d.get("ip"),
                   sd=SdInfo(bool(sd.get("present")), int(sd.get("total", 0)), int(sd.get("free", 0))),
                   max_upload=int(d.get("max_upload", MAX_UPLOAD_DEFAULT)),
                   firmware=str(d.get("firmware", "")),
                   rssi=_rssi(d.get("rssi")))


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


_BAD_NAME_MSG = ("Nom invalide : 1 à 32 caractères (lettres, chiffres, _ ou -), "
                 "commençant par une lettre ou un chiffre, extension .EXP.")


def validate_name(name: str) -> str | None:
    """Retourne None si valide, sinon un message d'erreur en français."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        return _BAD_NAME_MSG
    if name.rsplit(".", 1)[0].upper() in RESERVED_DOS:
        return "Nom invalide : nom réservé par le système."
    return None


def validate_file_name(name: str) -> str | None:
    """Comme `validate_name`, mais accepte aussi les compagnons .INF et .BMP (None si valide)."""
    if not isinstance(name, str) or not NAME_ANY_RE.match(name):
        return _BAD_NAME_MSG      # même message que pour un nom .EXP invalide
    if name.rsplit(".", 1)[0].upper() in RESERVED_DOS:
        return "Nom invalide : nom réservé par le système."
    return None


def is_companion_name(name: str) -> bool:
    return isinstance(name, str) and name[-4:].upper() in COMPANION_EXTS


def is_valid_name(name: str) -> bool:
    return validate_name(name) is None


def validate_hostname(host: str) -> str | None:
    if not isinstance(host, str) or not host:
        return "Nom d'hôte vide."
    base = host[:-6] if host.lower().endswith(".local") else host
    if not base or len(base) > 63 or not _HOST_LABEL.match(base):
        return "Nom d'hôte invalide (lettres, chiffres et tirets, 63 caractères maximum)."
    return None


def validate_wifi(ssid: str, password: str, hostname: str) -> str | None:
    if not isinstance(ssid, str) or not (1 <= len(ssid.encode("utf-8")) <= 32):
        return "Le nom du réseau (SSID) doit faire de 1 à 32 octets."
    if not isinstance(password, str):
        return "Mot de passe invalide."
    if password:
        if not (8 <= len(password) <= 63) or not all(32 <= ord(c) <= 126 for c in password):
            return "Le mot de passe doit faire de 8 à 63 caractères ASCII imprimables (ou être vide)."
    return validate_hostname(hostname)
