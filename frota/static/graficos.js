/* Gráficos do CMSeg Frota — SVG puro, sem bibliotecas externas (funciona sem internet). */
const Graficos = (() => {
  const NS = 'http://www.w3.org/2000/svg';
  const GRADE = '#e7e7e7', EIXO = '#c2c2c2', TXT2 = '#666666', TXT1 = '#191919', GAP = 2;

  const brl = v => (v || 0).toLocaleString('pt-BR', {style: 'currency', currency: 'BRL'});
  const compacto = v => {
    const a = Math.abs(v);
    if (a >= 1e6) return 'R$ ' + (v / 1e6).toLocaleString('pt-BR', {maximumFractionDigits: 1}) + ' mi';
    if (a >= 1e4) return 'R$ ' + (v / 1e3).toLocaleString('pt-BR', {maximumFractionDigits: 0}) + ' mil';
    if (a >= 1e3) return 'R$ ' + (v / 1e3).toLocaleString('pt-BR', {maximumFractionDigits: 1}) + ' mil';
    return 'R$ ' + Math.round(v).toLocaleString('pt-BR');
  };

  function el(tag, attrs, pai, texto) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (texto != null) e.textContent = texto;   // textos sempre via textContent
    if (pai) pai.appendChild(e);
    return e;
  }

  function escala(max) {
    if (!(max > 0)) return {topo: 1, passo: 1};
    const bruto = max / 4, mag = Math.pow(10, Math.floor(Math.log10(bruto)));
    const passo = [1, 2, 2.5, 5, 10].find(m => m * mag >= bruto) * mag;
    return {topo: Math.ceil(max / passo) * passo, passo};
  }

  // Retângulo com cantos arredondados (4px) só na ponta dos dados
  function barra(x, y, w, h, ponta, pai, cor) {
    const r = Math.min(4, w / 2, h / 2);
    let d;
    if (!ponta) d = `M${x},${y}h${w}v${h}h${-w}z`;
    else if (ponta === 'cima') d = `M${x},${y + h}V${y + r}q0,-${r} ${r},-${r}h${w - 2 * r}q${r},0 ${r},${r}V${y + h}z`;
    else d = `M${x},${y}h${w - r}q${r},0 ${r},${r}v${h - 2 * r}q0,${r} -${r},${r}h${-(w - r)}z`; // direita
    return el('path', {d, fill: cor}, pai);
  }

  // ---------- Dica (tooltip) ----------
  let dica;
  function mostrarDica(ev, titulo, linhas, rodape) {
    if (!dica) { dica = document.createElement('div'); dica.className = 'gr-dica'; document.body.appendChild(dica); }
    dica.replaceChildren();
    const t = document.createElement('div'); t.className = 'gr-dica-tit'; t.textContent = titulo; dica.appendChild(t);
    for (const l of linhas) {
      const row = document.createElement('div'); row.className = 'gr-dica-lin';
      if (l.cor) { const k = document.createElement('span'); k.className = 'gr-chave'; k.style.background = l.cor; row.appendChild(k); }
      const v = document.createElement('b'); v.textContent = l.valor; row.appendChild(v);
      if (l.nome) { const n = document.createElement('span'); n.textContent = l.nome; row.appendChild(n); }
      dica.appendChild(row);
    }
    if (rodape) { const r = document.createElement('div'); r.className = 'gr-dica-rod'; r.textContent = rodape; dica.appendChild(r); }
    dica.style.display = 'block';
    const bw = dica.offsetWidth, bh = dica.offsetHeight;
    let x = ev.clientX + 14, y = ev.clientY + 14;
    if (x + bw > innerWidth - 8) x = ev.clientX - bw - 14;
    if (y + bh > innerHeight - 8) y = ev.clientY - bh - 14;
    dica.style.left = Math.max(8, x) + 'px'; dica.style.top = Math.max(8, y) + 'px';
  }
  function esconderDica() { if (dica) dica.style.display = 'none'; }

  function svgBase(cont, h) {
    cont.replaceChildren();
    const w = Math.max(cont.clientWidth, 260);
    const svg = el('svg', {width: w, height: h, viewBox: `0 0 ${w} ${h}`, class: 'gr-svg'}, cont);
    svg.addEventListener('pointerleave', esconderDica);
    return {svg, w};
  }

  function vazio(cont, msg) {
    cont.replaceChildren();
    const d = document.createElement('div'); d.className = 'gr-vazio'; d.textContent = msg || 'Sem dados no período.';
    cont.appendChild(d);
  }

  // ---------- Colunas empilhadas (ex.: gastos por mês) ----------
  function colunas(cont, o) {
    const n = o.categorias.length;
    const totais = o.dados.map(c => c.reduce((s, v) => s + (v || 0), 0));
    if (!totais.some(t => t > 0)) return vazio(cont, o.vazio);
    const fmt = o.formato || brl, fmtCurto = o.formatoCurto || o.formato || compacto;
    const H = 300, m = {t: 24, r: 8, b: 30, l: 70};
    const {svg, w} = svgBase(cont, H);
    const pw = w - m.l - m.r, ph = H - m.t - m.b;
    const {topo, passo} = escala(Math.max(...totais));
    const y = v => m.t + ph - (v / topo) * ph;
    for (let v = 0; v <= topo + 1e-9; v += passo) {
      el('line', {x1: m.l, x2: w - m.r, y1: y(v), y2: y(v), style: v === 0 ? 'stroke:var(--gr-eixo)' : 'stroke:var(--gr-grade)', 'stroke-width': 1}, svg);
      el('text', {x: m.l - 8, y: y(v) + 4, 'text-anchor': 'end', class: 'gr-eixo'}, svg, fmtCurto(v));
    }
    const banda = pw / n, bw = Math.min(24, banda * 0.6);
    const cols = [];
    o.categorias.forEach((cat, i) => {
      const cx = m.l + banda * i + banda / 2;
      const g = el('g', {class: 'gr-col'}, svg);
      let acc = 0, desenhados = 0;
      const ultimo = o.dados[i].reduce((u, v, k) => v > 0 ? k : u, -1);
      o.dados[i].forEach((v, k) => {
        if (!(v > 0)) return;
        const base = y(acc) - (desenhados ? GAP : 0), topoPx = y(acc + v);
        acc += v;
        if (base - topoPx > 0.5) { barra(cx - bw / 2, topoPx, bw, base - topoPx, k === ultimo ? 'cima' : null, g, o.series[k].cor); desenhados++; }
      });
      const passoRot = Math.ceil(n / Math.max(1, Math.floor(pw / 56)));
      if (i % passoRot === 0 || i === n - 1)
        el('text', {x: cx, y: H - m.b + 18, 'text-anchor': 'middle', class: 'gr-eixo'}, svg, cat);
      if (totais[i] > 0 && banda >= 54)
        el('text', {x: cx, y: y(totais[i]) - 7, 'text-anchor': 'middle', class: 'gr-valor'}, svg, fmtCurto(totais[i]));
      const alvo = el('rect', {x: m.l + banda * i, y: m.t, width: banda, height: ph, fill: 'transparent', tabindex: 0,
        'aria-label': `${cat}: ${fmt(totais[i])}`}, svg);
      const mostrar = ev => {
        cols.forEach((c, j) => c.style.opacity = j === i ? 1 : 0.45);
        const lin = o.series.map((s, k) => ({cor: s.cor, nome: s.nome, valor: fmt(o.dados[i][k])}));
        mostrarDica(ev, cat, lin, o.series.length > 1 ? 'Total: ' + fmt(totais[i]) : '');
      };
      alvo.addEventListener('pointermove', mostrar);
      alvo.addEventListener('focus', () => { const r = alvo.getBoundingClientRect(); mostrar({clientX: r.left + r.width / 2, clientY: r.top + 20}); });
      alvo.addEventListener('pointerleave', () => { cols.forEach(c => c.style.opacity = 1); esconderDica(); });
      alvo.addEventListener('blur', () => { cols.forEach(c => c.style.opacity = 1); esconderDica(); });
      cols.push(g);
    });
  }

  // ---------- Barras horizontais (empilhadas ou simples) ----------
  function barras(cont, o) {
    const linhas = o.linhas;   // [{nome, valores:[...]}]
    if (!linhas.length) return vazio(cont, o.vazio);
    const fmt = o.formato || brl, fmtCurto = o.formatoCurto || o.formato || compacto;
    const alt = 34, m = {t: 4, r: 96, b: 4, l: Math.min(160, Math.max(84, ...linhas.map(l => l.nome.length * 8.6 + 14)))};
    const H = m.t + m.b + alt * linhas.length;
    const {svg, w} = svgBase(cont, H);
    const pw = w - m.l - m.r;
    const totais = linhas.map(l => l.valores.reduce((s, v) => s + (v || 0), 0));
    const max = Math.max(...totais) || 1;
    const x = v => (v / max) * pw;
    el('line', {x1: m.l, x2: m.l, y1: m.t, y2: H - m.b, style: 'stroke:var(--gr-eixo)', 'stroke-width': 1}, svg);
    const grupos = [];
    linhas.forEach((l, i) => {
      const cy = m.t + alt * i + alt / 2, bh = 20;
      const g = el('g', {}, svg);
      const nome = l.nome.length > 22 ? l.nome.slice(0, 21) + '…' : l.nome;
      el('text', {x: m.l - 8, y: cy + 4, 'text-anchor': 'end', class: 'gr-rot'}, svg, nome);
      let acc = 0, desenhados = 0;
      const ultimo = l.valores.reduce((u, v, k) => v > 0 ? k : u, -1);
      l.valores.forEach((v, k) => {
        if (!(v > 0)) return;
        const x0 = m.l + x(acc) + (desenhados ? GAP : 0), x1 = m.l + x(acc + v);
        acc += v;
        if (x1 - x0 > 0.5) { barra(x0, cy - bh / 2, x1 - x0, bh, k === ultimo ? 'dir' : null, g, o.series[k].cor); desenhados++; }
      });
      el('text', {x: m.l + x(totais[i]) + 6, y: cy + 4, class: 'gr-valor'}, svg, fmtCurto(totais[i]));
      const alvo = el('rect', {x: 0, y: m.t + alt * i, width: w, height: alt, fill: 'transparent', tabindex: 0,
        'aria-label': `${l.nome}: ${fmt(totais[i])}`}, svg);
      const mostrar = ev => {
        grupos.forEach((gg, j) => gg.style.opacity = j === i ? 1 : 0.45);
        const lin = o.series.length > 1 ? o.series.map((s, k) => ({cor: s.cor, nome: s.nome, valor: fmt(l.valores[k])}))
                                         : [{cor: o.series[0].cor, nome: o.series[0].nome, valor: fmt(totais[i])}];
        mostrarDica(ev, l.nome, lin, o.series.length > 1 ? 'Total: ' + fmt(totais[i]) : (l.extra || ''));
      };
      alvo.addEventListener('pointermove', mostrar);
      alvo.addEventListener('focus', () => { const r = alvo.getBoundingClientRect(); mostrar({clientX: r.left + m.l + 40, clientY: r.top}); });
      alvo.addEventListener('pointerleave', () => { grupos.forEach(gg => gg.style.opacity = 1); esconderDica(); });
      alvo.addEventListener('blur', () => { grupos.forEach(gg => gg.style.opacity = 1); esconderDica(); });
      grupos.push(g);
    });
  }

  // ---------- Linha (ex.: preço médio do litro por mês) ----------
  function linha(cont, o) {
    const vals = o.valores;
    const validos = vals.filter(v => v != null);
    if (!validos.length) return vazio(cont, o.vazio);
    const fmt = o.formato || brl;
    const H = 240, m = {t: 18, r: 64, b: 30, l: 70};
    const {svg, w} = svgBase(cont, H);
    const pw = w - m.l - m.r, ph = H - m.t - m.b, n = vals.length;
    let lo = Math.min(...validos), hi = Math.max(...validos);
    const folga = (hi - lo) * 0.15 || hi * 0.05 || 1;
    lo = Math.max(0, lo - folga); hi = hi + folga;
    const y = v => m.t + ph - ((v - lo) / (hi - lo)) * ph;
    const x = i => n === 1 ? m.l + pw / 2 : m.l + (pw * i) / (n - 1);
    for (let k = 0; k <= 4; k++) {
      const v = lo + ((hi - lo) * k) / 4;
      el('line', {x1: m.l, x2: w - m.r, y1: y(v), y2: y(v), style: k === 0 ? 'stroke:var(--gr-eixo)' : 'stroke:var(--gr-grade)', 'stroke-width': 1}, svg);
      el('text', {x: m.l - 8, y: y(v) + 4, 'text-anchor': 'end', class: 'gr-eixo'}, svg, fmt(v));
    }
    const passoRot = Math.ceil(n / Math.max(1, Math.floor(pw / 56)));
    o.categorias.forEach((c, i) => {
      if (i % passoRot === 0 || i === n - 1) el('text', {x: x(i), y: H - m.b + 18, 'text-anchor': 'middle', class: 'gr-eixo'}, svg, c);
    });
    let d = '', caneta = false;
    vals.forEach((v, i) => { if (v == null) { caneta = false; return; } d += (caneta ? 'L' : 'M') + x(i) + ',' + y(v); caneta = true; });
    el('path', {d, fill: 'none', stroke: o.cor, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round'}, svg);
    vals.forEach((v, i) => { if (v != null && (n <= 12 || i === n - 1)) el('circle', {cx: x(i), cy: y(v), r: 4, fill: o.cor, style: 'stroke:var(--card)', 'stroke-width': 2}, svg); });
    const iu = vals.map((v, i) => v != null ? i : -1).filter(i => i >= 0).pop();
    el('text', {x: x(iu) + 8, y: y(vals[iu]) + 4, class: 'gr-valor'}, svg, fmt(vals[iu]));
    const mira = el('line', {y1: m.t, y2: m.t + ph, style: 'stroke:var(--gr-eixo)', 'stroke-width': 1, visibility: 'hidden'}, svg);
    const ponto = el('circle', {r: 5, fill: o.cor, style: 'stroke:var(--card)', 'stroke-width': 2, visibility: 'hidden'}, svg);
    const alvo = el('rect', {x: m.l - 10, y: m.t, width: pw + 20, height: ph, fill: 'transparent'}, svg);
    alvo.addEventListener('pointermove', ev => {
      const r = svg.getBoundingClientRect();
      const i = Math.max(0, Math.min(n - 1, Math.round(((ev.clientX - r.left - m.l) / pw) * (n - 1))));
      mira.setAttribute('x1', x(i)); mira.setAttribute('x2', x(i)); mira.setAttribute('visibility', 'visible');
      if (vals[i] != null) { ponto.setAttribute('cx', x(i)); ponto.setAttribute('cy', y(vals[i])); ponto.setAttribute('visibility', 'visible'); }
      else ponto.setAttribute('visibility', 'hidden');
      mostrarDica(ev, o.categorias[i], [{cor: o.cor, nome: o.nome, valor: vals[i] != null ? fmt(vals[i]) : 'sem abastecimento'}]);
    });
    alvo.addEventListener('pointerleave', () => { mira.setAttribute('visibility', 'hidden'); ponto.setAttribute('visibility', 'hidden'); esconderDica(); });
  }

  // Redesenha ao mudar o tamanho da janela
  const registro = [];
  function desenhar(fn, cont, o) { registro.push([fn, cont, o]); fn(cont, o); }
  let tm;
  addEventListener('resize', () => { clearTimeout(tm); tm = setTimeout(() => registro.forEach(([f, c, o]) => f(c, o)), 150); });

  return {
    colunas: (c, o) => desenhar(colunas, c, o),
    barras: (c, o) => desenhar(barras, c, o),
    linha: (c, o) => desenhar(linha, c, o),
    brl, compacto,
  };
})();
