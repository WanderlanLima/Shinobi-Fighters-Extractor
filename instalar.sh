#!/bin/sh
# Instala o extrator: cria o venv, instala as dependencias e cria os comandos
# naruto-extrair e naruto-player em /usr/local/bin.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
echo ">> Criando ambiente Python em $DIR/venv ..."
python3 -m venv venv
./venv/bin/pip install -q --upgrade pip
./venv/bin/pip install -q -r requirements.txt
for par in extrair:naruto_extrator.extrair hub:naruto_extrator.servidor player:naruto_extrator.servidor; do
  nome=${par%%:*}; mod=${par#*:}
  cat > /usr/local/bin/naruto-$nome <<EOS
#!/bin/sh
export PYTHONWARNINGS=ignore
cd "$DIR" && exec "$DIR/venv/bin/python" -m $mod "\$@"
EOS
  chmod +x /usr/local/bin/naruto-$nome
done
echo ">> Pronto! Rode:  naruto-hub   (abre o app com tudo: extrator + player)"
