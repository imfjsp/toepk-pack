#!/bin/bash
# T'O EPK - instala el vigia en la VM (lo llama instalar.sh desde Cloud Shell).
#   sudo bash instalar-vm.sh <panel> <id-servidor> <minutos>     (la clave del panel llega por la entrada estandar)
set -euo pipefail
PANEL="$1"; SERVER="$2"; MIN="${3:-15}"
BASE=https://raw.githubusercontent.com/imfjsp/toepk-pack/main/servidor/encendido/vm
read -r KEY
[ -n "$KEY" ] || { echo "Falta la clave del panel"; exit 1; }
mkdir -p /opt/toepk /etc/toepk
curl -fsSL "$BASE/toepk-vigia.py" -o /opt/toepk/toepk-vigia.py
curl -fsSL "$BASE/toepk-vigia.service" -o /etc/systemd/system/toepk-vigia.service
chmod 755 /opt/toepk/toepk-vigia.py
umask 077
printf 'PANEL=%s\nSERVER=%s\nKEY=%s\nMINUTOS=%s\n' "$PANEL" "$SERVER" "$KEY" "$MIN" > /etc/toepk/vigia.conf
chmod 600 /etc/toepk/vigia.conf
# comprobar la clave antes de dejarlo andando
code=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $KEY" -H 'Accept: application/json' "$PANEL/api/client/servers/$SERVER/resources")
if [ "$code" != 200 ]; then echo "El panel rechazo la clave (HTTP $code). Revisa que sea una clave de cuenta (ptlc_...)."; exit 1; fi
systemctl daemon-reload
systemctl enable toepk-vigia.service
systemctl restart toepk-vigia.service
echo "Vigia instalado: apaga la VM tras $MIN min sin jugadores. Registro: journalctl -u toepk-vigia -f"
