#!/bin/bash
# T'O EPK: despues de agrandar el disco en Google Cloud, hace que Ubuntu use el espacio nuevo, sin reiniciar.
# Uso (SSH de la VM): bash <(curl -sL https://raw.githubusercontent.com/imfjsp/toepk-pack/main/servidor/agrandar-disco.sh)
set -e
ROOT=$(findmnt -n -o SOURCE /)
DISK=/dev/$(lsblk -no pkname "$ROOT")
PART=$(cat "/sys/class/block/$(basename "$ROOT")/partition")
echo "[toepk] raiz $ROOT (disco $DISK, particion $PART). Antes:"
df -h /
sudo growpart "$DISK" "$PART" || echo "[toepk] growpart: nada que agrandar"
if [ "$(findmnt -n -o FSTYPE /)" = "xfs" ]; then sudo xfs_growfs /; else sudo resize2fs "$ROOT"; fi
echo "[toepk] Despues:"
df -h /
echo "[toepk] LISTO-DISCO"
