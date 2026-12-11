#!/usr/bin/env python3
"""T'O EPK - vigia de la VM: al encenderse prende el servidor de Minecraft y, cuando lleva un rato sin jugadores,
lo detiene (guarda el mundo) y apaga la VM para no gastar credito.

Habla con Wings (el demonio de Pterodactyl) en la propia VM, con el token que ya esta en /etc/pterodactyl/config.yml:
no necesita ninguna clave aparte.
Ajustes en /etc/toepk/vigia.conf:  MINUTOS=10   SERVER=217c29d3 (prefijo del id del servidor en el panel)
Para trabajar en la VM sin que se apague:  sudo touch /etc/toepk/no-apagar   (y borrarlo al terminar)
Registro:  journalctl -u toepk-vigia -f
A mano:    sudo python3 /opt/toepk/toepk-vigia.py estado | encender | reiniciar | detener
"""
import json
import os
import re
import socket
import ssl
import struct
import subprocess
import time
import urllib.request

CONF = "/etc/toepk/vigia.conf"
NO_APAGAR = "/etc/toepk/no-apagar"
WINGS_CONF = "/etc/pterodactyl/config.yml"


def log(*a):
    print("[vigia]", *a, flush=True)


def conf():
    c = {}
    if os.path.exists(CONF):
        for line in open(CONF, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                c[k.strip()] = v.strip()
    return c


C = conf()
MINUTOS = int(C.get("MINUTOS", "10"))
SERVER = C.get("SERVER", "217c29d3")
MC_PORT = int(C.get("MC_PORT", "25565"))
_ctx = ssl.create_default_context()
_ctx.check_hostname = False
_ctx.verify_mode = ssl.CERT_NONE        # es la propia maquina (127.0.0.1): el certificado es del nombre publico
_uuid = None


def wings():
    """(url base, token) leidos de la configuracion de Wings"""
    t = open(WINGS_CONF, encoding="utf-8").read()
    token = re.search(r'^token:\s*"?([^"\n]+)"?', t, re.M).group(1).strip()
    api = t[t.index("\napi:"):] if "\napi:" in t else t
    port = int(re.search(r'^\s+port:\s*(\d+)', api, re.M).group(1))
    m = re.search(r'ssl:\s*\n\s+enabled:\s*(true|false)', api)
    scheme = "https" if m and m.group(1) == "true" else "http"
    return f"{scheme}://127.0.0.1:{port}", token


def api(method, path, body=None):
    base, token = wings()
    req = urllib.request.Request(base + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + token, "Accept": "application/json",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20, context=_ctx) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def uuid():
    global _uuid
    if _uuid is None:
        for s in api("GET", "/api/servers"):
            u = s.get("configuration", {}).get("uuid") or s.get("uuid", "")
            if u.startswith(SERVER):
                _uuid = u
                break
        if _uuid is None:
            raise RuntimeError("Wings no tiene el servidor " + SERVER)
    return _uuid


def estado():
    """running / starting / stopping / offline, o None si Wings aun no responde"""
    try:
        return api("GET", f"/api/servers/{uuid()}").get("state")
    except Exception as e:  # noqa: BLE001
        log("Wings sin respuesta:", str(e)[:140])
        return None


def power(action):
    try:
        api("POST", f"/api/servers/{uuid()}/power", {"action": action})
        log("servidor:", action)
    except Exception as e:  # noqa: BLE001
        log("no pude mandar", action, str(e)[:140])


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
    # 1) al encender: esperar a Wings y prender Minecraft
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
    import sys
    # a mano:  sudo python3 /opt/toepk/toepk-vigia.py estado | encender | reiniciar | detener
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "estado":
        print("servidor:", estado(), "| jugadores:", jugadores())
    elif cmd in ("encender", "reiniciar", "detener"):
        power({"encender": "start", "reiniciar": "restart", "detener": "stop"}[cmd])
    else:
        main()
