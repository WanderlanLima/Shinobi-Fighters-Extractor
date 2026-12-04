"""Encontra e le os arquivos do jogo: dentro de APKs (sem descompactar), soltos em pastas
ou direto de Android/data e Android/obb pela ponte (Shizuku ou ADB, ver ponte.py).

Espelhos: se a copia em Download/jogo_baixado foi apagada, os caminhos dela sao lidos da
pasta original do jogo pela ponte. Assim um inventario feito com a copia continua valendo.
"""
import os
import zipfile

from . import ponte

_ZIPS = {}

# copia (feita pelo naruto-copiar) -> pasta original do jogo
ESPELHOS = [('/sdcard/Download/jogo_baixado/data/', '/sdcard/Android/data/'),
            ('/sdcard/Download/jogo_baixado/obb/', '/sdcard/Android/obb/')]


def _zip(path):
    z = _ZIPS.get(path)
    if z is None:
        z = _ZIPS[path] = zipfile.ZipFile(path)
    return z


# ------------------------------------------------------------------ caminhos
def real(caminho):
    """Caminho que de fato vai ser lido (aplica os espelhos se a copia nao existe mais)."""
    if os.path.exists(caminho):
        return caminho
    for copia, orig in ESPELHOS:
        base = copia.rstrip('/')
        if caminho == base or caminho.startswith(copia):
            return orig.rstrip('/') + caminho[len(base):]
    return caminho


def usa_ponte(caminho):
    return ponte.restrito(real(caminho))


def existe(caminho):
    c = real(caminho)
    if ponte.restrito(c):
        return ponte.obter().tipo(c) is not None
    return os.path.exists(c)


def e_pasta(caminho):
    c = real(caminho)
    if ponte.restrito(c):
        return ponte.obter().tipo(c) == 'pasta'
    return os.path.isdir(c)


def e_arquivo(caminho):
    c = real(caminho)
    if ponte.restrito(c):
        return ponte.obter().tipo(c) == 'arquivo'
    return os.path.isfile(c)


def _arquivos_ponte(raiz):
    return ponte.obter().listar_arquivos(raiz)


def percorrer(raiz):
    """Como os.walk (raiz, subpastas, arquivos), tambem para pastas lidas pela ponte."""
    c = real(raiz)
    if not ponte.restrito(c):
        yield from os.walk(c)
        return
    pastas = {}
    for cam, _, _ in _arquivos_ponte(c):
        d, nome = os.path.split(cam)
        pastas.setdefault(d, []).append(nome)
    subs = {}
    for d in pastas:
        p = d
        while p != c and p.startswith(c):
            pai, nome = os.path.split(p)
            subs.setdefault(pai, set()).add(nome)
            p = pai
    for d in sorted(set(pastas) | set(subs)):
        yield d, sorted(subs.get(d, ())), sorted(pastas.get(d, []))


def tamanho(caminho):
    c = real(caminho)
    if ponte.restrito(c):
        d, nome = os.path.split(c)
        for n, _, tam in ponte.obter().listar_pasta(d):
            if n == nome:
                return tam
        raise FileNotFoundError(caminho)
    return os.path.getsize(c)


def ler_arquivo(caminho, n=None):
    """Bytes de um arquivo solto (ou so os primeiros n)."""
    c = real(caminho)
    if ponte.restrito(c):
        return ponte.obter().ler(c, n)
    with open(c, 'rb') as f:
        return f.read() if n is None else f.read(n)


def cabecalhos_da_pasta(raiz, n=16):
    """Para cada arquivo da pasta: (caminho, primeiros n bytes, tamanho, erro ou None).
    Pela ponte, pede os cabecalhos em lotes (um pedido por arquivo seria lento demais)."""
    c = real(raiz)
    if ponte.restrito(c):
        arquivos = _arquivos_ponte(c)
        cabs = ponte.obter().cabecalhos([a for a, tam, _ in arquivos if tam > 0], n)
        for cam, tam, _ in sorted(arquivos):
            yield cam, cabs.get(cam, b''), tam, None
        return
    for r, _, fs in os.walk(c):
        for nome in fs:
            p = os.path.join(r, nome)
            try:
                with open(p, 'rb') as f:
                    cab = f.read(n)
                yield p, cab, os.path.getsize(p), None
            except OSError as e:
                yield p, b'', 0, str(e)


# ------------------------------------------------------------------ bundles
def listar(entradas):
    """Devolve lista de (ref, tamanho, assinatura_cache). ref = 'apk::<apk>::<membro>' ou 'arq::<caminho>'."""
    refs = []
    for ent in entradas:
        ent_real = real(ent)
        if ponte.restrito(ent_real):
            refs += _listar_ponte(ent_real)
            continue
        if os.path.isfile(ent_real):
            arquivos = [ent_real]
        else:
            arquivos = [os.path.join(r, f) for r, _, fs in os.walk(ent_real) for f in fs]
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


def _listar_ponte(raiz):
    """Bundles de uma pasta bloqueada. APKs ali dentro sao ignorados (copie-os para Download)."""
    p = ponte.obter()
    tipo = p.tipo(raiz)
    if tipo is None:
        return []
    arquivos = _arquivos_ponte(raiz) if tipo == 'pasta' else \
        [(raiz, tam, 0) for n, _, tam in p.listar_pasta(os.path.dirname(raiz)) if n == os.path.basename(raiz)]
    cabs = ponte.cabecalhos_com_cache(arquivos)
    refs = []
    for cam, tam, mt in sorted(arquivos):
        if cabs.get(cam, b'').startswith(b'Unity'):
            refs.append((f'arq::{cam}', tam, f'{tam}:{mt}'))
    return refs


def ler(ref):
    tipo, resto = ref.split('::', 1)
    if tipo == 'apk':
        apk, membro = resto.split('::', 1)
        return _zip(real(apk)).read(membro)
    return ler_arquivo(resto)
