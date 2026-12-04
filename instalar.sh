#!/bin/sh
# Instala o extrator: cria o venv, instala as dependencias e cria os comandos
# naruto-extrair, naruto-hub, naruto-shizuku e outros em /usr/local/bin.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
echo ">> Instalando libvorbis (para converter o audio FMOD em .ogg) ..."
apt-get install -y -q libvorbis0a libvorbisenc2 >/dev/null 2>&1 || echo "   (nao consegui instalar libvorbis; o audio nao sera convertido)"
echo ">> Criando ambiente Python em $DIR/venv ..."
python3 -m venv venv
./venv/bin/pip install -q --upgrade pip
./venv/bin/pip install -q -r requirements.txt
for par in extrair:naruto_extrator.extrair shizuku:naruto_extrator.shizuku inventario:naruto_extrator.inventario exportar:naruto_extrator.exportar hub:naruto_extrator.servidor player:naruto_extrator.servidor; do
  nome=${par%%:*}; mod=${par#*:}
  cat > /usr/local/bin/naruto-$nome <<EOS
#!/bin/sh
export PYTHONWARNINGS=ignore
cd "$DIR" && exec "$DIR/venv/bin/python" -m $mod "\$@"
EOS
  chmod +x /usr/local/bin/naruto-$nome
done
echo ">> Pronto! Rode:  naruto-hub   (abre o app com tudo: extrator + player)"
