"""Inventario tecnico dos arquivos do Naruto Mobile (fase de investigacao).

Somente LEITURA nos arquivos do jogo. Tudo o que e gerado vai para a pasta de saida
(padrao ./inventario).

Uso:
  naruto-inventario bundles     # passo 1: um registro por bundle (retomavel)
  naruto-inventario soltos      # passo 1: arquivos que nao sao bundles Unity
  naruto-inventario resumo      # passo 1: gera resumo.md a partir de bundles.jsonl
  naruto-inventario tudo        # os tres acima, em ordem
  naruto-inventario metadados   # passo 2: decifra o global-metadata.dat e lista as tabelas protobuf
  naruto-inventario personagem 90001   # passo 2: tudo sobre um personagem (precisa do passo 1)
  naruto-inventario --ajuda
"""
import argparse
import collections
import json
import math
import os
import re
import shutil
import struct
import sys
import time
import warnings
import zlib
from multiprocessing import Pool

warnings.filterwarnings('ignore')

from . import fontes
from .khfs import kh_version

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENTRADAS_PADRAO = ['/sdcard/Download/jogo/base.apk',
                   '/sdcard/Download/jogo_baixado/data/com.tencent.KiHan']
SAIDA_PADRAO = os.path.join(RAIZ, 'inventario')
ESPACO_MINIMO = 500 * 1024 * 1024
LOTE = 200


# ----------------------------------------------------------------- utilidades
def _unitypy():
    warnings.simplefilter('ignore')
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = '2021.3.16f1'
    return UnityPy


def carregar_bytes(raw):
    from .khfs import to_unityfs
    return _unitypy().load(to_unityfs(raw))


def checar_espaco(pasta, minimo=ESPACO_MINIMO):
    livre = shutil.disk_usage(pasta).free
    if livre < minimo:
        sys.exit(f'Pouco espaco livre ({livre / 2**20:.0f} MB). Libere espaco e tente de novo.')
    return livre


def assinatura_kh(raw):
    m, _ = kh_version(raw)
    if m:
        return m.decode()
    return raw[:raw.find(b'\0')].decode('latin1') if b'\0' in raw[:16] else raw[:8].hex()


def fmt_tempo(seg):
    seg = int(seg)
    return f'{seg // 3600}h{seg % 3600 // 60:02d}m' if seg >= 3600 else f'{seg // 60}m{seg % 60:02d}s'


def separar_ref(ref):
    tipo, resto = ref.split('::', 1)
    if tipo == 'apk':
        apk, membro = resto.split('::', 1)
        return 'apk', apk, membro
    return 'data', resto, None


# ----------------------------------------------------------------- passo 1: bundles
def _inventariar(item):
    ref, tam, assin = item
    origem, arquivo, membro = separar_ref(ref)
    reg = {'ref': ref, 'origem': origem, 'arquivo': arquivo, 'membro': membro,
           'tamanho': tam, 'assin': assin}
    try:
        raw = fontes.ler(ref)
        reg['kh'] = assinatura_kh(raw)
        env = carregar_bytes(raw)
        reg['container'] = sorted(env.container.keys())
        tipos = collections.Counter()
        for o in env.objects:
            try:
                tipos[o.type.name] += 1
            except Exception:
                tipos[f'class_{o.class_id}'] += 1
        reg['tipos'] = dict(tipos)
        try:
            reg['unity'] = str(next(iter(env.files.values())).version_engine)
        except Exception:
            pass
    except Exception as e:
        reg['erro'] = f'{type(e).__name__}: {e}'[:300]
    return reg


def cmd_bundles(a):
    saida = a.saida
    os.makedirs(saida, exist_ok=True)
    checar_espaco(saida)
    jl = os.path.join(saida, 'bundles.jsonl')
    feitos = {}
    if os.path.exists(jl):
        for linha in open(jl, encoding='utf-8'):
            try:
                r = json.loads(linha)
                feitos[r['ref']] = r['assin']
            except (ValueError, KeyError):
                pass  # linha cortada por fechamento abrupto: sera refeita
    print('Procurando bundles em:', ', '.join(a.entrada))
    refs = fontes.listar(a.entrada)
    faltam = [r for r in refs if feitos.get(r[0]) != r[2]]
    print(f'  {len(refs)} bundles, {len(refs) - len(faltam)} ja no cache, {len(faltam)} a fazer.')
    if not faltam:
        return
    ini, n = time.time(), 0
    with open(jl, 'a', encoding='utf-8') as f, Pool(a.processos) as p:
        for i in range(0, len(faltam), LOTE):
            if shutil.disk_usage(saida).free < ESPACO_MINIMO:
                print('\nEspaco livre acabando; parei. Rode de novo depois de liberar espaco.')
                return
            for reg in p.imap_unordered(_inventariar, faltam[i:i + LOTE], chunksize=4):
                f.write(json.dumps(reg, ensure_ascii=False) + '\n')
                n += 1
            f.flush()
            os.fsync(f.fileno())
            dec = time.time() - ini
            print(f'\r  {n}/{len(faltam)} - faltam ~{fmt_tempo(dec / n * (len(faltam) - n))}   ',
                  end='', flush=True)
    print('\n  pronto.')


def ler_bundles(saida):
    regs = {}
    for linha in open(os.path.join(saida, 'bundles.jsonl'), encoding='utf-8'):
        try:
            r = json.loads(linha)
            regs[r['ref']] = r
        except (ValueError, KeyError):
            pass
    return list(regs.values())


# ----------------------------------------------------------------- nomes internos (CAB) de cada bundle
def _ler_cabecalho(ref):
    origem, arquivo, membro = separar_ref(ref)
    if origem == 'apk':
        return fontes.ler(ref)
    from .khfs import tamanho_cabecalho
    with open(arquivo, 'rb') as f:
        ini = f.read(64)
        n = tamanho_cabecalho(ini)
        return ini + f.read(max(0, n - 64))


def _cabs_um(ref):
    from .khfs import nomes_internos
    try:
        return {'ref': ref, 'nos': nomes_internos(_ler_cabecalho(ref))}
    except Exception as e:
        return {'ref': ref, 'erro': f'{type(e).__name__}: {e}'[:200]}


def cmd_cabs(a):
    """Mapa nome interno (CAB-...) -> bundle, para resolver dependencias entre bundles."""
    if not os.path.exists(os.path.join(a.saida, 'bundles.jsonl')):
        sys.exit('Rode  naruto-inventario bundles  antes.')
    checar_espaco(a.saida)
    jl = os.path.join(a.saida, 'cabs.jsonl')
    feitos = set()
    if os.path.exists(jl):
        for linha in open(jl, encoding='utf-8'):
            try:
                feitos.add(json.loads(linha)['ref'])
            except (ValueError, KeyError):
                pass
    refs = [r['ref'] for r in ler_bundles(a.saida) if r['ref'] not in feitos]
    print(f'Nomes internos: {len(feitos)} ja no cache, {len(refs)} a fazer.')
    ini, n = time.time(), 0
    with open(jl, 'a', encoding='utf-8') as f, Pool(a.processos) as p:
        for i in range(0, len(refs), LOTE * 5):
            for reg in p.imap_unordered(_cabs_um, refs[i:i + LOTE * 5], chunksize=16):
                f.write(json.dumps(reg, ensure_ascii=False) + '\n')
                n += 1
            f.flush()
            os.fsync(f.fileno())
            dec = time.time() - ini
            print(f'\r  {n}/{len(refs)} - faltam ~{fmt_tempo(dec / n * (len(refs) - n))}   ', end='', flush=True)
    print('\n  pronto.')


def ler_cabs(saida):
    """{nome_interno: [refs]} (sem o sufixo .resS)."""
    m = collections.defaultdict(list)
    path = os.path.join(saida, 'cabs.jsonl')
    if not os.path.exists(path):
        return m
    for linha in open(path, encoding='utf-8'):
        try:
            r = json.loads(linha)
        except ValueError:
            continue
        for n in r.get('nos', []):
            if not n.endswith(('.resS', '.resource')):
                m[n].append(r['ref'])
    return m


# ----------------------------------------------------------------- passo 1: arquivos soltos
def cmd_soltos(a):
    os.makedirs(a.saida, exist_ok=True)
    linhas = []
    for ent in a.entrada:
        if os.path.isfile(ent):
            continue  # APKs: o conteudo nao-bundle e listado em soltos_apk
        for r, _, fs in os.walk(ent):
            for nome in fs:
                p = os.path.join(r, nome)
                try:
                    with open(p, 'rb') as fh:
                        cab = fh.read(16)
                    tam = os.path.getsize(p)
                except OSError as e:
                    linhas.append({'arquivo': p, 'erro': str(e)})
                    continue
                if cab.startswith(b'Unity'):
                    continue
                ext = os.path.splitext(nome)[1].lower() or '(sem)'
                linhas.append({'arquivo': p, 'ext': ext, 'tamanho': tam, 'cab16': cab.hex(' ')})
    for ent in a.entrada:
        if os.path.isfile(ent) and ent.lower().endswith('.apk'):
            z = fontes._zip(ent)
            for zi in z.infolist():
                n = zi.filename
                if n.startswith('assets/bundle/') or n == 'assets/bin/Data/data.unity3d' or n.endswith('/'):
                    continue
                if not (n.startswith('assets/') or n.startswith('lib/arm64-v8a/')):
                    continue
                with z.open(zi) as fh:
                    cab = fh.read(16)
                linhas.append({'arquivo': f'{ent}::{n}', 'ext': os.path.splitext(n)[1].lower() or '(sem)',
                               'tamanho': zi.file_size, 'cab16': cab.hex(' ')})
    with open(os.path.join(a.saida, 'soltos.jsonl'), 'w', encoding='utf-8') as f:
        for l in linhas:
            f.write(json.dumps(l, ensure_ascii=False) + '\n')
    por_ext = collections.defaultdict(lambda: [0, 0, None])
    for l in linhas:
        if 'ext' in l:
            e = por_ext[l['ext']]
            e[0] += 1
            e[1] += l['tamanho']
            e[2] = e[2] or l['cab16']
    with open(os.path.join(a.saida, 'soltos.md'), 'w', encoding='utf-8') as f:
        f.write('# Arquivos que nao sao bundles Unity\n\nLista completa em `soltos.jsonl`.\n\n')
        f.write('| Extensao | Qtde | Tamanho total | Primeiros 16 bytes (exemplo) |\n|---|---:|---:|---|\n')
        for ext, (q, t, cab) in sorted(por_ext.items(), key=lambda x: -x[1][1]):
            f.write(f'| `{ext}` | {q} | {t / 2**20:.1f} MB | `{cab}` |\n')
    print(f'  {len(linhas)} arquivos nao-bundle listados em soltos.jsonl / soltos.md')


# ----------------------------------------------------------------- passo 1: resumo
def prefixo(path, nivel):
    partes = path.split('/')[:-1]
    if len(partes) > 1 and partes[1] == 'resources':
        nivel += 1
    return '/'.join(partes[:nivel]) or '(raiz)'


def cmd_resumo(a):
    if not os.path.exists(os.path.join(a.saida, 'bundles.jsonl')):
        print('  bundles.jsonl ainda nao existe: rode  naruto-inventario bundles  primeiro.')
        return
    regs = ler_bundles(a.saida)
    ok = [r for r in regs if 'erro' not in r]
    erros = [r for r in regs if 'erro' in r]
    tipos_total = collections.Counter()
    por_cat = collections.defaultdict(collections.Counter)   # categoria -> tipos
    tam_cat = collections.Counter()
    qtd_cat = collections.Counter()
    pref3 = collections.Counter()
    kh = collections.Counter(r.get('kh', '?') for r in regs)
    origem = collections.Counter(r['origem'] for r in regs)
    for r in ok:
        cont = r.get('container') or []
        cats = collections.Counter(prefixo(p, 2) for p in cont) or collections.Counter({'(sem container)': 1})
        cat = cats.most_common(1)[0][0]
        por_cat[cat].update(r.get('tipos', {}))
        tipos_total.update(r.get('tipos', {}))
        tam_cat[cat] += r['tamanho']
        qtd_cat[cat] += 1
        for p in cont:
            pref3[prefixo(p, 3)] += 1
    principais = [t for t, _ in tipos_total.most_common()]
    pedidos = ['Sprite', 'Texture2D', 'MonoBehaviour', 'MonoScript', 'TextAsset', 'AnimationClip',
               'Animator', 'AnimatorController', 'ParticleSystem', 'ParticleSystemRenderer', 'Material',
               'Shader', 'AudioClip', 'VideoClip', 'GameObject', 'PrefabInstance']
    colunas = [t for t in pedidos if t in tipos_total] + [t for t in principais if t not in pedidos][:8]
    with open(os.path.join(a.saida, 'resumo.md'), 'w', encoding='utf-8') as f:
        f.write('# Resumo do inventario de bundles\n\n')
        f.write(f'- Bundles: **{len(regs)}** ({dict(origem)}), lidos com sucesso: **{len(ok)}**, '
                f'com erro: **{len(erros)}**\n')
        f.write(f'- Assinaturas: {dict(kh)}\n')
        f.write(f'- Tamanho total: {sum(r["tamanho"] for r in regs) / 2**30:.2f} GB\n\n')
        f.write('## Total de objetos por tipo\n\n| Tipo | Objetos |\n|---|---:|\n')
        for t, q in tipos_total.most_common():
            f.write(f'| {t} | {q} |\n')
        ausentes = [t for t in pedidos if t not in tipos_total]
        if ausentes:
            f.write(f'\nTipos pedidos que **nao aparecem** em nenhum bundle: {", ".join(ausentes)}\n')
        f.write('\n## Tipos x categoria (prefixo de 2 niveis do container)\n\n')
        f.write('Cada bundle conta na categoria mais comum entre os seus caminhos.\n\n')
        f.write('| Categoria | Bundles | Tamanho | ' + ' | '.join(colunas) + ' |\n')
        f.write('|---|---:|---:|' + '---:|' * len(colunas) + '\n')
        for cat, _ in tam_cat.most_common():
            c = por_cat[cat]
            f.write(f'| `{cat}` | {qtd_cat[cat]} | {tam_cat[cat] / 2**20:.0f} MB | '
                    + ' | '.join(str(c.get(t, '')) for t in colunas) + ' |\n')
        f.write('\n## 50 prefixos de caminho mais comuns (3 niveis)\n\n| Prefixo | Caminhos |\n|---|---:|\n')
        for p, q in pref3.most_common(50):
            f.write(f'| `{p}` | {q} |\n')
        if erros:
            f.write('\n## Erros de leitura\n\n')
            ec = collections.Counter(r['erro'][:120] for r in erros)
            f.write('| Erro | Qtde | Exemplo |\n|---|---:|---|\n')
            for e, q in ec.most_common(20):
                ex = next(r['ref'] for r in erros if r['erro'][:120] == e)
                f.write(f'| `{e}` | {q} | `{ex}` |\n')
    print(f'  resumo.md gerado ({len(regs)} bundles).')


# ----------------------------------------------------------------- metadados IL2CPP
# O global-metadata.dat do jogo tem XOR 0x66 no cabecalho, nos primeiros 0x5000 bytes e nos
# bytes [0x1000, 0x5000) de cada bloco de 64 KB. A assinatura e a versao (8 primeiros bytes)
# foram trocadas; o resto do arquivo e o formato v29 normal (Unity 2021.3).
META_APK = 'assets/bin/Data/Managed/Metadata/global-metadata.dat'
META_SECOES = ('stringLiteral stringLiteralData string events properties methods parameterDefaultValues '
               'fieldDefaultValues fieldAndParameterDefaultValueData fieldMarshaledSizes parameters fields '
               'genericParameters genericParameterConstraints genericContainers nestedTypes interfaces '
               'vtableMethods interfaceOffsets typeDefinitions images assemblies fieldRefs referencedAssemblies '
               'attributeData attributeDataRange unresolvedVirtualCallParameterTypes '
               'unresolvedVirtualCallParameterRanges windowsRuntimeTypeNames windowsRuntimeStrings '
               'exportedTypeDefinitions').split()


def _xor66(b):
    return bytes(c ^ 0x66 for c in b)


def decifrar_metadata(m):
    d = bytearray(m)
    d[0:0x1000] = _xor66(d[0:0x1000])
    for base in range(0, len(d), 0x10000):
        s, e = base + 0x1000, min(base + 0x5000, len(d))
        if s < e:
            d[s:e] = _xor66(d[s:e])
    d[0:8] = b'\xaf\x1b\xb1\xfa' + struct.pack('<I', 29)
    return bytes(d)


class Metadata:
    TD = 88  # tamanho do Il2CppTypeDefinition na v29

    def __init__(self, dados):
        self.m = dados
        h = struct.unpack('<64I', dados[:0x100])
        self.sec = {n: (h[2 + 2 * i], h[3 + 2 * i]) for i, n in enumerate(META_SECOES)}
        so, ss = self.sec['string']
        self.STR = dados[so:so + ss]
        self.nt = self.sec['typeDefinitions'][1] // self.TD
        ro, rs = self.sec['attributeDataRange']
        self._ranges = [struct.unpack('<II', dados[ro + 8 * i:ro + 8 * i + 8]) for i in range(rs // 8)]
        self._tok = collections.defaultdict(list)
        for i, (tok, _) in enumerate(self._ranges):
            self._tok[tok].append(i)

    def s(self, i):
        try:
            return self.STR[i:self.STR.index(b'\0', i)].decode('utf-8', 'replace')
        except ValueError:
            return f'?{i}'

    def tipo(self, i):
        o = self.sec['typeDefinitions'][0] + i * self.TD
        v = struct.unpack('<16i8HII', self.m[o:o + self.TD])
        return {'name': self.s(v[0]), 'ns': self.s(v[1]), 'fieldStart': v[8], 'field_count': v[18],
                'token': v[25]}

    def campo(self, i):
        o = self.sec['fields'][0] + 12 * i
        n, t, tok = struct.unpack('<iiI', self.m[o:o + 12])
        return self.s(n), tok

    def _attr(self, tok):
        ao, asz = self.sec['attributeData']
        for i in self._tok.get(tok, []):
            ini = self._ranges[i][1]
            fim = self._ranges[i + 1][1] if i + 1 < len(self._ranges) else asz
            yield self.m[ao + ini:ao + fim]

    @staticmethod
    def _cu(b, o):
        c = b[o]
        if c < 0x80:
            return c, o + 1
        if c < 0xC0:
            return ((c & 0x3f) << 8) | b[o + 1], o + 2
        if c < 0xE0:
            return ((c & 0x1f) << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3], o + 4
        return struct.unpack('<I', b[o + 1:o + 5])[0], o + 5

    def campos_proto(self, ti):
        """[(tag ProtoMember ou None, nome)] na ordem de declaracao."""
        t = self.tipo(ti)
        out = []
        for j in range(t['field_count']):
            nome, tok = self.campo(t['fieldStart'] + j)
            tag = None
            for b in self._attr(tok):
                # 1 atributo, ctor (int32), 1 argumento do tipo I4 (0x08), valor comprimido com zigzag
                if len(b) > 9 and b[0] == 1 and b[7] == 0x03 and b[8] == 0x08:
                    v, _ = self._cu(b, 9)
                    tag = (v >> 1) ^ -(v & 1)
                    break
            out.append((tag, nome))
        return out


def carregar_metadata(entradas):
    for e in entradas:
        if os.path.isdir(e):
            p = os.path.join(e, 'files', 'il2cpp', 'Metadata', 'global-metadata.dat')
            if not os.path.exists(p):
                p = os.path.join(e, 'il2cpp', 'Metadata', 'global-metadata.dat')
            if os.path.exists(p):
                return p, open(p, 'rb').read()
    for e in entradas:
        if e.lower().endswith('.apk'):
            return f'{e}::{META_APK}', fontes._zip(e).read(META_APK)
    return None, None


def cmd_metadados(a):
    origem, m = carregar_metadata(a.entrada)
    if m is None:
        sys.exit('global-metadata.dat nao encontrado.')
    pasta = os.path.join(a.saida, 'metadados')
    os.makedirs(pasta, exist_ok=True)
    checar_espaco(a.saida)
    rel = {'origem': origem, 'tamanho': len(m), 'cab16': m[:16].hex(' '),
           'assinatura_padrao_AF1BB1FA': m[:4] == b'\xaf\x1b\xb1\xfa'}
    d = decifrar_metadata(m)
    md = Metadata(d)
    ruins = sum(1 for i in range(md.nt) if md.tipo(i)['name'].startswith('?'))
    rel.update({'tipos': md.nt, 'tipos_com_nome_invalido': ruins, 'secoes': md.sec})
    out = os.path.join(pasta, 'global-metadata.decifrado.dat')
    open(out, 'wb').write(d)
    tabelas = {}
    for i in range(md.nt):
        t = md.tipo(i)
        if t['ns'] == 'kihan_general_table':
            tabelas[t['name']] = [[tag, nome] for tag, nome in md.campos_proto(i)]
    json.dump(tabelas, open(os.path.join(pasta, 'tabelas_proto.json'), 'w'), ensure_ascii=False, indent=0)
    json.dump(rel, open(os.path.join(pasta, 'metadata_info.json'), 'w'), ensure_ascii=False, indent=1)
    print(f'  metadata: {md.nt} tipos ({ruins} com nome invalido); {len(tabelas)} classes de tabela.')
    print(f'  decifrado em {out} (para usar no Il2CppDumper junto com o libil2cpp.so do APK)')


# ----------------------------------------------------------------- protobuf sem schema
def _varint(b, o):
    r = s = 0
    while True:
        c = b[o]
        o += 1
        r |= (c & 0x7f) << s
        s += 7
        if c < 0x80:
            return r, o


def pb_campos(b):
    o = 0
    while o < len(b):
        k, o = _varint(b, o)
        f, w = k >> 3, k & 7
        if f == 0:
            raise ValueError('campo 0')
        if w == 0:
            v, o = _varint(b, o)
        elif w == 1:
            v, o = struct.unpack('<q', b[o:o + 8])[0], o + 8
        elif w == 5:
            v, o = struct.unpack('<f', b[o:o + 4])[0], o + 4
        elif w == 2:
            n, o = _varint(b, o)
            v, o = b[o:o + n], o + n
            if o > len(b):
                raise ValueError('tamanho alem do fim')
        else:
            raise ValueError(f'wire type {w}')
        yield f, w, v


def pb_decodificar(b, schema=None, tabelas=None, filhos=None, prof=0):
    """Decodifica protobuf. schema: classe em tabelas (tag -> nome do campo).
    filhos: {nome_do_campo: classe} ou {nome_do_campo: '[]Classe'} (mensagem cujo campo 1 e a lista).
    Sub-mensagens com um unico campo 1 inteiro sao o tipo de ponto fixo do jogo (Q32.32):
    viram {'raw': inteiro, 'valor': raw / 2^32}."""
    nomes = {t: n for t, n in (tabelas or {}).get(schema, []) if t is not None}
    out = []
    for f, w, v in pb_campos(b):
        nome = nomes.get(f, f'#{f}')
        if w == 2:
            sub = None
            filho = (filhos or {}).get(nome)
            if prof < 8 and v and not _parece_texto(v):
                try:
                    if filho and filho.startswith('[]'):
                        sub = [pb_decodificar(x, filho[2:], tabelas, filhos, prof + 2)
                               for ff, ww, x in pb_campos(v) if ff == 1 and ww == 2]
                    else:
                        sub = pb_decodificar(v, filho, tabelas, filhos, prof + 1)
                        if len(sub) == 1 and sub[0][0] in ('#1',) and isinstance(sub[0][1], int):
                            raw = sub[0][1]
                            sub = {'raw': raw, 'valor': round(raw / 2**32, 6)}
                except Exception:
                    sub = None
            if sub is not None:
                v = sub
            else:
                try:
                    v = v.decode('utf-8')
                except UnicodeDecodeError:
                    v = v.hex()
        elif w == 0 and v >= 1 << 63:
            v -= 1 << 64
        out.append([nome, v])
    return out


def _parece_texto(b):
    try:
        s = b.decode('utf-8')
    except UnicodeDecodeError:
        return False
    return all(c.isprintable() or c in '\n\r\t' for c in s)


def ler_stream(path):
    """Arquivos de StreamConfig: [u32 tamanho do indice][indice protobuf][registros protobuf]."""
    b = open(path, 'rb').read()
    hl = struct.unpack('<I', b[:4])[0]
    idx, dados = b[4:4 + hl], b[4 + hl:]
    (_, _, lista), = [x for x in pb_campos(idx) if x[0] == 1][:1]
    ents = [dict((f, v) for f, w, v in pb_campos(x)) for f, w, x in pb_campos(lista)]
    info = ents.pop() if ents and 1 in ents[-1] and isinstance(ents[-1][1], bytes) else {}
    regs = []
    for i, e in enumerate(ents):
        fim = ents[i + 1][3] if i + 1 < len(ents) else len(dados)
        regs.append((e.get(1, e.get(2)), dados[e.get(3, 0):fim]))
    info = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in info.items()}
    return info, regs


# ----------------------------------------------------------------- passo 2: um personagem a fundo
HASHES_ATRIBUTO = {zlib.crc32(n.encode()): n for n in (
    'VisibleMeshListIndex', 'VisibleSubMeshIndex', 'm_Sprite', 'm_Enabled', 'm_IsActive', 'm_Color',
    'm_Color.r', 'm_Color.g', 'm_Color.b', 'm_Color.a', 'm_FlipX', 'm_FlipY', 'm_SortingOrder')}
TIPO_BINDING = {1: 'GameObject', 4: 'Transform', 114: 'MonoBehaviour', 212: 'SpriteRenderer', 23: 'MeshRenderer'}
ATRIBUTO_TRANSFORM = {1: 'posicao', 2: 'rotacao(quat)', 3: 'escala', 4: 'rotacao(euler)'}


def entropia(b):
    if not b:
        return 0.0
    c = collections.Counter(b)
    n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def formato_dados(b):
    if not b:
        return 'vazio'
    if b[:4] == b'!1@3':
        return 'lua cifrado (prefixo !1@3 + base64)'
    if b[:1] in (b'{', b'[') or b[:3] == b'\xef\xbb\xbf':
        return 'texto/JSON'
    if b'{"' in b[:64]:
        return 'serializado Unity com JSON embutido'
    if entropia(b) > 7.5:
        return f'cifrado/comprimido (entropia {entropia(b):.2f}, cabecalho {b[:2].hex()})'
    try:
        list(pb_campos(b))
        return 'protobuf'
    except Exception:
        pass
    return f'binario proprio (entropia {entropia(b):.2f})'


def decodificar_streamed(dados_u32):
    """m_StreamedClip: lista de quadros (tempo, [(curva, valor)])."""
    raw = struct.pack(f'<{len(dados_u32)}I', *dados_u32)
    o, quadros = 0, []
    while o + 8 <= len(raw):
        tempo, n = struct.unpack('<fI', raw[o:o + 8])
        o += 8
        chaves = []
        for _ in range(n):
            idx, = struct.unpack('<I', raw[o:o + 4])
            coef = struct.unpack('<4f', raw[o + 4:o + 20])
            chaves.append((idx, coef[3]))
            o += 20
        quadros.append((tempo, chaves))
    return quadros


def resumo_clip(t):
    mc = t.get('m_MuscleClip', {})
    clip = mc.get('m_Clip', {}).get('data', {})
    binds = t.get('m_ClipBindingConstant', {}).get('genericBindings', [])
    alvos = []
    for b in binds:
        tid = b.get('typeID')
        if tid == 4:
            nome = ATRIBUTO_TRANSFORM.get(b['attribute'], b['attribute'])
        else:
            nome = HASHES_ATRIBUTO.get(b['attribute'], b['attribute'])
        alvos.append(f"{TIPO_BINDING.get(tid, tid)}.{nome}{' (PPtr)' if b.get('isPPtrCurve') else ''}")
    sc = clip.get('m_StreamedClip', {})
    quadros = decodificar_streamed(sc.get('data', [])) if sc.get('data') else []
    tempos = sorted({round(q[0], 4) for q in quadros if -1e30 < q[0] < 1e30})
    return {'nome': t['m_Name'], 'taxa': t.get('m_SampleRate'), 'inicio': mc.get('m_StartTime'),
            'fim': mc.get('m_StopTime'), 'loop': mc.get('m_LoopTime'),
            'curvas_streamed': sc.get('curveCount'), 'quadros_dense': clip.get('m_DenseClip', {}).get('m_FrameCount'),
            'curvas_constantes': len(clip.get('m_ConstantClip', {}).get('data', [])),
            'alvos': collections.Counter(alvos), 'tempos_das_chaves': tempos[:200],
            'eventos': [{'tempo': e['time'], 'funcao': e['functionName'], 'texto': e['data'],
                         'int': e['intParameter'], 'float': e['floatParameter']} for e in t.get('m_Events', [])],
            '_quadros': quadros}


def cmd_personagem(a):
    pid = a.id
    if not os.path.exists(os.path.join(a.saida, 'bundles.jsonl')):
        sys.exit('Rode  naruto-inventario bundles  antes.')
    out = os.path.join(a.saida, 'amostras', pid)
    for sub in ('sprites', 'efeitos', 'typetrees', 'tabelas', 'audio', 'video', 'clips'):
        os.makedirs(os.path.join(out, sub), exist_ok=True)
    checar_espaco(a.saida)
    rx = re.compile(rf'(?<![0-9]){re.escape(pid)}(?![0-9])')
    regs = [r for r in ler_bundles(a.saida) if 'erro' not in r]
    meus = [r for r in regs if any(rx.search(p) for p in r.get('container', []))]
    rel = {'id': pid, 'bundles': [], 'caminhos': collections.Counter(), 'sprites': {}, 'monobehaviours': {},
           'clips': [], 'textassets': [], 'efeitos': [], 'erros': []}
    for r in meus:
        rel['bundles'].append({'ref': r['ref'], 'tipos': r.get('tipos'),
                               'container': [p for p in r['container'] if rx.search(p)]})
        for p in r['container']:
            if rx.search(p):
                rel['caminhos'][re.sub(r'[0-9]+', '#', p)] += 1
    print(f'  {len(meus)} bundles com o ID {pid}.')
    sprites, mbs_vistos, png_salvos = {}, set(), 0
    for r in meus:
        try:
            env = carregar_bytes(fontes.ler(r['ref']))
        except Exception as e:
            rel['erros'].append(f"{r['ref']}: {type(e).__name__}: {e}"[:300])
            continue
        efeito = any('/effect' in p for p in r['container'])
        for o in env.objects:
            t = o.type.name
            try:
                if t == 'Sprite':
                    x = o.read()
                    rd = x.m_RD
                    sprites[x.m_Name] = {'rect': [x.m_Rect.x, x.m_Rect.y, x.m_Rect.width, x.m_Rect.height],
                                         'pivo': [x.m_Pivot.x, x.m_Pivot.y], 'ppu': x.m_PixelsToUnits,
                                         'offset_textura': [rd.textureRectOffset.x, rd.textureRectOffset.y],
                                         'bundle': r['ref']}
                    if png_salvos < 12 and not efeito and re.search(r'_0*[0-9]{1,4}[A-Z]?$', x.m_Name):
                        x.image.save(os.path.join(out, 'sprites', nome_arquivo(x.m_Name) + '.png'))
                        png_salvos += 1
                elif t == 'MonoBehaviour':
                    mb = o.read(check_read=False)
                    try:
                        cn = mb.m_Script.read().m_ClassName
                    except Exception:
                        cn = '(script em outro bundle)'
                    rel['monobehaviours'][cn] = rel['monobehaviours'].get(cn, 0) + 1
                    if cn not in mbs_vistos:
                        mbs_vistos.add(cn)
                        try:
                            tt = o.read_typetree()
                            json.dump(tt, open(os.path.join(out, 'typetrees', nome_arquivo(cn) + '.json'), 'w'),
                                      ensure_ascii=False, indent=1, default=str)
                        except Exception as e:
                            rel['erros'].append(f'TypeTree {cn}: {type(e).__name__}: {e}'[:300])
                elif t == 'AnimationClip':
                    rc = resumo_clip(o.read_typetree())
                    q = rc.pop('_quadros')
                    if len(rel['clips']) < 400:
                        rel['clips'].append(rc)
                    if len(rel['clips']) <= 3:
                        json.dump(q, open(os.path.join(out, 'clips', nome_arquivo(rc['nome']) + '.json'), 'w'))
                elif t == 'TextAsset':
                    x = o.read()
                    s = x.m_Script
                    b = s.encode('utf-8', 'surrogateescape') if isinstance(s, str) else bytes(s)
                    info = {'nome': x.m_Name, 'tamanho': len(b), 'cab16': b[:16].hex(' '),
                            'formato': formato_dados(b), 'bundle': r['ref']}
                    rel['textassets'].append(info)
                    base = os.path.join(out, 'tabelas', nome_arquivo(x.m_Name))
                    open(base + '.bin', 'wb').write(b)
                    if info['formato'] == 'protobuf':
                        json.dump(pb_decodificar(b), open(base + '.json', 'w'), ensure_ascii=False, indent=1,
                                  default=str)
                elif t == 'ParticleSystem' and len(rel['efeitos']) < 3:
                    tt = o.read_typetree()
                    rel['efeitos'].append({'bundle': r['ref'], 'container': r['container'][:3]})
                    json.dump(tt, open(os.path.join(out, 'efeitos', f'particlesystem_{len(rel["efeitos"])}.json'),
                                       'w'), ensure_ascii=False, indent=1, default=str)
                elif t == 'Texture2D' and efeito and png_salvos < 20:
                    x = o.read()
                    if x.m_Width:
                        x.image.save(os.path.join(out, 'efeitos', nome_arquivo(x.m_Name) + '.png'))
                        png_salvos += 1
            except Exception as e:
                rel['erros'].append(f"{t} em {r['ref']}: {type(e).__name__}: {e}"[:300])
    rel['sprites'] = analisar_sprites(sprites)
    json.dump(sprites, open(os.path.join(out, 'sprites', 'sprites.json'), 'w'), ensure_ascii=False, indent=0)
    rel['outros_arquivos'] = arquivos_por_id(a.entrada, pid, out)
    rel['tabelas_stream'] = tabelas_do_personagem(a, pid, out)
    rel['caminhos'] = dict(rel['caminhos'].most_common())
    json.dump(rel, open(os.path.join(out, 'personagem.json'), 'w'), ensure_ascii=False, indent=1, default=str)
    print(f'  amostras em {out}')


def nome_arquivo(s):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f ]', '_', s)[:120] or 'sem_nome'


def analisar_sprites(sprites):
    """Agrupa os sprites do sequencepack em animacoes: quadros, pedacos B/C e saltos de numeracao."""
    anims = collections.defaultdict(lambda: collections.defaultdict(list))
    for nome in sprites:
        m = re.match(r'^(.*?)_?([0-9]{4})([A-Z]?)$', nome)
        if m:
            anims[m.group(1)][int(m.group(2))].append(m.group(3) or '-')
    res = {}
    for an, qs in sorted(anims.items()):
        nums = sorted(qs)
        saltos = collections.Counter(b - a for a, b in zip(nums, nums[1:]))
        res[an] = {'quadros': len(nums), 'primeiro': nums[0], 'ultimo': nums[-1],
                   'pedacos': dict(collections.Counter(p for v in qs.values() for p in v)),
                   'saltos_na_numeracao': dict(saltos)}
    return res


def arquivos_por_id(entradas, pid, out):
    """Videos, bancos de audio e outros arquivos soltos com o ID no nome."""
    achados = []
    rx = re.compile(rf'(?<![0-9]){re.escape(pid)}')
    for e in entradas:
        if os.path.isdir(e):
            for r, _, fs in os.walk(e):
                for f in fs:
                    if rx.search(f):
                        p = os.path.join(r, f)
                        achados.append({'arquivo': p, 'tamanho': os.path.getsize(p)})
    return achados


def tabelas_do_personagem(a, pid, out):
    """Procura o ID nas tabelas de StreamConfig (protobuf) e grava os registros decodificados."""
    origem, m = carregar_metadata(a.entrada)
    tabelas = {}
    if m is not None:
        md = Metadata(decifrar_metadata(m))
        for i in range(md.nt):
            t = md.tipo(i)
            if t['ns'] == 'kihan_general_table':
                tabelas[t['name']] = md.campos_proto(i)
    res = {}
    for e in a.entrada:
        if not os.path.isdir(e):
            continue
        for r, _, fs in os.walk(e):
            if os.path.basename(r) != 'StreamConfig':
                continue
            for f in fs:
                if not f.endswith('.bytes') or 'patch' in f:
                    continue
                p = os.path.join(r, f)
                try:
                    info, regs = ler_stream(p)
                except Exception as ex:
                    res[p] = {'erro': f'{type(ex).__name__}: {ex}'}
                    continue
                classe = (info.get(1) or '').split('.')[-1]
                filhos = {'zip': '[]SkillConfig2', 'skills': '[]SkillConfig2'} if classe == 'SkillGroupConfig2' else {}
                meus = [(k, b) for k, b in regs if isinstance(k, int) and str(k).startswith(pid)]
                saida = []
                for k, b in meus[:200]:
                    try:
                        saida.append({'chave': k, 'registro': pb_decodificar(b, classe, tabelas, filhos)})
                    except Exception as ex:
                        saida.append({'chave': k, 'erro': f'{type(ex).__name__}: {ex}'})
                res[p] = {'classe': info.get(1), 'registros_total': len(regs), 'do_personagem': len(meus)}
                if saida:
                    json.dump(saida, open(os.path.join(out, 'tabelas', f'{os.path.splitext(f)[0]}_{pid}.json'),
                                          'w'), ensure_ascii=False, indent=1, default=str)
    return res


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(prog='naruto-inventario', add_help=False,
                                 description='Inventario tecnico (somente leitura) dos arquivos do jogo.')
    ap.add_argument('--ajuda', '-h', action='help', help='mostra esta ajuda')
    ap.add_argument('comando', choices=['bundles', 'soltos', 'resumo', 'tudo', 'metadados', 'personagem', 'cabs'])
    ap.add_argument('id', nargs='?', help='ID do personagem (so para o comando personagem), ex: 90001')
    ap.add_argument('--entrada', '-e', action='append',
                    help=f'APK ou pasta (pode repetir). Padrao: {", ".join(ENTRADAS_PADRAO)}')
    ap.add_argument('--saida', '-s', default=SAIDA_PADRAO, help=f'pasta de saida. Padrao: {SAIDA_PADRAO}')
    ap.add_argument('--processos', type=int, default=3, help='nucleos (maximo 3)')
    a = ap.parse_args()
    a.entrada = a.entrada or ENTRADAS_PADRAO
    a.processos = max(1, min(3, a.processos))
    for e in a.entrada:
        if not os.path.exists(e):
            sys.exit(f'Nao encontrei: {e}')
    if a.comando in ('bundles', 'tudo'):
        cmd_bundles(a)
    if a.comando in ('soltos', 'tudo'):
        cmd_soltos(a)
    if a.comando in ('resumo', 'tudo'):
        cmd_resumo(a)
    if a.comando in ('cabs', 'tudo'):
        cmd_cabs(a)
    if a.comando == 'metadados':
        cmd_metadados(a)
    if a.comando == 'personagem':
        if not a.id:
            sys.exit('Informe o ID: naruto-inventario personagem 90001')
        cmd_personagem(a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
