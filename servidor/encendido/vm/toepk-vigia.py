#!/usr/bin/env python3
"""T'O EPK - vigia de la VM: al encenderse prende el servidor en Pterodactyl y, cuando lleva un rato sin jugadores,
lo detiene (guarda el mundo) y apaga la VM para no gastar credito.

Ajustes en /etc/toepk/vigia.conf (lo escribe instalar-vm.sh; la clave del panel queda solo ahi, permisos 600):
  PANEL=https://...   SERVER=217c29d3   KEY=ptlc_...   MINUTOS=15
Para trabajar en la VM sin que se apague:  sudo touch /etc/toepk/no-apagar   (y borrarlo al terminar)
Registro:  journalctl -u toepk-vigia -f
"""
import json
import os
import socket
import struct
import subprocess
import time
import urllib.request

CONF = "/etc/toepk/vigia.conf"
NO_APAGAR = "/etc/toepk/no-apagar"


def log(*a):
    print("[vigia]", *a, flush=True)


def conf():
    c = {}
    for line in open(CONF, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            c[k.strip()] = v.strip()
    return c


C = conf()
PANEL = C["PANEL"].rstrip("/")
SERVER = C["SERVER"]
KEY = C["KEY"]
MINUTOS = int(C.get("MINUTOS", "15"))
MC_PORT = int(C.get("MC_PORT", "25565"))


def api(method, path, body=None):
    req = urllib.request.Request(f"{PANEL}/api/client/servers/{SERVER}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + KEY, "Accept": "application/json",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def estado():
    """running / starting / stopping / offline, o None si el panel aun no responde"""
    try:
        return api("GET", "/resources")["attributes"]["current_state"]
    except Exception as e:  # noqa: BLE001
        log("panel sin respuesta:", str(e)[:120])
        return None


def power(signal):
    try:
        api("POST", "/power", {"signal": signal})
        log("panel:", signal)
    except Exception as e:  # noqa: BLE001
        log("no pude mandar", signal, str(e)[:120])


def _varint(n):
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def _read_varint(s):
    n = shift = 0
    while True:
        b = s.recv(1)
        if not b:
            raise OSError("cerrado")
        n |= (b[0] & 0x7F) << shift
        if not b[0] & 0x80:
            return n
        shift += 7


def jugadores():
    """jugadores conectados, o None si Minecraft no responde"""
    try:
        with socket.create_connection(("127.0.0.1", MC_PORT), timeout=3) as s:
            s.settimeout(5)
            hs = _varint(0) + _varint(763) + _varint(9) + b"127.0.0.1" + struct.pack(">H", MC_PORT) + _varint(1)
            s.sendall(_varint(len(hs)) + hs + _varint(1) + _varint(0))
            _read_varint(s)
            _read_varint(s)
            n = _read_varint(s)
            data = b""
            while len(data) < n:
                chunk = s.recv(n - len(data))
                if not chunk:
                    break
                data += chunk
            return int(json.loads(data.decode("utf-8", "replace")).get("players", {}).get("online", 0))
    except Exception:  # noqa: BLE001
        return None


def apagar():
    log("sin jugadores", MINUTOS, "min: detengo el servidor y apago la VM")
    power("stop")
    for _ in range(60):          # hasta 5 minutos para guardar el mundo
        time.sleep(5)
        if estado() == "offline":
            break
    else:
        log("no se detuvo a tiempo: lo fuerzo")
        power("kill")
        time.sleep(5)
    subprocess.run(["systemctl", "poweroff"], check=False)


def main():
    log(f"empieza (apaga tras {MINUTOS} min sin jugadores)")
    # 1) al encender: esperar al panel y prender Minecraft
    for _ in range(120):          # hasta 10 minutos
        st = estado()
        if st is not None:
            if st == "offline":
                power("start")
            break
        time.sleep(5)
    ultimo = time.time()          # la ultima vez que hubo alguien (o que el servidor aun cargaba)
    while True:
        time.sleep(60)
        if os.path.exists(NO_APAGAR):
            ultimo = time.time()
            continue
        st = estado()
        n = jugadores()
        if n is None and st in ("starting", None):
            ultimo = time.time()  # cargando: el reloj empieza cuando ya se puede entrar
            continue
        if n:
            ultimo = time.time()
            continue
        quieto = (time.time() - ultimo) / 60
        if quieto >= MINUTOS:
            apagar()
            return
        log(f"sin jugadores hace {quieto:.0f} min (estado {st})")


if __name__ == "__main__":
    main()
