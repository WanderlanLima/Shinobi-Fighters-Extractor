"""naruto-shizuku: prepara o Shizuku para o extrator ler Android/data direto (sem copiar).

Antes, no app Shizuku: "Usar o Shizuku em aplicativos de terminal" > "Exportar arquivos"
e escolha a pasta Download/rish. Depois rode:  naruto-shizuku
"""
import argparse
import glob
import os
import shutil
import stat
import sys

from . import ponte

ORIGENS = ['/sdcard/Download/rish', '/sdcard/Download', '/sdcard/rish', '/sdcard/Documents/rish']


def achar_exportados(extra=None):
    pastas = ([extra] if extra else []) + ORIGENS
    pastas += sorted(set(os.path.dirname(p) for p in glob.glob('/sdcard/Download/*/rish_shizuku.dex')))
    for p in pastas:
        if os.path.isfile(os.path.join(p, 'rish')) and os.path.isfile(os.path.join(p, 'rish_shizuku.dex')):
            return p
    return None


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
        if origem:
            script = instalar(origem)
            print(f'rish copiado de {origem} para {os.path.dirname(script)}')
        elif not any(os.path.isfile(c) for c in ponte.candidatos_rish()):
            print('Nao achei os arquivos do Shizuku (rish e rish_shizuku.dex).')
            print('No app Shizuku: "Usar o Shizuku em aplicativos de terminal" > "Exportar arquivos"')
            print('e escolha a pasta Download/rish. Depois rode  naruto-shizuku  de novo.')
            print('\nTestando assim mesmo (pode funcionar pelo ADB)...')
    print('Testando (se o Shizuku pedir permissao para o Termux, toque em Permitir)...')
    return mostrar(ponte.diagnostico())


if __name__ == '__main__':
    sys.exit(main())
