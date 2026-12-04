"""naruto-shizuku: prepara o Shizuku para o extrator ler Android/data direto (sem copiar).

Precisa de dois arquivos do Shizuku: rish e rish_shizuku.dex. Ha dois jeitos de consegui-los:
  a) Extrair o APK do Shizuku (ou Shizuku Next) com um app extrator de APK, para a pasta
     Download. O naruto-shizuku tira os dois arquivos de dentro do APK sozinho.
  b) No Shizuku original: "Usar o Shizuku em aplicativos de terminal" > "Exportar arquivos"
     e escolha a pasta Download/rish.
Depois rode:  naruto-shizuku
"""
import argparse
import glob
import os
import shutil
import stat
import sys
import zipfile

from . import ponte

ORIGENS = ['/sdcard/Download/rish', '/sdcard/Download', '/sdcard/rish', '/sdcard/Documents/rish']


def achar_exportados(extra=None):
    pastas = ([extra] if extra else []) + ORIGENS
    pastas += sorted(set(os.path.dirname(p) for p in glob.glob('/sdcard/Download/*/rish_shizuku.dex')))
    for p in pastas:
        if os.path.isfile(os.path.join(p, 'rish')) and os.path.isfile(os.path.join(p, 'rish_shizuku.dex')):
            return p
    return None


def achar_apk_shizuku(extra=None):
    """Procura um APK do Shizuku (qualquer versao/fork) que traga assets/rish e assets/rish_shizuku.dex."""
    cands = []
    for base in ([extra] if extra else []) + ['/sdcard/Download', '/sdcard/Documents', '/sdcard']:
        if base and os.path.isdir(base):
            cands += glob.glob(os.path.join(base, '*.apk')) + glob.glob(os.path.join(base, '*', '*.apk'))
    # primeiro os que tem "shizuku" no nome; ignora APKs grandes (o do jogo tem 1,7 GB)
    cands = sorted(set(cands), key=lambda p: ('shizuku' not in p.lower(), p))
    for p in cands:
        try:
            if os.path.getsize(p) > 150 * 2**20:
                continue
            with zipfile.ZipFile(p) as z:
                nomes = set(z.namelist())
                if {'assets/rish', 'assets/rish_shizuku.dex'} <= nomes:
                    return p
        except (OSError, zipfile.BadZipFile):
            continue
    return None


def _pm(*args):
    """Roda o pm do Android (lista e caminho de apps). Devolve a saida ou ''."""
    import subprocess
    env = ponte._env_rish()
    for pm in ('/system/bin/pm', 'pm'):
        try:
            r = subprocess.run([pm, *args], capture_output=True, text=True, timeout=60, env=env,
                               stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                return r.stdout
        except (OSError, subprocess.SubprocessError):
            continue
    return ''


def achar_apk_instalado():
    """O APK do Shizuku (ou de um fork como o Shizuku Next) instalado no celular, se der para ler."""
    pacotes = [l.split(':', 1)[1].strip() for l in _pm('list', 'packages', '--user', '0').splitlines()
               if l.startswith('package:') and 'shizuku' in l.lower()]
    for pkg in sorted(pacotes, key=lambda x: x != 'moe.shizuku.privileged.api'):
        for l in _pm('path', '--user', '0', pkg).splitlines():
            apk = l.split(':', 1)[-1].strip()
            try:
                with zipfile.ZipFile(apk) as z:
                    if {'assets/rish', 'assets/rish_shizuku.dex'} <= set(z.namelist()):
                        return apk
            except (OSError, zipfile.BadZipFile):
                continue
    return None


def preparar_automatico():
    """Instala o rish sem perguntar nada, se ainda nao estiver instalado. Devolve True se instalou."""
    if any(os.path.isfile(c) for c in ponte.candidatos_rish()):
        return False
    origem = achar_exportados()
    if not origem:
        apk = achar_apk_instalado() or achar_apk_shizuku()
        if not apk:
            return False
        origem = extrair_do_apk(apk)
    instalar(origem)
    return True


def extrair_do_apk(apk):
    pasta = os.path.join(ponte.PASTA_RISH, '_apk')
    os.makedirs(pasta, exist_ok=True)
    with zipfile.ZipFile(apk) as z:
        for nome in ('rish', 'rish_shizuku.dex'):
            destino = os.path.join(pasta, nome)
            if os.path.exists(destino):
                os.chmod(destino, stat.S_IRUSR | stat.S_IWUSR)
            with z.open('assets/' + nome) as fi, open(destino, 'wb') as fo:
                fo.write(fi.read())
    return pasta


def instalar(origem):
    os.makedirs(ponte.PASTA_RISH, exist_ok=True)
    dex = os.path.join(ponte.PASTA_RISH, 'rish_shizuku.dex')
    if os.path.exists(dex):
        os.chmod(dex, stat.S_IRUSR | stat.S_IWUSR)
    shutil.copyfile(os.path.join(origem, 'rish_shizuku.dex'), dex)
    os.chmod(dex, stat.S_IRUSR)  # Android 14+ so carrega dex sem permissao de escrita
    texto = open(os.path.join(origem, 'rish'), encoding='utf-8', errors='replace').read()
    texto = texto.replace('RISH_APPLICATION_ID="PKG"', f'RISH_APPLICATION_ID="{ponte.PACOTE_TERMUX}"')
    script = os.path.join(ponte.PASTA_RISH, 'rish')
    with open(script, 'w', encoding='utf-8') as f:
        f.write(texto)
    os.chmod(script, 0o755)
    return script


def mostrar(d):
    if d['disponivel']:
        nome = 'Shizuku' if d['modo'] == 'shizuku' else 'ADB'
        print(f'Funcionou! Lendo Android/data pelo {nome}.')
        print('Agora, no hub, adicione a fonte  /sdcard/Android/data/com.tencent.KiHan')
        print('(botao "Pasta do jogo" no navegador de pastas). Nao precisa mais copiar nada.')
        return 0
    print('Ainda nao funcionou. O que foi tentado:')
    for e in d['erros']:
        print('  -', e)
    print('\nConfira:')
    print('  1. O app Shizuku esta aberto e mostra "Shizuku esta em execucao".')
    print('  2. Se aparecer um pedido de permissao para o Termux, toque em Permitir.')
    print('     (ou: Shizuku > Aplicativos autorizados > ative o Termux)')
    print('  3. Rode de novo:  naruto-shizuku --testar')
    return 1


def main():
    ap = argparse.ArgumentParser(prog='naruto-shizuku', add_help=False, description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--ajuda', '-h', action='help', help='mostra esta ajuda')
    ap.add_argument('--testar', action='store_true', help='so testa (nao copia o rish de novo)')
    ap.add_argument('--de', help='pasta onde voce exportou os arquivos do Shizuku (padrao: procura em Download)')
    a = ap.parse_args()
    if not a.testar:
        origem = achar_exportados(a.de)
        apk = None if origem else (achar_apk_shizuku(a.de) or achar_apk_instalado())
        if apk:
            origem = extrair_do_apk(apk)
            print(f'Arquivos do Shizuku tirados de {apk}')
        if origem:
            script = instalar(origem)
            print(f'rish instalado em {os.path.dirname(script)}')
        elif not any(os.path.isfile(c) for c in ponte.candidatos_rish()):
            print('Nao achei os arquivos do Shizuku.')
            print('Extraia o APK do Shizuku (ou Shizuku Next) para a pasta Download com um app')
            print('extrator de APK e rode  naruto-shizuku  de novo.')
            print('\nTestando assim mesmo (pode funcionar pelo ADB)...')
    print('Testando (se o Shizuku pedir permissao para o Termux, toque em Permitir)...')
    return mostrar(ponte.diagnostico())


if __name__ == '__main__':
    sys.exit(main())
