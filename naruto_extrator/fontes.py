"""Encontra bundles do jogo: dentro de APKs (sem descompactar) ou soltos em pastas."""
import os
import zipfile

_ZIPS = {}


def _zip(path):
    z = _ZIPS.get(path)
    if z is None:
        z = _ZIPS[path] = zipfile.ZipFile(path)
    return z


def listar(entradas):
    """Devolve lista de (ref, tamanho, assinatura_cache). ref = 'apk::<apk>::<membro>' ou 'arq::<caminho>'."""
    refs = []
    for ent in entradas:
        if os.path.isfile(ent):
            arquivos = [ent]
        else:
            arquivos = [os.path.join(r, f) for r, _, fs in os.walk(ent) for f in fs]
        for p in sorted(arquivos):
            if p.lower().endswith('.apk'):
                st = os.stat(p)
                for zi in _zip(p).infolist():
                    n = zi.filename
                    if n.startswith('assets/bundle/') or n == 'assets/bin/Data/data.unity3d':
                        refs.append((f'apk::{p}::{n}', zi.file_size, f'{st.st_size}:{zi.CRC}'))
            else:
                try:
                    with open(p, 'rb') as f:
                        cab = f.read(8)
                    st = os.stat(p)
                except OSError:
                    continue
                if cab.startswith(b'Unity'):
                    refs.append((f'arq::{p}', st.st_size, f'{st.st_size}:{int(st.st_mtime)}'))
    return refs


def ler(ref):
    tipo, resto = ref.split('::', 1)
    if tipo == 'apk':
        apk, membro = resto.split('::', 1)
        return _zip(apk).read(membro)
    with open(resto, 'rb') as f:
        return f.read()
