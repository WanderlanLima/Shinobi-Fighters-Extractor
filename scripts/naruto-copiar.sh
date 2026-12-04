#!/data/data/com.termux/files/usr/bin/sh
# Copia os arquivos que o jogo baixou (Android/data e Android/obb) para a pasta Download,
# usando o ADB do proprio celular (Depuracao por Wi-Fi). Rode no Termux:  naruto-copiar
PKG=com.tencent.KiHan
DEST=/sdcard/Download/jogo_baixado

echo "=== Copiar arquivos baixados pelo jogo ==="
if ! command -v adb >/dev/null 2>&1; then
  echo ">> Instalando o adb (so na primeira vez)..."
  pkg install -y android-tools || { echo "Nao consegui instalar o adb."; exit 1; }
fi

conectado() { adb devices 2>/dev/null | grep -q '[[:space:]]device$'; }

# Pergunta uma porta ate receber um numero valido. Aceita "1234" ou "192.168.0.10:1234".
pedir_porta() {
  while :; do
    printf "%s" "$1" >&2
    read R
    R=$(echo "$R" | tr -d ' ')
    R=${R##*:}
    case "$R" in
      ''|*[!0-9]*) echo "   -> Digite so os numeros da porta (ex: 37891)." >&2 ;;
      *) echo "$R"; return ;;
    esac
  done
}

if ! conectado; then
  cat <<'EOF'

O ADB precisa ser ligado uma vez. Faca assim:
 1. Configuracoes > Sobre o telefone > toque 7x em "Numero da versao"
    (isso libera as "Opcoes do desenvolvedor").
 2. Configuracoes > Sistema > Opcoes do desenvolvedor > ative "Depuracao por Wi-Fi"
    (o celular precisa estar conectado a um Wi-Fi).
 3. Abra o Termux e as Configuracoes em TELA DIVIDIDA (a janela do codigo fecha
    se voce trocar de app).
 4. Toque em "Depuracao por Wi-Fi" > "Parear dispositivo com codigo de pareamento".

EOF
  echo "Na janela do codigo aparece algo como:  192.168.0.10:37891  e  o codigo 123456"
  PP=$(pedir_porta "Digite a PORTA da janela do codigo (os numeros depois do ':'): ")
  while :; do
    printf "Digite o CODIGO de 6 digitos: "; read CODE
    CODE=$(echo "$CODE" | tr -d ' ')
    case "$CODE" in [0-9][0-9][0-9][0-9][0-9][0-9]) break ;; *) echo "   -> O codigo tem 6 numeros." ;; esac
  done
  if ! adb pair "127.0.0.1:$PP" "$CODE"; then
    echo
    echo "Pareamento falhou. Dicas:"
    echo " - A janela do codigo precisa continuar ABERTA enquanto voce digita (use tela dividida)."
    echo " - Cada vez que a janela abre, a porta e o codigo mudam: use os da janela atual."
    echo "Rode naruto-copiar de novo."
    exit 1
  fi
  echo
  echo "Agora feche a janela do codigo. Na tela 'Depuracao por Wi-Fi' aparece"
  echo "'Endereco IP e porta' (ex: 192.168.0.10:41234)."
  CP=$(pedir_porta "Digite a PORTA desse endereco (numeros depois do ':'): ")
  adb connect "127.0.0.1:$CP" >/dev/null
  sleep 1
  conectado || { echo "Nao conectou. Confira a porta e tente de novo."; exit 1; }
fi
echo ">> ADB conectado."

for pasta in data obb; do
  ORIG=/sdcard/Android/$pasta/$PKG
  if adb shell "[ -d $ORIG ]"; then
    TAM=$(adb shell "du -sh $ORIG 2>/dev/null" | cut -f1)
    echo ">> Copiando Android/$pasta ($TAM). Pode demorar varios minutos, nao feche o Termux..."
    adb shell "mkdir -p $DEST/$pasta && cp -r $ORIG $DEST/$pasta/" || { echo "Erro ao copiar $pasta."; exit 1; }
  else
    echo ">> Android/$pasta/$PKG nao existe (ok)."
  fi
done
echo
echo "=== Pronto! Copiado para $DEST ==="
echo "Agora abra o hub (naruto-hub), va em Extrair, adicione a pasta"
echo "Download/jogo_baixado e toque em Comecar extracao."
