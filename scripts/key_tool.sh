#!/usr/bin/env bash
# Outils clé T-Dongle-S3 : port | info | backup [fichier] | build | erase | flash | restore fichier
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKETCH="$ROOT/firmware/t-dongle-s3/BerninaKey"

port() {
  if [[ -n "${PORT:-}" ]]; then echo "$PORT"; return; fi
  local ports=(/dev/cu.usbmodem*)
  if [[ ! -e "${ports[0]}" ]]; then
    echo "Aucun port /dev/cu.usbmodem* trouvé. Maintenez le bouton BOOT enfoncé en branchant la clé." >&2
    exit 1
  fi
  if [[ ${#ports[@]} -ne 1 ]]; then
    echo "Plusieurs ports : ${ports[*]}. Choisissez avec PORT=/dev/cu.usbmodemXXXX." >&2
    exit 1
  fi
  echo "${ports[0]}"
}

confirmer() {  # $1 = port
  echo "Port : $1"
  ioreg -p IOUSB -l 2>/dev/null | grep -iE '"(USB Product Name|kUSBProductString)"' | sort -u || true
  read -r -p "Opération destructive sur la mémoire flash. Tapez « oui » pour continuer : " rep
  [[ "$rep" == "oui" ]] || { echo "Annulé."; exit 1; }
}

cmd="${1:-}"; shift || true
case "$cmd" in
  port) port ;;
  info) esptool --chip esp32s3 -p "$(port)" flash-id ;;
  backup)
    out="${1:-$ROOT/firmware/backups/tdongle-$(date +%Y-%m-%d).bin}"
    mkdir -p "$(dirname "$out")"
    esptool --chip esp32s3 -p "$(port)" read-flash 0 ALL "$out"
    shasum -a 256 "$out" ;;
  # Dossier de build vidé à chaque fois : arduino-cli reste bloqué (résolution des bibliothèques) s'il le réutilise.
  build) rm -rf "$SKETCH/build/obj"; arduino-cli compile --profile tdongle --build-path "$SKETCH/build/obj" --export-binaries "$SKETCH" ;;
  erase) p="$(port)"; confirmer "$p"; esptool --chip esp32s3 -p "$p" erase-flash ;;
  flash)
    bin="$SKETCH/build/esp32.esp32.esp32s3/BerninaKey.ino.merged.bin"; [[ -f "$bin" ]] || bin=""
    [[ -n "$bin" ]] || { echo "Binaire introuvable : lancez d'abord « key_tool.sh build »." >&2; exit 1; }
    p="$(port)"; confirmer "$p"
    esptool --chip esp32s3 -p "$p" write-flash 0x0 "$bin" ;;
  restore)
    [[ -f "${1:-}" ]] || { echo "Usage : key_tool.sh restore fichier.bin" >&2; exit 1; }
    p="$(port)"; confirmer "$p"
    esptool --chip esp32s3 -p "$p" write-flash 0x0 "$1" ;;
  *) echo "Usage : key_tool.sh {port|info|backup [fichier]|build|erase|flash|restore fichier}" >&2; exit 1 ;;
esac
