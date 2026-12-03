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
import time
import urllib.parse

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(RAIZ, 'docs')
VERSAO = '2.0'
ENTRADA_PADRAO = '/sdcard/Download/jogo'
# Sites que podem usar o servidor (alem do proprio localhost)
ORIGENS_PERMITIDAS = {'https://wanderlanlima.github.io'}


def origem_ok(origem):
    return (not origem or origem in ORIGENS_PERMITIDAS
            or origem.startswith(('http://localhost:', 'http://127.0.0.1:')))


# ------------------------------------------------------------------ tarefa de extracao
class Extracao:
    def __init__(self, dados_dir):
        self.dados = dados_dir
        self.lock = threading.Lock()
        self.proc = None
        self.estado = {'rodando': False}
        self.log = collections.deque(maxlen=200)

    def iniciar(self, op):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                raise RuntimeError('Ja existe uma extracao rodando.')
            entradas = [str(e) for e in (op.get('entradas') or [ENTRADA_PADRAO]) if str(e).strip()]
            for e in entradas:
                if not os.path.exists(e):
                    raise RuntimeError(f'Nao encontrei: {e}')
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
            env = dict(os.environ, NARUTO_JSON='1', PYTHONWARNINGS='ignore')
            self.log.clear()
            self.estado = {'rodando': True, 'inicio': time.time(), 'etapa': 'Iniciando...',
                           'pct': 0, 'feito': 0, 'total': 0, 'faltam': '', 'item': '', 'fim': None,
                           'entradas': entradas}
            self.proc = subprocess.Popen(cmd, cwd=RAIZ, env=env, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, bufsize=1,
                                         start_new_session=True)
            threading.Thread(target=self._ler, args=(self.proc,), daemon=True).start()

    def _ler(self, proc):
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
                self.log.append(linha)
                if not self.estado.get('total'):
                    self.estado['etapa'] = linha.strip()[:80]
        cod = proc.wait()
        self.estado['rodando'] = False
        self.estado['codigo'] = cod
        self.estado['duracao'] = int(time.time() - self.estado.get('inicio', time.time()))
        if cod != 0 and not self.estado.get('parado'):
            self.estado['erro'] = 'A extracao terminou com erro. Veja o registro abaixo.'

    def parar(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.estado['parado'] = True
                try:
                    os.killpg(self.proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass

    def ver(self):
        e = dict(self.estado)
        e['log'] = list(self.log)[-60:]
        return e


# ------------------------------------------------------------------ status e navegador de pastas
def status(dados_dir, extr):
    os.makedirs(dados_dir, exist_ok=True)
    du = shutil.disk_usage(dados_dir)
    bib = os.path.join(dados_dir, 'biblioteca.json')
    info = {'versao': VERSAO, 'dados': dados_dir, 'livre_gb': round(du.free / 2**30, 1),
            'total_gb': round(du.total / 2**30, 1), 'personagens': 0, 'gerado': None,
            'entrada_padrao': ENTRADA_PADRAO, 'entrada_existe': os.path.exists(ENTRADA_PADRAO),
            'extraindo': bool(extr.estado.get('rodando'))}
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
    try:
        nomes = sorted(os.listdir(caminho), key=str.lower)
    except PermissionError:
        res['erro'] = ('O Android nao deixa ler esta pasta. Copie os arquivos para a pasta '
                       'Download (veja a Ajuda).')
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
def criar_handler(dados_dir, extr):
    class H(http.server.SimpleHTTPRequestHandler):
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                          '.webmanifest': 'application/manifest+json', '.js': 'text/javascript',
                          '.json': 'application/json', '.webp': 'image/webp'}

        def translate_path(self, path):
            path = posixpath.normpath(urllib.parse.unquote(urllib.parse.urlsplit(path).path))
            partes = [p for p in path.split('/') if p and p not in ('.', '..')]
            if partes and partes[0] == 'dados':
                return os.path.join(dados_dir, *partes[1:])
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
                    return self._json(status(dados_dir, extr))
                if u.path == '/api/extrair':
                    return self._json(extr.ver())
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
    try:
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', a.porta), criar_handler(a.dados, extr))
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
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        extr.parar()
        print('\nHub desligado.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
