"""Pone un jar nuevo de toepk en los packs y comprueba todos los hashes.
Uso:  python3 subir_packs.py <viejo> <nuevo> [--servidor] [--callado] [repo] [carpeta dist]
<viejo> y <nuevo> son lo que va entre "toepk-" y ".jar": 1.0.132, o 1.0.132-r2.

Actualizacion para todos (cambia la version):  subir_packs.py 1.0.132 1.0.133
   full, lite y server, y copia las novedades a la raiz del repo: eso es lo que enciende "Actualizar" en el menu.
Solo del servidor:  bash build.sh r2 ; subir_packs.py 1.0.132 1.0.132-r2 --servidor
   solo server/. No toca full, lite ni novedades: a los jugadores no les sale nada.
--callado: los tres packs sin aviso (algo pequeno del cliente que puede esperar a que abran el juego otra vez).
Al final debe decir "bad 0"; si no, no publicar."""
import hashlib, json, os, re, shutil, sys
flags = [a for a in sys.argv[1:] if a.startswith('--')]; pos = [a for a in sys.argv[1:] if not a.startswith('--')]
if len(pos) < 2 or set(flags) - {'--servidor', '--callado'}: sys.exit(__doc__)
OLD, NEW = pos[:2]; R = pos[2] if len(pos) > 2 else '/home/claude/toepk-pack'; DIST = pos[3] if len(pos) > 3 else '/home/claude/dev/dist'
J = os.path.join(DIST, f'toepk-{NEW}.jar'); base = lambda v: v.split('-')[0]; quiet = bool(flags)
assert quiet == (base(OLD) == base(NEW)) or '--callado' in flags, 'la version cambia solo si es para todos; si es solo del servidor, usa -rN y --servidor'
if '--servidor' in flags: assert base(OLD) == base(NEW), 'solo servidor: la version no cambia'
h = lambda p, a='sha256': hashlib.new(a, open(p, 'rb').read()).hexdigest()
total = 0
for e in (('server',) if '--servidor' in flags else ('full', 'lite', 'server')):
    d = f'{R}/{e}'; ix = f'{d}/index.toml'; s = open(ix).read(); m0 = re.search(r'file = "mods/toepk-([0-9][^"]*)\.jar"', s); have = m0[1]
    if have != OLD and not (e == 'server' and base(have) == base(OLD)): sys.exit(f'{e}: tiene la {have}, no la {OLD}')
    s, n = re.subn(r'(file = "mods/toepk-)' + re.escape(have) + r'(\.jar"\nhash = ")[0-9a-f]+', lambda m: m[1] + NEW + m[2] + h(J), s); assert n == 1
    p = f'{d}/pack.toml'; t = open(p).read()
    os.remove(f'{d}/mods/toepk-{have}.jar'); shutil.copy(J, f'{d}/mods/toepk-{NEW}.jar'); os.chmod(f'{d}/mods/toepk-{NEW}.jar', 0o644)
    open(ix, 'w').write(s)
    t2 = re.sub(r'(\[index\][^\[]*?hash = ")[0-9a-f]+', lambda m: m[1] + h(ix), t, flags=re.S); t2 = re.sub(r'(?m)^version = ".*?"', f'version = "{base(NEW)}"', t2, count=1); assert t2 != t
    open(p, 'w').write(t2)
    bad = c = 0
    for m in re.finditer(r'\[\[files\]\]\n(.*?)(?=\n\[\[|\Z)', s, re.S):
        b = m[1]; f = re.search(r'file = "(.*?)"', b)[1]; k = re.search(r'\nhash = "(.*?)"', b)[1]; a = re.search(r'hash-format = "(.*?)"', b); c += 1
        if not os.path.exists(f'{d}/{f}') or h(f'{d}/{f}', a[1] if a else 'sha256') != k: bad += 1; print('MAL', f)
    total += bad; print(e, c, 'bad', bad)
if not quiet:
    nv = os.path.join(DIST, '..', 'res/assets/toepk/novedades.json'); assert json.load(open(nv))['latest'] == NEW, 'novedades.json no es de esta version'
    shutil.copy(nv, f'{R}/novedades.json'); print('novedades', NEW)
sys.exit(1 if total else 0)
