"""Servidor local do player: serve o app em / e os sprites extraidos em /dados/.
So aceita conexoes do proprio celular (127.0.0.1)."""
import argparse
import http.server
import json
import os
import posixpath
import shutil
import subprocess
import sys
import urllib.parse

# Sites que podem pedir os dados ao servidor (alem do proprio localhost)
ORIGENS_PERMITIDAS = {'https://wanderlanlima.github.io'}
APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs')


def criar_handler(dados_dir):
    class H(http.server.SimpleHTTPRequestHandler):
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                          '.webmanifest': 'application/manifest+json', '.js': 'text/javascript',
                          '.json': 'application/json', '.webp': 'image/webp'}

        def translate_path(self, path):
            path = urllib.parse.unquote(urllib.parse.urlsplit(path).path)
            path = posixpath.normpath(path)
            partes = [p for p in path.split('/') if p and p not in ('.', '..')]
            if partes and partes[0] == 'dados':
                return os.path.join(dados_dir, *partes[1:])
            return os.path.join(APP_DIR, *partes)

        def _cors(self):
            origem = self.headers.get('Origin')
            if origem in ORIGENS_PERMITIDAS:
                self.send_header('Access-Control-Allow-Origin', origem)
                self.send_header('Vary', 'Origin')
                self.send_header('Access-Control-Allow-Private-Network', 'true')
                self.send_header('Access-Control-Allow-Local-Network', 'true')

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Max-Age', '600')
            self.end_headers()

        def end_headers(self):
            self._cors()
            if self.path.endswith(('.json', '.js', '.html', '/', 'sw.js', '.css')):
                self.send_header('Cache-Control', 'no-cache')
            super().end_headers()

        def do_POST(self):
            origem = self.headers.get('Origin')
            if origem and origem not in ORIGENS_PERMITIDAS and not origem.startswith(('http://localhost', 'http://127.0.0.1')):
                self.send_error(403)
                return
            if self.path.rstrip('/') != '/api/nome':
                self.send_error(404)
                return
            try:
                n = int(self.headers.get('Content-Length', 0))
                d = json.loads(self.rfile.read(min(n, 10000)))
                pid, nome = str(d['id']), str(d['nome'])[:100]
                arq = os.path.join(dados_dir, 'nomes.json')
                nomes = json.load(open(arq, encoding='utf-8')) if os.path.exists(arq) else {}
                nomes[pid] = nome
                tmp = arq + '.tmp'
                json.dump(nomes, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                os.replace(tmp, arq)
                self.send_response(204)
                self.end_headers()
            except Exception as e:
                self.send_error(400, str(e)[:100])

        def log_message(self, *a):
            pass

    return H


def abrir_navegador(url):
    for cmd in (['termux-open-url', url],
                ['/data/data/com.termux/files/usr/bin/termux-open-url', url],
                ['am', 'start', '-a', 'android.intent.action.VIEW', '-d', url]):
        if shutil.which(cmd[0]) or os.path.exists(cmd[0]):
            try:
                subprocess.run(cmd, timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except Exception:
                pass
    return False


def main():
    ap = argparse.ArgumentParser(prog='naruto-player', description='Abre o player de sprites.')
    ap.add_argument('--dados', default='/sdcard/Download/sprites', help='pasta com os sprites extraidos')
    ap.add_argument('--porta', type=int, default=8765)
    ap.add_argument('--nao-abrir', action='store_true', help='nao tenta abrir o navegador sozinho')
    a = ap.parse_args()
    if not os.path.exists(os.path.join(a.dados, 'biblioteca.json')):
        print(f'Aviso: nao achei {a.dados}/biblioteca.json. Rode "naruto-extrair" antes.')
    try:
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', a.porta), criar_handler(a.dados))
    except OSError:
        print(f'O player ja parece estar aberto. Acesse: http://localhost:{a.porta}')
        return 0
    url = f'http://localhost:{a.porta}/'
    print('=' * 50)
    print(' Player rodando! Abra no navegador do celular:')
    print(f'   {url}')
    print(' Deixe esta janela aberta enquanto usa o player.')
    print(' Para fechar: aperte CTRL + C')
    print('=' * 50)
    if not a.nao_abrir and not abrir_navegador(url):
        print('(Abra o endereco acima manualmente no Chrome.)')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\nPlayer fechado.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
