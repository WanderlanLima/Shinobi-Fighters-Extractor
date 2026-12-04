"""Extrator de sprites/animacoes do Naruto Mobile (com.tencent.KiHan).

Uso basico:  naruto-extrair
Veja todas as opcoes:  naruto-extrair --ajuda
"""
import argparse
import json
import math
import os
import re
import shutil
import sys
import time
import warnings
from collections import defaultdict
from multiprocessing import Pool

warnings.filterwarnings('ignore')

from . import fontes
from .khfs import to_unityfs

ENTRADA_PADRAO = '/sdcard/Download/jogo'
SAIDA_PADRAO = '/sdcard/Download/sprites'
VERSAO_INDICE = 1
ESPACO_MINIMO = 300 * 1024 * 1024  # para quando sobrar menos de 300 MB

RE_PLAYER = re.compile(r'^assets/player/([^/]+)/')
RE_RETRATO = re.compile(r'^assets/resources/common/(portrait[^/]*)/(\d+)(?:_\d+)?_portrait\.(?:png|prefab)$')
RE_QUADRO = re.compile(r'^(.*?)_?(\d{4})([A-Z]?)$')


# ----------------------------------------------------------------- utilidades
def _unitypy():
    warnings.simplefilter('ignore')
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = '2021.3.16f1'
    return UnityPy


def carregar(ref):
    return _unitypy().load(to_unityfs(fontes.ler(ref)))


def nome_seguro(s):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', s).strip(' .')
    return s or 'sem_nome'


def espaco_livre(pasta):
    return shutil.disk_usage(pasta).free


def fmt_tempo(seg):
    seg = int(seg)
    if seg < 60:
        return f'{seg}s'
    if seg < 3600:
        return f'{seg // 60}min {seg % 60:02d}s'
    return f'{seg // 3600}h {seg % 3600 // 60:02d}min'


MODO_JSON = bool(os.environ.get('NARUTO_JSON'))  # usado quando o hub controla o extrator


def evento(**dados):
    """No modo hub, manda uma linha JSON para a tela acompanhar."""
    if MODO_JSON:
        print('@@' + json.dumps(dados, ensure_ascii=False), flush=True)


class Progresso:
    def __init__(self, total, titulo):
        self.total, self.titulo, self.ini, self.feito = max(total, 1), titulo, time.time(), 0

    def passo(self, extra=''):
        self.feito += 1
        dec = time.time() - self.ini
        resta = dec / self.feito * (self.total - self.feito)
        pct = self.feito * 100 // self.total
        if MODO_JSON:
            evento(tipo='progresso', etapa=self.titulo.strip(), feito=self.feito, total=self.total,
                   pct=pct, faltam=fmt_tempo(resta), item=extra[:40])
            return
        barra = '#' * (pct // 5) + '-' * (20 - pct // 5)
        msg = f'\r  {self.titulo} [{barra}] {self.feito}/{self.total} ({pct}%) - faltam ~{fmt_tempo(resta)} {extra[:30]:<30}'
        sys.stdout.write(msg)
        sys.stdout.flush()
        if self.feito >= self.total:
            sys.stdout.write(f'\n  pronto em {fmt_tempo(dec)}\n')


# ----------------------------------------------------------------- indice
def _indexar_um(item):
    ref, assin = item
    try:
        env = carregar(ref)
        return ref, {'assin': assin, 'paths': list(env.container.keys())}
    except Exception as e:
        return ref, {'assin': assin, 'erro': repr(e)[:200]}


INVENTARIO_PADRAO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'inventario')


def chave_bundle(ref, tam):
    """Identifica o mesmo bundle lido de lugares diferentes (copia em Download ou pasta original)."""
    if ref.startswith('arq::'):
        p = ref[5:]
        i = p.find('/com.tencent.KiHan/')
        return ('arq', p[i:] if i >= 0 else p, tam)
    _, apk, membro = ref.split('::', 2)
    return ('apk', os.path.basename(apk), membro, tam)


def sem_repetidos(refs):
    """Se o mesmo bundle aparece na copia e na pasta original, fica so um (o mais rapido de ler)."""
    from . import ponte
    vistos, unicos = set(), []
    for r in sorted(refs, key=lambda x: ponte.restrito(x[0].split('::', 1)[1].split('::')[0])):
        k = chave_bundle(r[0], r[1])
        if k not in vistos:
            vistos.add(k)
            unicos.append(r)
    return unicos


def do_inventario(pasta=INVENTARIO_PADRAO):
    """{chave_bundle: caminhos} do inventario (naruto-inventario), se ja foi feito."""
    jl = os.path.join(pasta, 'bundles.jsonl')
    res = {}
    if not os.path.exists(jl):
        return res
    for linha in open(jl, encoding='utf-8'):
        try:
            r = json.loads(linha)
        except ValueError:
            continue
        if 'erro' not in r and 'container' in r:
            res[chave_bundle(r['ref'], r.get('tamanho'))] = r['container']
    return res


def montar_indice(refs, cache_path, processos):
    cache = {}
    if os.path.exists(cache_path):
        try:
            c = json.load(open(cache_path))
            if c.get('versao') == VERSAO_INDICE:
                cache = c['bundles']
        except Exception:
            pass
    faltam = [(r, a) for r, _, a in refs if cache.get(r, {}).get('assin') != a]
    novo = {r: cache[r] for r, _, a in refs if r in cache and cache[r].get('assin') == a}
    if faltam:
        inv = do_inventario()
        if inv:
            tam = {r: t for r, t, _ in refs}
            achados = 0
            for r, a in faltam:
                paths = inv.get(chave_bundle(r, tam[r]))
                if paths is not None:
                    novo[r] = {'assin': a, 'paths': paths}
                    achados += 1
            if achados:
                print(f'Usando o inventario ja feito: {achados} bundles nao precisam ser abertos de novo.')
                faltam = [(r, a) for r, a in faltam if r not in novo]
                _salvar_indice(cache_path, novo)
    if faltam:
        print(f'Etapa 1/2: abrindo e catalogando {len(faltam)} bundles (so na primeira vez)...')
        prog = Progresso(len(faltam), 'indexando')
        with Pool(processos) as p:
            for i, (r, info) in enumerate(p.imap_unordered(_indexar_um, faltam, chunksize=4)):
                novo[r] = info
                prog.passo()
                if i % 300 == 0:
                    _salvar_indice(cache_path, novo)
        _salvar_indice(cache_path, novo)
    else:
        print('Etapa 1/2: catalogo ja existe (usando o salvo).')
    return novo


def _salvar_indice(path, bundles):
    tmp = path + '.tmp'
    json.dump({'versao': VERSAO_INDICE, 'bundles': bundles}, open(tmp, 'w'))
    os.replace(tmp, path)


def classificar(indice):
    personagens = defaultdict(list)   # id -> refs de sequencepack/modelo
    retratos = defaultdict(list)      # id -> [(ref, path)]
    outros = []                        # (ref, primeiro path)
    for ref, info in indice.items():
        paths = info.get('paths') or []
        alvo = None
        for p in paths:
            m = RE_PLAYER.match(p)
            if m:
                alvo = m.group(1)
                break
        if alvo:
            personagens[alvo].append(ref)
            continue
        ret = [(RE_RETRATO.match(p), p) for p in paths]
        ret = [(m.group(2), p) for m, p in ret if m]
        if ret:
            for i, p in ret:
                retratos[i].append((ref, p))
            continue
        if 'erro' not in info:
            outros.append((ref, paths[0] if paths else ''))
    return personagens, retratos, outros


# ----------------------------------------------------------------- personagens
def _montar_animacoes(sprites):
    """sprites: {nome: (PIL.Image, pivo_x, pivo_y, w, h, off_x, off_y)}.
    Agrupa pedacos (sufixo B/C) em quadros e quadros em animacoes."""
    anims = defaultdict(lambda: defaultdict(list))
    for nome, dados in sprites.items():
        m = RE_QUADRO.match(nome)
        if m:
            anims[m.group(1) or nome][int(m.group(2))].append((m.group(3), dados))
        else:
            anims[nome][0].append(('', dados))
    return anims


def _posicoes(pecas):
    """Posicao (x, y em coordenadas de imagem, origem = pe do personagem) de cada pedaco."""
    out = []
    for _, (im, px, py, w, h, ox, oy) in sorted(pecas, key=lambda t: t[0]):
        esq = -px * w + ox
        base = -py * h + oy
        topo = base + im.height
        out.append((im, round(esq), round(-topo)))
    return out


def processar_personagem(args):
    pid, refs, saida, opcoes = args
    from PIL import Image
    pasta = os.path.join(saida, 'personagens', nome_seguro(pid))
    meta_path = os.path.join(pasta, 'personagem.json')
    if os.path.exists(meta_path) and not opcoes['refazer']:
        return pid, 'ja existia'
    if espaco_livre(saida) < ESPACO_MINIMO:
        return pid, 'SEM ESPACO'
    os.makedirs(pasta, exist_ok=True)
    sprites, folhas, outras = {}, [], []
    for ref in refs:
        try:
            env = carregar(ref)
        except Exception as e:
            continue
        for o in env.objects:
            t = o.type.name
            if t not in ('Sprite', 'Texture2D'):
                continue
            try:
                x = o.read()
                if t == 'Texture2D':
                    if x.m_Width == 0:
                        continue
                    destino = 'folhas' if 'pack' in x.m_Name.lower() else 'texturas'
                    os.makedirs(os.path.join(pasta, destino), exist_ok=True)
                    arq = f'{destino}/{nome_seguro(x.m_Name)}.png'
                    x.image.save(os.path.join(pasta, arq))
                    (folhas if destino == 'folhas' else outras).append(arq)
                else:
                    rd = x.m_RD
                    sprites[x.m_Name] = (x.image, x.m_Pivot.x, x.m_Pivot.y, x.m_Rect.width,
                                         x.m_Rect.height, rd.textureRectOffset.x, rd.textureRectOffset.y)
            except Exception:
                continue

    animacoes = []
    for anome, quadros in sorted(_montar_animacoes(sprites).items()):
        nums = sorted(quadros)
        pos = {n: _posicoes(quadros[n]) for n in nums}
        xs0 = min(x for n in nums for _, x, _ in pos[n])
        ys0 = min(y for n in nums for _, _, y in pos[n])
        xs1 = max(x + im.width for n in nums for im, x, _ in pos[n])
        ys1 = max(y + im.height for n in nums for im, _, y in pos[n])
        W, H = xs1 - xs0, ys1 - ys0
        if W <= 0 or H <= 0 or W * H > 4096 * 4096:
            continue
        sub = f'animacoes/{nome_seguro(anome)}'
        os.makedirs(os.path.join(pasta, sub), exist_ok=True)
        gaps = [b - a for a, b in zip(nums, nums[1:]) if b > a]
        gap_padrao = min(gaps) if gaps else 1
        lista, imgs = [], []
        for i, n in enumerate(nums):
            tela = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            for im, x, y in pos[n]:
                tela.alpha_composite(im.convert('RGBA'), (x - xs0, y - ys0))
            arq = f'{sub}/{n:04d}.png'
            tela.save(os.path.join(pasta, arq))
            dur = (nums[i + 1] - n) if i + 1 < len(nums) else gap_padrao
            lista.append({'arquivo': arq, 'numero': n, 'duracao': max(1, dur)})
            if opcoes['webp']:
                imgs.append(tela)
        if opcoes['webp'] and imgs:
            fps = opcoes['fps']
            imgs[0].save(os.path.join(pasta, sub + '.webp'), save_all=True, append_images=imgs[1:],
                         duration=[round(q['duracao'] * 1000 / fps) for q in lista], loop=0, lossless=True)
        animacoes.append({'nome': anome, 'largura': W, 'altura': H,
                          'origem': [-xs0, -ys0], 'quadros': lista})

    retratos = sorted(os.path.join('retratos', f) for f in os.listdir(os.path.join(pasta, 'retratos'))) \
        if os.path.isdir(os.path.join(pasta, 'retratos')) else []
    meta = {'id': pid, 'fps': opcoes['fps'], 'animacoes': animacoes, 'folhas': sorted(folhas),
            'texturas': sorted(outras), 'retratos': retratos}
    json.dump(meta, open(meta_path, 'w'), ensure_ascii=False, indent=1)
    return pid, f'{len(animacoes)} animacoes'


def processar_retratos(args):
    pid, itens, saida = args
    pasta = os.path.join(saida, 'personagens', nome_seguro(pid), 'retratos')
    os.makedirs(pasta, exist_ok=True)
    feitos = 0
    for ref, path in itens:
        try:
            env = carregar(ref)
        except Exception:
            continue
        base = nome_seguro(path.split('/')[-2] + '_' + os.path.splitext(path.split('/')[-1])[0])
        for o in env.objects:
            if o.type.name != 'Texture2D':
                continue
            try:
                x = o.read()
                if x.m_Width:
                    x.image.save(os.path.join(pasta, f'{base}_{nome_seguro(x.m_Name)}.png'))
                    feitos += 1
            except Exception:
                pass
    return pid, feitos


def processar_outro(args):
    ref, path, saida = args
    if espaco_livre(saida) < ESPACO_MINIMO:
        return ref, 'SEM ESPACO'
    rel = path[len('assets/'):] if path.startswith('assets/') else (path or 'sem_caminho')
    rel = os.path.dirname(rel.replace('resources/', '', 1))
    pasta = os.path.join(saida, 'outros', *[nome_seguro(p) for p in rel.split('/') if p])
    try:
        env = carregar(ref)
    except Exception as e:
        return ref, 'erro'
    n = 0
    for o in env.objects:
        if o.type.name != 'Texture2D':
            continue
        try:
            x = o.read()
            if not x.m_Width:
                continue
            os.makedirs(pasta, exist_ok=True)
            x.image.save(os.path.join(pasta, nome_seguro(x.m_Name) + '.png'))
            n += 1
        except Exception:
            pass
    return ref, n


# ----------------------------------------------------------------- biblioteca
def gerar_biblioteca(saida):
    """Gera biblioteca.json (lido pelo player) e o nomes.json editavel."""
    base = os.path.join(saida, 'personagens')
    nomes_path = os.path.join(saida, 'nomes.json')
    nomes = json.load(open(nomes_path)) if os.path.exists(nomes_path) else {}
    lista = []
    for pid in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        pasta = os.path.join(base, pid)
        meta_path = os.path.join(pasta, 'personagem.json')
        if os.path.exists(meta_path):
            meta = json.load(open(meta_path))
        else:
            meta = {'id': pid, 'animacoes': [], 'folhas': [], 'texturas': []}
        rdir = os.path.join(pasta, 'retratos')
        meta['retratos'] = sorted('retratos/' + f for f in os.listdir(rdir)) if os.path.isdir(rdir) else []
        json.dump(meta, open(meta_path, 'w'), ensure_ascii=False, indent=1)
        capa = meta['retratos'][0] if meta['retratos'] else None
        if not capa and meta['animacoes']:
            idle = [a for a in meta['animacoes'] if a['nome'].lower().startswith('idle')] or meta['animacoes']
            capa = idle[0]['quadros'][0]['arquivo']
        nomes.setdefault(pid, '')
        lista.append({'id': pid, 'capa': capa, 'animacoes': len(meta['animacoes']),
                      'imagens': len(meta['retratos']) + len(meta['folhas']) + len(meta.get('texturas', []))})
    json.dump(nomes, open(nomes_path, 'w'), ensure_ascii=False, indent=1)

    outros = []
    odir = os.path.join(saida, 'outros')
    if os.path.isdir(odir):
        for r, _, fs in os.walk(odir):
            imgs = sorted(f for f in fs if f.endswith('.png'))
            if imgs:
                rel = os.path.relpath(r, saida)
                outros.append({'pasta': rel, 'arquivos': imgs})
    json.dump({'gerado': time.strftime('%Y-%m-%d %H:%M'), 'personagens': lista},
              open(os.path.join(saida, 'biblioteca.json'), 'w'), ensure_ascii=False)
    json.dump({'pastas': sorted(outros, key=lambda o: o['pasta'])},
              open(os.path.join(saida, 'outros.json'), 'w'), ensure_ascii=False)
    return len(lista), sum(len(o['arquivos']) for o in outros)


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(prog='naruto-extrair', add_help=False,
                                 description='Extrai sprites e animacoes do Naruto Mobile.')
    ap.add_argument('--ajuda', '-h', action='help', help='mostra esta ajuda')
    ap.add_argument('--entrada', '-e', action='append',
                    help=f'APK ou pasta com APKs/bundles (pode repetir). Padrao: {ENTRADA_PADRAO}')
    ap.add_argument('--saida', '-s', default=SAIDA_PADRAO, help=f'pasta de saida. Padrao: {SAIDA_PADRAO}')
    ap.add_argument('--tudo', action='store_true',
                    help='tambem extrai TODAS as outras imagens (menus, efeitos...). Ocupa muito espaco!')
    ap.add_argument('--webp', action='store_true', help='tambem salva cada animacao como WebP animado')
    ap.add_argument('--fps', type=int, default=30, help='quadros por segundo base das animacoes (padrao 30)')
    ap.add_argument('--so', action='append', help='extrai so este(s) personagem(ns) (ID)')
    ap.add_argument('--refazer', action='store_true', help='refaz personagens que ja foram extraidos')
    ap.add_argument('--processos', type=int, default=3, help='quantos nucleos usar (padrao 3)')
    a = ap.parse_args()

    entradas = a.entrada or [ENTRADA_PADRAO]
    os.makedirs(a.saida, exist_ok=True)
    cache_dir = os.path.join(a.saida, '.cache')
    os.makedirs(cache_dir, exist_ok=True)
    livre = espaco_livre(a.saida)
    print(f'Espaco livre no aparelho: {livre / 2**30:.1f} GB')
    if livre < ESPACO_MINIMO:
        print('Pouco espaco livre (menos de 300 MB). Libere espaco e tente de novo.')
        return 1

    print('Procurando arquivos do jogo em:', ', '.join(entradas))
    refs = sem_repetidos(fontes.listar(entradas))
    if not refs:
        print('Nenhum APK ou bundle encontrado.')
        return 1
    print(f'  {len(refs)} bundles encontrados.')
    indice = montar_indice(refs, os.path.join(cache_dir, 'indice.json'), a.processos)
    personagens, retratos, outros = classificar(indice)
    if a.so:
        personagens = {k: v for k, v in personagens.items() if k in a.so}
        retratos = {k: v for k, v in retratos.items() if k in a.so}
    print(f'  {len(personagens)} personagens com animacao, {len(retratos)} com retrato, '
          f'{len(outros)} bundles de outras imagens.')

    print('Etapa 2/2: extraindo...')
    with Pool(a.processos) as p:
        if retratos:
            prog = Progresso(len(retratos), 'retratos  ')
            for pid, _ in p.imap_unordered(processar_retratos, [(k, v, a.saida) for k, v in retratos.items()]):
                prog.passo(pid)
        opcoes = {'refazer': a.refazer, 'webp': a.webp, 'fps': a.fps}
        sem_espaco = False
        if personagens:
            prog = Progresso(len(personagens), 'personagens')
            for pid, st in p.imap_unordered(processar_personagem,
                                            [(k, v, a.saida, opcoes) for k, v in sorted(personagens.items())]):
                prog.passo(f'{pid}: {st}')
                sem_espaco |= st == 'SEM ESPACO'
        if a.tudo and outros and not sem_espaco:
            prog = Progresso(len(outros), 'outras img')
            for _, st in p.imap_unordered(processar_outro, [(r, pth, a.saida) for r, pth in outros], chunksize=4):
                prog.passo()
                sem_espaco |= st == 'SEM ESPACO'
    if sem_espaco:
        print('\nATENCAO: o espaco livre acabou (< 300 MB) e parte da extracao foi pulada.')
    np_, no = gerar_biblioteca(a.saida)
    print(f'\nConcluido! {np_} personagens, {no} outras imagens em {a.saida}')
    evento(tipo='fim', personagens=np_, outras=no, sem_espaco=sem_espaco)
    print(f'Para dar nomes aos personagens, edite {os.path.join(a.saida, "nomes.json")}')
    print('Para ver tudo, rode:  naruto-hub')
    return 0


if __name__ == '__main__':
    sys.exit(main())
