#!/bin/bash
# T'O EPK - instala (o actualiza) el vigia en la VM:   sudo bash instalar-vm.sh [minutos] [id-servidor]
# Usa el token de Wings que ya esta en la VM: no hace falta ninguna clave.
set -euo pipefail
MIN="${1:-10}"; SERVER="${2:-217c29d3}"
BASE=https://raw.githubusercontent.com/imfjsp/toepk-pack/main/servidor/encendido/vm
[ -f /etc/pterodactyl/config.yml ] || { echo "No encuentro Wings (/etc/pterodactyl/config.yml)"; exit 1; }
mkdir -p /opt/toepk /etc/toepk
curl -fsSL "$BASE/toepk-vigia.py" -o /opt/toepk/toepk-vigia.py
curl -fsSL "$BASE/toepk-vigia.service" -o /etc/systemd/system/toepk-vigia.service
chmod 755 /opt/toepk/toepk-vigia.py
printf 'MINUTOS=%s\nSERVER=%s\n' "$MIN" "$SERVER" > /etc/toepk/vigia.conf
# comprobar que Wings responde y conoce el servidor antes de dejarlo andando
python3 - <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("v", "/opt/toepk/toepk-vigia.py"); v = importlib.util.module_from_spec(spec); spec.loader.exec_module(v)
print("Servidor:", v.uuid(), "estado:", v.estado())
PY
systemctl daemon-reload
systemctl enable toepk-vigia.service
systemctl restart toepk-vigia.service
echo "Vigia instalado: apaga la VM tras $MIN min sin jugadores. Registro: journalctl -u toepk-vigia -f"
