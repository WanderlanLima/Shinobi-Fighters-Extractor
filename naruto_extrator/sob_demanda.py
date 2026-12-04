"""Ninjas sob demanda: lista todos os ninjas do jogo pelo indice (inventario ou cache do extrator)
e monta as imagens de UM ninja so quando ele e aberto no hub.

Uso direto:  python -m naruto_extrator.sob_demanda 90003
"""
import argparse
import json
import os
import sys

from . import extrair as ex
from . import fontes, ponte


def _cache_extrator(saida):
    return os.path.join(saida, '.cache', 'indice.json')


def assinatura(saida):
    """Muda quando o inventario ou o cache do extrator mudam (para o hub saber quando recarregar)."""
    res = []
    for p in (os.path.join(ex.INVENTARIO_PADRAO, 'bundles.jsonl'), _cache_extrator(saida)):
        try:
            st = os.stat(p)
            res.append((st.st_size, int(st.st_mtime)))
        except OSError:
            res.append(None)
    return tuple(res)


def indice_completo(saida):
    """{ref: caminhos internos} juntando o inventario e o cache do extrator, sem repetir bundles."""
    m, vistos = {}, set()

    def por(ref, paths):
        k = ex.chave_bundle(ref, None)
        if k not in vistos:
            vistos.add(k)
            m[ref] = paths

    jl = os.path.join(ex.INVENTARIO_PADRAO, 'bundles.jsonl')
    if os.path.exists(jl):
        for linha in open(jl, encoding='utf-8'):
            try:
                r = json.loads(linha)
            except ValueError:
                continue
            if 'erro' not in r and r.get('container'):
                por(r['ref'], r['container'])
    try:
        c = json.load(open(_cache_extrator(saida)))
        for ref, info in c.get('bundles', {}).items():
            if info.get('paths'):
                por(ref, info['paths'])
    except (OSError, ValueError):
        pass
    return m


def classificar(saida):
    """(personagens {id: refs}, retratos {id: [(ref, caminho)]})."""
    idx = indice_completo(saida)
    personagens, retratos, _ = ex.classificar({r: {'paths': p} for r, p in idx.items()})
    return dict(personagens), dict(retratos)


def ids_do_jogo(saida):
    p, r = classificar(saida)
    return sorted(set(p) | set(r), key=lambda x: (len(x), x))


def preparar(pid, saida):
    """Monta as imagens de um ninja (se ainda nao foram montadas) e atualiza a biblioteca."""
    personagens, retratos = classificar(saida)
    if pid not in personagens and pid not in retratos:
        raise SystemExit(f'O ninja {pid} nao esta no indice. Rode o inventario ou uma extracao completa.')
    refs = personagens.get(pid) or [r for r, _ in retratos.get(pid, [])]
    try:
        fontes.ler(refs[0])  # confere se da para ler antes de criar pastas vazias
    except Exception as e:
        caminho = refs[0].split('::')[1]
        if ponte.restrito(fontes.real(caminho)):
            raise SystemExit(f'Nao consegui ler a pasta do jogo. O Shizuku esta ligado? ({e})'[:300])
        raise SystemExit(f'Nao encontrei os arquivos do jogo deste ninja ({caminho}). '
                         'Confira se o APK continua em Download/jogo e a copia em Download/jogo_baixado.'[:300])
    os.makedirs(saida, exist_ok=True)
    if retratos.get(pid):
        _, n = ex.processar_retratos((pid, retratos[pid], saida))
        print(f'{pid}: {n} retratos')
    if personagens.get(pid):
        _, st = ex.processar_personagem((pid, personagens[pid], saida, {'refazer': False, 'webp': False, 'fps': 30}))
        print(f'{pid}: {st}')
        if st == 'SEM ESPACO':
            raise SystemExit('Pouco espaco livre no celular (menos de 300 MB).')
    ex.gerar_biblioteca(saida)
    return 0


def main():
    ap = argparse.ArgumentParser(prog='naruto-abrir', description='Monta as imagens de um ninja.')
    ap.add_argument('id')
    ap.add_argument('--saida', '-s', default=ex.SAIDA_PADRAO)
    a = ap.parse_args()
    return preparar(a.id, a.saida)


if __name__ == '__main__':
    sys.exit(main())
