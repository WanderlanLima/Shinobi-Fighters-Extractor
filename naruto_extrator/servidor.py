"""Servidor do hub: serve o app (pasta docs/), os sprites extraidos (/dados/) e uma API
para o app controlar o extrator. So escuta no proprio celular (127.0.0.1)."""
import argparse
import collections
import http.server
import json
import os
import posixpath
import shutil
import signal
import subprocess
import sys
import threading
import re
import time
import urllib.parse

from . import fontes, ponte

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(RAIZ, 'docs')
INVENTARIO_DIR = os.path.join(RAIZ, 'inventario')
EXPORTADO_DIR = os.path.join(RAIZ, 'exportado')
VERSAO = '2.1'
ENTRADA_PADRAO = '/sdcard/Download/jogo'
PASTA_JOGO = '/sdcard/Android/data/com.tencent.KiHan'
RX_ID = re.compile(r'^[0-9A-Za-z_]{1,40}$')
# Sites que podem usar o servidor (alem do proprio localhost)
ORIGENS_PERMITIDAS = {'https://wanderlanlima.github.io'}


def origem_ok(origem):
    return (not origem or origem in ORIGENS_PERMITIDAS
            or origem.startswith(('http://localhost:', 'http://127.0.0.1:')))


# ------------------------------------------------------------------ tarefas (extracao, inventario, ficha)
TAREFAS = []  # todas as tarefas: so uma roda por vez (o celular nao aguenta duas)
TRAVA_TAREFAS = threading.Lock()


def checar_entradas(entradas):
    for e in entradas:
        try:
            ok = fontes.existe(e)
        except ponte.PonteIndisponivel as erro:
            raise RuntimeError(f'{e}: {erro}')
        if not ok:
            raise RuntimeError(f'Nao encontrei: {e}')


class Tarefa:
    """Roda um ou mais comandos em sequencia, guardando o progresso e o registro."""

    def __init__(self, nome):
        self.nome = nome
        self.lock = threading.Lock()
        self.proc = None
        self.estado = {'rodando': False}
        self.log = collections.deque(maxlen=200)
        TAREFAS.append(self)

    def rodando(self):
        return bool(self.estado.get('rodando'))

    def _comecar(self, cmds, extra):
        with TRAVA_TAREFAS:
            for t in TAREFAS:
                if t.rodando():
                    raise RuntimeError('Ja tem uma tarefa rodando. Espere terminar ou pare a atual.')
            self.log.clear()
            self.estado = {'rodando': True, 'inicio': time.time(), 'etapa': 'Iniciando...',
                           'pct': 0, 'feito': 0, 'total': 0, 'faltam': '', 'item': '', 'fim': None, **extra}
        env = dict(os.environ, NARUTO_JSON='1', PYTHONWARNINGS='ignore')
        threading.Thread(target=self._sequencia, args=(cmds, env), daemon=True).start()

    def _sequencia(self, cmds, env):
        cod = 0
        for i, (rotulo, cmd) in enumerate(cmds):
            if self.estado.get('parado'):
                break
            self.estado.update({'passo': i + 1, 'passos': len(cmds), 'rotulo': rotulo, 'pct': 0, 'total': 0})
            with self.lock:
                self.proc = subprocess.Popen(cmd, cwd=RAIZ, env=env, stdout=subprocess.PIPE,
                                             stderr=subprocess.STDOUT, text=True, bufsize=1,
                                             start_new_session=True)
            cod = self._ler(self.proc)
            if cod != 0:
                break
        self.estado['rodando'] = False
        self.estado['codigo'] = cod
        self.estado['duracao'] = int(time.time() - self.estado.get('inicio', time.time()))
        if cod != 0 and not self.estado.get('parado'):
            self.estado['erro'] = 'Terminou com erro. Veja o registro abaixo.'

    def _ler(self, proc):
        # text=True troca '\r' por quebra de linha: as barras de progresso viram linhas
        rx = re.compile(r'(\d+)/(\d+)(?:.*?faltam ~?([^\s].*?))?\s*$')
        for linha in proc.stdout:
            linha = linha.rstrip('\n')
            if linha.startswith('@@'):
                try:
                    ev = json.loads(linha[2:])
                except ValueError:
                    continue
                if ev.get('tipo') == 'progresso':
                    self.estado.update({k: ev[k] for k in ('etapa', 'pct', 'feito', 'total', 'faltam', 'item')})
                elif ev.get('tipo') == 'fim':
                    self.estado['fim'] = ev
            elif linha.strip() and 'version_str' not in linha and 'Warning' not in linha:
                m = rx.search(linha)
                if m and int(m.group(2)) > 0 and not linha.lstrip().startswith(('Procurando', 'Etapa')):
                    feito, total = int(m.group(1)), int(m.group(2))
                    self.estado.update({'feito': feito, 'total': total, 'pct': min(100, feito * 100 // total),
                                        'faltam': (m.group(3) or '').strip()})
                    if self.log and rx.search(self.log[-1]):
                        self.log[-1] = linha.strip()  # nao enche o registro com a mesma barra
                        continue
                else:
                    self.estado['etapa'] = linha.strip()[:80]
                self.log.append(linha.strip())
        return proc.wait()

    def parar(self):
        with self.lock:
            if self.rodando():
                self.estado['parado'] = True
            if self.proc and self.proc.poll() is None:
                try:
                    os.killpg(self.proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass

    def ver(self):
        e = dict(self.estado)
        e['log'] = list(self.log)[-60:]
        return e


class Extracao(Tarefa):
    def __init__(self, dados_dir):
        super().__init__('extrair')
        self.dados = dados_dir

    def iniciar(self, op):
        with self.lock:
            entradas = [str(e) for e in (op.get('entradas') or [ENTRADA_PADRAO]) if str(e).strip()]
            p = info_ponte()
            copia = '/sdcard/Download/jogo_baixado'
            tem_jogo = any(e.startswith((copia, PASTA_JOGO)) for e in entradas)
            if not tem_jogo and os.path.isdir(copia):
                entradas.append(copia)  # copia ja feita: mais rapida de ler que pelo Shizuku
            elif not tem_jogo and p and p.get('disponivel'):
                entradas.append(PASTA_JOGO)  # Shizuku ligado: inclui os ninjas baixados pelo jogo
            if not (p and p.get('disponivel')):
                fora = [e for e in entradas if ponte.restrito(fontes.real(e))]
                if fora and len(fora) < len(entradas):
                    entradas = [e for e in entradas if e not in fora]  # sem Shizuku: segue so com o APK
            checar_entradas(entradas)
            cmd = [sys.executable, '-u', '-m', 'naruto_extrator.extrair', '-s', self.dados]
            for e in entradas:
                cmd += ['-e', e]
            if op.get('tudo'):
                cmd.append('--tudo')
            if op.get('webp'):
                cmd.append('--webp')
            if op.get('refazer'):
                cmd.append('--refazer')
            for i in op.get('so') or []:
                if str(i).strip():
                    cmd += ['--so', str(i).strip()]
            if op.get('fps'):
                cmd += ['--fps', str(int(op['fps']))]
            if op.get('processos'):
                cmd += ['--processos', str(max(1, min(8, int(op['processos']))))]
        self._comecar([('Extrair', cmd)], {'entradas': entradas})


# ------------------------------------------------------------------ ficha completa (inventario + exportador)
def estado_inventario():
    arq = lambda *p: os.path.exists(os.path.join(INVENTARIO_DIR, *p))
    entradas = []
    try:
        entradas = json.load(open(os.path.join(INVENTARIO_DIR, 'entradas.json'), encoding='utf-8'))
    except (OSError, ValueError):
        pass
    return {'bundles': arq('bundles.jsonl'), 'cabs': arq('cabs.jsonl'),
            'metadados': arq('metadados', 'tabelas_proto.json'), 'entradas': entradas,
            'pronto': arq('bundles.jsonl') and arq('cabs.jsonl') and arq('metadados', 'tabelas_proto.json')}


class Trabalho(Tarefa):
    """Inventario (uma vez, demora horas) e exportacao da ficha completa de um ninja."""

    def __init__(self):
        super().__init__('trabalho')

    def inventario(self, entradas, processos=3):
        entradas = [str(e) for e in entradas if str(e).strip()]
        if not entradas:
            raise RuntimeError('Adicione as fontes (APK e pasta do jogo) em Extrair.')
        checar_entradas(entradas)
        os.makedirs(INVENTARIO_DIR, exist_ok=True)
        json.dump(entradas, open(os.path.join(INVENTARIO_DIR, 'entradas.json'), 'w', encoding='utf-8'))
        base = [sys.executable, '-u', '-m', 'naruto_extrator.inventario']
        es = [x for e in entradas for x in ('-e', e)]
        proc = ['--processos', str(max(1, min(3, int(processos or 3))))]
        self._comecar([('Catalogar todos os arquivos do jogo', base + ['tudo'] + es + proc),
                       ('Ler os nomes das tabelas do jogo', base + ['metadados'] + es)],
                      {'tipo': 'inventario'})

    def exportar(self, pid, refazer=False):
        if not RX_ID.match(pid):
            raise RuntimeError('ID invalido.')
        inv = estado_inventario()
        if not inv['pronto']:
            raise RuntimeError('Prepare o inventario primeiro (Extrair > Ficha completa).')
        cmd = [sys.executable, '-u', '-m', 'naruto_extrator.exportar', pid]
        for e in inv['entradas']:
            cmd += ['-e', e]
        if refazer:
            cmd.append('--refazer')
        self._comecar([(f'Gerar a ficha de {pid}', cmd)], {'tipo': 'exportar', 'id': pid})


def ficha(pid):
    """O que ja foi exportado de um ninja (arquivos sao servidos em /exportado/<id>/)."""
    if not RX_ID.match(pid):
        return {'existe': False}
    pasta = os.path.join(EXPORTADO_DIR, pid)
    res = {'existe': os.path.isdir(pasta), 'id': pid, 'inventario': estado_inventario()}
    if not res['existe']:
        return res
    tem = lambda rel: os.path.exists(os.path.join(pasta, rel))
    lista = lambda sub, ext: sorted(f for f in os.listdir(os.path.join(pasta, sub)) if f.endswith(ext)) \
        if os.path.isdir(os.path.join(pasta, sub)) else []
    res['ninja'] = f'dados/{pid}_ninja.json' if tem(f'dados/{pid}_ninja.json') else None
    res['catalogo'] = 'audio/catalogo.json' if tem('audio/catalogo.json') else None
    res['videos'] = ['video/' + f for f in lista('video', '.mp4')]
    res['efeitos'] = len(lista('efeitos', '.json'))
    res['sprites'] = 'sprites.json' if tem('sprites.json') else None
    atores, faltando = [], collections.Counter()
    for f in lista('ator', '.json'):
        try:
            a = json.load(open(os.path.join(pasta, 'ator', f), encoding='utf-8'))
        except (OSError, ValueError):
            continue
        for cab, n in (a.get('dependencias_faltando') or {}).items():
            faltando[cab] += n
        atores.append({'arquivo': 'ator/' + f, 'clips': sum(len(x.get('clips', [])) for x in a.get('animators', []))})
    res['atores'] = atores
    res['faltando'] = dict(faltando)
    try:
        res['progresso'] = sorted(json.load(open(os.path.join(pasta, '.progresso.json'), encoding='utf-8')))
    except (OSError, ValueError):
        res['progresso'] = []
    return res


# ------------------------------------------------------------------ ninjas sob demanda
class SobDemanda:
    """Lista todos os ninjas do jogo e monta as imagens de um so quando ele e aberto."""

    def __init__(self, dados_dir):
        self.dados = dados_dir
        self.lock = threading.Lock()
        self.fila = threading.Semaphore(1)  # um ninja por vez
        self.pedidos = {}  # id -> {'status': 'esperando'|'montando'|'pronto'|'erro', ...}
        self._cat = (None, [])

    def ids(self):
        from . import sob_demanda
        assin = sob_demanda.assinatura(self.dados)
        if self._cat[0] != assin:
            try:
                self._cat = (assin, sob_demanda.ids_do_jogo(self.dados))
            except Exception:
                self._cat = (assin, [])
        return self._cat[1]

    def catalogo(self):
        bib = {}
        try:
            b = json.load(open(os.path.join(self.dados, 'biblioteca.json'), encoding='utf-8'))
            bib = {p['id']: p for p in b.get('personagens', [])}
        except (OSError, ValueError):
            b = {}
        lista = []
        for pid in self.ids():
            if pid in bib:
                lista.append({**bib.pop(pid), 'extraido': True})
            else:
                lista.append({'id': pid, 'capa': None, 'animacoes': None, 'imagens': None, 'extraido': False})
        lista += [{**p, 'extraido': True} for p in bib.values()]
        return {'gerado': b.get('gerado'), 'personagens': lista}

    def pedir(self, pid):
        if not RX_ID.match(pid):
            raise RuntimeError('ID invalido.')
        with self.lock:
            atual = self.pedidos.get(pid, {})
            if atual.get('status') in ('esperando', 'montando'):
                return
            self.pedidos[pid] = {'status': 'esperando', 'inicio': time.time()}
        threading.Thread(target=self._rodar, args=(pid,), daemon=True).start()

    def _rodar(self, pid):
        with self.fila:
            self.pedidos[pid]['status'] = 'montando'
            cmd = [sys.executable, '-u', '-m', 'naruto_extrator.sob_demanda', pid, '-s', self.dados]
            env = dict(os.environ, PYTHONWARNINGS='ignore')
            try:
                r = subprocess.run(cmd, cwd=RAIZ, env=env, capture_output=True, text=True, timeout=1800)
                saida = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
                if r.returncode == 0:
                    self.pedidos[pid] = {'status': 'pronto'}
                else:
                    self.pedidos[pid] = {'status': 'erro', 'erro': (saida[-1] if saida else 'erro')[:300]}
            except Exception as e:
                self.pedidos[pid] = {'status': 'erro', 'erro': str(e)[:300]}

    def ver(self, pid):
        return self.pedidos.get(pid, {'status': 'nada'})


# ------------------------------------------------------------------ ponte (Shizuku / ADB)
_ponte_cache = {'quando': 0.0, 'info': None}


def info_ponte(forcar=False):
    c = _ponte_cache
    if forcar or not c['info'] or time.time() - c['quando'] > 30:
        try:
            c['info'] = ponte.diagnostico()
        except Exception as e:
            c['info'] = {'disponivel': False, 'erros': [str(e)]}
        c['quando'] = time.time()
    return c['info']


# ------------------------------------------------------------------ status e navegador de pastas
_no_jogo = [None]  # total de ninjas no indice (preenchido pelo /api/catalogo)


def status(dados_dir, extr, trab=None):
    os.makedirs(dados_dir, exist_ok=True)
    du = shutil.disk_usage(dados_dir)
    bib = os.path.join(dados_dir, 'biblioteca.json')
    info = {'versao': VERSAO, 'dados': dados_dir, 'livre_gb': round(du.free / 2**30, 1),
            'total_gb': round(du.total / 2**30, 1), 'personagens': 0, 'gerado': None,
            'entrada_padrao': ENTRADA_PADRAO, 'entrada_existe': os.path.exists(ENTRADA_PADRAO),
            'extraindo': extr.rodando(), 'trabalhando': bool(trab and trab.rodando()),
            'pasta_jogo': PASTA_JOGO, 'inventario': estado_inventario(), 'no_jogo': _no_jogo[0],
            'ponte': _ponte_cache['info']}
    if os.path.exists(bib):
        try:
            b = json.load(open(bib, encoding='utf-8'))
            info['personagens'] = len(b.get('personagens', []))
            info['animados'] = sum(1 for p in b.get('personagens', []) if p.get('animacoes'))
            info['gerado'] = b.get('gerado')
        except ValueError:
            pass
    outros = os.path.join(dados_dir, 'outros.json')
    if os.path.exists(outros):
        try:
            info['outras'] = sum(len(p['arquivos']) for p in json.load(open(outros))['pastas'])
        except (ValueError, KeyError):
            pass
    return info


def navegar(caminho):
    caminho = os.path.abspath(caminho or '/sdcard')
    res = {'caminho': caminho, 'pai': os.path.dirname(caminho) if caminho != '/' else None, 'itens': []}
    if ponte.restrito(caminho):
        try:
            itens = ponte.obter().listar_pasta(caminho)
        except ponte.PonteIndisponivel as e:
            res['erro'] = ('O Android bloqueia esta pasta. Ligue o Shizuku e rode naruto-shizuku no Termux '
                           '(veja a Ajuda). Detalhe: ' + str(e)[:300])
            return res
        res['ponte'] = True
        for n, tipo, tam in sorted(itens, key=lambda t: t[0].lower()):
            if tipo == 'pasta':
                res['itens'].append({'nome': n, 'tipo': 'pasta'})
            elif n.lower().endswith('.apk'):
                res['itens'].append({'nome': n, 'tipo': 'apk', 'mb': round(tam / 2**20)})
        return res
    try:
        nomes = sorted(os.listdir(caminho), key=str.lower)
    except PermissionError:
        res['erro'] = ('O Android nao deixa ler esta pasta. Use o Shizuku (veja a Ajuda) '
                       'ou copie os arquivos para a pasta Download.')
        return res
    except OSError as e:
        res['erro'] = str(e)
        return res
    for n in nomes:
        if n.startswith('.'):
            continue
        p = os.path.join(caminho, n)
        try:
            if os.path.isdir(p):
                res['itens'].append({'nome': n, 'tipo': 'pasta'})
            elif n.lower().endswith('.apk'):
                res['itens'].append({'nome': n, 'tipo': 'apk', 'mb': round(os.path.getsize(p) / 2**20)})
        except OSError:
            pass
    return res


# ------------------------------------------------------------------ HTTP
def criar_handler(dados_dir, extr, trab, sob):
    class H(http.server.SimpleHTTPRequestHandler):
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                          '.webmanifest': 'application/manifest+json', '.js': 'text/javascript',
                          '.json': 'application/json', '.webp': 'image/webp',
                          '.ogg': 'audio/ogg', '.mp4': 'video/mp4', '.wav': 'audio/wav'}

        def translate_path(self, path):
            path = posixpath.normpath(urllib.parse.unquote(urllib.parse.urlsplit(path).path))
            partes = [p for p in path.split('/') if p and p not in ('.', '..')]
            if partes and partes[0] == 'dados':
                return os.path.join(dados_dir, *partes[1:])
            if partes and partes[0] == 'exportado':
                return os.path.join(EXPORTADO_DIR, *partes[1:])
            return os.path.join(APP_DIR, *partes)

        def _cors(self):
            origem = self.headers.get('Origin')
            if origem and origem in ORIGENS_PERMITIDAS:
                self.send_header('Access-Control-Allow-Origin', origem)
                self.send_header('Vary', 'Origin')
                self.send_header('Access-Control-Allow-Private-Network', 'true')
                self.send_header('Access-Control-Allow-Local-Network', 'true')

        def end_headers(self):
            self._cors()
            if self.path.split('?')[0].endswith(('.json', '.js', '.html', '/', '.css')) or self.path.startswith('/api/'):
                self.send_header('Cache-Control', 'no-cache')
            super().end_headers()

        def _json(self, obj, cod=200):
            corpo = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self.send_response(cod)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def _corpo(self):
            n = int(self.headers.get('Content-Length', 0) or 0)
            return json.loads(self.rfile.read(min(n, 100000)) or b'{}')

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Max-Age', '600')
            self.end_headers()

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            if u.path.startswith('/api/'):
                if not origem_ok(self.headers.get('Origin')):
                    return self._json({'erro': 'origem nao permitida'}, 403)
                q = urllib.parse.parse_qs(u.query)
                if u.path == '/api/status':
                    return self._json(status(dados_dir, extr, trab))
                if u.path == '/api/extrair':
                    return self._json(extr.ver())
                if u.path == '/api/trabalho':
                    return self._json(trab.ver())
                if u.path == '/api/catalogo':
                    cat = sob.catalogo()
                    _no_jogo[0] = len(cat['personagens'])
                    return self._json(cat)
                if u.path == '/api/preparar':
                    return self._json(sob.ver((q.get('id') or [''])[0]))
                if u.path == '/api/ficha':
                    return self._json(ficha((q.get('id') or [''])[0]))
                if u.path == '/api/ponte':
                    return self._json(info_ponte(bool(q.get('testar'))))
                if u.path == '/api/navegar':
                    return self._json(navegar((q.get('caminho') or [''])[0]))
                return self._json({'erro': 'nao existe'}, 404)
            return super().do_GET()

        def do_POST(self):
            if not origem_ok(self.headers.get('Origin')):
                return self._json({'erro': 'origem nao permitida'}, 403)
            try:
                d = self._corpo()
            except ValueError:
                return self._json({'erro': 'pedido invalido'}, 400)
            p = self.path.split('?')[0].rstrip('/')
            try:
                if p == '/api/nome':
                    pid, nome = str(d['id']), str(d['nome'])[:100]
                    arq = os.path.join(dados_dir, 'nomes.json')
                    nomes = json.load(open(arq, encoding='utf-8')) if os.path.exists(arq) else {}
                    nomes[pid] = nome
                    tmp = arq + '.tmp'
                    json.dump(nomes, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                    os.replace(tmp, arq)
                    return self._json({'ok': True})
                if p == '/api/extrair':
                    extr.iniciar(d)
                    return self._json({'ok': True})
                if p == '/api/extrair/parar':
                    extr.parar()
                    return self._json({'ok': True})
                if p == '/api/inventario':
                    trab.inventario(d.get('entradas') or [], d.get('processos') or 3)
                    return self._json({'ok': True})
                if p == '/api/exportar':
                    trab.exportar(str(d['id']), bool(d.get('refazer')))
                    return self._json({'ok': True})
                if p == '/api/preparar':
                    sob.pedir(str(d['id']))
                    return self._json({'ok': True})
                if p == '/api/trabalho/parar':
                    trab.parar()
                    return self._json({'ok': True})
            except (RuntimeError, KeyError, ValueError) as e:
                return self._json({'erro': str(e)}, 400)
            return self._json({'erro': 'nao existe'}, 404)

        def log_message(self, *a):
            pass

    return H


def abrir_navegador(url):
    for cmd in (['termux-open-url', url],
                ['/data/data/com.termux/files/usr/bin/termux-open-url', url]):
        if shutil.which(cmd[0]) or os.path.exists(cmd[0]):
            try:
                subprocess.run(cmd, timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except Exception:
                pass
    return False


def main():
    ap = argparse.ArgumentParser(prog='naruto-hub', description='Abre o hub (extrator + player).')
    ap.add_argument('--dados', default='/sdcard/Download/sprites', help='pasta dos sprites extraidos')
    ap.add_argument('--porta', type=int, default=8765)
    ap.add_argument('--nao-abrir', action='store_true', help='nao abre o navegador sozinho')
    a = ap.parse_args()
    extr = Extracao(a.dados)
    trab = Trabalho()
    sob = SobDemanda(a.dados)
    try:
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', a.porta), criar_handler(a.dados, extr, trab, sob))
    except OSError:
        print(f'O hub ja parece estar aberto. Acesse: http://localhost:{a.porta}')
        return 0
    url = f'http://localhost:{a.porta}/'
    print('=' * 52)
    print(' Hub ligado! Abra no navegador do celular:')
    print(f'   {url}')
    print('   ou https://wanderlanlima.github.io/Shinobi-Fighters-Extractor/')
    print(' Deixe esta janela aberta enquanto usa o app.')
    print(' Para desligar: aperte CTRL + C')
    print('=' * 52)
    if not a.nao_abrir and not abrir_navegador(url):
        print('(Abra o endereco acima manualmente no Chrome.)')
    def preparar_ponte():
        try:
            from . import shizuku
            if shizuku.preparar_automatico():
                print(' Shizuku configurado automaticamente.')
        except Exception:
            pass
        info_ponte(True)
    threading.Thread(target=preparar_ponte, daemon=True).start()  # Shizuku/ADB em segundo plano
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        extr.parar()
        trab.parar()
        print('\nHub desligado.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
