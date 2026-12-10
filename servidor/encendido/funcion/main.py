"""T'O EPK - "timbre" para encender el servidor sin entrar a Google Cloud.

Corre en Cloud Run (Cloud Functions 2a gen.) con una cuenta de servicio que SOLO puede ver y encender la VM
toepk-server (rol propio toepkVmStarter: compute.instances.get + compute.instances.start, puesto en la VM, no en el
proyecto). No guarda claves: el token lo da Google a la cuenta de servicio.

  GET  /                   pagina para encender desde el navegador o el celular
  GET  /?accion=estado     {"vm": "...", "minecraft": "apagado|cargando|abriendo|listo", "jugadores": n, "max": n, "version": "...",
                            "nombres": [...], "desde": segundos encendida (o -1), "apagada_hace": segundos (o -1)}
  POST /?accion=encender   enciende la VM si esta apagada (lo usa el boton del juego y la pagina)

Variables: PROJECT, ZONE, VM, MC_HOST, MC_PORT (25565).
El apagado lo hace la propia VM (toepk-vigia) cuando lleva un rato sin jugadores.
"""
import json
import os
import re
import socket
import struct
import time

import functions_framework
import google.auth
import google.auth.transport.requests
import requests

PROJECT = os.environ["PROJECT"]
ZONE = os.environ["ZONE"]
VM = os.environ["VM"]
MC_HOST = os.environ.get("MC_HOST", "")
MC_PORT = int(os.environ.get("MC_PORT", "25565"))
API = f"https://compute.googleapis.com/compute/v1/projects/{PROJECT}/zones/{ZONE}/instances/{VM}"

_creds = None
_last_start = 0.0


def _token():
    global _creds
    if _creds is None:
        _creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    if not _creds.valid:
        _creds.refresh(google.auth.transport.requests.Request())
    return _creds.token


def _vm():
    r = requests.get(API, headers={"Authorization": "Bearer " + _token()}, timeout=15)
    r.raise_for_status()
    return r.json()


def _vm_status():
    return _vm().get("status", "?")


def _since(ts):
    """segundos desde una marca RFC3339 de Compute ("2026-12-10T10:53:01.123-08:00")"""
    if not ts:
        return -1
    try:
        from datetime import datetime, timezone
        return max(0, int((datetime.now(timezone.utc) - datetime.fromisoformat(ts)).total_seconds()))
    except Exception:  # noqa: BLE001
        return -1


def _vm_start():
    r = requests.post(API + "/start", headers={"Authorization": "Bearer " + _token()}, timeout=20)
    r.raise_for_status()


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


def _mc_status():
    """Server List Ping: None si no responde (apagado o cargando), si no (jugadores, max, version)."""
    if not MC_HOST:
        return None
    try:
        with socket.create_connection((MC_HOST, MC_PORT), timeout=3) as s:
            s.settimeout(4)
            host = MC_HOST.encode()
            hs = _varint(0) + _varint(763) + _varint(len(host)) + host + struct.pack(">H", MC_PORT) + _varint(1)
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
            st = json.loads(data.decode("utf-8", "replace"))
            p = st.get("players", {})
            names = [x.get("name", "") for x in (p.get("sample") or []) if isinstance(x, dict)][:12]
            desc = json.dumps(st.get("description", ""))
            return p.get("online", 0), p.get("max", 0), st.get("version", {}).get("name", ""), names, _ready(desc), _pack(desc)
    except Exception:
        return None


def _pack(desc):
    m = re.search(r"toepk:datos\|v=([0-9.]+)", desc)
    return m.group(1) if m else ""


def _ready(desc):
    """el servidor ya deja entrar: toepk 0.88.4+ lo marca con la insercion toepk:listo cuando termina de arrancar
    (antes de eso Forge responde a la lista pero rechaza con "Server is still starting!"). Sin los datos de T'O EPK
    aun es el estado provisional del arranque; con un toepk mas viejo, basta con que responda."""
    if "toepk:listo" in desc:
        return True
    v = _pack(desc)
    if not v:
        return False
    n = [int(x) for x in v.split(".")[:3] if x.isdigit()] + [0, 0, 0]
    return tuple(n[:3]) < (0, 88, 4)


def _estado():
    info = _vm()
    vm = info.get("status", "?")
    out = {"vm": vm, "minecraft": "apagado", "jugadores": 0, "max": 0, "version": "", "nombres": [],
           "desde": -1, "apagada_hace": -1, "pack": ""}
    if vm in ("RUNNING", "STAGING", "PROVISIONING"):
        out["desde"] = _since(info.get("lastStartTimestamp"))      # segundos desde que se encendio
    else:
        out["apagada_hace"] = _since(info.get("lastStopTimestamp"))
    if vm == "RUNNING":
        mc = _mc_status()
        if mc is None:
            out["minecraft"] = "cargando"
        else:
            out["jugadores"], out["max"], out["version"], out["nombres"], listo, out["pack"] = mc
            out["minecraft"] = "listo" if listo else "abriendo"
    elif vm in ("PROVISIONING", "STAGING"):
        out["minecraft"] = "cargando"
    return out


def _json(obj, code=200):
    return (json.dumps(obj, ensure_ascii=False), code,
            {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"})


@functions_framework.http
def main(request):
    global _last_start
    accion = request.args.get("accion", "")
    try:
        if accion == "estado":
            return _json(_estado())
        if accion == "encender":
            if request.method != "POST":
                return _json({"error": "usa POST"}, 405)
            vm = _vm_status()
            if vm in ("TERMINATED", "STOPPED"):
                if time.time() - _last_start < 20:
                    return _json({"ok": True, "mensaje": "Ya se esta encendiendo", "vm": "STAGING"})
                _vm_start()
                _last_start = time.time()
                return _json({"ok": True, "mensaje": "Encendiendo: en 3-4 minutos esta listo", "vm": "STAGING"})
            if vm == "STOPPING":
                return _json({"ok": False, "mensaje": "Se esta apagando: prueba en un minuto", "vm": vm}, 409)
            return _json({"ok": True, "mensaje": "Ya esta encendido", "vm": vm})
        return (PAGINA, 200, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"})
    except Exception as e:  # noqa: BLE001
        return _json({"error": str(e)[:200]}, 500)


PAGINA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>T'O EPK - servidor</title>
<style>
:root{--bg:#0f0a18;--panel:#1a1028;--line:#3a2a55;--txt:#f2e8ff;--mut:#b9a7d6;--acc:#c08aff;--gold:#f5c842;--ok:#7fe08a;--bad:#ff6b6b}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(circle at 50% 20%,#2a1745,var(--bg) 70%);
color:var(--txt);font:16px/1.4 system-ui,Segoe UI,Roboto,sans-serif}
.card{width:min(92vw,420px);background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:26px 24px;box-shadow:0 20px 60px #0008;text-align:center}
h1{margin:0 0 4px;font-size:22px;letter-spacing:.04em}h1 b{color:var(--acc)}.sub{color:var(--mut);font-size:13px;margin-bottom:22px}
.dot{width:14px;height:14px;border-radius:50%;display:inline-block;margin-right:8px;vertical-align:-1px;background:var(--mut)}
.st{font-size:20px;font-weight:600;margin:6px 0 4px}.det{color:var(--mut);font-size:14px;min-height:20px}
.bar{height:6px;background:#2a1a44;border-radius:4px;overflow:hidden;margin:16px 0 4px;display:none}.bar i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--acc),var(--gold));transition:width 1s linear}
button{margin-top:20px;width:100%;padding:14px;border:0;border-radius:10px;font-size:17px;font-weight:700;color:#1a1026;background:linear-gradient(var(--gold),#d9a82a);cursor:pointer}
button:disabled{background:#3a2a55;color:#8e7bb5;cursor:default}.ip{margin-top:16px;color:var(--mut);font-size:13px}.ip code{color:var(--txt);background:#0c0714;padding:2px 6px;border-radius:5px}
</style></head><body><div class="card">
<h1>T'<b>O</b> EPK</h1><div class="sub">Servidor de Minecraft</div>
<div class="st"><span class="dot" id="dot"></span><span id="st">Consultando...</span></div>
<div class="det" id="det"></div><div class="bar" id="bar"><i id="fill"></i></div>
<button id="btn" disabled>Encender servidor</button>
<div class="ip">Se apaga solo cuando nadie juega un rato.<br>IP: <code>__IP__</code></div>
</div><script>
const $=id=>document.getElementById(id);let since=0;
function show(e){const mc=e.minecraft;let c='var(--mut)',t='Apagado',d='Nadie lo está usando. Puedes encenderlo.';
 if(mc==='listo'){c='var(--ok)';t='Listo para jugar';d=e.jugadores+' de '+e.max+' jugadores conectados'+(e.nombres&&e.nombres.length?': '+e.nombres.join(', '):'');since=0}
 else if(mc==='cargando'||mc==='abriendo'||e.vm==='STAGING'||e.vm==='PROVISIONING'){c='var(--gold)';t='Encendiendo...';if(!since)since=Date.now();
  if(e.desde>=0)since=Date.now()-e.desde*1000;const s=Math.round((Date.now()-since)/1000);d=(mc==='abriendo'?'Abriendo el mundo, ya casi (':'Carga el modpack: suele tardar unos minutos (')+Math.floor(s/60)+':'+String(s%60).padStart(2,'0')+')';}
 else if(e.vm==='STOPPING'){c='var(--bad)';t='Apagándose';d='Espera un minuto y vuelve a encenderlo.'}
 $('dot').style.background=c;$('st').textContent=t;$('det').textContent=d;
 const loading=t==='Encendiendo...';$('bar').style.display=loading?'block':'none';
 if(loading)$('fill').style.width=Math.min(95,(Date.now()-since)/2400)+'%';
 $('btn').disabled=!(e.vm==='TERMINATED'||e.vm==='STOPPED');$('btn').textContent=$('btn').disabled?(mc==='listo'?'Encendido':'Espera...'):'Encender servidor';}
async function poll(){try{const r=await fetch('?accion=estado',{cache:'no-store'});show(await r.json())}catch(e){$('det').textContent='Sin respuesta, reintentando...'}}
$('btn').onclick=async()=>{$('btn').disabled=true;$('btn').textContent='Encendiendo...';since=Date.now();
 try{const r=await fetch('?accion=encender',{method:'POST'});const j=await r.json();$('det').textContent=j.mensaje||j.error||''}catch(e){}
 setTimeout(poll,3000)};
poll();setInterval(poll,5000);
</script></body></html>""".replace("__IP__", (MC_HOST + ("" if MC_PORT == 25565 else ":" + str(MC_PORT))) or "-")
