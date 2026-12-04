'use strict';
// Shinobi Hub – painel de controle do extrator + visualizador.
// Aberto pelo naruto-hub (localhost): fala com o mesmo endereço.
// Aberto pelo GitHub Pages: fala com o naruto-hub rodando no celular.
const LOCAL = ['localhost', '127.0.0.1'].includes(location.hostname);
const SERVIDOR = LOCAL ? '' : (localStorage.getItem('servidor') || 'http://localhost:8765/');
const DADOS = SERVIDOR + 'dados/';
const EXPORTADO = SERVIDOR + 'exportado/';
const API = SERVIDOR + 'api/';
const PASTA_JOGO = '/sdcard/Android/data/com.tencent.KiHan';
const $ = (s) => document.querySelector(s);
const VELOCIDADES = [0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4];
const TELAS = ['telaInicio', 'telaExtrair', 'telaLista', 'telaPersonagem', 'telaOutros', 'telaAjuda'];

const estado = {
  online: null, status: null, biblioteca: null,
  personagens: [], nomes: {}, atual: null, meta: null,
  anim: null, imgs: [], quadro: 0, tocando: false, loop: true,
  vel: 1, zoom: 1, ajustado: true, origem: false, suave: false,
  ultimo: 0, acumulado: 0, carregando: 0,
  extraindo: false, timerExt: 0,
  trabalhando: false, timerTrab: 0, ficha: null, som: null,
};

// ------------------------------------------------------------ utilidades
const url = (pid, arq) => `${DADOS}personagens/${encodeURIComponent(pid)}/${arq.split('/').map(encodeURIComponent).join('/')}`;
const nomeDe = (pid) => (estado.nomes[pid] || '').trim();
const rotulo = (pid) => nomeDe(pid) || `Personagem ${pid}`;
const bonito = (n) => n.replace(/_/g, ' ');
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function json(caminho, opcoes) {
  const r = await fetch(caminho, { cache: 'no-cache', ...opcoes });
  const corpo = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(corpo.erro || `${caminho}: ${r.status}`);
  return corpo;
}
const post = (rota, dados) => json(API + rota, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(dados || {}),
});

let avisoTimer = 0;
function aviso(txt, ms = 3500) {
  const a = $('#aviso');
  a.textContent = txt;
  a.hidden = false;
  clearTimeout(avisoTimer);
  avisoTimer = setTimeout(() => { a.hidden = true; }, ms);
}

function mostrar(tela, titulo, navAtivo) {
  for (const t of TELAS) $('#' + t).hidden = t !== tela;
  $('#voltar').hidden = tela !== 'telaPersonagem';
  $('#titulo').textContent = titulo;
  document.querySelectorAll('#navInferior a').forEach((a) => a.classList.toggle('ativo', a.dataset.t === navAtivo));
  if (tela !== 'telaPersonagem') { pausar(); pararSom(); }
  window.scrollTo(0, 0);
}

// ------------------------------------------------------------ conexão e status
async function atualizarStatus() {
  try {
    estado.status = await json(API + 'status');
    marcarOnline(true);
  } catch (e) {
    marcarOnline(false);
    return;
  }
  const s = estado.status;
  $('#stPers').textContent = s.no_jogo ?? s.personagens;
  $('#stAnim').textContent = s.personagens;
  $('#stOutras').textContent = s.outras ?? 0;
  $('#stLivre').textContent = s.livre_gb + ' GB';
  $('#stGerado').textContent = s.gerado ? `Última extração: ${s.gerado}` : 'Nada extraído ainda. Vá em Extrair.';
  if (s.extraindo && !estado.extraindo) acompanharExtracao();
  if (s.trabalhando && !estado.trabalhando) acompanharTrabalho();
  desenharPonte(s.ponte);
  desenharInventario(s.inventario);
}

// ------------------------------------------------------------ Shizuku / ADB (pasta Android/data)
function desenharPonte(p) {
  const c = $('#cartaoPonte');
  c.hidden = false;
  if (!p) {
    c.className = 'cartao';
    $('#ponteTitulo').textContent = 'Pasta do jogo: testando o Shizuku…';
    $('#ponteTxt').textContent = '';
    return;
  }
  if (p.disponivel) {
    c.className = 'cartao ok';
    $('#ponteTitulo').textContent = `Pasta do jogo liberada (${p.modo === 'adb' ? 'ADB' : 'Shizuku'}) ✓`;
    $('#ponteTxt').textContent = 'Os ninjas baixados pelo jogo são lidos direto, sem copiar. Em Extrair, use “+ Pasta do jogo”.';
  } else {
    c.className = 'cartao alerta';
    $('#ponteTitulo').textContent = 'Pasta do jogo bloqueada';
    $('#ponteTxt').textContent = p.rish_instalado
      ? 'O Shizuku não respondeu. Abra o app Shizuku e confira se ele está em execução e se o Termux tem permissão.'
      : 'Para ler os ninjas baixados pelo jogo sem copiar nada, configure o Shizuku (veja a Ajuda).';
  }
}

async function testarPonte() {
  $('#ponteTitulo').textContent = 'Testando…';
  try { desenharPonte(await json(API + 'ponte?testar=1')); } catch (e) { aviso('Sem conexão com o Termux.'); }
}

function marcarOnline(on) {
  const mudou = estado.online !== on;
  estado.online = on;
  $('#luz').className = 'luz ' + (on ? 'on' : 'off');
  $('#luz').title = on ? 'Conectado ao Termux' : 'Sem conexão com o Termux';
  $('#avisoOffline').hidden = on;
  if (mudou && on && !estado.biblioteca) carregarBiblioteca();
}

async function carregarBiblioteca() {
  try {
    estado.biblioteca = await json(API + 'catalogo');  // todos os ninjas do jogo (abertos ou não)
  } catch (e) {
    try { estado.biblioteca = await json(DADOS + 'biblioteca.json'); } catch (e2) { estado.biblioteca = null; }
  }
  estado.personagens = estado.biblioteca ? estado.biblioteca.personagens : [];
  if (estado.biblioteca && !estado.biblioteca.personagens.length) estado.biblioteca = null;
  $('#stPers').textContent = estado.personagens.length || '–';
  $('#stAnim').textContent = estado.personagens.filter((p) => p.extraido !== false).length;
  try { estado.nomes = await json(DADOS + 'nomes.json'); } catch (e) { estado.nomes = {}; }
  if (!$('#telaLista').hidden) desenharLista();
}

// ------------------------------------------------------------ extração
function fontes() {
  try { return JSON.parse(localStorage.getItem('fontes')) || ['/sdcard/Download/jogo']; } catch (e) { return ['/sdcard/Download/jogo']; }
}
function salvarFontes(l) { localStorage.setItem('fontes', JSON.stringify(l)); desenharFontes(); }

function desenharFontes() {
  const ul = $('#listaFontes');
  ul.innerHTML = '';
  const l = fontes();
  if (!l.length) ul.innerHTML = '<li><span class="dica">Nenhuma. Adicione uma pasta ou APK.</span></li>';
  l.forEach((f, i) => {
    const li = document.createElement('li');
    const icone = f.toLowerCase().endsWith('.apk') ? '📦' : (f.startsWith('/sdcard/Android/') ? '🔓' : '📁');
    li.innerHTML = `<span>${icone} ${esc(f)}</span><button class="icone" aria-label="Remover">✕</button>`;
    li.querySelector('button').onclick = () => { const n = fontes(); n.splice(i, 1); salvarFontes(n); };
    ul.appendChild(li);
  });
}

function adicionarPastaJogo() {
  const l = fontes();
  if (!l.includes(PASTA_JOGO)) l.push(PASTA_JOGO);
  salvarFontes(l);
  const p = estado.status && estado.status.ponte;
  aviso(p && p.disponivel ? 'Pasta do jogo adicionada.' : 'Adicionada. Ela só funciona com o Shizuku ligado (veja a Ajuda).', 5000);
}

async function comecarExtracao() {
  if (!estado.online) { aviso('Ligue o naruto-hub no Termux primeiro.'); return; }
  const f = fontes();
  if (!f.length) { aviso('Adicione pelo menos uma pasta ou APK.'); return; }
  if ($('#opTudo').checked && estado.status && estado.status.livre_gb < 5 &&
      !confirm(`Só há ${estado.status.livre_gb} GB livres. "Todas as outras imagens" pode ocupar vários GB. Continuar?`)) return;
  const op = {
    entradas: f, tudo: $('#opTudo').checked, webp: $('#opWebp').checked, refazer: $('#opRefazer').checked,
    so: $('#opSo').value.split(/[\s,;]+/).filter(Boolean), fps: +$('#opFps').value || 30, processos: +$('#opProc').value || 3,
  };
  try {
    await post('extrair', op);
  } catch (e) { aviso('Não consegui começar: ' + e.message, 6000); return; }
  $('#pgFim').hidden = true;
  acompanharExtracao();
}

function acompanharExtracao() {
  estado.extraindo = true;
  clearTimeout(estado.timerExt);
  const ciclo = async () => {
    let e;
    try { e = await json(API + 'extrair'); } catch (err) { estado.timerExt = setTimeout(ciclo, 3000); return; }
    desenharProgresso(e);
    if (e.rodando) estado.timerExt = setTimeout(ciclo, 1000);
    else terminouExtracao(e);
  };
  ciclo();
}

function desenharProgresso(e) {
  const rodando = !!e.rodando;
  $('#btnExtrair').disabled = rodando;
  $('#btnExtrair').textContent = rodando ? 'Extraindo…' : '▶ Começar extração';
  $('#btnParar').hidden = !rodando;
  $('#progresso').hidden = !rodando;
  $('#cartaoExtraindo').hidden = !rodando;
  const etapa = { 'indexando': 'Catalogando arquivos do jogo', 'retratos': 'Extraindo retratos',
    'personagens': 'Extraindo personagens e animações', 'outras img': 'Extraindo outras imagens' }[e.etapa] || e.etapa || '';
  const txt = e.total ? `${e.feito} de ${e.total} (${e.pct}%) · faltam ~${e.faltam}` : '';
  $('#pgEtapa b').textContent = etapa;
  $('#pgBarra').style.width = (e.pct || 0) + '%';
  $('#pgTxt').textContent = txt;
  $('#miniBarra').style.width = (e.pct || 0) + '%';
  $('#miniTxt').textContent = etapa + (txt ? ' · ' + txt : '');
  const log = $('#pgLog');
  log.textContent = (e.log || []).join('\n');
  log.scrollTop = log.scrollHeight;
}

async function terminouExtracao(e) {
  const estava = estado.extraindo;
  estado.extraindo = false;
  desenharProgresso(e);
  if (!estava || e.inicio === undefined) return;
  const fim = $('#pgFim');
  fim.hidden = false;
  fim.className = 'cartao ' + (e.erro ? 'alerta' : 'ok');
  if (e.parado) fim.innerHTML = '<b>Extração parada.</b><p>O que já foi extraído foi mantido. Na próxima vez ele continua de onde parou.</p>';
  else if (e.erro) fim.innerHTML = `<b>Deu erro.</b><p>${esc(e.erro)}</p>`;
  else {
    const f = e.fim || {};
    fim.innerHTML = `<b>Pronto!</b><p>${f.personagens ?? '?'} personagens e ${f.outras ?? 0} outras imagens.` +
      `${f.sem_espaco ? ' <b>Atenção: o espaço acabou e parte foi pulada.</b>' : ''}</p>` +
      '<a class="texto" href="#personagens">Ver personagens</a>';
  }
  outros = null;
  await carregarBiblioteca();
  atualizarStatus();
}

// ------------------------------------------------------------ navegador de pastas
let navAtual = '/sdcard/Download';
async function abrirNavegador(caminho) {
  $('#navegador').hidden = false;
  await navegarPara(caminho || navAtual);
}
async function navegarPara(caminho) {
  let r;
  try { r = await json(API + 'navegar?caminho=' + encodeURIComponent(caminho)); } catch (e) { aviso('Sem conexão com o Termux.'); return; }
  navAtual = r.caminho;
  $('#navCaminho').textContent = r.caminho;
  $('#navSubir').disabled = !r.pai;
  $('#navSubir').onclick = () => r.pai && navegarPara(r.pai);
  $('#navErro').hidden = !r.erro;
  $('#navErro').textContent = r.erro || '';
  $('#navUsar').disabled = !!r.erro;
  const ul = $('#navItens');
  ul.innerHTML = '';
  if (!r.erro && !r.itens.length) ul.innerHTML = '<li class="dica">Pasta vazia (sem subpastas nem APKs).</li>';
  for (const it of r.itens) {
    const li = document.createElement('li');
    const cam = (r.caminho.endsWith('/') ? r.caminho : r.caminho + '/') + it.nome;
    if (it.tipo === 'pasta') {
      li.innerHTML = `<span>📁</span><span>${esc(it.nome)}</span>`;
      li.onclick = () => navegarPara(cam);
    } else {
      li.className = 'apk';
      li.innerHTML = `<span>📦</span><b>${esc(it.nome)}</b><small>${it.mb} MB · tocar para usar</small>`;
      li.onclick = () => adicionarFonte(cam);
    }
    ul.appendChild(li);
  }
}
function adicionarFonte(cam) {
  const l = fontes();
  if (!l.includes(cam)) l.push(cam);
  salvarFontes(l);
  $('#navegador').hidden = true;
  aviso('Adicionado: ' + cam);
}

// ------------------------------------------------------------ lista de personagens
function desenharLista() {
  const grade = $('#grade');
  if (!estado.biblioteca) {
    $('#contagem').textContent = '';
    grade.innerHTML = estado.online === false
      ? '<p class="dica">Sem conexão com o Termux. Rode <b>naruto-hub</b>.</p>'
      : '<p class="dica">Nada extraído ainda. <a href="#extrair">Ir para Extrair</a>.</p>';
    return;
  }
  const termo = $('#busca').value.trim().toLowerCase();
  const ordem = $('#ordem').value;
  const soAnim = $('#soAnimados').checked;
  const lista = estado.personagens.filter((p) => (!soAnim || p.extraido !== false) &&
    (!termo || p.id.toLowerCase().includes(termo) || nomeDe(p.id).toLowerCase().includes(termo)));
  lista.sort((a, b) => {
    if (ordem === 'nome') return rotulo(a.id).localeCompare(rotulo(b.id), 'pt');
    if (ordem === 'anim') return (b.animacoes ?? -1) - (a.animacoes ?? -1);
    return a.id.localeCompare(b.id, 'pt', { numeric: true });
  });
  $('#contagem').textContent = `${lista.length} de ${estado.personagens.length} personagens`;
  grade.innerHTML = '';
  const frag = document.createDocumentFragment();
  for (const p of lista) {
    const c = document.createElement('div');
    c.className = 'card';
    const info = p.extraido === false ? 'toque para abrir' : `${p.animacoes} anim · ${p.imagens} img`;
    c.innerHTML = `<div class="mini">${p.capa ? '<img loading="lazy" alt="">' : '<span class="vazio">🥷</span>'}</div>
      <div class="rot"><b></b><span>${info}</span></div>`;
    if (p.capa) c.querySelector('img').src = url(p.id, p.capa);
    c.querySelector('b').textContent = rotulo(p.id);
    c.onclick = () => { location.hash = '#p/' + encodeURIComponent(p.id); };
    frag.appendChild(c);
  }
  grade.appendChild(frag);
}

// ------------------------------------------------------------ personagem
async function abrirPersonagem(pid) {
  mostrar('telaPersonagem', rotulo(pid), 'personagens');
  estado.atual = pid;
  estado.ficha = null;
  pararSom();
  $('#pid').textContent = 'ID: ' + pid;
  $('#nomeEdit').value = nomeDe(pid);
  $('#erroPreparar').hidden = true;
  const item = estado.personagens.find((p) => p.id === pid);
  if (item && item.extraido === false) {
    const ok = await prepararNinja(pid);
    if (!ok || estado.atual !== pid) return;
  }
  try {
    estado.meta = await json(url(pid, 'personagem.json'));
  } catch (e) {
    estado.meta = { id: pid, animacoes: [], folhas: [], texturas: [], retratos: [] };
  }
  const m = estado.meta;
  if (m.fps) $('#fps').value = m.fps;
  const sel = $('#listaAnim');
  sel.innerHTML = '';
  m.animacoes.forEach((a, i) => {
    const o = document.createElement('option');
    o.value = i;
    o.textContent = `${bonito(a.nome)} (${a.quadros.length})`;
    sel.appendChild(o);
  });
  desenharImagens();
  $('.abas [data-aba=anim]').disabled = !m.animacoes.length;
  if (m.animacoes.length) {
    trocarAba('anim');
    const idle = m.animacoes.findIndex((a) => /^idle/i.test(a.nome));
    sel.value = Math.max(0, idle);
    carregarAnim(+sel.value);
  } else {
    estado.anim = null;
    trocarAba('imgs');
  }
}

// monta as imagens de um ninja na primeira vez que ele é aberto
async function prepararNinja(pid) {
  const partes = ['.abas', '#abaAnim', '#abaImgs', '#abaFicha'];
  const mostrarConteudo = (v) => partes.forEach((q) => { const el = $(q); if (q === '.abas' || !v) el.hidden = !v; });
  mostrarConteudo(false);
  $('#preparando').hidden = false;
  let r;
  try {
    await post('preparar', { id: pid });
    for (;;) {
      await new Promise((ok) => setTimeout(ok, 1500));
      if (estado.atual !== pid) return false;
      r = await json(API + 'preparar?id=' + encodeURIComponent(pid));
      if (r.status === 'pronto' || r.status === 'erro' || r.status === 'nada') break;
    }
  } catch (e) {
    r = { status: 'erro', erro: 'Sem conexão com o Termux.' };
  }
  $('#preparando').hidden = true;
  if (r.status !== 'pronto') {
    const box = $('#erroPreparar');
    box.hidden = false;
    box.innerHTML = `<b>Não consegui abrir este ninja.</b><p>${esc(r.erro || 'Erro desconhecido.')}</p>
      <p class="dica">Se falar do Shizuku ou de arquivo não encontrado, confira se o Shizuku está ligado (tela Início).</p>`;
    return false;
  }
  mostrarConteudo(true);
  await carregarBiblioteca();
  return true;
}

function trocarAba(aba) {
  document.querySelectorAll('.abas button').forEach((b) => b.classList.toggle('ativa', b.dataset.aba === aba));
  $('#abaAnim').hidden = aba !== 'anim';
  $('#abaImgs').hidden = aba !== 'imgs';
  $('#abaFicha').hidden = aba !== 'ficha';
  if (aba === 'anim') redimensionar(); else pausar();
  if (aba === 'ficha') desenharFicha(estado.atual);
  else pararSom();
}

function desenharImagens() {
  const m = estado.meta, g = $('#gradeImgs');
  g.innerHTML = '';
  const itens = [...(m.retratos || []), ...(m.folhas || []), ...(m.texturas || [])];
  if (!itens.length) { g.innerHTML = '<p class="dica">Sem imagens soltas.</p>'; return; }
  for (const arq of itens) g.appendChild(cardImagem(url(m.id, arq), arq.split('/').pop()));
}

function cardImagem(src, nome) {
  const c = document.createElement('div');
  c.className = 'card';
  c.innerHTML = '<div class="mini"><img loading="lazy" alt=""></div><div class="rot"><b></b></div>';
  c.querySelector('img').src = src;
  c.querySelector('b').textContent = nome;
  c.onclick = () => abrirVisor(src, nome);
  return c;
}

// ------------------------------------------------------------ player
const canvas = $('#tela');
const ctx = canvas.getContext('2d');

function carregarAnim(i) {
  pausar();
  const a = estado.meta.animacoes[i];
  estado.anim = a;
  estado.quadro = 0;
  estado.acumulado = 0;
  estado.ajustado = true;
  const pid = estado.atual, token = ++estado.carregando;
  $('#carregando').hidden = false;
  $('#carregando').textContent = 'Carregando…';
  $('#barraQuadro').max = a.quadros.length - 1;
  let prontos = 0;
  estado.imgs = a.quadros.map((q) => {
    const img = new Image();
    img.onload = img.onerror = () => {
      if (token !== estado.carregando) return;
      prontos++;
      $('#carregando').textContent = `Carregando… ${prontos}/${a.quadros.length}`;
      if (prontos === a.quadros.length) {
        $('#carregando').hidden = true;
        redimensionar();
        tocar();
      }
    };
    img.src = url(pid, q.arquivo);
    return img;
  });
  atualizarInfo();
}

function redimensionar() {
  const r = canvas.getBoundingClientRect();
  if (!r.width) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.round(r.width * dpr));
  canvas.height = Math.max(1, Math.round(r.height * dpr));
  if (estado.ajustado) ajustarZoom();
  desenhar();
}

function ajustarZoom() {
  const a = estado.anim;
  if (!a) return;
  const dpr = window.devicePixelRatio || 1;
  const z = Math.min(canvas.width / dpr / a.largura, canvas.height / dpr / a.altura) * 0.92;
  estado.zoom = Math.max(0.1, z);
  estado.ajustado = true;
  atualizarInfo();
}

function mudarZoom(fator) {
  estado.zoom = Math.min(16, Math.max(0.1, estado.zoom * fator));
  estado.ajustado = false;
  atualizarInfo();
  desenhar();
}

function desenhar() {
  const a = estado.anim;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!a) return;
  const img = estado.imgs[estado.quadro];
  const dpr = window.devicePixelRatio || 1;
  const z = estado.zoom * dpr;
  const x = Math.round((canvas.width - a.largura * z) / 2);
  const y = Math.round((canvas.height - a.altura * z) / 2);
  ctx.imageSmoothingEnabled = estado.suave;
  if (img && img.complete && img.naturalWidth) ctx.drawImage(img, x, y, a.largura * z, a.altura * z);
  if (estado.origem && a.origem) {
    const ox = x + a.origem[0] * z, oy = y + a.origem[1] * z;
    ctx.strokeStyle = '#ff3b6b';
    ctx.lineWidth = Math.max(1, dpr);
    ctx.beginPath();
    ctx.moveTo(ox - 12 * dpr, oy); ctx.lineTo(ox + 12 * dpr, oy);
    ctx.moveTo(ox, oy - 12 * dpr); ctx.lineTo(ox, oy + 12 * dpr);
    ctx.stroke();
  }
}

function atualizarInfo() {
  const a = estado.anim;
  if (!a) { $('#infoQuadro').textContent = '–'; return; }
  const q = a.quadros[estado.quadro];
  $('#infoQuadro').textContent = `Quadro ${estado.quadro + 1}/${a.quadros.length} · nº ${q.numero} · dura ${q.duracao}`;
  $('#infoZoom').textContent = Math.round(estado.zoom * 100) + '%';
  $('#barraQuadro').value = estado.quadro;
  $('#baixarQuadro').href = url(estado.atual, q.arquivo);
  $('#baixarQuadro').download = `${estado.atual}_${a.nome}_${String(q.numero).padStart(4, '0')}.png`;
}

function irPara(i) {
  const n = estado.anim ? estado.anim.quadros.length : 0;
  if (!n) return;
  estado.quadro = ((i % n) + n) % n;
  estado.acumulado = 0;
  atualizarInfo();
  desenhar();
}

function tocar() {
  if (!estado.anim || estado.tocando) return;
  if (!estado.loop && estado.quadro === estado.anim.quadros.length - 1) irPara(0);
  estado.tocando = true;
  estado.ultimo = performance.now();
  $('#btnPlay').innerHTML = '&#10074;&#10074;';
  requestAnimationFrame(passo);
}

function pausar() {
  estado.tocando = false;
  $('#btnPlay').innerHTML = '&#9654;';
}

function passo(agora) {
  if (!estado.tocando) return;
  const a = estado.anim;
  const fps = Math.max(1, +$('#fps').value || 30);
  estado.acumulado += (agora - estado.ultimo) * estado.vel;
  estado.ultimo = agora;
  let mudou = false;
  for (let guarda = 0; guarda < 200; guarda++) {
    const dur = a.quadros[estado.quadro].duracao * 1000 / fps;
    if (estado.acumulado < dur) break;
    estado.acumulado -= dur;
    if (estado.quadro + 1 >= a.quadros.length) {
      if (!estado.loop) { pausar(); break; }
      estado.quadro = 0;
    } else estado.quadro++;
    mudou = true;
  }
  if (mudou) { atualizarInfo(); desenhar(); }
  requestAnimationFrame(passo);
}

// gestos no palco: pinça = zoom, toque duplo = ajustar
(function gestos() {
  const ptrs = new Map();
  let dist0 = 0, zoom0 = 1, ultimoToque = 0;
  const palco = $('#palco');
  palco.addEventListener('pointerdown', (e) => {
    ptrs.set(e.pointerId, e);
    palco.setPointerCapture(e.pointerId);
    if (ptrs.size === 2) {
      const [p, q] = [...ptrs.values()];
      dist0 = Math.hypot(p.clientX - q.clientX, p.clientY - q.clientY);
      zoom0 = estado.zoom;
    } else if (ptrs.size === 1) {
      const t = performance.now();
      if (t - ultimoToque < 300) { ajustarZoom(); desenhar(); }
      ultimoToque = t;
    }
  });
  palco.addEventListener('pointermove', (e) => {
    if (!ptrs.has(e.pointerId)) return;
    ptrs.set(e.pointerId, e);
    if (ptrs.size === 2 && dist0) {
      const [p, q] = [...ptrs.values()];
      const d = Math.hypot(p.clientX - q.clientX, p.clientY - q.clientY);
      estado.zoom = Math.min(16, Math.max(0.1, zoom0 * d / dist0));
      estado.ajustado = false;
      atualizarInfo(); desenhar();
    }
  });
  const fim = (e) => { ptrs.delete(e.pointerId); if (ptrs.size < 2) dist0 = 0; };
  palco.addEventListener('pointerup', fim);
  palco.addEventListener('pointercancel', fim);
  palco.addEventListener('wheel', (e) => { e.preventDefault(); mudarZoom(e.deltaY < 0 ? 1.15 : 1 / 1.15); }, { passive: false });
})();

// ------------------------------------------------------------ visor de imagens
const visor = { z: 1, x: 0, y: 0 };
function abrirVisor(src, nome) {
  const img = $('#visorImg');
  $('#visor').hidden = false;
  $('#visorNome').textContent = nome;
  $('#visorBaixar').href = src;
  $('#visorBaixar').download = nome;
  img.onload = () => visorAjustar();
  img.src = src;
  history.pushState({ visor: true }, '');
}
function fecharVisor() { $('#visor').hidden = true; $('#visorImg').removeAttribute('src'); }
function visorAplicar() {
  $('#visorImg').style.transform = `translate(${visor.x}px, ${visor.y}px) scale(${visor.z})`;
  $('#vZoom').textContent = Math.round(visor.z * 100) + '%';
}
function visorAjustar() {
  const img = $('#visorImg'), area = $('#visorArea').getBoundingClientRect();
  if (!img.naturalWidth) return;
  visor.z = Math.min(area.width / img.naturalWidth, area.height / img.naturalHeight, 8) * 0.95;
  visorCentrar();
}
function visorCentrar() {
  const img = $('#visorImg'), area = $('#visorArea').getBoundingClientRect();
  visor.x = (area.width - img.naturalWidth * visor.z) / 2;
  visor.y = (area.height - img.naturalHeight * visor.z) / 2;
  visorAplicar();
}
function visorZoomEm(fator, cx, cy) {
  const area = $('#visorArea').getBoundingClientRect();
  if (cx === undefined) { cx = area.width / 2; cy = area.height / 2; }
  const nz = Math.min(32, Math.max(0.05, visor.z * fator));
  visor.x = cx - (cx - visor.x) * nz / visor.z;
  visor.y = cy - (cy - visor.y) * nz / visor.z;
  visor.z = nz;
  visorAplicar();
}
(function gestosVisor() {
  const area = $('#visorArea'), ptrs = new Map();
  let ini = null, ultimoToque = 0;
  const estadoIni = () => {
    const ps = [...ptrs.values()], r = area.getBoundingClientRect();
    const cx = ps.reduce((s, p) => s + p.clientX, 0) / ps.length - r.left;
    const cy = ps.reduce((s, p) => s + p.clientY, 0) / ps.length - r.top;
    const d = ps.length > 1 ? Math.hypot(ps[0].clientX - ps[1].clientX, ps[0].clientY - ps[1].clientY) : 0;
    return { cx, cy, d, z: visor.z, x: visor.x, y: visor.y };
  };
  area.addEventListener('pointerdown', (e) => {
    ptrs.set(e.pointerId, e); area.setPointerCapture(e.pointerId); ini = estadoIni();
    if (ptrs.size === 1) {
      const t = performance.now();
      if (t - ultimoToque < 300) { if (visor.z < 1.5) visorZoomEm(2.5 / visor.z, ini.cx, ini.cy); else visorAjustar(); }
      ultimoToque = t;
    }
  });
  area.addEventListener('pointermove', (e) => {
    if (!ptrs.has(e.pointerId) || !ini) return;
    ptrs.set(e.pointerId, e);
    const at = estadoIni();
    let z = ini.z;
    if (ptrs.size > 1 && ini.d) z = Math.min(32, Math.max(0.05, ini.z * at.d / ini.d));
    visor.z = z;
    visor.x = at.cx - (ini.cx - ini.x) * z / ini.z;
    visor.y = at.cy - (ini.cy - ini.y) * z / ini.z;
    visorAplicar();
  });
  const fim = (e) => { ptrs.delete(e.pointerId); ini = ptrs.size ? estadoIni() : null; };
  area.addEventListener('pointerup', fim);
  area.addEventListener('pointercancel', fim);
  area.addEventListener('wheel', (e) => {
    e.preventDefault();
    const r = area.getBoundingClientRect();
    visorZoomEm(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
})();

// ------------------------------------------------------------ outras imagens
let outros = null;
async function abrirOutros() {
  mostrar('telaOutros', 'Outras imagens', 'outros');
  if (!outros) {
    try { outros = (await json(DADOS + 'outros.json')).pastas; } catch (e) { outros = []; }
  }
  desenharOutros();
}
function desenharOutros() {
  const termo = $('#buscaOutros').value.trim().toLowerCase();
  const box = $('#listaOutros');
  box.innerHTML = '';
  if (!outros || !outros.length) {
    box.innerHTML = '<p class="dica">Nenhuma ainda. Em <a href="#extrair">Extrair</a>, marque <b>Todas as outras imagens</b> (ocupa bastante espaço).</p>';
    return;
  }
  const lista = outros.filter((p) => !termo || p.pasta.toLowerCase().includes(termo));
  for (const p of lista.slice(0, 300)) {
    const d = document.createElement('details');
    d.className = 'pasta';
    d.innerHTML = '<summary></summary><div class="grade imgs"></div>';
    d.querySelector('summary').textContent = `${p.pasta.replace(/^outros\/?/, '') || '/'} (${p.arquivos.length})`;
    d.addEventListener('toggle', () => {
      const g = d.querySelector('.grade');
      if (!d.open || g.childElementCount) return;
      const base = DADOS + p.pasta.split('/').map(encodeURIComponent).join('/') + '/';
      for (const f of p.arquivos) g.appendChild(cardImagem(base + encodeURIComponent(f), f));
    });
    box.appendChild(d);
  }
  if (lista.length > 300) box.insertAdjacentHTML('beforeend', '<p class="dica">Mostrando 300 pastas. Use o filtro.</p>');
}

// ------------------------------------------------------------ inventário e tarefas longas
function desenharInventario(inv) {
  if (!inv) return;
  const el = $('#invStatus');
  if (inv.pronto) {
    el.className = 'ok-txt';
    el.textContent = '✓ Inventário pronto. Abra um personagem e toque na aba Ficha.';
    $('#btnInventario').textContent = 'Atualizar inventário';
  } else {
    el.className = 'dica';
    el.textContent = inv.bundles ? 'Inventário pela metade: toque para continuar de onde parou.' : 'Inventário ainda não preparado.';
    $('#btnInventario').textContent = 'Preparar inventário';
  }
}

async function prepararInventario() {
  if (!estado.online) { aviso('Ligue o naruto-hub no Termux primeiro.'); return; }
  const f = fontes();
  if (!f.length) { aviso('Adicione as fontes no passo 1.'); return; }
  if (!confirm('Catalogar o jogo inteiro? Demora algumas horas e usa bastante a bateria (deixe carregando). Pode parar e continuar depois.')) return;
  try { await post('inventario', { entradas: f, processos: +$('#opProc').value || 3 }); } catch (e) { aviso('Não consegui começar: ' + e.message, 7000); return; }
  $('#tbFim').hidden = true;
  acompanharTrabalho();
}

async function gerarFicha(pid, refazer) {
  try { await post('exportar', { id: pid, refazer: !!refazer }); } catch (e) { aviso(e.message, 6000); return; }
  acompanharTrabalho();
}

function acompanharTrabalho() {
  estado.trabalhando = true;
  clearTimeout(estado.timerTrab);
  const ciclo = async () => {
    let t;
    try { t = await json(API + 'trabalho'); } catch (err) { estado.timerTrab = setTimeout(ciclo, 3000); return; }
    desenharTrabalho(t);
    if (t.rodando) estado.timerTrab = setTimeout(ciclo, 1500);
    else terminouTrabalho(t);
  };
  ciclo();
}

function textoTrabalho(t) {
  const passo = t.passos > 1 ? `Passo ${t.passo} de ${t.passos}: ` : '';
  const conta = t.total ? `${t.feito} de ${t.total} (${t.pct}%)${t.faltam ? ' · faltam ~' + t.faltam : ''}` : (t.etapa || '');
  return { titulo: passo + (t.rotulo || 'Trabalhando…'), conta };
}

function desenharTrabalho(t) {
  const rodando = !!t.rodando;
  $('#btnInventario').disabled = rodando;
  $('#btnPararTrab').hidden = !rodando;
  $('#tbProgresso').hidden = !rodando;
  const { titulo, conta } = textoTrabalho(t);
  $('#tbEtapa b').textContent = titulo;
  $('#tbBarra').style.width = (t.pct || 0) + '%';
  $('#tbTxt').textContent = conta;
  const log = $('#tbLog');
  log.textContent = (t.log || []).join('\n');
  log.scrollTop = log.scrollHeight;
  const fp = $('#fichaProgresso');
  if (fp && t.tipo === 'exportar' && t.id === estado.atual) {
    fp.hidden = !rodando;
    fp.querySelector('b').textContent = conta || titulo;
    fp.querySelector('.barra div').style.width = (t.pct || 0) + '%';
    fp.querySelector('pre').textContent = (t.log || []).slice(-8).join('\n');
  }
}

function terminouTrabalho(t) {
  const estava = estado.trabalhando;
  estado.trabalhando = false;
  desenharTrabalho(t);
  if (!estava || t.inicio === undefined) return;
  if (t.tipo === 'inventario') {
    const fim = $('#tbFim');
    fim.hidden = false;
    fim.className = 'cartao ' + (t.erro ? 'alerta' : 'ok');
    fim.innerHTML = t.parado ? '<b>Parado.</b><p>Na próxima vez ele continua de onde parou.</p>'
      : t.erro ? `<b>Deu erro.</b><p>${esc(t.erro)}</p>` : '<b>Inventário pronto!</b><p>Abra um personagem e toque na aba <b>Ficha</b>.</p>';
  } else if (t.tipo === 'exportar') {
    if (t.erro && !t.parado) aviso('A ficha terminou com erro. Veja o registro em Extrair → 4.', 7000);
    if (t.id === estado.atual && !$('#abaFicha').hidden) desenharFicha(t.id, true);
  }
  atualizarStatus();
}

// ------------------------------------------------------------ ficha completa
const ROTULOS = {
  dmg_rate: 'Dano', stiff_rate: 'Rigidez', hurt_aid: 'Reação', powerX: 'Força X', powerY: 'Força Y', powerZ: 'Força Z',
  attackDX: 'Alcance X', attackDY: 'Alcance Y', attackDZ: 'Alcance Z', cd: 'Recarga',
};
const rotuloCampo = (k) => ROTULOS[k] ? `${ROTULOS[k]} (${k})` : k;
const expUrl = (pid, arq) => `${EXPORTADO}${encodeURIComponent(pid)}/${arq.split('/').map(encodeURIComponent).join('/')}`;
const escalar = (v) => v === null || ['string', 'number', 'boolean'].includes(typeof v);
const fmtValor = (v) => typeof v === 'number' && !Number.isInteger(v) ? String(+v.toFixed(4)) : String(v);

function pararSom() {
  if (estado.som) { estado.som.pause(); estado.som = null; }
  document.querySelectorAll('.som.tocando').forEach((b) => b.classList.remove('tocando'));
}

async function desenharFicha(pid, forcar) {
  const box = $('#fichaConteudo');
  if (!pid) return;
  if (estado.ficha && estado.ficha.id === pid && !forcar) return;
  box.innerHTML = '<p class="dica">Carregando…</p>';
  let f;
  try { f = await json(API + 'ficha?id=' + encodeURIComponent(pid)); } catch (e) {
    box.innerHTML = '<p class="dica">Sem conexão com o Termux.</p>'; return;
  }
  if (pid !== estado.atual) return;
  estado.ficha = f;
  const progresso = `<div id="fichaProgresso" class="cartao" hidden><b>Gerando…</b><div class="barra"><div></div></div><pre class="mini-log"></pre></div>`;
  if (!f.existe) {
    const pronto = f.inventario && f.inventario.pronto;
    box.innerHTML = `<div class="cartao">
      <b>Ficha completa ainda não gerada</b>
      <p class="dica">Ela traz as habilidades (nome, descrição, recarga e golpes com dano), os sons e o vídeo do especial deste ninja.</p>
      ${pronto ? '<button class="grande-txt" id="btnGerarFicha">Gerar ficha</button><p class="dica">Leva de alguns segundos a poucos minutos.</p>'
        : '<p>Antes, prepare o inventário uma vez em <a href="#extrair">Extrair → 4. Ficha completa</a>.</p>'}
    </div>${progresso}`;
    if (pronto) $('#btnGerarFicha').onclick = () => gerarFicha(pid);
    if (estado.trabalhando) acompanharTrabalho();
    return;
  }
  const partes = [];
  const nFaltam = Object.keys(f.faltando || {}).length;
  if (nFaltam) {
    partes.push(`<div class="cartao alerta"><b>Faltam ${nFaltam} pacote(s) de imagens deste ninja</b>
      <p>O jogo só baixa esses arquivos quando o ninja é usado, então algumas animações podem sair incompletas. Use este ninja uma vez no jogo (no modo treino, por exemplo) e toque em <b>Gerar de novo</b>.</p></div>`);
  }
  partes.push('<div id="fichaDados"><p class="dica">Carregando dados…</p></div>');
  if (f.videos.length) {
    partes.push('<h3>Vídeos</h3>' + f.videos.map((v) =>
      `<div class="video"><video controls playsinline preload="metadata" src="${expUrl(pid, v)}"></video><small>${esc(v.split('/').pop())}</small></div>`).join(''));
  }
  partes.push('<div id="fichaSons"></div>');
  const extras = [];
  if (f.atores.length) extras.push(`${f.atores.reduce((s, a) => s + a.clips, 0)} animações com tempo exato`);
  if (f.efeitos) extras.push(`${f.efeitos} efeitos`);
  partes.push(`<div class="cartao"><p class="dica">${extras.join(' · ') || 'Ficha gerada.'}. Os arquivos para o Godot ficam em <code>exportado/${esc(pid)}</code> no Termux.</p>
    <button class="texto" id="btnRefazerFicha">Gerar de novo</button></div>`);
  partes.push(progresso);
  box.innerHTML = partes.join('');
  $('#btnRefazerFicha').onclick = () => { if (confirm('Gerar a ficha de novo?')) gerarFicha(pid, true); };
  if (estado.trabalhando) acompanharTrabalho();
  if (f.ninja) carregarDadosNinja(pid, f.ninja); else $('#fichaDados').innerHTML = '';
  if (f.catalogo) carregarSons(pid, f.catalogo);
}

function tabelaCampos(obj) {
  const linhas = Object.entries(obj).filter(([, v]) => escalar(v) && v !== '');
  if (!linhas.length) return '';
  return '<table class="campos">' + linhas.map(([k, v]) => `<tr><th>${esc(rotuloCampo(k))}</th><td>${esc(fmtValor(v))}</td></tr>`).join('') + '</table>';
}

function tabelaGolpes(golpes) {
  if (!golpes || !golpes.length) return '';
  const chaves = [];
  const prioridade = Object.keys(ROTULOS);
  for (const g of golpes) for (const k of Object.keys(g)) if (escalar(g[k]) && !chaves.includes(k)) chaves.push(k);
  chaves.sort((a, b) => (prioridade.indexOf(a) + 1 || 99) - (prioridade.indexOf(b) + 1 || 99));
  const cab = '<tr><th>#</th>' + chaves.map((k) => `<th>${esc(ROTULOS[k] || k)}</th>`).join('') + '</tr>';
  const corpo = golpes.map((g, i) => `<tr><td>${i + 1}</td>` + chaves.map((k) => `<td>${g[k] === undefined ? '' : esc(fmtValor(g[k]))}</td>`).join('') + '</tr>').join('');
  return `<div class="rolagem"><table class="golpes">${cab}${corpo}</table></div>`;
}

async function carregarDadosNinja(pid, arq) {
  const box = $('#fichaDados');
  let d;
  try { d = await json(expUrl(pid, arq)); } catch (e) { box.innerHTML = '<p class="dica">Não consegui ler os dados.</p>'; return; }
  if (pid !== estado.atual) return;
  const ficha = (d.ficha || [])[0] || {};
  const partes = [];
  if (ficha.name) partes.push(`<p class="nome-ninja">${esc(ficha.name)}</p>`);
  if (Object.keys(ficha).length) partes.push(`<details class="cartao"><summary>Atributos do ninja</summary>${tabelaCampos(ficha)}</details>`);
  const habs = d.habilidades || [];
  partes.push(`<h3>Habilidades (${habs.length})</h3>`);
  if (!habs.length) partes.push('<p class="dica">Nenhuma habilidade encontrada nas tabelas.</p>');
  for (const h of habs) {
    const titulo = h.name || `Habilidade ${h._chave}`;
    const golpes = h.golpes || [];
    const resumo = [h.cd !== undefined ? `recarga ${fmtValor(h.cd)}` : '', golpes.length ? `${golpes.length} golpe(s)` : '', `ID ${h._chave}`].filter(Boolean).join(' · ');
    const descr = [h.des, h.des2].filter((x) => x && typeof x === 'string').map((x) => `<p>${esc(x)}</p>`).join('');
    const outros = Object.fromEntries(Object.entries(h).filter(([k]) => !['name', 'des', 'des2', 'golpes', '_chave'].includes(k)));
    partes.push(`<details class="habilidade"><summary><b>${esc(titulo)}</b><small>${esc(resumo)}</small></summary>
      ${descr}${tabelaGolpes(golpes)}
      <details class="mais"><summary>Todos os campos</summary>${tabelaCampos(outros)}</details></details>`);
  }
  partes.push('<p class="dica">Os números são os valores das tabelas do jogo, sem conversão. Quadros de acerto e hitboxes ainda não estão disponíveis (ficam num arquivo cifrado).</p>');
  box.innerHTML = partes.join('');
}

async function carregarSons(pid, arq) {
  const box = $('#fichaSons');
  let c;
  try { c = await json(expUrl(pid, arq)); } catch (e) { return; }
  if (pid !== estado.atual) return;
  const sons = [];
  for (const [banco, b] of Object.entries(c.bancos || {})) {
    for (const s of b.amostras || []) if (s.arquivo) sons.push({ ...s, banco });
  }
  if (!sons.length) { box.innerHTML = ''; return; }
  box.innerHTML = `<h3>Sons (${sons.length})</h3>
    <input id="buscaSons" type="search" placeholder="Filtrar sons (ex.: atk, skill, VO)…" autocomplete="off">
    <ul id="listaSons" class="sons"></ul>`;
  const desenhar = () => {
    const termo = $('#buscaSons').value.trim().toLowerCase();
    const lista = sons.filter((s) => !termo || s.nome.toLowerCase().includes(termo));
    const ul = $('#listaSons');
    ul.innerHTML = '';
    for (const s of lista.slice(0, 25)) {
      const li = document.createElement('li');
      li.innerHTML = `<button class="icone som" aria-label="Tocar">▶</button><span><b></b><small></small></span><a class="icone" download aria-label="Baixar">⬇</a>`;
      li.querySelector('b').textContent = s.nome;
      li.querySelector('small').textContent = `${s.duracao_s ?? '?'} s · ${s.banco}`;
      const src = expUrl(pid, s.arquivo);
      li.querySelector('a').href = src;
      li.querySelector('a').download = s.arquivo.split('/').pop();
      const btn = li.querySelector('button');
      btn.onclick = () => {
        const tocandoEste = btn.classList.contains('tocando');
        pararSom();
        if (tocandoEste) return;
        estado.som = new Audio(src);
        btn.classList.add('tocando');
        estado.som.onended = () => btn.classList.remove('tocando');
        estado.som.play().catch(() => { btn.classList.remove('tocando'); aviso('Não consegui tocar este som.'); });
      };
      ul.appendChild(li);
    }
    if (lista.length > 25) ul.insertAdjacentHTML('beforeend', `<li class="dica">Mostrando 25 de ${lista.length}. Use o filtro.</li>`);
  };
  $('#buscaSons').oninput = desenhar;
  desenhar();
}

// ------------------------------------------------------------ nomes
let salvarTimer = 0;
function salvarNome() {
  const pid = estado.atual, nome = $('#nomeEdit').value.trim();
  estado.nomes[pid] = nome;
  $('#titulo').textContent = rotulo(pid);
  clearTimeout(salvarTimer);
  salvarTimer = setTimeout(() => { post('nome', { id: pid, nome }).catch(() => aviso('Nome não salvo: sem conexão.')); }, 500);
}

// ------------------------------------------------------------ navegação
function rotear() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (!$('#visor').hidden) fecharVisor();
  $('#navegador').hidden = true;
  if (h.startsWith('p/')) abrirPersonagem(h.slice(2));
  else if (h === 'extrair') { mostrar('telaExtrair', 'Extrair', 'extrair'); desenharFontes(); }
  else if (h === 'personagens') { mostrar('telaLista', 'Personagens', 'personagens'); desenharLista(); }
  else if (h === 'outros') abrirOutros();
  else if (h === 'ajuda') { mostrar('telaAjuda', 'Ajuda', 'ajuda'); $('#cfgServidor').value = SERVIDOR || location.origin + '/'; }
  else { mostrar('telaInicio', 'Shinobi Hub', 'inicio'); atualizarStatus(); }
}
window.addEventListener('hashchange', rotear);
window.addEventListener('popstate', () => { if (!$('#visor').hidden) fecharVisor(); });
window.addEventListener('resize', () => { if (!$('#abaAnim').hidden && !$('#telaPersonagem').hidden) redimensionar(); });

// ------------------------------------------------------------ ligações
$('#voltar').onclick = () => { location.hash = '#personagens'; };
$('#btnReconectar').onclick = async () => { await atualizarStatus(); if (estado.online) { aviso('Conectado!'); carregarBiblioteca(); } else aviso('Ainda sem conexão.'); };
$('#endServidor').textContent = SERVIDOR || location.origin + '/';
$('#busca').oninput = desenharLista;
$('#ordem').onchange = desenharLista;
$('#soAnimados').onchange = desenharLista;
$('#buscaOutros').oninput = desenharOutros;
$('#nomeEdit').oninput = salvarNome;
$('#btnExtrair').onclick = comecarExtracao;
$('#btnParar').onclick = async () => { if (confirm('Parar a extração? O que já foi feito fica salvo.')) { try { await post('extrair/parar'); } catch (e) { aviso(e.message); } } };
$('#btnAddFonte').onclick = () => abrirNavegador();
$('#btnAddJogo').onclick = adicionarPastaJogo;
$('#btnTestarPonte').onclick = testarPonte;
$('#btnInventario').onclick = prepararInventario;
$('#btnPararTrab').onclick = async () => { if (confirm('Parar? O que já foi feito fica salvo e continua na próxima vez.')) { try { await post('trabalho/parar'); } catch (e) { aviso(e.message); } } };
$('#navFechar').onclick = () => { $('#navegador').hidden = true; };
$('#navUsar').onclick = () => adicionarFonte(navAtual);
document.querySelectorAll('[data-ir]').forEach((b) => { b.onclick = () => navegarPara(b.dataset.ir); });
$('#btnSalvarServidor').onclick = () => {
  const v = $('#cfgServidor').value.trim();
  if (LOCAL) { aviso('Aberto pelo próprio hub: o endereço já é este.'); return; }
  if (v) localStorage.setItem('servidor', v.endsWith('/') ? v : v + '/'); else localStorage.removeItem('servidor');
  location.reload();
};
document.querySelectorAll('.abas button').forEach((b) => { b.onclick = () => trocarAba(b.dataset.aba); });
$('#listaAnim').onchange = (e) => carregarAnim(+e.target.value);
$('#btnPlay').onclick = () => (estado.tocando ? pausar() : tocar());
$('#btnAnt').onclick = () => { pausar(); irPara(estado.quadro - 1); };
$('#btnProx').onclick = () => { pausar(); irPara(estado.quadro + 1); };
$('#btnLoop').onclick = () => { estado.loop = !estado.loop; $('#btnLoop').classList.toggle('ligado', estado.loop); };
$('#barraQuadro').oninput = (e) => { pausar(); irPara(+e.target.value); };
$('#vel').oninput = (e) => { estado.vel = VELOCIDADES[+e.target.value]; $('#velTxt').textContent = estado.vel + 'x'; };
$('#zMais').onclick = () => mudarZoom(1.25);
$('#zMenos').onclick = () => mudarZoom(1 / 1.25);
$('#zAjustar').onclick = () => { ajustarZoom(); desenhar(); };
document.querySelectorAll('button.fundo').forEach((b) => {
  b.onclick = () => {
    const p = $('#palco');
    p.classList.remove('xadrez', 'preto', 'branco', 'verde');
    p.classList.add(b.dataset.f);
  };
});
$('#chkOrigem').onchange = (e) => { estado.origem = e.target.checked; desenhar(); };
$('#chkSuave').onchange = (e) => { estado.suave = e.target.checked; desenhar(); };
$('#visorFechar').onclick = () => history.back();
$('#vMais').onclick = () => visorZoomEm(1.25);
$('#vMenos').onclick = () => visorZoomEm(1 / 1.25);
$('#vAjustar').onclick = visorAjustar;
$('#v1x').onclick = () => { visor.z = 1; visorCentrar(); };
document.addEventListener('keydown', (e) => {
  if ($('#telaPersonagem').hidden || e.target.tagName === 'INPUT') return;
  if (e.key === ' ') { e.preventDefault(); if (estado.tocando) pausar(); else tocar(); }
  if (e.key === 'ArrowLeft') { pausar(); irPara(estado.quadro - 1); }
  if (e.key === 'ArrowRight') { pausar(); irPara(estado.quadro + 1); }
});

// verifica a conexão de tempos em tempos
setInterval(() => { if (!document.hidden) atualizarStatus(); }, 8000);

if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
(async () => {
  await atualizarStatus();
  if (estado.online) await carregarBiblioteca();
  rotear();
})();
