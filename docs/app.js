'use strict';
// Sprite Player – mostra o que o extrator salvou em /dados (= /sdcard/Download/sprites)
// Aberto pelo naruto-player (localhost) os dados vem do mesmo endereco.
// Aberto pelo GitHub Pages, busca no naruto-player rodando no celular.
const LOCAL = ['localhost', '127.0.0.1'].includes(location.hostname);
const SERVIDOR = LOCAL ? '' : (localStorage.getItem('servidor') || 'http://localhost:8765/');
const DADOS = SERVIDOR + 'dados/';
const $ = (s) => document.querySelector(s);
const VELOCIDADES = [0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4];

const estado = {
  personagens: [], nomes: {}, atual: null, meta: null,
  anim: null, imgs: [], quadro: 0, tocando: false, loop: true,
  vel: 1, zoom: 1, ajustado: true, fundo: 'xadrez', origem: false, suave: false,
  ultimo: 0, acumulado: 0, carregando: 0,
};

// ------------------------------------------------------------ utilidades
const url = (pid, arq) => `${DADOS}personagens/${encodeURIComponent(pid)}/${arq.split('/').map(encodeURIComponent).join('/')}`;
const nomeDe = (pid) => (estado.nomes[pid] || '').trim();
const rotulo = (pid) => nomeDe(pid) || `Personagem ${pid}`;
const bonito = (n) => n.replace(/_/g, ' ');

async function json(caminho) {
  const r = await fetch(caminho, { cache: 'no-cache' });
  if (!r.ok) throw new Error(`${caminho}: ${r.status}`);
  return r.json();
}

function mostrar(tela) {
  for (const t of ['telaLista', 'telaPersonagem', 'telaOutros']) $('#' + t).hidden = t !== tela;
  $('#voltar').hidden = tela === 'telaLista';
  $('#btnOutros').hidden = tela !== 'telaLista';
  if (tela !== 'telaPersonagem') pausar();
  window.scrollTo(0, 0);
}

// ------------------------------------------------------------ lista
async function iniciar() {
  try {
    const bib = await json(DADOS + 'biblioteca.json');
    estado.personagens = bib.personagens;
    $('#contagem').dataset.gerado = bib.gerado || '';
  } catch (e) {
    $('#grade').innerHTML = LOCAL
      ? '<p class="dica">Não achei <b>biblioteca.json</b>. Rode <b>naruto-extrair</b> primeiro.</p>'
      : `<div class="dica"><p><b>Não consegui falar com o seu celular.</b></p>
         <p>1. Abra o Termux e rode <b>naruto-player</b> (deixe aberto).<br>
         2. Se o Chrome perguntar sobre acesso a dispositivos da rede local, toque em <b>Permitir</b>.<br>
         3. Toque em <b>Tentar de novo</b>.</p>
         <p><button class="texto" onclick="location.reload()">Tentar de novo</button></p>
         <p>Endereço usado: ${SERVIDOR}</p></div>`;
    return;
  }
  try { estado.nomes = await json(DADOS + 'nomes.json'); } catch (e) { estado.nomes = {}; }
  desenharLista();
  rotear();
}

function desenharLista() {
  const termo = $('#busca').value.trim().toLowerCase();
  const ordem = $('#ordem').value;
  let lista = estado.personagens.filter((p) =>
    !termo || p.id.toLowerCase().includes(termo) || nomeDe(p.id).toLowerCase().includes(termo));
  lista.sort((a, b) => {
    if (ordem === 'nome') return rotulo(a.id).localeCompare(rotulo(b.id), 'pt');
    if (ordem === 'anim') return b.animacoes - a.animacoes;
    return a.id.localeCompare(b.id, 'pt', { numeric: true });
  });
  $('#contagem').textContent = `${lista.length} de ${estado.personagens.length} personagens`;
  const grade = $('#grade');
  grade.innerHTML = '';
  const frag = document.createDocumentFragment();
  for (const p of lista) {
    const c = document.createElement('div');
    c.className = 'card';
    c.innerHTML = `<div class="mini">${p.capa ? `<img loading="lazy" alt="">` : '—'}</div>
      <div class="rot"><b></b><span>${p.animacoes} anim · ${p.imagens} img</span></div>`;
    if (p.capa) c.querySelector('img').src = url(p.id, p.capa);
    c.querySelector('b').textContent = rotulo(p.id);
    c.onclick = () => { location.hash = '#p/' + encodeURIComponent(p.id); };
    frag.appendChild(c);
  }
  grade.appendChild(frag);
}

// ------------------------------------------------------------ personagem
async function abrirPersonagem(pid) {
  mostrar('telaPersonagem');
  estado.atual = pid;
  $('#titulo').textContent = rotulo(pid);
  $('#pid').textContent = 'ID: ' + pid;
  $('#nomeEdit').value = nomeDe(pid);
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
  if (m.animacoes.length) {
    trocarAba('anim');
    const idle = m.animacoes.findIndex((a) => /^idle/i.test(a.nome));
    sel.value = Math.max(0, idle);
    carregarAnim(+sel.value);
  } else {
    trocarAba('imgs');
  }
  $('.abas [data-aba=anim]').disabled = !m.animacoes.length;
}

function trocarAba(aba) {
  document.querySelectorAll('.abas button').forEach((b) => b.classList.toggle('ativa', b.dataset.aba === aba));
  $('#abaAnim').hidden = aba !== 'anim';
  $('#abaImgs').hidden = aba !== 'imgs';
  if (aba === 'anim') redimensionar(); else pausar();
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
function fecharVisor() { $('#visor').hidden = true; $('#visorImg').src = ''; }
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
      if (t - ultimoToque < 300) { visor.z < 1.5 ? visorZoomEm(2.5 / visor.z, ini.cx, ini.cy) : visorAjustar(); }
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
  mostrar('telaOutros');
  $('#titulo').textContent = 'Outras imagens';
  if (!outros) {
    try { outros = (await json(DADOS + 'outros.json')).pastas; } catch (e) { outros = []; }
  }
  desenharOutros();
}
function desenharOutros() {
  const termo = $('#buscaOutros').value.trim().toLowerCase();
  const box = $('#listaOutros');
  box.innerHTML = '';
  const lista = outros.filter((p) => !termo || p.pasta.toLowerCase().includes(termo));
  if (!outros.length) {
    box.innerHTML = '<p class="dica">Nenhuma. Para extrair menus, efeitos etc. rode <b>naruto-extrair --tudo</b> (ocupa bastante espaço).</p>';
    return;
  }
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
}

// ------------------------------------------------------------ nomes
let salvarTimer = 0;
async function salvarNome() {
  const pid = estado.atual, nome = $('#nomeEdit').value.trim();
  estado.nomes[pid] = nome;
  $('#titulo').textContent = rotulo(pid);
  clearTimeout(salvarTimer);
  salvarTimer = setTimeout(async () => {
    try {
      await fetch(SERVIDOR + 'api/nome', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: pid, nome }) });
    } catch (e) { /* offline: fica só nesta sessão */ }
  }, 400);
}

// ------------------------------------------------------------ navegação
function rotear() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (!$('#visor').hidden) fecharVisor();
  if (h.startsWith('p/')) abrirPersonagem(h.slice(2));
  else if (h === 'outros') abrirOutros();
  else { mostrar('telaLista'); $('#titulo').textContent = 'Personagens'; desenharLista(); }
}
window.addEventListener('hashchange', rotear);
window.addEventListener('popstate', () => { if (!$('#visor').hidden) fecharVisor(); });
window.addEventListener('resize', () => { if (!$('#abaAnim').hidden) redimensionar(); });

// ------------------------------------------------------------ ligações
$('#voltar').onclick = () => { location.hash = ''; };
$('#btnOutros').onclick = () => { location.hash = '#outros'; };
$('#busca').oninput = desenharLista;
$('#ordem').onchange = desenharLista;
$('#buscaOutros').oninput = desenharOutros;
$('#nomeEdit').oninput = salvarNome;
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
  if (e.key === ' ') { e.preventDefault(); estado.tocando ? pausar() : tocar(); }
  if (e.key === 'ArrowLeft') { pausar(); irPara(estado.quadro - 1); }
  if (e.key === 'ArrowRight') { pausar(); irPara(estado.quadro + 1); }
});

if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
iniciar();
