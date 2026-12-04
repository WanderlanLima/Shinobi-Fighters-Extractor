"""naruto-exportar: exporta um ninja para o Godot 4 (etapas 1 a 5 do inventario/RELATORIO.md).

Somente leitura nos arquivos do jogo. Tudo vai para ./exportado/<ID>/.
Precisa do inventario pronto (naruto-inventario tudo + naruto-inventario cabs).

Etapas:
  1 sprites      PNG de cada quadro + pivo/rect/PPU (sprites.json)
  2 animacoes    AnimationClips do ator -> tempos reais por quadro; cena Godot (.tscn) com AnimationPlayer
  3 tabelas      ficha do ninja (ActorConfig), habilidades/golpes (SkillGroupConfig2), tremor de camera
  4 efeitos      prefabs de efeito -> JSON completo + texturas + cena Godot aproximada
  5 audio/video  bancos FMOD -> .ogg, videos <ID>*.mp4
"""
import argparse
import collections
import json
import math
import os
import re
import shutil
import sys
import time
import zlib

from . import fontes
from . import inventario as inv

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAIDA_PADRAO = os.path.join(RAIZ, 'exportado')
INVENTARIO_PADRAO = os.path.join(RAIZ, 'inventario')
PPU_GODOT = 100.0  # 1 unidade Unity = 100 px (PPU dos sprites do jogo)
ESPACO_MINIMO = 300 * 2**20

# ----------------------------------------------------------------- indice de bundles e dependencias


def prioridade(ref):
    """Versao mais nova primeiro: hotfix 1.80.80.8 > pacote 999 > apkupdate > base.apk."""
    if '/files/1.80.80.8/' in ref:
        return 0
    if '/files/999/' in ref:
        return 1
    if 'apkupdate' in ref:
        return 2
    if ref.startswith('arq::'):
        return 3
    return 4


class Indice:
    def __init__(self, pasta_inv):
        if not os.path.exists(os.path.join(pasta_inv, 'bundles.jsonl')):
            sys.exit('Inventario nao encontrado. Rode  naruto-inventario tudo  antes.')
        self.regs = [r for r in inv.ler_bundles(pasta_inv) if 'erro' not in r]
        self.por_container = collections.defaultdict(list)
        for r in self.regs:
            for c in r.get('container', []):
                self.por_container[c].append(r['ref'])
        for v in self.por_container.values():
            v.sort(key=prioridade)
        self.cabs = inv.ler_cabs(pasta_inv)
        if not self.cabs:
            sys.exit('Indice de nomes internos nao encontrado. Rode  naruto-inventario cabs  antes.')
        for v in self.cabs.values():
            v.sort(key=prioridade)
        self._envs = collections.OrderedDict()
        self.faltando = collections.Counter()

    def ref(self, container):
        v = self.por_container.get(container)
        return v[0] if v else None

    def containers(self, regex):
        rx = re.compile(regex)
        return sorted(c for c in self.por_container if rx.search(c))

    def env(self, ref):
        e = self._envs.get(ref)
        if e is None:
            e = inv.carregar_bytes(fontes.ler(ref))
            self._envs[ref] = e
            while len(self._envs) > 24:
                self._envs.popitem(last=False)
        else:
            self._envs.move_to_end(ref)
        return e

    def env_container(self, container):
        r = self.ref(container)
        return self.env(r) if r else None

    @staticmethod
    def arquivo(env):
        for o in env.objects:
            return o.assets_file

    def resolver(self, sf, pptr):
        """PPtr (dict com m_FileID/m_PathID) -> ObjectReader, ou None (registra o que falta)."""
        fid, pid = pptr.get('m_FileID', 0), pptr.get('m_PathID', 0)
        if not pid:
            return None
        if fid == 0:
            return sf.objects.get(pid)
        try:
            ext = sf.externals[fid - 1].path
        except IndexError:
            return None
        cab = ext.split('/')[-1]
        refs = self.cabs.get(cab)
        if not refs:
            self.faltando[cab] += 1
            return None
        alvo = self.arquivo(self.env(refs[0]))
        if alvo is None or alvo.name != cab:
            # o bundle pode ter mais de um arquivo serializado
            for f in self.env(refs[0]).files.values():
                for sub in getattr(f, 'files', {}).values():
                    if getattr(sub, 'name', None) == cab:
                        alvo = sub
        return alvo.objects.get(pid) if alvo is not None else None


# ----------------------------------------------------------------- utilidades


def nome_seguro(s):
    s = re.sub(r'[^0-9A-Za-z_.\-一-鿿]+', '_', s).strip('_')
    return s or 'sem_nome'


def salvar_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)
    os.replace(tmp, path)


def checar_espaco(pasta):
    os.makedirs(pasta, exist_ok=True)
    livre = shutil.disk_usage(pasta).free
    if livre < ESPACO_MINIMO:
        sys.exit(f'Pouco espaco livre ({livre / 2**20:.0f} MB). Libere espaco e rode de novo (o progresso fica salvo).')


def r6(x):
    return round(float(x), 6)


class Progresso:
    """Marca etapas concluidas em .progresso.json para poder retomar."""

    def __init__(self, pasta):
        self.path = os.path.join(pasta, '.progresso.json')
        self.d = json.load(open(self.path)) if os.path.exists(self.path) else {}

    def feito(self, chave):
        return self.d.get(chave)

    def marcar(self, chave, info=True):
        self.d[chave] = info
        salvar_json(self.path, self.d)


# ----------------------------------------------------------------- hierarquia (GameObject/Transform)

HASHES = {zlib.crc32(n.encode()): n for n in (
    'm_Sprite', 'm_Enabled', 'm_IsActive', 'm_Color.r', 'm_Color.g', 'm_Color.b', 'm_Color.a',
    'm_FlipX', 'm_FlipY', 'm_SortingOrder', 'material._TintColor.r', 'material._TintColor.g',
    'material._TintColor.b', 'material._TintColor.a', 'material._Color.r', 'material._Color.g',
    'material._Color.b', 'material._Color.a', 'material._MainTex_ST.x', 'material._MainTex_ST.y',
    'material._MainTex_ST.z', 'material._MainTex_ST.w', 'VisibleMeshListIndex', 'VisibleSubMeshIndex')}
TAM_TRANSFORM = {1: 3, 2: 4, 3: 3, 4: 3}
NOME_TRANSFORM = {1: 'posicao', 2: 'rotacao_quat', 3: 'escala', 4: 'rotacao_euler'}
CLASSE = {1: 'GameObject', 4: 'Transform', 23: 'MeshRenderer', 114: 'MonoBehaviour', 212: 'SpriteRenderer',
          198: 'ParticleSystem', 199: 'ParticleSystemRenderer', 95: 'Animator'}


class Arvore:
    """Hierarquia de um prefab: nos com nome, caminho, transform e componentes."""

    def __init__(self, sf, raiz_go):
        self.sf = sf
        self.nos = []  # dicts
        self.por_go = {}
        self._visitar(raiz_go, None, '')

    def _visitar(self, go_obj, pai, caminho):
        go = go_obj.read_typetree()
        comps = []
        tr = None
        for c in go['m_Component']:
            o = self.sf.objects.get(c['component']['m_PathID']) if c['component']['m_FileID'] == 0 else None
            if o is None:
                continue
            if o.type.name in ('Transform', 'RectTransform'):
                tr = o.read_typetree()
            comps.append(o)
        no = {'nome': go['m_Name'], 'caminho': caminho, 'ativo': bool(go.get('m_IsActive', 1)),
              'go': go_obj.path_id, 'pai': pai, 'transform': tr, 'componentes': comps, 'filhos': []}
        self.nos.append(no)
        self.por_go[go_obj.path_id] = no
        if pai is not None:
            pai['filhos'].append(no)
        for ch in (tr or {}).get('m_Children', []):
            t_obj = self.sf.objects.get(ch['m_PathID'])
            if t_obj is None:
                continue
            go_filho = self.sf.objects.get(t_obj.read_typetree()['m_GameObject']['m_PathID'])
            if go_filho is not None:
                sub = f"{caminho}/{go_filho.read_typetree()['m_Name']}" if caminho else go_filho.read_typetree()['m_Name']
                self._visitar(go_filho, no, sub)

    def raiz(self):
        return self.nos[0]

    def subcaminhos(self, no):
        """{crc32(caminho relativo a no): caminho relativo} (como o Animator da Unity grava)."""
        base = no['caminho']
        res = {0: ''}
        for n in self.nos:
            if n['caminho'].startswith(base) and n is not no:
                rel = n['caminho'][len(base) + 1:] if base else n['caminho']
                res[zlib.crc32(rel.encode())] = rel
        return res


def acha_raizes(sf):
    """GameObjects cujo Transform nao tem pai."""
    raizes = []
    for o in sf.objects.values():
        if o.type.name == 'Transform':
            t = o.read_typetree()
            if not t['m_Father']['m_PathID']:
                go = sf.objects.get(t['m_GameObject']['m_PathID'])
                if go is not None:
                    raizes.append(go)
    return raizes


# ----------------------------------------------------------------- AnimationClip


def _streamed(dados_u32):
    import struct
    raw = struct.pack(f'<{len(dados_u32)}I', *dados_u32)
    o, quadros = 0, []
    while o + 8 <= len(raw):
        tempo, n = struct.unpack('<fI', raw[o:o + 8])
        o += 8
        chaves = []
        for _ in range(n):
            idx, = struct.unpack('<I', raw[o:o + 4])
            coef = struct.unpack('<4f', raw[o + 4:o + 20])
            chaves.append((idx, coef))
            o += 20
        quadros.append((tempo, chaves))
    return quadros


def decodificar_clip(t):
    """Devolve {'nome','duracao','loop','fps','curvas':[{binding, componente, chaves:[(t, valor, coef|None)]}], 'eventos'}.
    Curvas streamed guardam os coeficientes cubicos (valor exato em qualquer instante);
    dense = amostras por quadro; constant = um valor so."""
    mc = t['m_MuscleClip']
    clip = mc['m_Clip']['data']
    binds = t['m_ClipBindingConstant']['genericBindings']
    # curva -> (binding, componente)
    mapa = []
    for b in binds:
        n = TAM_TRANSFORM.get(b['attribute'], 1) if b['typeID'] == 4 else 1
        for k in range(n):
            mapa.append((b, k))
    curvas = collections.defaultdict(list)
    sc = clip['m_StreamedClip']
    n_stream = sc.get('curveCount', 0)
    if sc.get('data'):
        for tempo, chaves in _streamed(sc['data']):
            if tempo < -1e30:
                tempo = 0.0
            if tempo > 1e30:
                continue
            for idx, coef in chaves:
                curvas[idx].append((tempo, coef[3], coef))
    dc = clip['m_DenseClip']
    n_dense = dc.get('m_CurveCount', 0)
    arr = dc.get('m_SampleArray', [])
    for q in range(dc.get('m_FrameCount', 0)):
        tq = dc.get('m_BeginTime', 0.0) + q / (dc.get('m_SampleRate') or 30.0)
        for j in range(n_dense):
            i = q * n_dense + j
            if i < len(arr):
                curvas[n_stream + j].append((tq, arr[i], None))
    const = clip['m_ConstantClip']['data']
    for j, v in enumerate(const):
        curvas[n_stream + n_dense + j].append((0.0, v, None))
    saida = []
    for idx in sorted(curvas):
        if idx >= len(mapa):
            continue
        b, k = mapa[idx]
        # remove chaves repetidas no mesmo instante (fica a ultima)
        vistos = collections.OrderedDict()
        for c in curvas[idx]:
            vistos[round(c[0], 5)] = c
        saida.append({'binding': b, 'componente': k, 'chaves': list(vistos.values())})
    ev = [{'tempo': e['time'], 'funcao': e['functionName'], 'texto': e['data'], 'int': e['intParameter'],
           'float': e['floatParameter']} for e in t.get('m_Events', [])]
    return {'nome': t['m_Name'], 'duracao': mc['m_StopTime'] - mc['m_StartTime'], 'loop': bool(mc.get('m_LoopTime')),
            'fps': t.get('m_SampleRate', 30.0), 'curvas': saida, 'eventos': ev,
            'pptr': t['m_ClipBindingConstant'].get('pptrCurveMapping', [])}


def amostrar(chaves, fps, duracao):
    """Curva float -> [(t, v)]: nas chaves e, entre chaves streamed, a cada 1/fps usando o polinomio."""
    if len(chaves) <= 1 or all(c[2] is None for c in chaves):
        return [(c[0], c[1]) for c in chaves]
    pts = []
    for i, (t0, v0, coef) in enumerate(chaves):
        t1 = chaves[i + 1][0] if i + 1 < len(chaves) else max(duracao, t0)
        pts.append((t0, v0))
        if coef is None or t1 <= t0:
            continue
        a, b, c, d = coef
        if abs(a) < 1e-9 and abs(b) < 1e-9 and abs(c) < 1e-9:
            continue  # constante ate a proxima chave
        n = max(1, int(round((t1 - t0) * fps)))
        for s in range(1, n):
            x = (t1 - t0) * s / n
            pts.append((t0 + x, ((a * x + b) * x + c) * x + d))
    return pts


def estados_controller(sf, ctrl_pptr):
    """AnimatorController -> ([clips na ordem], {nome_do_estado: [indices de clip]}, estado padrao)."""
    o = sf.objects.get(ctrl_pptr['m_PathID']) if ctrl_pptr.get('m_FileID', 0) == 0 else None
    if o is None:
        return [], {}, None
    t = o.read_typetree()
    tos = dict(t.get('m_TOS', []))
    clips = t.get('m_AnimationClips', [])
    estados, padrao = {}, None
    for sm in t['m_Controller']['m_StateMachineArray']:
        sm = sm.get('data', sm)
        for i, st in enumerate(sm['m_StateConstantArray']):
            st = st.get('data', st)
            nome = tos.get(st['m_NameID'], str(st['m_NameID']))
            idx = []
            for bt in st.get('m_BlendTreeConstantArray', []):
                bt = bt.get('data', bt)
                for nd in bt.get('m_NodeArray', []):
                    nd = nd.get('data', nd)
                    if nd.get('m_ClipID', -1) >= 0:
                        idx.append(nd['m_ClipID'])
            estados[nome] = idx
            if i == sm.get('m_DefaultState', -1):
                padrao = nome
    return clips, estados, padrao


# ----------------------------------------------------------------- escrita de cenas Godot (.tscn)


def gd_str(s):
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"') + '"'


def gd_num(x):
    x = float(x)
    if math.isnan(x) or math.isinf(x):
        return '0'
    s = f'{x:.6g}'
    return s


def gd_cor(c):
    return f'Color({gd_num(c[0])}, {gd_num(c[1])}, {gd_num(c[2])}, {gd_num(c[3])})'


class Cena:
    """Monta um .tscn (formato 3, Godot 4)."""

    def __init__(self, raiz_res):
        self.raiz_res = raiz_res.rstrip('/')
        self.ext = collections.OrderedDict()  # caminho -> id
        self.subs = []
        self.nos = []
        self._n = 0

    def textura(self, rel):
        if rel not in self.ext:
            self.ext[rel] = f'{len(self.ext) + 1}_t'
        return f'ExtResource("{self.ext[rel]}")'

    def sub(self, tipo, props):
        self._n += 1
        sid = f'{tipo}_{self._n}'
        self.subs.append((tipo, sid, props))
        return f'SubResource("{sid}")'

    def no(self, nome, tipo, pai, props=None):
        self.nos.append((nome, tipo, pai, props or []))

    def texto(self):
        L = [f'[gd_scene load_steps={len(self.ext) + len(self.subs) + 1} format=3]', '']
        for rel, i in self.ext.items():
            L.append(f'[ext_resource type="Texture2D" path={gd_str(self.raiz_res + "/" + rel)} id="{i}"]')
        if self.ext:
            L.append('')
        for tipo, sid, props in self.subs:
            L.append(f'[sub_resource type="{tipo}" id="{sid}"]')
            L += [f'{k} = {v}' for k, v in props]
            L.append('')
        for nome, tipo, pai, props in self.nos:
            cab = f'[node name={gd_str(nome)} type="{tipo}"'
            if pai is not None:
                cab += f' parent={gd_str(pai)}'
            L.append(cab + ']')
            L += [f'{k} = {v}' for k, v in props]
            L.append('')
        return '\n'.join(L)


def trilha(props, i, caminho, tipo_valor, chaves, discreto, loop):
    """Adiciona a trilha i (tipo value) a uma lista de propriedades de Animation."""
    tempos = ', '.join(gd_num(t) for t, _ in chaves)
    trans = ', '.join('1' for _ in chaves)
    valores = ', '.join(v for _, v in chaves)
    props += [(f'tracks/{i}/type', '"value"'), (f'tracks/{i}/imported', 'false'),
              (f'tracks/{i}/enabled', 'true'), (f'tracks/{i}/path', f'NodePath({gd_str(caminho)})'),
              (f'tracks/{i}/interp', '0' if discreto else '1'), (f'tracks/{i}/loop_wrap', 'true'),
              (f'tracks/{i}/keys', '{\n"times": PackedFloat32Array(' + tempos + '),\n"transitions": PackedFloat32Array('
               + trans + '),\n"update": ' + ('1' if discreto else '0') + ',\n"values": [' + valores + ']\n}')]


# ----------------------------------------------------------------- etapa 1: sprites


class Sprites:
    """Exporta Sprites (PNG recortado) uma vez so e guarda os metadados."""

    def __init__(self, indice, pasta, sub='sprites'):
        self.indice = indice
        self.pasta = os.path.join(pasta, sub)
        self.sub = sub
        os.makedirs(self.pasta, exist_ok=True)
        self.meta_path = os.path.join(pasta, f'{sub}.json')
        self.meta = json.load(open(self.meta_path, encoding='utf-8')) if os.path.exists(self.meta_path) else {}
        self.por_obj = {}  # (cab, path_id) -> nome do arquivo
        for nome, m in self.meta.items():
            self.por_obj[(m['cab'], m['path_id'])] = nome

    def exportar(self, obj, origem=''):
        cab = obj.assets_file.name
        chave = (cab, obj.path_id)
        if chave in self.por_obj:
            return self.por_obj[chave]
        s = obj.read()
        base = nome_seguro(s.m_Name)
        nome = base
        k = 2
        while nome in self.meta:
            nome = f'{base}__{k}'
            k += 1
        png = os.path.join(self.pasta, nome + '.png')
        img = s.image
        if not os.path.exists(png):
            img.save(png)
        r = s.m_Rect
        w, h = img.size
        px, py = s.m_Pivot.x, s.m_Pivot.y
        self.meta[nome] = {
            'arquivo': f'{self.sub}/{nome}.png', 'nome_original': s.m_Name, 'cab': cab, 'path_id': obj.path_id,
            'origem': origem, 'rect': [r6(r.x), r6(r.y), r6(r.width), r6(r.height)], 'tamanho_png': [w, h],
            'pivo_normalizado': [r6(px), r6(py)], 'ppu': r6(s.m_PixelsToUnits),
            # offset para Sprite2D com centered=false: o pivo da Unity vira a origem do no
            'offset_godot': [r6(-px * w), r6(-(1.0 - py) * h)],
            'escala_godot': r6(PPU_GODOT / s.m_PixelsToUnits) if s.m_PixelsToUnits else 1.0,
        }
        self.por_obj[chave] = nome
        return nome

    def salvar(self):
        salvar_json(self.meta_path, self.meta)


# ----------------------------------------------------------------- etapas 1+2: ator (sprites + animacoes)


def converter_clip_godot(cena, clip, mapa_caminhos, sprites_por_indice, sprites, prefixo_no, avisos):
    """Clip decodificado -> sub_resource Animation. mapa_caminhos: crc32 -> caminho relativo.
    sprites_por_indice: indice no pptrCurveMapping -> nome do sprite exportado (ou None)."""
    props = [('resource_name', gd_str(clip['nome'])), ('length', gd_num(max(clip['duracao'], 1 / 60))),
             ('loop_mode', '1' if clip['loop'] else '0'), ('step', gd_num(1 / (clip['fps'] or 30)))]
    i = 0
    nao_conv = collections.Counter()
    # agrupa componentes de transform
    grupos = collections.defaultdict(dict)
    for cv in clip['curvas']:
        b = cv['binding']
        cam = mapa_caminhos.get(b['path'])
        if cam is None:
            nao_conv[f'caminho desconhecido {b["path"]}'] += 1
            continue
        no = '/'.join(x for x in (prefixo_no, cam) if x) or '.'
        tid, attr = b['typeID'], b['attribute']
        if b.get('isPPtrCurve'):
            if tid == 212 and (attr == 0 or HASHES.get(attr) == 'm_Sprite'):  # Unity grava m_Sprite como atributo 0
                ch_tex, ch_off = [], []
                for tq, v, _ in cv['chaves']:
                    nome = sprites_por_indice.get(int(v))
                    if nome:
                        m = sprites.meta[nome]
                        ch_tex.append((tq, cena.textura(m['arquivo'])))
                        ch_off.append((tq, f'Vector2({gd_num(m["offset_godot"][0])}, {gd_num(m["offset_godot"][1])})'))
                    else:
                        ch_tex.append((tq, 'null'))
                        ch_off.append((tq, 'Vector2(0, 0)'))
                trilha(props, i, f'{no}:texture', 'tex', ch_tex, True, clip['loop'])
                trilha(props, i + 1, f'{no}:offset', 'v2', ch_off, True, clip['loop'])
                i += 2
            else:
                nao_conv[f'PPtr {CLASSE.get(tid, tid)}.{HASHES.get(attr, attr)}'] += 1
            continue
        if tid == 4:
            grupos[(no, attr)][cv['componente']] = cv['chaves']
            continue
        nome_attr = HASHES.get(attr)
        if tid == 1 and nome_attr == 'm_IsActive' or tid in (212, 23) and nome_attr == 'm_Enabled':
            ch = [(tq, 'true' if v > 0.5 else 'false') for tq, v, _ in cv['chaves']]
            trilha(props, i, f'{no}:visible', 'b', ch, True, clip['loop'])
            i += 1
        elif tid == 212 and nome_attr and nome_attr.startswith('m_Color.'):
            canal = nome_attr[-1]
            ch = [(tq, gd_num(v)) for tq, v in amostrar(cv['chaves'], clip['fps'], clip['duracao'])]
            trilha(props, i, f'{no}:modulate:{canal}', 'f', ch, False, clip['loop'])
            i += 1
        elif tid == 212 and nome_attr in ('m_FlipX', 'm_FlipY'):
            ch = [(tq, 'true' if v > 0.5 else 'false') for tq, v, _ in cv['chaves']]
            trilha(props, i, f'{no}:{"flip_h" if nome_attr == "m_FlipX" else "flip_v"}', 'b', ch, True, clip['loop'])
            i += 1
        elif nome_attr and nome_attr.startswith('material.') and nome_attr[-2:] in ('.r', '.g', '.b', '.a') \
                and ('_TintColor' in nome_attr or '_Color' in nome_attr):
            canal = nome_attr[-1]
            ch = [(tq, gd_num(v)) for tq, v in amostrar(cv['chaves'], clip['fps'], clip['duracao'])]
            trilha(props, i, f'{no}:self_modulate:{canal}', 'f', ch, False, clip['loop'])
            i += 1
        else:
            nao_conv[f'{CLASSE.get(tid, tid)}.{nome_attr or attr}'] += 1
    for (no, attr), comps in grupos.items():
        if attr in (1, 3):
            xs = comps.get(0, [])
            ys = comps.get(1, [])
            if not xs and not ys:
                continue
            ax = amostrar(xs, clip['fps'], clip['duracao']) if xs else []
            ay = amostrar(ys, clip['fps'], clip['duracao']) if ys else []
            tempos = sorted({round(t, 5) for t, _ in ax} | {round(t, 5) for t, _ in ay})

            def val(pts, tq, padrao):
                ant = padrao
                for t0, v in pts:
                    if t0 <= tq + 1e-6:
                        ant = v
                    else:
                        break
                return ant
            ch = []
            for tq in tempos:
                x = val(ax, tq, 0.0 if attr == 1 else 1.0)
                y = val(ay, tq, 0.0 if attr == 1 else 1.0)
                if attr == 1:
                    ch.append((tq, f'Vector2({gd_num(x * PPU_GODOT)}, {gd_num(-y * PPU_GODOT)})'))
                else:
                    ch.append((tq, f'Vector2({gd_num(x)}, {gd_num(y)})'))
            trilha(props, i, f'{no}:{"position" if attr == 1 else "scale"}', 'v2', ch, False, clip['loop'])
            i += 1
        elif attr == 4 and 2 in comps:
            ch = [(tq, gd_num(-math.radians(v))) for tq, v in amostrar(comps[2], clip['fps'], clip['duracao'])]
            trilha(props, i, f'{no}:rotation', 'f', ch, False, clip['loop'])
            i += 1
        elif attr == 2 and 2 in comps and 3 in comps:
            zs = dict((round(t, 5), v) for t, v in amostrar(comps[2], clip['fps'], clip['duracao']))
            ws = dict((round(t, 5), v) for t, v in amostrar(comps[3], clip['fps'], clip['duracao']))
            ch = [(tq, gd_num(-2 * math.atan2(zs[tq], ws[tq]))) for tq in sorted(set(zs) & set(ws))]
            if ch:
                trilha(props, i, f'{no}:rotation', 'f', ch, False, clip['loop'])
                i += 1
        else:
            nao_conv[f'Transform.{NOME_TRANSFORM.get(attr, attr)}'] += 1
    if nao_conv:
        avisos.append({'clip': clip['nome'], 'nao_convertido': dict(nao_conv)})
    return cena.sub('Animation', props)


def descrever_clip(clip, mapa_caminhos, sprites_por_indice):
    """Versao JSON (fiel) do clip: por trilha, as chaves com tempo e valor."""
    trilhas = []
    for cv in clip['curvas']:
        b = cv['binding']
        alvo = HASHES.get(b['attribute'])
        if b.get('isPPtrCurve') and b['typeID'] == 212 and b['attribute'] == 0:
            alvo = 'm_Sprite'
        if b['typeID'] == 4:
            alvo = f"{NOME_TRANSFORM.get(b['attribute'], b['attribute'])}[{'xyzw'[cv['componente']]}]"
        tr = {'no': mapa_caminhos.get(b['path'], f'?{b["path"]}'), 'componente': CLASSE.get(b['typeID'], b['typeID']),
              'atributo': alvo or b['attribute'], 'pptr': bool(b.get('isPPtrCurve'))}
        if tr['pptr']:
            tr['chaves'] = [{'t': r6(tq), 'quadro_30fps': r6(tq * 30), 'sprite': sprites_por_indice.get(int(v))}
                            for tq, v, _ in cv['chaves']]
        else:
            tr['chaves'] = [{'t': r6(tq), 'valor': r6(v)} for tq, v, _ in cv['chaves']]
        trilhas.append(tr)
    return {'nome': clip['nome'], 'duracao': r6(clip['duracao']), 'loop': clip['loop'], 'fps': clip['fps'],
            'eventos': clip['eventos'], 'trilhas': trilhas}


def montar_nos_godot(cena, arvore, sprites, indice, raiz_nome, avisos, extra=None):
    """Cria os nos (Node2D/Sprite2D/...) espelhando a hierarquia Unity. Devolve {go_path_id: caminho_godot}."""
    caminhos = {}
    for no in arvore.nos:
        tr = no['transform'] or {}
        pos = tr.get('m_LocalPosition', {'x': 0, 'y': 0, 'z': 0})
        esc = tr.get('m_LocalScale', {'x': 1, 'y': 1, 'z': 1})
        rot = tr.get('m_LocalRotation', {'x': 0, 'y': 0, 'z': 0, 'w': 1})
        props = []
        if abs(pos['x']) > 1e-6 or abs(pos['y']) > 1e-6:
            props.append(('position', f'Vector2({gd_num(pos["x"] * PPU_GODOT)}, {gd_num(-pos["y"] * PPU_GODOT)})'))
        if abs(esc['x'] - 1) > 1e-6 or abs(esc['y'] - 1) > 1e-6:
            props.append(('scale', f'Vector2({gd_num(esc["x"])}, {gd_num(esc["y"])})'))
        ang = -2 * math.atan2(rot.get('z', 0), rot.get('w', 1))
        if abs(ang) > 1e-6:
            props.append(('rotation', gd_num(ang)))
        if abs(pos.get('z', 0)) > 1e-6:
            # Unity desenha mais perto da camera (z menor) por cima; z_index relativo aproximado
            props.append(('z_index', str(int(round(-pos['z'] * 100)))))
        if not no['ativo']:
            props.append(('visible', 'false'))
        tipo = 'Node2D'
        for c in no['componentes']:
            if c.type.name == 'SpriteRenderer':
                t = c.read_typetree()
                tipo = 'Sprite2D'
                props.append(('centered', 'false'))
                sp = indice.resolver(arvore.sf, t['m_Sprite'])
                if sp is not None:
                    nome = sprites.exportar(sp, 'SpriteRenderer inicial')
                    m = sprites.meta[nome]
                    props.append(('texture', cena.textura(m['arquivo'])))
                    props.append(('offset', f'Vector2({gd_num(m["offset_godot"][0])}, {gd_num(m["offset_godot"][1])})'))
                cor = t.get('m_Color', {'r': 1, 'g': 1, 'b': 1, 'a': 1})
                if any(abs(cor[k] - 1) > 1e-6 for k in 'rgba'):
                    props.append(('modulate', gd_cor([cor['r'], cor['g'], cor['b'], cor['a']])))
                if t.get('m_FlipX'):
                    props.append(('flip_h', 'true'))
                if t.get('m_FlipY'):
                    props.append(('flip_v', 'true'))
                if t.get('m_SortingOrder'):
                    props.append(('z_index', str(t['m_SortingOrder'])))
        if extra:
            tipo, props = extra(no, tipo, props)
        if no['pai'] is None:
            cena.no(raiz_nome, tipo, None, props)
            caminhos[no['go']] = '.'
        else:
            pai = caminhos[no['pai']['go']]
            nome = nome_seguro(no['nome']) if no['nome'] else 'no'
            irmaos = [f['nome'] for f in no['pai']['filhos']]
            if irmaos.count(no['nome']) > 1:
                nome = f'{nome}_{no["go"] & 0xffff:x}'
            cena.no(nome, tipo, pai, props)
            caminhos[no['go']] = nome if pai == '.' else f'{pai}/{nome}'
    return caminhos


def exportar_animator(cena, arvore, no_animator, caminhos_godot, sprites, indice, avisos, nome_player,
                      autoplay=False):
    """Converte o Animator de um no: clips -> AnimationLibrary + AnimationPlayer. Devolve descricao JSON."""
    an = [c for c in no_animator['componentes'] if c.type.name == 'Animator'][0].read_typetree()
    clips_pptr, estados, padrao = estados_controller(arvore.sf, an['m_Controller'])
    crc = arvore.subcaminhos(no_animator)
    base_godot = caminhos_godot[no_animator['go']]
    mapa = {}
    for h, rel in crc.items():
        mapa[h] = rel
    anims, desc = [], []
    vistos = set()
    for cp in clips_pptr:
        o = indice.resolver(arvore.sf, cp)
        if o is None or o.path_id in vistos:
            continue
        vistos.add(o.path_id)
        clip = decodificar_clip(o.read_typetree())
        sprites_por_indice = {}
        for k, pp in enumerate(clip['pptr']):
            sp = indice.resolver(arvore.sf, pp)
            if sp is not None and sp.type.name == 'Sprite':
                sprites_por_indice[k] = sprites.exportar(sp, f'clip {clip["nome"]}')
            elif pp.get('m_PathID'):
                sprites_por_indice[k] = None
                avisos.append({'clip': clip['nome'], 'sprite_nao_encontrado': pp})
        res = converter_clip_godot(cena, clip, mapa, sprites_por_indice, sprites, '', avisos)
        anims.append((clip['nome'], res))
        desc.append(descrever_clip(clip, mapa, sprites_por_indice))
    if not anims:
        return None
    lib = cena.sub('AnimationLibrary', [('_data', '{\n' + ',\n'.join(f'{gd_str(n)}: {r}' for n, r in anims) + '\n}')])
    props = [('root_node', 'NodePath("..")'), ('libraries', '{\n"": ' + lib + '\n}')]
    if autoplay and padrao:
        clip_padrao = None
        for i in estados.get(padrao, []):
            if i < len(desc):
                clip_padrao = desc[i]['nome']
        if clip_padrao:
            props.append(('autoplay', gd_str(clip_padrao)))
    cena.no(nome_player, 'AnimationPlayer', base_godot, props)
    estados_nomes = {}
    for nome, idx in estados.items():
        estados_nomes[nome] = [desc[i]['nome'] for i in idx if i < len(desc)]
    return {'no': base_godot, 'estado_padrao': padrao, 'estados': estados_nomes, 'clips': desc}


def etapa_ator(a, indice, pasta, prog):
    pid = a.id
    sprites = Sprites(indice, pasta)
    prefabs = indice.containers(rf'^assets/resources/actor/{pid}(_[0-9a-z]+)*_*\.prefab$')
    if not prefabs:
        print(f'  Nenhum prefab de ator para {pid}.')
        return
    resumo = {}
    for c in prefabs:
        nome = os.path.basename(c)[:-len('.prefab')]
        if prog.feito(f'ator:{nome}'):
            print(f'  {nome}: ja exportado')
            continue
        print(f'  {nome}: lendo prefab...')
        env = indice.env_container(c)
        sf = Indice.arquivo(env)
        raizes = acha_raizes(sf)
        if not raizes:
            continue
        arvore = Arvore(sf, raizes[0])
        cena = Cena(f'{a.godot_raiz}/{pid}')
        avisos = []
        caminhos = montar_nos_godot(cena, arvore, sprites, indice, nome_seguro(nome), avisos)
        anim = []
        for no in arvore.nos:
            if any(x.type.name == 'Animator' for x in no['componentes']):
                d = exportar_animator(cena, arvore, no, caminhos, sprites, indice, avisos,
                                      'AnimationPlayer' if not anim else f'AnimationPlayer{len(anim) + 1}')
                if d:
                    anim.append(d)
        logic = [x for x in no_mb(arvore, 'logicResId')]
        os.makedirs(os.path.join(pasta, 'ator'), exist_ok=True)
        with open(os.path.join(pasta, 'ator', f'{nome}.tscn'), 'w', encoding='utf-8') as f:
            f.write(cena.texto())
        info = {'prefab': c, 'bundle': indice.ref(c), 'logicResId': logic,
                'hierarquia': [{'caminho': n['caminho'], 'componentes': [x.type.name for x in n['componentes']]}
                               for n in arvore.nos],
                'animators': anim, 'avisos': avisos,
                'dependencias_faltando': dict(indice.faltando)}
        salvar_json(os.path.join(pasta, 'ator', f'{nome}.json'), info)
        sprites.salvar()
        n_clips = sum(len(x['clips']) for x in anim)
        resumo[nome] = {'clips': n_clips, 'avisos': len(avisos), 'faltando': dict(indice.faltando)}
        print(f'  {nome}: {n_clips} animacoes, {len(sprites.meta)} sprites ate agora'
              + (f', FALTAM dependencias: {dict(indice.faltando)}' if indice.faltando else ''))
        indice.faltando.clear()
        prog.marcar(f'ator:{nome}', resumo[nome])
    # sprites dos packs que nenhuma animacao usou (ficam exportados tambem, para nao perder nada)
    if not prog.feito('sprites:packs'):
        packs = indice.containers(rf'^assets/player/{pid}/sequencepack/{pid}pack\d+\.png$')
        n0 = len(sprites.meta)
        for c in packs:
            env = indice.env_container(c)
            for o in env.objects:
                if o.type.name == 'Sprite':
                    sprites.exportar(o, os.path.basename(c))
        sprites.salvar()
        print(f'  packs {[os.path.basename(p) for p in packs]}: +{len(sprites.meta) - n0} sprites sem animacao no ator')
        prog.marcar('sprites:packs', {'packs': packs, 'sprites_total': len(sprites.meta)})


def no_mb(arvore, campo):
    for n in arvore.nos:
        for c in n['componentes']:
            if c.type.name == 'MonoBehaviour':
                try:
                    t = c.read_typetree()
                except Exception:
                    continue
                if campo in t:
                    yield t[campo]


# ----------------------------------------------------------------- etapa 3: tabelas


def _tabelas_proto(inv_dir):
    p = os.path.join(inv_dir, 'metadados', 'tabelas_proto.json')
    if not os.path.exists(p):
        sys.exit('Rode  naruto-inventario metadados  antes (gera tabelas_proto.json).')
    # extensionObject e interno do protobuf-net; a leitura do atributo dele as vezes da uma tag falsa
    return {k: [(t, n) for t, n in v if n != 'extensionObject'] for k, v in json.load(open(p, encoding='utf-8')).items()}


def _plano(reg):
    """Lista [nome, valor] -> dict; ponto fixo vira numero; listas repetidas viram lista."""
    d = {}
    for k, v in reg:
        if isinstance(v, dict) and 'valor' in v:
            v = v['valor']
        elif isinstance(v, list) and v and isinstance(v[0], list) and v and isinstance(v[0][0], list):
            v = [_plano(x) for x in v]
        elif isinstance(v, list) and v and all(isinstance(x, list) and len(x) == 2 for x in v):
            v = _plano(v)
        if k in d:
            if not isinstance(d[k], list) or not d.get(f'__lista_{k}'):
                d[k] = [d[k]]
                d[f'__lista_{k}'] = True
            d[k].append(v)
        else:
            d[k] = v
    return {k: v for k, v in d.items() if not k.startswith('__lista_')}


def ler_config(indice, nome):
    c = f'assets/resources/config/{nome}'
    r = indice.ref(c)
    if not r:
        return None, None
    env = indice.env(r)
    for o in env.objects:
        if o.type.name == 'TextAsset':
            t = o.read_typetree()
            s = t['m_Script']
            return (s.encode('utf-8', 'surrogateescape') if isinstance(s, str) else bytes(s)), r
    return None, r


def etapa_tabelas(a, indice, pasta, prog):
    pid = a.id
    T = _tabelas_proto(a.inventario)
    dados = {'id': pid, 'fontes': {}}
    # ficha do ninja
    b, r = ler_config(indice, 'actor.bytes')
    if b:
        regs = [inv.pb_decodificar(v, 'ActorConfig', T) for f, w, v in inv.pb_campos(b) if f == 1 and w == 2]
        meus = [_plano(x) for x in regs if str(dict(x).get('res_id', '')) == pid]
        dados['ficha'] = meus
        dados['fontes']['ficha'] = {'arquivo': 'assets/resources/config/actor.bytes', 'bundle': r,
                                    'classe': 'kihan_general_table.ActorConfig'}
    # habilidades (StreamConfig/skillgroup.bytes)
    habilidades = []
    for ent in a.entrada:
        if not fontes.e_pasta(ent):
            continue
        cands = []
        for raiz, _, fs in fontes.percorrer(ent):
            if os.path.basename(raiz) == 'StreamConfig' and 'skillgroup.bytes' in fs:
                cands.append(os.path.join(raiz, 'skillgroup.bytes'))
        for p in sorted(cands, key=prioridade):
            info, regs = inv.ler_stream(p)
            filhos = {'zip': '[]SkillConfig2', 'skills': '[]SkillConfig2'}
            for k, bb in regs:
                if isinstance(k, int) and str(k).startswith(pid) and len(str(k)) == len(pid) + 4:
                    reg = _plano(inv.pb_decodificar(bb, 'SkillGroupConfig2', T, filhos))
                    golpes = reg.pop('zip', None) or reg.pop('skills', None) or []
                    if isinstance(golpes, dict):
                        golpes = [golpes]
                    # SkillConfig2 so tem campos numericos: sub-mensagem vazia ('') = ponto fixo 0
                    reg['golpes'] = [{k: (0 if v == '' else v) for k, v in (_plano(g) if isinstance(g, list) else g).items()}
                                     for g in golpes]
                    reg['_chave'] = k
                    habilidades.append(reg)
            dados['fontes']['habilidades'] = {'arquivo': p, 'classe': info.get(1),
                                              'obs': 'golpes vem na tag 13 (zip) e foram lidos como SkillConfig2'}
            break
    dados['habilidades'] = habilidades
    # tremor de camera (tabela global, pequena)
    b, r = ler_config(indice, 'shakecamera.bytes')
    if b:
        dados['tremores_de_camera'] = [_plano(inv.pb_decodificar(v, 'ShakeCameraTableConfig', T))
                                       for f, w, v in inv.pb_campos(b) if f == 1 and w == 2]
        dados['fontes']['tremores_de_camera'] = {'arquivo': 'assets/resources/config/shakecamera.bytes', 'bundle': r,
                                                 'obs': 'qual golpe usa qual tremor fica no logicdata (cifrado)'}
    dados['unidades'] = {
        'ponto_fixo': 'campos Q32.32 ja convertidos (valor = bruto / 2^32)',
        'posicao/alcance': 'unidades Unity do jogo (1 unidade = 100 px no Godot exportado)'}
    salvar_json(os.path.join(pasta, 'dados', f'{pid}_ninja.json'), dados)
    nome = (dados.get('ficha') or [{}])[0].get('name', '?')
    print(f'  ficha: {nome}; {len(habilidades)} habilidades com '
          f'{sum(len(h["golpes"]) for h in habilidades)} golpes; '
          f'{len(dados.get("tremores_de_camera", []))} tremores de camera')
    prog.marcar('tabelas', {'nome': nome, 'habilidades': len(habilidades)})


# ----------------------------------------------------------------- etapa 4: efeitos

BLEND = {0: 'Zero', 1: 'One', 2: 'DstColor', 3: 'SrcColor', 4: 'OneMinusDstColor', 5: 'SrcAlpha',
         6: 'OneMinusSrcColor', 7: 'DstAlpha', 8: 'OneMinusDstAlpha', 9: 'SrcAlphaSaturate', 10: 'OneMinusSrcAlpha'}


def _props_material(t):
    sp = t['m_SavedProperties']
    tex = {k: v for k, v in sp.get('m_TexEnvs', [])}
    flo = {k: v for k, v in sp.get('m_Floats', [])}
    cor = {k: v for k, v in sp.get('m_Colors', [])}
    return tex, flo, cor


def modo_godot(src, dst, shader):
    """Mistura Unity -> blend_mode do CanvasItemMaterial (0 mix, 1 add, 2 sub, 3 mul, 4 premult)."""
    if src is not None and dst is not None:
        s, d = int(src), int(dst)
        if d == 1:
            return 1, f'{BLEND.get(s)}+One -> add' + (' (screen aproximado)' if s == 4 else '')
        if s == 2 and d == 0 or s == 0 and d == 3:
            return 3, 'multiplicar'
        if s == 1 and d == 10:
            return 4, 'alfa pre-multiplicado'
        return 0, f'{BLEND.get(s)}/{BLEND.get(d)} -> mix'
    sh = (shader or '').lower()
    if 'add' in sh:
        return 1, f'shader {shader} -> add (pelo nome do shader)'
    if 'multiply' in sh:
        return 3, f'shader {shader} -> multiplicar (pelo nome do shader)'
    return 0, 'sem _BlendSrc/_BlendDst: mix'


def _curva_min_max(c):
    """MinMaxCurve -> (min, max) usando so os escalares (curvas ficam no JSON)."""
    st = c.get('minMaxState', 0)
    if st == 3:
        return c.get('minScalar', 0.0), c.get('scalar', 0.0)
    if st in (1, 2):
        ks = [k['value'] for k in c.get('maxCurve', {}).get('m_Curve', [])] or [1.0]
        return min(ks) * c.get('scalar', 1.0), max(ks) * c.get('scalar', 1.0)
    return c.get('scalar', 0.0), c.get('scalar', 0.0)


def _limpar(t, prof=0):
    """Tira arrays enormes (buffers de malha) do JSON."""
    if isinstance(t, dict):
        return {k: _limpar(v, prof + 1) for k, v in t.items()}
    if isinstance(t, list):
        if len(t) > 400 and all(isinstance(x, (int, float)) for x in t[:50]):
            return f'<{len(t)} numeros omitidos>'
        return [_limpar(x, prof + 1) for x in t]
    if isinstance(t, (bytes, bytearray)):
        return f'<{len(t)} bytes>'
    return t


def _malha_obj(mesh_obj):
    """Mesh -> (vertices xy, uvs, triangulos) via export OBJ do UnityPy."""
    m = mesh_obj.read()
    txt = m.export()
    vs, vts, tris = [], [], []
    for linha in txt.splitlines():
        p = linha.split()
        if not p:
            continue
        if p[0] == 'v':
            vs.append((-float(p[1]), float(p[2])))  # o OBJ do UnityPy espelha x
        elif p[0] == 'vt':
            vts.append((float(p[1]), float(p[2])))
        elif p[0] == 'f':
            idx = [int(x.split('/')[0]) - 1 for x in p[1:]]
            for k in range(1, len(idx) - 1):
                tris.append((idx[0], idx[k + 1], idx[k]))
    return m.m_Name, vs, vts, tris


class Texturas:
    def __init__(self, pasta, sub):
        self.pasta = os.path.join(pasta, sub)
        self.sub = sub
        os.makedirs(self.pasta, exist_ok=True)
        self.por_obj = {}
        self.usados = set(os.listdir(self.pasta))

    def exportar(self, obj):
        chave = (obj.assets_file.name, obj.path_id)
        if chave in self.por_obj:
            return self.por_obj[chave]
        t = obj.read()
        base = nome_seguro(t.m_Name)
        nome = base + '.png'
        k = 2
        while nome in self.usados:
            nome = f'{base}__{k}.png'
            k += 1
        try:
            img = t.image
            img.save(os.path.join(self.pasta, nome))
            info = {'arquivo': f'{self.sub}/{nome}', 'tamanho': list(img.size)}
        except Exception as e:
            info = {'arquivo': None, 'erro': f'{type(e).__name__}: {e}'[:200]}
        self.usados.add(nome)
        self.por_obj[chave] = info
        return info


def etapa_efeitos(a, indice, pasta, prog):
    pid = a.id
    lista = indice.containers(rf'^assets/resources/effect/actor/{pid}/{pid}\d+\.prefab$')
    print(f'  {len(lista)} efeitos (versoes lod ignoradas)')
    texturas = Texturas(os.path.join(pasta, 'efeitos'), 'texturas')
    sprites = Sprites(indice, os.path.join(pasta, 'efeitos'), 'sprites_efeito')
    resumo = prog.feito('efeitos') or {}
    for n, c in enumerate(lista, 1):
        eid = os.path.basename(c)[:-len('.prefab')]
        if eid in resumo:
            continue
        if shutil.disk_usage(pasta).free < ESPACO_MINIMO:
            sys.exit('Espaco livre acabando; parei. Libere espaco e rode de novo.')
        try:
            resumo[eid] = exportar_efeito(a, indice, c, eid, pasta, texturas, sprites)
        except Exception as e:
            resumo[eid] = {'erro': f'{type(e).__name__}: {e}'[:300]}
        sprites.salvar()
        prog.marcar('efeitos', resumo)
        r = resumo[eid]
        print(f'  [{n}/{len(lista)}] {eid}: ' + (r['erro'] if 'erro' in r else
              f"{r['nos']} nos, {r['particulas']} particulas, {r['malhas']} malhas, {r['animacoes']} animacoes"))


def exportar_efeito(a, indice, container, eid, pasta, texturas, sprites):
    env = indice.env_container(container)
    # o bundle pode ter varios prefabs: acha a raiz cujo nome e o eid
    alvo_sf, raiz = None, None
    for f in env.files.values():
        pass
    for o in env.objects:
        if o.type.name == 'GameObject' and o.read_typetree()['m_Name'] == eid:
            sf = o.assets_file
            t = o.read_typetree()
            for comp in t['m_Component']:
                co = sf.objects.get(comp['component']['m_PathID'])
                if co is not None and co.type.name == 'Transform' and not co.read_typetree()['m_Father']['m_PathID']:
                    alvo_sf, raiz = sf, o
            if raiz:
                break
    if raiz is None:
        return {'erro': 'raiz do prefab nao encontrada'}
    arvore = Arvore(alvo_sf, raiz)
    cena = Cena(f'{a.godot_raiz}/{a.id}/efeitos')
    avisos = []
    desc_nos = []
    contagem = collections.Counter()

    def extra(no, tipo, props):
        info = {'go': no['go'], 'caminho': no['caminho'], 'ativo': no['ativo'], 'transform': _limpar(no['transform']),
                'componentes': []}
        renderer_mat = None
        for c in no['componentes']:
            tn = c.type.name
            if tn == 'Transform':
                continue
            try:
                t = c.read_typetree()
            except Exception as e:
                info['componentes'].append({'tipo': tn, 'erro': str(e)[:200]})
                continue
            d = {'tipo': tn}
            if tn == 'MonoBehaviour':
                scr = indice.resolver(alvo_sf, t['m_Script'])
                d['script'] = scr.read_typetree().get('m_ClassName') if scr is not None else None
            d['dados'] = _limpar({k: v for k, v in t.items() if k not in ('m_GameObject',)})
            if tn in ('MeshRenderer', 'ParticleSystemRenderer', 'SpriteRenderer'):
                mats = []
                for mp in t.get('m_Materials', []):
                    mo = indice.resolver(alvo_sf, mp)
                    if mo is None:
                        continue
                    mt = mo.read_typetree()
                    tex, flo, cor = _props_material(mt)
                    sh = indice.resolver(mo.assets_file, mt['m_Shader'])
                    sh_nome = None
                    if sh is not None:
                        try:
                            sh_nome = sh.read().m_ParsedForm.m_Name
                        except Exception:
                            sh_nome = None
                    texinfo = {}
                    for k, v in tex.items():
                        to = indice.resolver(mo.assets_file, v['m_Texture'])
                        if to is not None and to.type.name == 'Texture2D':
                            texinfo[k] = dict(texturas.exportar(to), escala=v['m_Scale'], offset=v['m_Offset'])
                    modo, expl = modo_godot(flo.get('_BlendSrc'), flo.get('_BlendDst'), sh_nome)
                    mats.append({'nome': mt['m_Name'], 'shader': sh_nome, 'texturas': texinfo, 'floats': flo,
                                 'cores': cor, 'mistura_godot': modo, 'mistura_explicacao': expl})
                d['materiais'] = mats
                if mats:
                    renderer_mat = (tn, mats[0], t)
            if tn == 'MeshFilter':
                mo = indice.resolver(alvo_sf, t['m_Mesh'])
                if mo is not None:
                    try:
                        d['malha'] = _malha_obj(mo)
                    except Exception as e:
                        d['malha_erro'] = f'{type(e).__name__}: {e}'[:200]
            info['componentes'].append(d)
        desc_nos.append(info)
        # ---- no Godot
        comps = {x['tipo']: x for x in info['componentes']}
        if renderer_mat:
            rtipo, mat, rt = renderer_mat
            tex = mat['texturas'].get('_MainTex') or next(iter(mat['texturas'].values()), None)
            cm = cena.sub('CanvasItemMaterial', [('blend_mode', str(mat['mistura_godot']))])
            cor = mat['cores'].get('_TintColor') or mat['cores'].get('_Color')
            if rtipo == 'MeshRenderer' and 'MeshFilter' in comps and 'malha' in comps['MeshFilter']:
                _, vs, vts, tris = comps['MeshFilter']['malha']
                tipo = 'Polygon2D'
                tam = (tex or {}).get('tamanho') or [1, 1]
                props += [('polygon', 'PackedVector2Array(' + ', '.join(
                    f'{gd_num(x * PPU_GODOT)}, {gd_num(-y * PPU_GODOT)}' for x, y in vs) + ')')]
                if vts and len(vts) == len(vs) and tex and tex.get('arquivo'):
                    props += [('texture', cena.textura(tex['arquivo'])),
                              ('uv', 'PackedVector2Array(' + ', '.join(
                                  f'{gd_num(u * tam[0])}, {gd_num((1 - v) * tam[1])}' for u, v in vts) + ')')]
                props += [('polygons', '[' + ', '.join(f'PackedInt32Array({i}, {j}, {k})' for i, j, k in tris) + ']')]
                contagem['malhas'] += 1
            elif rtipo == 'ParticleSystemRenderer' and 'ParticleSystem' in comps:
                tipo = 'CPUParticles2D'
                props += particulas_godot(comps['ParticleSystem']['dados'], cena, tex)
                contagem['particulas'] += 1
            if tipo in ('Polygon2D', 'CPUParticles2D', 'Sprite2D'):
                props.append(('material', cm))
                if cor and tipo != 'CPUParticles2D':
                    props.append(('self_modulate', gd_cor([cor['r'], cor['g'], cor['b'], cor['a']])))
        return tipo, props

    caminhos = montar_nos_godot(cena, arvore, sprites, indice, nome_seguro(eid), avisos, extra)
    anim = []
    for no in arvore.nos:
        if any(x.type.name == 'Animator' for x in no['componentes']):
            d = exportar_animator(cena, arvore, no, caminhos, sprites, indice, avisos,
                                  f'AnimationPlayer{len(anim) + 1}', autoplay=True)
            if d:
                anim.append(d)
    kh = [c['dados'] for n in desc_nos for c in n['componentes'] if c.get('script') == 'KHEffectComponent']
    vida = kh[0].get('m_fLifeTime') if kh else None
    nc_conv = animar_scripts_fx(cena, desc_nos, caminhos, vida)
    nc = collections.Counter(c.get('script') for n in desc_nos for c in n['componentes'] if c.get('script'))
    pasta_ef = os.path.join(pasta, 'efeitos')
    with open(os.path.join(pasta_ef, f'{eid}.tscn'), 'w', encoding='utf-8') as f:
        f.write(cena.texto())
    salvar_json(os.path.join(pasta_ef, f'{eid}.json'), {
        'efeito': eid, 'prefab': container, 'bundle': indice.ref(container),
        'KHEffectComponent': kh, 'scripts': dict(nc), 'nos': desc_nos, 'animators': anim, 'avisos': avisos,
        'dependencias_faltando': dict(indice.faltando),
        'convertido_para_animacao_efeito': nc_conv,
        'nao_convertido_na_cena': {k: v for k, v in nc.items()
                                   if k and k not in nc_conv and k not in ('KHEffectComponent', 'ParticleQualityLevel')}})
    indice.faltando.clear()
    return {'nos': len(desc_nos), 'particulas': contagem['particulas'], 'malhas': contagem['malhas'],
            'animacoes': sum(len(x['clips']) for x in anim) + (1 if nc_conv else 0),
            'duracao': (kh[0].get('m_fLifeTime') if kh else None), 'audioID': (kh[0].get('audioID') if kh else None)}


def avaliar_curva(curva, x):
    """AnimationCurve da Unity (Hermite com inSlope/outSlope), fora do intervalo fica no extremo."""
    ks = curva.get('m_Curve', [])
    if not ks:
        return 0.0
    if x <= ks[0]['time']:
        return ks[0]['value']
    if x >= ks[-1]['time']:
        return ks[-1]['value']
    for k0, k1 in zip(ks, ks[1:]):
        if k0['time'] <= x <= k1['time']:
            dt = k1['time'] - k0['time']
            if dt <= 0:
                return k1['value']
            s = (x - k0['time']) / dt
            m0, m1 = k0['outSlope'] * dt, k1['inSlope'] * dt
            if math.isinf(m0) or math.isinf(m1):
                return k0['value']
            s2, s3 = s * s, s * s * s
            return ((2 * s3 - 3 * s2 + 1) * k0['value'] + (s3 - 2 * s2 + s) * m0
                    + (-2 * s3 + 3 * s2) * k1['value'] + (s3 - s2) * m1)
    return ks[-1]['value']


def _gradiente(g, x):
    nc, na = g.get('m_NumColorKeys', 2), g.get('m_NumAlphaKeys', 2)

    def interp(n, tempo, canal):
        pts = [(g[f'{tempo}{i}'] / 65535, g[f'key{i}'][canal] if canal != 'a' else g[f'key{i}']['a']) for i in range(n)]
        if x <= pts[0][0]:
            return pts[0][1]
        for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
            if t0 <= x <= t1:
                return v0 + (v1 - v0) * ((x - t0) / (t1 - t0) if t1 > t0 else 1)
        return pts[-1][1]
    return [interp(nc, 'ctime', c) for c in 'rgb'] + [interp(na, 'atime', 'a')]


def animar_scripts_fx(cena, desc_nos, caminhos, vida):
    """Scripts do FXMaker -> uma Animation 'efeito' (autoplay) no AnimationPlayer da raiz.
    Parametros exatos do prefab; a forma de aplicar segue o FXMaker (ver LEIAME: aproximado)."""
    fps = 30.0
    trilhas = []  # (caminho:propriedade, discreto, [(t, valor_godot)])
    usados = collections.Counter()
    fim = vida or 0.0
    for info in desc_nos:
        no = caminhos.get(info['go'])
        if no is None:
            continue
        tr = info.get('transform') or {}
        pos0 = tr.get('m_LocalPosition', {'x': 0, 'y': 0, 'z': 0})
        esc0 = tr.get('m_LocalScale', {'x': 1, 'y': 1, 'z': 1})
        for c in info['componentes']:
            s, d = c.get('script'), c.get('dados', {})
            if s == 'NcDelayActive' and d.get('delayTime', 0) > 0:
                trilhas.append((f'{no}:visible', True, [(0.0, 'false'), (d['delayTime'], 'true')]))
                usados[s] += 1
            elif s == 'NcCurveAnimation':
                atraso, dur = d.get('m_fDelayTime', 0.0), d.get('m_fDurationTime', 0.0)
                if dur <= 0:
                    continue
                fim = max(fim, atraso + dur)
                n = max(2, int(round(dur * fps)) + 1)
                for ci in d.get('m_CurveInfoList', []):
                    if not ci.get('m_bEnabled', 1):
                        continue
                    tipo, op, esc = ci['m_ApplyType'], ci['m_bApplyOption'], ci.get('m_fValueScale', 1.0)
                    amostras = [(atraso + dur * i / (n - 1), avaliar_curva(ci['m_AniCurve'], i / (n - 1)) * esc)
                                for i in range(n)]
                    prop_cor = 'modulate' if ci.get('m_bRecursively') else 'self_modulate'
                    if tipo in (4, 6):  # MATERIAL_COLOR / MESH_COLOR: Lerp(From, To, valor)
                        de, ate = ci['m_FromColor'], ci['m_ToColor']
                        for k, canal in enumerate('xyzw'):
                            if op[k]:
                                ch = [(tq, gd_num(de[canal] + (ate[canal] - de[canal]) * v)) for tq, v in amostras]
                                trilhas.append((f'{no}:{prop_cor}:{"rgba"[k]}', False, ch))
                    elif tipo in (7, 8):  # *_GCOLOR: cor do gradiente no ponto 'valor'
                        for k in range(4):
                            if op[k] or (k < 3 and op[:3] == [1, 1, 1]):
                                ch = [(tq, gd_num(_gradiente(ci['m_GColor'], min(1, max(0, v)))[k])) for tq, v in amostras]
                                trilhas.append((f'{no}:{prop_cor}:{"rgba"[k]}', False, ch))
                    elif tipo == 3:  # SCALE: escala original + valor nos eixos marcados
                        ch = [(tq, f'Vector2({gd_num(esc0["x"] + (v if op[0] else 0))}, '
                                   f'{gd_num(esc0["y"] + (v if op[1] else 0))})') for tq, v in amostras]
                        trilhas.append((f'{no}:scale', False, ch))
                    elif tipo == 1:  # POSITION: posicao original + valor nos eixos marcados
                        ch = [(tq, f'Vector2({gd_num((pos0["x"] + (v if op[0] else 0)) * PPU_GODOT)}, '
                                   f'{gd_num(-(pos0["y"] + (v if op[1] else 0)) * PPU_GODOT)})') for tq, v in amostras]
                        trilhas.append((f'{no}:position', False, ch))
                    elif tipo == 2 and op[2]:  # ROTATION em z (graus)
                        ch = [(tq, gd_num(-math.radians(v))) for tq, v in amostras]
                        trilhas.append((f'{no}:rotation', False, ch))
                    else:
                        usados[f'NcCurveAnimation tipo {tipo} (nao convertido)'] += 1
                        continue
                usados[s] += 1
            elif s in ('NcSpriteAnimation', 'NcSpriteAnimationExtend') and d.get('m_TextureType', 0) == 0:
                malha = next((x.get('malha') for x in info['componentes'] if x.get('malha')), None)
                mat = next((x['materiais'][0] for x in info['componentes'] if x.get('materiais')), None)
                tex = (mat or {}).get('texturas', {}).get('_MainTex')
                if not malha or not tex or not tex.get('tamanho'):
                    continue
                tx, ty = max(1, d['m_nTilingX']), max(1, d['m_nTilingY'])
                W, H = tex['tamanho']
                fps_s = d.get('m_fFps') or 20.0
                ini = d.get('m_fDelayTime', 0.0)
                quadros = list(range(d['m_nStartFrame'], d['m_nStartFrame'] + d['m_nFrameCount']))
                ch = []
                for i, q in enumerate(quadros):
                    col, lin = q % tx, q // tx
                    uv = ', '.join(f'{gd_num((u + col) / tx * W)}, {gd_num(((1 - v) + lin) / ty * H)}' for u, v in malha[2])
                    ch.append((ini + i / fps_s, f'PackedVector2Array({uv})'))
                fim = max(fim, ini + len(quadros) / fps_s)
                trilhas.append((f'{no}:uv', True, ch))
                if ini > 0:
                    trilhas.append((f'{no}:visible', True, [(0.0, 'false'), (ini, 'true')]))
                usados[s] += 1
    if not trilhas:
        return {}
    # varias curvas na mesma propriedade (janelas de tempo diferentes): junta numa trilha so
    juntas = collections.OrderedDict()
    for cam, disc, ch in trilhas:
        if cam in juntas:
            por_t = {round(t, 5): (t, v) for t, v in juntas[cam][1]}
            por_t.update({round(t, 5): (t, v) for t, v in ch})
            juntas[cam] = (disc, sorted(por_t.values(), key=lambda x: x[0]))
        else:
            juntas[cam] = (disc, list(ch))
    trilhas = [(cam, disc, ch) for cam, (disc, ch) in juntas.items()]
    fim = max(fim, max(t for _, _, ch in trilhas for t, _ in ch))
    props = [('resource_name', '"efeito"'), ('length', gd_num(max(fim, 1 / fps))), ('step', gd_num(1 / fps))]
    for i, (cam, disc, ch) in enumerate(trilhas):
        trilha(props, i, cam, None, ch, disc, False)
    an = cena.sub('Animation', props)
    lib = cena.sub('AnimationLibrary', [('_data', '{\n"efeito": ' + an + '\n}')])
    cena.no('AnimacaoFX', 'AnimationPlayer', '.', [('root_node', 'NodePath("..")'),
                                                    ('libraries', '{\n"": ' + lib + '\n}'),
                                                    ('autoplay', '"efeito"')])
    return dict(usados)


def particulas_godot(ps, cena, tex):
    """ParticleSystem (Unity) -> propriedades de CPUParticles2D. APROXIMADO: so os escalares principais."""
    ini = ps.get('InitialModule', {})
    em = ps.get('EmissionModule', {})
    sh = ps.get('ShapeModule', {})
    vida = _curva_min_max(ini.get('startLifetime', {}))
    vel = _curva_min_max(ini.get('startSpeed', {}))
    tam = _curva_min_max(ini.get('startSize', {}))
    taxa = _curva_min_max(em.get('rateOverTime', {}))[1] if em.get('enabled', True) else 0
    rajadas = sum(_curva_min_max(b.get('countCurve', {}))[1] if 'countCurve' in b else b.get('maxCount', 0)
                  for b in em.get('m_Bursts', []))
    maxp = int(ini.get('maxNumParticles', 100))
    dur = ps.get('lengthInSec', 1.0)
    quant = max(1, min(maxp, int(round(rajadas + taxa * max(vida[1], 0.01))) or 1))
    props = [('amount', str(quant)), ('lifetime', gd_num(max(vida[1], 0.01))),
             ('one_shot', 'false' if ps.get('looping') else 'true'),
             ('explosiveness', gd_num(1.0 if rajadas and not taxa else 0.0)),
             ('initial_velocity_min', gd_num(vel[0] * PPU_GODOT)),
             ('initial_velocity_max', gd_num(vel[1] * PPU_GODOT))]
    if vida[0] != vida[1] and vida[1] > 0:
        props.append(('lifetime_randomness', gd_num(max(0.0, min(1.0, 1 - vida[0] / vida[1])))))
    larg = ((tex or {}).get('tamanho') or [100, 100])[0] or 100
    props += [('scale_amount_min', gd_num(tam[0] * PPU_GODOT / larg)),
              ('scale_amount_max', gd_num(tam[1] * PPU_GODOT / larg))]
    if sh.get('enabled'):
        ang = sh.get('angle', 25.0) if sh.get('type') in (4, 8) else 180.0
        props.append(('spread', gd_num(ang)))
        raio = sh.get('radius', {}).get('value', sh.get('radius', 0)) if isinstance(sh.get('radius'), dict) else sh.get('radius', 0)
        if raio:
            props += [('emission_shape', '1'), ('emission_sphere_radius', gd_num(float(raio) * PPU_GODOT))]
    g = _curva_min_max(ini.get('gravityModifier', {}))[1]
    props.append(('gravity', f'Vector2(0, {gd_num(g * 9.81 * PPU_GODOT)})'))
    cor = ini.get('startColor', {})
    c = cor.get('maxColor') or {'r': 1, 'g': 1, 'b': 1, 'a': 1}
    props.append(('color', gd_cor([c['r'], c['g'], c['b'], c['a']])))
    col = ps.get('ColorModule', {})
    if col.get('enabled'):
        gr = col.get('gradient', {}).get('maxGradient', {})
        n_c, n_a = gr.get('m_NumColorKeys', 0), gr.get('m_NumAlphaKeys', 0)
        if n_c:
            pts = []
            for i in range(max(n_c, n_a)):
                k = gr.get(f'key{min(i, n_c - 1)}', {})
                ka = gr.get(f'key{min(i, n_a - 1)}', {}) if n_a else k
                tt = gr.get(f'ctime{min(i, n_c - 1)}', 0) / 65535
                pts.append((tt, [k.get('r', 1), k.get('g', 1), k.get('b', 1), ka.get('a', 1)]))
            gid = cena.sub('Gradient', [('offsets', 'PackedFloat32Array(' + ', '.join(gd_num(t) for t, _ in pts) + ')'),
                                        ('colors', 'PackedColorArray(' + ', '.join(
                                            ', '.join(gd_num(x) for x in c4) for _, c4 in pts) + ')')])
            props.append(('color_ramp', gid))
    if tex and tex.get('arquivo'):
        props.append(('texture', cena.textura(tex['arquivo'])))
    if ini.get('startDelay'):
        d = _curva_min_max(ini['startDelay'])[1]
        if d:
            props.append(('# atraso_inicial_unity', gd_num(d)))
    return [(k, v) for k, v in props if not k.startswith('#')]


# ----------------------------------------------------------------- etapa 5: audio e video


def codigo_sprites(pasta):
    """Codigo do personagem nos nomes dos sprites (ex.: '1ssk' em attack_1_1sskcmb00_0002)."""
    p = os.path.join(pasta, 'sprites.json')
    if not os.path.exists(p):
        return None
    cont = collections.Counter()
    for m in json.load(open(p, encoding='utf-8')).values():
        for x in re.findall(r'(?:^|_)(\d[a-z]{3})[a-z]', m['nome_original']):
            cont[x] += 1
    return cont.most_common(1)[0][0] if cont else None


def etapa_audio(a, indice, pasta, prog):
    import fsb5
    pid = a.id
    cod = codigo_sprites(pasta)
    bancos = {}
    for ent in a.entrada:
        if not fontes.e_pasta(ent):
            continue
        for raiz, _, fs in fontes.percorrer(ent):
            if os.path.basename(raiz) != 'Audio':
                continue
            for f in fs:
                if f.endswith('.bank'):
                    p = os.path.join(raiz, f)
                    if f not in bancos or prioridade('arq::' + p) < prioridade('arq::' + bancos[f]):
                        bancos[f] = p
    escolhidos = {}
    for f, p in sorted(bancos.items()):
        motivo = None
        if f == f'nj_{pid}.bank':
            motivo = 'nome nj_<ID>.bank'
        elif cod:
            try:
                d = fontes.ler_arquivo(p)
                i = d.find(b'FSB5')
                if i >= 0:
                    nomes = [s.name for s in fsb5.FSB5(d[i:]).samples]
                    if nomes and sum(n.lower().startswith(cod) for n in nomes) >= max(3, len(nomes) // 4):
                        motivo = f'amostras com o prefixo {cod} (mesmo codigo dos sprites)'
            except Exception:
                pass
        if motivo:
            escolhidos[f] = (p, motivo)
    print(f'  codigo do personagem nos sprites: {cod}; bancos escolhidos: {list(escolhidos) or "nenhum"}')
    saida = os.path.join(pasta, 'audio')
    os.makedirs(saida, exist_ok=True)
    catalogo = prog.feito('audio') or {}
    for f, (p, motivo) in escolhidos.items():
        if f in catalogo:
            continue
        d = fontes.ler_arquivo(p)
        i = d.find(b'FSB5')
        fsb = fsb5.FSB5(d[i:])
        itens = []
        sub = os.path.join(saida, nome_seguro(f[:-5]))
        os.makedirs(sub, exist_ok=True)
        for s in fsb.samples:
            arq = os.path.join(sub, nome_seguro(s.name) + '.' + fsb.get_sample_extension())
            item = {'nome': s.name, 'frequencia': s.frequency, 'canais': s.channels, 'amostras': s.samples,
                    'duracao_s': round(s.samples / s.frequency, 3) if s.frequency else None}
            try:
                if not os.path.exists(arq):
                    dados = fsb.rebuild_sample(s)
                    with open(arq + '.tmp', 'wb') as fo:
                        fo.write(dados)
                    os.replace(arq + '.tmp', arq)
                item['arquivo'] = os.path.relpath(arq, pasta)
            except Exception as e:
                item['erro'] = f'{type(e).__name__}: {e}'[:200]
            itens.append(item)
        catalogo[f] = {'origem': p, 'motivo': motivo, 'amostras': itens}
        prog.marcar('audio', catalogo)
        print(f'  {f}: {len(itens)} sons ({sum("erro" in x for x in itens)} com erro)')
    # videos
    vids = {}
    for ent in a.entrada:
        if not fontes.e_pasta(ent):
            continue
        for raiz, _, fs in fontes.percorrer(ent):
            if os.path.basename(raiz) == 'Movie':
                for f in fs:
                    if re.match(rf'^{pid}(\D.*)?\.mp4$', f):
                        p = os.path.join(raiz, f)
                        if f not in vids or prioridade('arq::' + p) < prioridade('arq::' + vids[f]):
                            vids[f] = p
    os.makedirs(os.path.join(pasta, 'video'), exist_ok=True)
    for f, p in vids.items():
        dst = os.path.join(pasta, 'video', f)
        if not os.path.exists(dst):
            with open(dst + '.tmp', 'wb') as fo:
                fo.write(fontes.ler_arquivo(p))
            os.replace(dst + '.tmp', dst)
    salvar_json(os.path.join(pasta, 'audio', 'catalogo.json'),
                {'bancos': catalogo, 'videos': vids,
                 'obs': 'qual som toca em qual quadro do golpe esta no logicdata (cifrado); '
                        'nos efeitos ha audioID/audio_delaytime (ver efeitos/<id>.json)'})
    print(f'  videos: {list(vids) or "nenhum"}')
    prog.marcar('video', list(vids))


# ----------------------------------------------------------------- main

LEIAME = """# {pid} exportado para Godot 4

Gerado por `naruto-exportar {pid}` (somente leitura nos arquivos do jogo).

Copie esta pasta para dentro do projeto Godot como `{raiz}/{pid}/`. As cenas usam esse caminho.
Para mudar, rode de novo com `--godot-raiz res://outra/pasta`.

| Pasta / arquivo | Conteudo |
|---|---|
| `sprites/` + `sprites.json` | um PNG por quadro; `offset_godot` = pivo da Unity (use `centered = false`) |
| `ator/<prefab>.tscn` | cena do ninja: hierarquia original (Root/Scale/MainTexture/PRS0...), `AnimationPlayer` com todas as animacoes e tempos reais de cada quadro |
| `ator/<prefab>.json` | as mesmas animacoes em JSON: por trilha, tempo de cada chave e sprite; estados do Animator |
| `dados/{pid}_ninja.json` | ficha (nome, HP, peso, velocidades), habilidades com nome/descricao/recarga e cada golpe (dano, rigidez, forca, alcance...), tremores de camera |
| `efeitos/<id>.tscn` / `.json` | cada efeito: hierarquia, malhas (Polygon2D), particulas (CPUParticles2D aproximado), mistura de cor, animacoes; o JSON tem TODOS os parametros originais |
| `audio/` | sons dos bancos FMOD em .ogg + `catalogo.json` |
| `video/` | videos `{pid}*.mp4` |

Unidades: 1 unidade Unity = 100 px. Eixo Y invertido (Godot cresce para baixo).

Fidelidade:
- **Exato**: quadros, pivos, tempos das animacoes do ator, numeros das tabelas, sons, video,
  todos os parametros dos efeitos (no JSON).
- **Aproximado** (conferir no visual): nas cenas de efeito, particulas (so os parametros principais
  do ParticleSystem viram CPUParticles2D), modos de mistura sem equivalente no Godot (screen -> add) e a
  animacao "efeito", que aplica NcCurveAnimation/NcDelayActive/NcSpriteAnimation como o FXMaker faz.
- **Nao convertido na cena** (so no JSON): NcUvAnimation (rolagem de UV), KHEffectAnimation (parametros de shader),
  curvas de cor/tamanho ao longo da vida das particulas alem do gradiente de cor.
Limites conhecidos: ver `inventario/RELATORIO.md` (hitboxes/quadros ativos ficam no logicdata cifrado).
"""


def main():
    ap = argparse.ArgumentParser(prog='naruto-exportar', add_help=False,
                                 description='Exporta um ninja para o Godot 4 (somente leitura nos arquivos do jogo).')
    ap.add_argument('--ajuda', '-h', action='help', help='mostra esta ajuda')
    ap.add_argument('id', help='ID do ninja, ex.: 90003')
    ap.add_argument('--etapas', default='1,2,3,4,5', help='quais etapas rodar (padrao: 1,2,3,4,5)')
    ap.add_argument('--saida', '-s', default=SAIDA_PADRAO, help=f'pasta de saida (padrao: {SAIDA_PADRAO})')
    ap.add_argument('--inventario', default=INVENTARIO_PADRAO, help='pasta do inventario')
    ap.add_argument('--entrada', '-e', action='append', help='APK ou pasta (padrao: os do inventario)')
    ap.add_argument('--godot-raiz', default='res://naruto', help='onde a pasta vai ficar no projeto Godot')
    ap.add_argument('--refazer', action='store_true', help='ignora o progresso salvo')
    a = ap.parse_args()
    a.entrada = a.entrada or inv.ENTRADAS_PADRAO
    etapas = {int(x) for x in a.etapas.split(',') if x.strip()}
    pasta = os.path.join(a.saida, a.id)
    checar_espaco(pasta)
    if a.refazer and os.path.exists(os.path.join(pasta, '.progresso.json')):
        os.remove(os.path.join(pasta, '.progresso.json'))
    prog = Progresso(pasta)
    ini = time.time()
    print('Carregando inventario...')
    indice = Indice(a.inventario)
    if etapas & {1, 2}:
        print('Etapas 1+2: sprites e animacoes do ator')
        etapa_ator(a, indice, pasta, prog)
    if 3 in etapas:
        print('Etapa 3: tabelas')
        etapa_tabelas(a, indice, pasta, prog)
    if 4 in etapas:
        print('Etapa 4: efeitos')
        etapa_efeitos(a, indice, pasta, prog)
    if 5 in etapas:
        print('Etapa 5: audio e video')
        etapa_audio(a, indice, pasta, prog)
    with open(os.path.join(pasta, 'LEIAME.md'), 'w', encoding='utf-8') as f:
        f.write(LEIAME.format(pid=a.id, raiz=a.godot_raiz))
    print(f'Pronto em {inv.fmt_tempo(time.time() - ini)}: {pasta}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
