# Shinobi Fighters Extractor

Ferramenta para **extrair sprites, imagens e animações** do jogo Naruto Mobile (Tencent, pacote `com.tencent.KiHan`) a partir do **seu próprio APK**, para uso pessoal. Inclui um **player web (PWA)** para ver tudo no celular.

> Este repositório **não contém nenhum arquivo do jogo**. Você precisa ter o APK. As imagens e personagens pertencem aos seus donos. Use apenas para fins pessoais.

Feito para rodar no **Android via Termux + Ubuntu (proot)**, mas funciona em qualquer Linux com Python 3.10+.

---

## Instalação

```sh
git clone https://github.com/WanderlanLima/Shinobi-Fighters-Extractor.git
cd Shinobi-Fighters-Extractor
sh instalar.sh
```

O instalador cria um ambiente Python (`venv`), instala as dependências e cria o comando **`naruto-hub`** (e também `naruto-extrair`, para quem prefere o terminal).

## Uso (pelo app)

1. Coloque o(s) APK(s) do jogo em `/sdcard/Download/jogo`.
2. No Termux, rode:
   ```sh
   naruto-hub
   ```
   Deixe a janela aberta: o Termux faz o trabalho pesado e o app é o painel de controle.
3. O **Shinobi Hub** abre no navegador (`http://localhost:8765` ou https://wanderlanlima.github.io/Shinobi-Fighters-Extractor/). Para instalar na tela inicial: Chrome → ⋮ → **Instalar app**.

Tudo é feito dentro do app:

| Aba | O que faz |
|---|---|
| **Início** | Status da conexão com o Termux, nº de personagens, espaço livre, extração em andamento |
| **Extrair** | Escolher APKs/pastas (com navegador de arquivos), marcar opções, iniciar/parar e acompanhar a barra de progresso |
| **Personagens** | Lista com busca e o player de animações |
| **Imagens** | Menus, efeitos e ícones (se extraídos) |
| **Ajuda** | Passo a passo, como copiar os arquivos baixados pelo jogo e configurações |

## Uso (pelo terminal)

```sh
naruto-extrair            # extrai com as opções padrão
naruto-extrair --ajuda    # mostra todas as opções
```

### Opções do extrator

| Opção | O que faz |
|---|---|
| `-e PASTA_OU_APK` | De onde ler (pode repetir). Aceita APKs e pastas com bundles soltos. |
| `-s PASTA` | Pasta de saída (padrão `/sdcard/Download/sprites`). |
| `--tudo` | Também extrai **todas** as outras imagens (menus, efeitos, ícones…). Ocupa muito espaço. |
| `--webp` | Também salva cada animação como WebP animado. |
| `--so ID` | Extrai só esse personagem (pode repetir). |
| `--refazer` | Refaz personagens já extraídos. |
| `--fps N` | Ritmo base das animações (padrão 30). |
| `--processos N` | Quantos núcleos usar (padrão 3). |

### Personagens baixados pelo jogo (Shizuku)

O APK traz só alguns ninjas. O jogo baixa o restante para `/sdcard/Android/data/com.tencent.KiHan/`, uma pasta que o Android bloqueia para outros apps. Com o **Shizuku** (ou Shizuku Next) o extrator lê essa pasta **direto, sem copiar** os ~20 GB:

1. Ligue o Shizuku. Salve o APK do Shizuku (ou Shizuku Next) na pasta `Download` com um app extrator de APK. No Shizuku original também dá para usar **Usar o Shizuku em aplicativos de terminal** → **Exportar arquivos** → `Download/rish`.
2. No Ubuntu do Termux: `naruto-shizuku` (tira o `rish` de dentro do APK, instala e testa; se o Shizuku pedir permissão para o Termux, permita).
3. No hub, em **Extrair**, toque em **+ Pasta do jogo (Shizuku)**. Pelo terminal:
   ```sh
   naruto-extrair -e /sdcard/Download/jogo -e /sdcard/Android/data/com.tencent.KiHan
   ```

Como funciona: `naruto_extrator/ponte.py` mantém um shell do Shizuku (`rish`, com permissão de *shell*) aberto e pede a ele as listas e o conteúdo dos arquivos. Só usa `find`, `stat`, `head` e `xxd`/`od`, ou seja, só leitura. Se o Shizuku não estiver disponível, a ponte tenta o `adb shell` (Depuração por Wi-Fi, a mesma do `naruto-copiar`).

Sem Shizuku: `naruto-copiar` (ADB por Wi-Fi) ou `adb pull` pelo computador, copiando para `Download/jogo_baixado`. Se você apagar essa cópia depois, os caminhos dela passam a ser lidos da pasta original pela ponte, e um inventário feito com a cópia continua valendo.

## O que sai

```
sprites/
  biblioteca.json            ← lista lida pelo player
  nomes.json                 ← dê nomes aos IDs (ou edite pelo player)
  personagens/<ID>/
    animacoes/<animação>/NNNN.png   ← quadros já montados, mesmo tamanho
    folhas/<ID>PackN.png            ← folhas de sprites originais
    retratos/*.png
    personagem.json                 ← tamanho, ponto de origem e duração de cada quadro
  outros/...                 ← (só com --tudo)
```

## Player

Duas formas de abrir (as duas precisam do `naruto-hub` rodando no Termux, que é quem entrega as imagens):

- **Local:** `http://localhost:8765` (abre sozinho ao rodar `naruto-hub`)
- **Online (GitHub Pages):** https://wanderlanlima.github.io/Shinobi-Fighters-Extractor/ — o site contém só o app; as imagens continuam no seu celular. Na primeira vez o Chrome pode pedir permissão para acessar dispositivos da rede local: toque em **Permitir**.

- Lista de personagens com busca por nome ou ID
- Player de animação: tocar/pausar, velocidade (0,1x–4x), quadro a quadro, repetir, zoom (botões, pinça, toque duplo), fundos, marcação do ponto de origem e download do quadro
- Visualizador de imagens com zoom e arraste
- Funciona como app instalado (PWA)

## Ficha completa no hub

Em cada personagem, a aba **Ficha** mostra as habilidades (nome, descrição, recarga e golpes com dano, rigidez e alcance), os sons e os vídeos do ninja, e avisa quando faltam pacotes de imagens que o jogo ainda não baixou. Para gerar:

1. **Extrair → 4. Ficha completa → Preparar inventário** (uma vez; roda `naruto-inventario tudo` e `metadados`, demora horas e continua de onde parou).
2. No personagem, aba **Ficha → Gerar ficha** (roda `naruto-exportar <ID>`).

## Exportar um ninja para o Godot 4

```sh
naruto-inventario tudo      # uma vez: lê todos os bundles (demora horas; retoma se fechar)
naruto-inventario metadados # uma vez: decifra o metadata e extrai os schemas das tabelas
naruto-inventario cabs      # uma vez: mapa de dependências entre bundles (minutos)
naruto-exportar 90003       # exporta o Sasuke para exportado/90003/
```

Tudo é somente leitura nos arquivos do jogo. O resultado (sprites, cena `.tscn` com todas as animações,
ficha e golpes, efeitos, sons e vídeo) está descrito em `exportado/<ID>/LEIAME.md`.
Os limites conhecidos estão em `inventario/RELATORIO.md`.

## Como funciona (detalhes técnicos)

- O jogo usa **Unity 2021.3.16f1** (IL2CPP).
- Os AssetBundles usam assinaturas modificadas: `UnityKHFS`, `UnityKHNFS`, `UnityKH1FS`. Só o índice (*blocksInfo*) é embaralhado; os blocos de dados são LZ4 normais. `naruto_extrator/khfs.py` desfaz o embaralhamento e converte para `UnityFS` padrão, que o [UnityPy](https://github.com/K0lb3/UnityPy) lê. O algoritmo foi baseado no [AssetStudioMobile](https://github.com/0d00dff/AssetStudioMobile).
- Os ninjas 2D ficam em `assets/player/<ID>/sequencepack/`. Cada quadro é um `Sprite` chamado `<animação>_<NNNN>[B|C]`. `B` e `C` são pedaços do mesmo quadro, que o extrator monta usando o *pivot* de cada pedaço. A ordem e o tempo de cada quadro **não** vêm da numeração: ficam nos `AnimationClip` do prefab do ator (`assets/resources/actor/<ID>_p.prefab`, 30 fps, curva de sprite no `SpriteRenderer`). O deslocamento do corpo já vem no pivô de cada quadro.

## Estrutura do código

```
naruto_extrator/khfs.py      decodificador dos bundles UnityKH*FS
naruto_extrator/fontes.py    lê bundles direto do APK (sem descompactar), de pastas ou pela ponte
naruto_extrator/ponte.py     leitura de Android/data via Shizuku (rish) ou ADB
naruto_extrator/shizuku.py   prepara e testa o Shizuku (comando naruto-shizuku)
naruto_extrator/extrair.py   extrator (comando naruto-extrair)
naruto_extrator/inventario.py inventário técnico (comando naruto-inventario)
naruto_extrator/exportar.py  exportador de um ninja para o Godot 4 (comando naruto-exportar)
naruto_extrator/servidor.py  servidor do hub + API do extrator (comando naruto-hub)
docs/                        app Shinobi Hub (PWA), publicado no GitHub Pages
instalar.sh                  instalador
```
