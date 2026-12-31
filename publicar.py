# junta la diferencia con el jar publicado, comprueba que el resultado es identico y lo pone en los tres packs
import hashlib, json, os, subprocess, sys, zipfile, zlib
H, M = sys.argv[1:3]; OLD, NEW = '1.0.133', '1.0.133-r2'
d = zlib.decompress(open(H + '/diferencia.bin', 'rb').read()); k = d.index(b'\0'); j = json.loads(d[:k]); ins = d[k + 1:]
A = open(f'{M}/server/mods/toepk-{OLD}.jar', 'rb').read(); sha = lambda x: hashlib.sha256(x).hexdigest()
assert sha(A) == j['viejo'], 'el jar publicado no es el esperado'
B = b''.join((A if t == 0 else ins)[p:p + n] for t, p, n in j['ops'])
assert sha(B) == j['nuevo'], 'el jar no quedo identico'
os.makedirs('t/dist'); os.makedirs('t/res/assets/toepk'); J = f't/dist/toepk-{NEW}.jar'; open(J, 'wb').write(B)
open('t/res/assets/toepk/novedades.json', 'wb').write(zipfile.ZipFile(J).read('assets/toepk/novedades.json'))
print('jar identico', sha(B)); sys.stdout.flush()
sys.exit(subprocess.run([sys.executable, H + '/subir_packs.py', OLD, NEW, '--callado', M, 't/dist']).returncode)
