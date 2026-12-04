"""Ponte para as pastas que o Android bloqueia (Android/data e Android/obb).

O Termux nao consegue ler essas pastas, mas um shell com permissao de "shell" (uid 2000)
consegue. Ha dois jeitos de abrir esse shell:

  1. Shizuku: o comando `rish` (exportado pelo app Shizuku, ver `naruto-shizuku`).
  2. ADB por Wi-Fi: `adb shell` (o mesmo usado pelo `naruto-copiar`).

A ponte deixa UM shell aberto por processo e pede a ele listas de arquivos e o conteudo de
cada arquivo, com um protocolo simples (tamanho em uma linha + bytes). Assim o extrator le
os arquivos do jogo direto da pasta original, sem copiar os ~20 GB para a pasta Download.

Tudo aqui e SOMENTE LEITURA: os unicos comandos usados sao find, stat, head, xxd/od e id.
"""
import json
import os
import re
import select
import shlex
import shutil
import subprocess
import threading
import time
import uuid

PACOTE_TERMUX = 'com.termux'
RX_RESTRITO = re.compile(
    r'^/(?:sdcard|mnt/sdcard|storage/emulated/\d+|storage/self/primary)/Android/(?:data|obb)(?:/|$)')
PASTA_RISH = os.path.expanduser('~/.local/share/naruto/rish')


def restrito(caminho):
    """True se o caminho fica numa pasta que so a ponte consegue ler."""
    return bool(RX_RESTRITO.match(os.path.abspath(caminho)))


def candidatos_rish():
    vistos, lista = set(), []
    for c in (os.environ.get('NARUTO_RISH'), os.path.join(PASTA_RISH, 'rish'), os.path.expanduser('~/rish/rish'),
              '/data/data/com.termux/files/home/rish/rish'):
        if c and c not in vistos:
            vistos.add(c)
            lista.append(c)
    return lista


class PonteIndisponivel(RuntimeError):
    pass


class Shell:
    """Um shell remoto (rish ou adb shell) mantido aberto, com leitura binaria segura."""

    def __init__(self, cmd, modo, env=None):
        self.cmd, self.modo, self.env = cmd, modo, env
        self.lock = threading.Lock()
        self.proc = None
        self.buf = bytearray()
        self.xxd = None

    # --------------------------------------------------------------- baixo nivel
    def _abrir(self):
        self.fechar()
        self.buf = bytearray()
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=self.env, bufsize=0,
                                     start_new_session=True)

    def fechar(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.stdin.close()
            except OSError:
                pass
            try:
                p.kill()
            except OSError:
                pass

    def _encher(self, limite):
        fd = self.proc.stdout.fileno()
        resto = limite - time.monotonic()
        if resto <= 0:
            raise TimeoutError('a ponte demorou demais para responder')
        prontos, _, _ = select.select([fd], [], [], resto)
        if not prontos:
            raise TimeoutError('a ponte demorou demais para responder')
        pedaco = os.read(fd, 1 << 20)
        if not pedaco:
            raise ConnectionError('a ponte fechou (Shizuku parado ou ADB desconectado?)')
        self.buf += pedaco

    def _linha(self, limite):
        while True:
            i = self.buf.find(b'\n')
            if i >= 0:
                linha = bytes(self.buf[:i])
                del self.buf[:i + 1]
                return linha.decode('utf-8', 'replace')
            self._encher(limite)

    def _bytes(self, n, limite):
        while len(self.buf) < n:
            self._encher(limite)
        dados = bytes(self.buf[:n])
        del self.buf[:n]
        return dados

    def _enviar(self, script):
        if self.proc is None or self.proc.poll() is not None:
            self._abrir()
        self.proc.stdin.write(script.encode('utf-8') + b'\n')
        self.proc.stdin.flush()

    def _executar(self, funcao, tentativas=2):
        """Roda funcao() com o lock; se a ponte cair ou travar, reabre e tenta de novo."""
        with self.lock:
            for t in range(tentativas):
                try:
                    return funcao()
                except FileNotFoundError:
                    raise
                except OSError as e:  # inclui TimeoutError, ConnectionError e BrokenPipeError
                    self.fechar()
                    if t + 1 >= tentativas:
                        raise PonteIndisponivel(str(e)) from e

    def _texto(self, script, timeout=120):
        """Roda o script e devolve as linhas de saida (texto)."""
        fim = '@@FIM-' + uuid.uuid4().hex
        limite = time.monotonic() + timeout

        def f():
            self._enviar(f'{script}\necho; echo {fim}')
            linhas = []
            while True:
                linha = self._linha(limite)
                if linha == fim:
                    break
                linhas.append(linha)
            if linhas and linhas[-1] == '':
                linhas.pop()
            return linhas
        return self._executar(f)

    # --------------------------------------------------------------- comandos
    def uid(self, timeout=60):
        linhas = self._texto('id -u', timeout=timeout)
        return linhas[-1].strip() if linhas else ''

    def tipo(self, caminho):
        q = shlex.quote(caminho)
        r = self._texto(f'if [ -d {q} ]; then echo d; elif [ -f {q} ]; then echo f; else echo n; fi', 30)
        return {'d': 'pasta', 'f': 'arquivo'}.get((r or ['n'])[-1].strip())

    def listar_pasta(self, caminho):
        """[(nome, 'pasta'|'arquivo', tamanho)] de uma pasta (sem descer)."""
        q = shlex.quote(caminho)
        res = []
        for linha in self._texto(f"find {q} -mindepth 1 -maxdepth 1 -exec stat -c '%F|%s|%n' {{}} + 2>/dev/null", 60):
            partes = linha.split('|', 2)
            if len(partes) != 3:
                continue
            tipo, tam, nome = partes
            res.append((os.path.basename(nome), 'pasta' if tipo == 'directory' else 'arquivo',
                        int(tam) if tam.isdigit() else 0))
        return res

    def listar_arquivos(self, raiz):
        """[(caminho, tamanho, mtime)] de todos os arquivos abaixo de raiz."""
        q = shlex.quote(raiz)
        res = []
        for linha in self._texto(f"find {q} -type f -exec stat -c '%s %Y %n' {{}} + 2>/dev/null", 1800):
            partes = linha.split(' ', 2)
            if len(partes) == 3 and partes[0].isdigit():
                res.append((partes[2], int(partes[0]), int(partes[1]) if partes[1].isdigit() else 0))
        return res

    def cabecalhos(self, caminhos, n=8):
        """{caminho: primeiros n bytes} (um lote por vez, sem abrir um processo por pedido)."""
        if self.xxd is None:
            r = self._texto('command -v xxd >/dev/null 2>&1 && echo sim || echo nao', 30)
            self.xxd = bool(r) and r[-1].strip() == 'sim'
        leitor = f'xxd -p -l {n} "$f"' if self.xxd else f'od -An -tx1 -N{n} "$f" | tr -d " \\n"; echo'
        res = {}
        for i in range(0, len(caminhos), 1000):
            lote = caminhos[i:i + 1000]
            marca = 'EOF_' + uuid.uuid4().hex
            script = (f"while IFS= read -r f; do printf '%s\\t' \"$f\"; {leitor} 2>/dev/null || echo; done <<'{marca}'\n"
                      + '\n'.join(lote) + f'\n{marca}')
            for linha in self._texto(script, 600):
                cam, _, hexa = linha.partition('\t')
                try:
                    res[cam] = bytes.fromhex(hexa.strip())
                except ValueError:
                    res[cam] = b''
        return res

    def ler(self, caminho, n=None):
        """Conteudo do arquivo (ou so os primeiros n bytes)."""
        q = shlex.quote(caminho)
        corta = f'[ "$s" -gt {int(n)} ] && s={int(n)}; ' if n is not None else ''
        script = (f's=$(stat -c %s {q} 2>/dev/null); [ -n "$s" ] || s=-1; {corta}'
                  f'echo "$s"; [ "$s" -gt 0 ] && head -c "$s" {q}')

        def f():
            limite = time.monotonic() + 60
            self._enviar(script)
            linha = self._linha(limite).strip()
            try:
                tam = int(linha)
            except ValueError:
                raise ConnectionError(f'resposta inesperada da ponte: {linha[:60]!r}')
            if tam < 0:
                raise FileNotFoundError(caminho)
            # tempo extra para arquivos grandes (~2 MB/s no pior caso)
            return self._bytes(tam, time.monotonic() + 60 + tam / 2e6)
        return self._executar(f)


# ------------------------------------------------------------------ descoberta (uma ponte por processo)
_ponte = None
_pid = None
_falha = (0.0, None)
_trava = threading.Lock()  # o hub atende varios pedidos ao mesmo tempo


def _env_rish():
    env = dict(os.environ)
    env.setdefault('RISH_APPLICATION_ID', PACOTE_TERMUX)
    if '/system/bin' not in env.get('PATH', '').split(':'):
        env['PATH'] = env.get('PATH', '/usr/bin:/bin') + ':/system/bin'  # getprop, usado pelo rish
    # o app_process do Android precisa destas variaveis; o proot-distro normalmente ja as repassa
    for k, v in (('ANDROID_ROOT', '/system'), ('ANDROID_DATA', '/data'),
                 ('ANDROID_ART_ROOT', '/apex/com.android.art'), ('ANDROID_I18N_ROOT', '/apex/com.android.i18n'),
                 ('ANDROID_TZDATA_ROOT', '/apex/com.android.tzdata')):
        env.setdefault(k, v)
    return env


def _tentar(cmd, modo, env, erros, timeout):
    sh = Shell(cmd, modo, env)
    try:
        u = sh.uid(timeout=timeout)
    except Exception as e:
        sh.fechar()
        erros.append(f'{modo}: {e}')
        return None
    if u in ('2000', '0'):
        return sh
    sh.fechar()
    erros.append(f'{modo}: respondeu, mas sem permissao de shell (uid {u or "?"}).')
    return None


def descobrir(timeout=45):
    """Tenta rish e depois adb. Devolve (Shell ou None, lista de erros)."""
    erros = []
    sh_bin = '/system/bin/sh' if os.path.exists('/system/bin/sh') else 'sh'
    achou_rish = False
    for c in candidatos_rish():
        if not os.path.isfile(c):
            continue
        achou_rish = True
        s = _tentar([sh_bin, c], 'shizuku', _env_rish(), erros, timeout)
        if s:
            return s, erros
    if not achou_rish:
        erros.append('shizuku: o rish nao esta instalado (rode  naruto-shizuku).')
    adb = shutil.which('adb')
    if adb:
        try:
            saida = subprocess.run([adb, 'devices'], capture_output=True, text=True, timeout=15).stdout
            conectados = [l.split()[0] for l in saida.splitlines()[1:] if l.strip().endswith('\tdevice')]
        except Exception as e:
            conectados = []
            erros.append(f'adb: {e}')
        if conectados:
            s = _tentar([adb, '-s', conectados[0], 'shell', '-T'], 'adb', None, erros, timeout)
            if s:
                return s, erros
        else:
            erros.append('adb: nenhum aparelho conectado (rode  naruto-copiar  uma vez para parear).')
    else:
        erros.append('adb: nao instalado.')
    return None, erros


def obter():
    """A ponte deste processo (cria na primeira vez). Levanta PonteIndisponivel com a explicacao."""
    with _trava:
        return _obter()


def _obter():
    global _ponte, _pid, _falha
    if _pid != os.getpid():
        _ponte, _pid = None, os.getpid()  # processo filho (multiprocessing): precisa da propria ponte
    if _ponte is not None:
        return _ponte
    quando, msg = _falha
    if msg and time.monotonic() - quando < 20:
        raise PonteIndisponivel(msg)
    s, erros = descobrir()
    if s is None:
        msg = ('Nao consegui ler Android/data. Ligue o Shizuku (e rode naruto-shizuku) ou conecte o ADB. '
               + ' | '.join(erros))
        _falha = (time.monotonic(), msg)
        raise PonteIndisponivel(msg)
    _ponte, _falha = s, (0.0, None)
    return s


def diagnostico():
    """Para o hub e para `naruto-shizuku --testar`: diz se a ponte funciona e por que nao."""
    with _trava:
        return _diagnostico()


def _diagnostico():
    global _ponte, _pid, _falha
    if _pid == os.getpid() and _ponte is not None:
        try:
            return {'disponivel': True, 'modo': _ponte.modo, 'uid': _ponte.uid(timeout=15), 'erros': []}
        except Exception:
            _ponte.fechar()
            _ponte = None
    _falha = (0.0, None)
    s, erros = descobrir()
    if s is None:
        return {'disponivel': False, 'modo': None, 'erros': erros,
                'rish_instalado': any(os.path.isfile(c) for c in candidatos_rish())}
    _ponte, _pid = s, os.getpid()
    return {'disponivel': True, 'modo': s.modo, 'uid': s.uid(timeout=15), 'erros': erros}


# ------------------------------------------------------------------ cache dos cabecalhos (8 bytes por arquivo)
CACHE_CAB = os.path.expanduser('~/.cache/naruto/ponte_cabecalhos.json')


def cabecalhos_com_cache(arquivos):
    """arquivos: [(caminho, tamanho, mtime)] -> {caminho: 8 bytes}. So pergunta a ponte pelo que mudou."""
    try:
        cache = json.load(open(CACHE_CAB))
    except (OSError, ValueError):
        cache = {}
    res, faltam = {}, []
    for cam, tam, mt in arquivos:
        c = cache.get(cam)
        if c and c[0] == tam and c[1] == mt:
            res[cam] = bytes.fromhex(c[2])
        elif tam >= 8:
            faltam.append(cam)
        else:
            res[cam] = b''
    if faltam:
        info = {cam: (tam, mt) for cam, tam, mt in arquivos}
        novos = obter().cabecalhos(faltam)
        for cam, cab in novos.items():
            res[cam] = cab
            tam, mt = info.get(cam, (0, 0))
            cache[cam] = [tam, mt, cab.hex()]
        try:
            os.makedirs(os.path.dirname(CACHE_CAB), exist_ok=True)
            tmp = CACHE_CAB + '.tmp'
            json.dump(cache, open(tmp, 'w'))
            os.replace(tmp, CACHE_CAB)
        except OSError:
            pass
    return res
