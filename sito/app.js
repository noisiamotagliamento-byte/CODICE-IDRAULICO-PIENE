// Pagina "Piene del Tagliamento" – © Noi Siamo Tagliamento, tutti i diritti riservati
import {
  WebGLRenderer, Scene, PerspectiveCamera, ColorManagement, LinearSRGBColorSpace, BufferGeometry, BufferAttribute,
  DynamicDrawUsage, Mesh, MeshBasicMaterial, DoubleSide, LineBasicMaterial, LineDashedMaterial, Line, Vector3,
  SphereGeometry, OrbitControls, LineSegments2, LineSegmentsGeometry, LineMaterial
} from './lib/three.js';

const $ = id => document.getElementById(id);
const COLORI = ['#d89360', '#5fb38d', '#b8e0f2', '#e7e1d4', '#aeb9d3', '#8fa3d0'];
const RADAR = [[1, 0, '#00bfff'], [3, .2, '#0055ff'], [8, .4, '#00cc00'], [30, .6, '#ffee00'], [60, .8, '#ee0000'], [80, .9, '#8b0000'], [100, 1, '#9c00a3']]
  .map(([mm, , c]) => [mm, ...[1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16) / 255)]);
const PIOGGIA_ALFA = .35, PASSO_CURSORE = 900;            // il cursore si muove di 15 minuti
const RILIEVO = 2.1, PARETE = 2.5;                        // esagerazione verticale; parete massima rispetto al monte più alto
const numero = new Intl.NumberFormat('it-IT', {maximumFractionDigits: 0});
const decimale = new Intl.NumberFormat('it-IT', {minimumFractionDigits: 1, maximumFractionDigits: 1});
const data = o => new Intl.DateTimeFormat('it-IT', {timeZone: 'Europe/Rome', ...o});
const fOra = data({hour: '2-digit', minute: '2-digit'}), fGiorno = data({weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
const fBreve = data({weekday: 'short', day: 'numeric', month: 'short'});

let geo, dati, t = 0, scelta = null, inMoto = false, eventi = [], attiva = '';

// ---------- lettura ----------
async function leggi(url, fresco) {
  const r = await fetch(url, {cache: fresco ? 'no-cache' : 'default'});
  if (!r.ok) throw new Error(url + ': ' + r.status);
  return r.json();
}
function binario(b64, Tipo) {
  const s = atob(b64), u = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
  return new Tipo(u.buffer);
}
// valore di una serie all'istante t (passi frazionari); null se manca il dato
function valore(v, x) {
  const i = Math.min(Math.floor(x), v.length - 1), f = x - i, a = v[i];
  if (f < 1e-6) return a;
  const b = v[i + 1];
  return a == null || b == null ? null : a + (b - a) * f;
}

// ---------- misure dalla Protezione Civile ----------
// La pagina chiede un solo sensore per stazione e riusa ciò che ha già scaricato.
const API = 'https://monitor.protezionecivile.fvg.it/api/stations/';
const SENSORI = {portata: 27, livello: 24, pioggiaOraria: 85, pioggia60: 53, pluviometro: 30};
const ORA = 3600, SOGLIA_PIENA = 1000, INSIEME = 8;       // m³/s a Venzone; richieste contemporanee
const scaricati = new Map();                               // "stazione/sensore/inizio" -> Map(secondi -> valore)
const utc = s => Date.parse(s.replace(' ', 'T') + 'Z') / 1000;
const testoUtc = s => new Date(s * 1000).toISOString().slice(0, 19).replace('T', '%20');

async function misure(id, sensore, da, a) {
  const chiave = `${id}/${sensore}/${da}`, m = scaricati.get(chiave) || new Map();
  const inizio = m.size ? Math.max(da, Math.max(...m.keys()) - ORA) : da;
  const url = `${API}${id}/measures?sensor_id=${sensore}&from=${testoUtc(inizio)}&to=${testoUtc(a)}`;
  for (let prova = 0; ; prova++) try {
    const r = await fetch(url, {signal: AbortSignal.timeout(20000)});
    if (!r.ok) throw new Error(r.status);
    for (const x of (await r.json()).measures || []) if (x.value != null) m.set(utc(x.dt), +x.value);
    scaricati.set(chiave, m);
    return m;
  } catch (e) { if (prova) throw e; await new Promise(f => setTimeout(f, 1200)); }
}
async function aGruppi(lista, lavoro, avanza) {
  const esiti = Array(lista.length); let k = 0, fatti = 0;
  await Promise.all(Array.from({length: INSIEME}, async () => {
    while (k < lista.length) { const i = k++; try { esiti[i] = await lavoro(lista[i]); } catch (e) { esiti[i] = null; } avanza?.(++fatti, lista.length); }
  }));
  return esiti;
}
// Riempie i buchi fino a 3 ore; quelli più lunghi restano vuoti
function riempi(v) {
  let p = -1;
  v.forEach((x, i) => {
    if (x == null) return;
    if (p >= 0 && i - p > 1 && i - p <= 4) for (let k = p + 1; k < i; k++) v[k] = v[p] + (x - v[p]) * (k - p) / (i - p);
    p = i;
  });
  return v;
}
function medieOrarie(m, da, n, minimo) {
  const s = Array(n).fill(0), c = Array(n).fill(0);
  for (const [t, v] of m) { const i = Math.floor((t - da) / ORA); if (i >= 0 && i < n && v >= minimo) { s[i] += v; c[i]++; } }
  return riempi(s.map((x, i) => c[i] ? x / c[i] : null));
}
const validi = v => v.filter(x => x != null).length;
// La pioggia registrata all'ora T è caduta fra T-1 e T
function pioggiaOraria(m, da, n) {
  const v = Array.from({length: n}, (_, i) => { const x = m.get(da + (i + 1) * ORA); return x >= 0 && x < 250 ? x : null; });
  riempi(v);
  const u = v.findLastIndex(x => x != null);
  if (u >= 0 && u < n - 1) v[u + 1] = v[u];
  return v;
}
async function leggiPioggia(s, da, a, n) {
  for (const k of [SENSORI.pioggiaOraria, SENSORI.pioggia60]) {
    const v = pioggiaOraria(await misure(s.id, k, da, a + ORA), da, n);
    if (validi(v) >= 6) return v;
  }
  const m = await misure(s.id, SENSORI.pluviometro, da, a + ORA), o = new Map();
  for (const [t, x] of m) if (x >= 0 && x < 250) { const T = Math.ceil(t / ORA) * ORA; o.set(T, (o.get(T) || 0) + x); }
  return pioggiaOraria(o, da, n);
}
// Manning su sezione trapezia
function portataDaLivello(v, p) {
  return v.map(x => {
    if (x == null) return null;
    const h = Math.max(0, x - p.h0), A = (p.b + p.z * h) * h, P = p.b + 2 * h * Math.sqrt(1 + p.z * p.z);
    return A / p.n * (A / P) ** (2 / 3) * Math.sqrt(p.slope_s);
  });
}
async function scarica(titolo, da, a, avanza) {
  da = Math.floor(da / ORA) * ORA;
  let n = Math.floor(a / ORA) - da / ORA + 1, ultimo = 0;
  const colmi = new Map(), elenco = [...geo.portate.map(s => ({s, q: true})), ...geo.pluviometri.map(s => ({s}))];
  const esiti = await aGruppi(elenco, async ({s, q}) => {
    if (!q) return leggiPioggia(s, da, a, n);
    const m = await misure(s.id, s.stima ? SENSORI.livello : SENSORI.portata, da, Math.floor(a / ORA) * ORA + ORA - 1);
    for (const t of m.keys()) if (t > ultimo) ultimo = t;
    const v = medieOrarie(m, da, n, s.stima ? -50 : 0);
    if (validi(v) < 6) return [];
    const alto = Math.max(...m.values());                  // lettura più alta fra quelle a 15 minuti
    if (!s.stima) { colmi.set(s.id, alto * s.coeff); return v.map(x => x == null ? null : x * s.coeff); }
    const p = {...s.manning, h0: s.manning.h0 ?? Math.min(...v.filter(x => x != null)) - .1};
    colmi.set(s.id, portataDaLivello([alto], p)[0]);
    return portataDaLivello(v, p);
  }, avanza);
  const buone = (inizio, lista) => lista.map((s, i) => ({...s, v: esiti[inizio + i]})).filter(s => s.v && validi(s.v) >= 6);
  const portate = buone(0, geo.portate).map(s => ({...s, colmo: colmi.get(s.id)})), pluviometri = buone(geo.portate.length, geo.pluviometri);
  if (!portate.length) throw new Error('nessuna portata disponibile');
  n = Math.min(n, Math.floor((ultimo - da - ORA / 2) / ORA) + 1);     // niente punti oltre l'ultima misura
  [...portate, ...pluviometri].forEach(s => { s.v = s.v.slice(0, n); });

  // pioggia media sulle celle del bacino, con la stessa interpolazione della mappa
  const N = geo.n, dentro = binario(geo.nel_bacino, Uint8Array), pm = Array(n).fill(0); let celle = 0;
  const [lo0, lo1] = geo.lon, [la0, la1] = geo.lat;
  for (let i = 0; i < N * N; i++) if (dentro[i]) {
    celle++;
    const lo = lo0 + (lo1 - lo0) * (i % N) / (N - 1), la = la0 + (la1 - la0) * Math.floor(i / N) / (N - 1);
    const w = pluviometri.map(s => 1 / ((lo - s.lon) ** 2 + (la - s.lat) ** 2 + .012));
    for (let k = 0; k < n; k++) {
      let s = 0, p = 0;
      for (let j = 0; j < w.length; j++) { const x = pluviometri[j].v[k]; if (x != null) { s += w[j] * x; p += w[j]; } }
      if (p) pm[k] += s / p;
    }
  }
  return {titolo, inizio: da + ORA / 2, passo: ORA, passi: n, ultimo_dato: ultimo, pioggia_media: pm.map(x => x / (celle || 1)), portate, pluviometri};
}
// Piene più recenti dell'elenco: si cercano nella portata di Venzone
async function cercaPiene() {
  const venzone = geo.portate.find(s => !s.stima && /venzone/i.test(s.nome));
  if (!venzone) return;
  const ora = Date.now() / 1000, da = Math.floor(Math.max(ora - 90 * 86400, ...eventi.map(e => utc(e.fine))) / ORA) * ORA;
  const v = medieOrarie(await misure(venzone.id, SENSORI.portata, da, ora), da, Math.ceil((ora - da) / ORA), 0), trovate = [];
  v.forEach((x, i) => {
    if (x == null || x < SOGLIA_PIENA) return;
    const t = da + i * ORA, u = trovate.at(-1);
    if (u && t - u[1] <= 36 * ORA) u[1] = t; else trovate.push([t, t]);
  });
  const g = trovate.map(([x, y]) => ({titolo: 'Piena del ' + data({day: 'numeric', month: 'long', year: 'numeric'}).formatRange(x * 1000, y * 1000),
    inizio: testoUtc(x - 24 * ORA).replace('%20', 'T'), fine: testoUtc(Math.min(ora, y + 36 * ORA)).replace('%20', 'T')}));
  if (g.length) { eventi = [...g.reverse(), ...eventi]; menu(); }
}

// ---------- scena 3D ----------
ColorManagement.enabled = false;
const tela = $('tela'), scena = new Scene(), camera = new PerspectiveCamera(30, 1, .01, 20);
let renderer, comandi, terreno, pareti, linee, etichette = [], daDisegnare = true;
const VISTA = {bersaglio: new Vector3(-.09, 0, .02), posizione: new Vector3(-.40, 1.10, 1.17)};
let px, py, pz;                                            // lon, lat, quota -> scena

function preparaScena() {
  renderer = new WebGLRenderer({antialias: true, alpha: true});
  renderer.outputColorSpace = LinearSRGBColorSpace;
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  tela.append(renderer.domElement);
  comandi = new OrbitControls(camera, renderer.domElement);
  Object.assign(comandi, {enableDamping: true, dampingFactor: .08, enableZoom: false, minDistance: .5, maxDistance: 4, maxPolarAngle: 1.45});
  // La rotella scorre la pagina; lo zoom si fa con Ctrl o con due dita
  renderer.domElement.addEventListener('wheel', e => {
    if (!e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    const v = camera.position.clone().sub(comandi.target);
    v.setLength(Math.min(4, Math.max(.5, v.length() * Math.exp(e.deltaY * .003))));
    camera.position.copy(comandi.target).add(v); daDisegnare = true;
  }, {passive: false});
  renderer.domElement.addEventListener('touchstart', e => { comandi.enableZoom = e.touches.length > 1; }, {passive: true});
  comandi.addEventListener('change', () => { daDisegnare = true; });
  vistaIniziale();

  const n = geo.n, quota = binario(geo.quota, Int16Array), dentro = binario(geo.dentro, Uint8Array), colore = binario(geo.colore, Uint8Array);
  const [lo0, lo1] = geo.lon, [la0, la1] = geo.lat;
  let zMax = 1;
  for (let i = 0; i < quota.length; i++) if (dentro[i]) zMax = Math.max(zMax, quota[i]);
  const kz = .0195 / zMax * RILIEVO;
  px = lo => (lo - (lo0 + lo1) / 2) / (lo1 - lo0) * 1.25;
  py = la => -(la - (la0 + la1) / 2) / (la1 - la0) * 1.08;
  pz = z => z * kz;

  // rilievo
  const pos = new Float32Array(n * n * 3), indici = [];
  geo.vlon = new Float32Array(n * n); geo.vlat = new Float32Array(n * n);
  for (let r = 0, i = 0; r < n; r++) for (let c = 0; c < n; c++, i++) {
    const lo = lo0 + (lo1 - lo0) * c / (n - 1), la = la0 + (la1 - la0) * r / (n - 1);
    geo.vlon[i] = lo; geo.vlat[i] = la;
    pos.set([px(lo), pz(quota[i]), py(la)], i * 3);
    if (r && c) {
      const q = [i - n - 1, i - n, i, i - 1].filter(k => dentro[k]);
      if (q.length === 4) indici.push(q[0], q[1], q[2], q[0], q[2], q[3]);
      else if (q.length === 3) indici.push(...q);
    }
  }
  geo.usati = [...new Set(indici)];
  geo.base = Float32Array.from(colore, c => c / 255);
  const g = new BufferGeometry();
  g.setAttribute('position', new BufferAttribute(pos, 3));
  g.setAttribute('color', new BufferAttribute(geo.base.slice(), 3).setUsage(DynamicDrawUsage));
  g.setIndex(indici);
  terreno = new Mesh(g, new MeshBasicMaterial({vertexColors: true, side: DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1}));
  scena.add(terreno);

  const contorno = (punti, materiale) => {
    const l = new Line(new BufferGeometry().setFromPoints(punti.map(p => new Vector3(px(p[0]), pz(p[2]) + .001, py(p[1])))), materiale);
    l.computeLineDistances(); scena.add(l);
  };
  geo.confine.forEach(p => contorno(p, new LineBasicMaterial({color: 0xe7e1d4, transparent: true, opacity: .8})));
  geo.bacino.forEach(p => contorno(p, new LineDashedMaterial({color: 0x222222, dashSize: .008, gapSize: .005})));

  // fiumi: pareti azzurre e linea blu sul bordo superiore
  const nodi = geo.fiumi.flat(), a = [];
  let k = 0;
  for (const f of geo.fiumi) { for (let i = 0; i < f.length - 1; i++) a.push(k + i); k += f.length; }
  geo.segmenti = a; geo.nodi = nodi; geo.cima = new Float32Array(nodi.length); geo.fondo = Float32Array.from(nodi, p => pz(p[2]) + .0006);
  geo.d = binario(geo.distanze, Uint16Array);
  const vp = new Float32Array(a.length * 12), vi = new Uint32Array(a.length * 6);
  a.forEach((i, s) => {
    [i, i + 1, i + 1, i].forEach((q, j) => vp.set([px(nodi[q][0]), geo.fondo[q], py(nodi[q][1])], s * 12 + j * 3));
    vi.set([0, 1, 2, 0, 2, 3].map(j => s * 4 + j), s * 6);
  });
  const gp = new BufferGeometry();
  gp.setAttribute('position', new BufferAttribute(vp, 3).setUsage(DynamicDrawUsage)); gp.setIndex(new BufferAttribute(vi, 1));
  pareti = new Mesh(gp, new MeshBasicMaterial({color: 0xb8e0f2, transparent: true, opacity: .72, side: DoubleSide, depthWrite: false}));
  pareti.frustumCulled = false; pareti.renderOrder = 2; scena.add(pareti);
  linee = new LineSegments2(new LineSegmentsGeometry(), new LineMaterial({color: 0x3563c8, linewidth: 1.7}));
  linee.geometry.setPositions(new Float32Array(a.length * 6));
  linee.frustumCulled = false; linee.renderOrder = 3; scena.add(linee);

  new ResizeObserver(dimensiona).observe(tela); dimensiona();
  (function ciclo(ora) { requestAnimationFrame(ciclo); anima(ora); comandi.update(); if (daDisegnare) disegnaScena(); })();
}
function vistaIniziale() {
  const stretto = tela.clientWidth < 620;
  comandi.target.copy(VISTA.bersaglio);
  camera.position.copy(VISTA.posizione).sub(VISTA.bersaglio).multiplyScalar(stretto ? 1.45 : 1).add(VISTA.bersaglio);
  comandi.update(); daDisegnare = true;
}
function dimensiona() {
  const w = tela.clientWidth, h = tela.clientHeight;
  renderer.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix();
  linee.material.resolution.set(w, h); daDisegnare = true;
}
function disegnaScena() {
  daDisegnare = false; renderer.render(scena, camera);
  const w = tela.clientWidth, h = tela.clientHeight, v = new Vector3(), occupati = [];
  for (const e of etichette) {
    v.copy(e.punto).project(camera);
    let x = (v.x + 1) / 2 * w + 10, y = (1 - v.y) / 2 * h - 12;
    x = Math.max(0, Math.min(w - e.el.offsetWidth, x));
    while (occupati.some(o => Math.abs(o[1] - y) < 24 && x < o[0] + o[2] && o[0] < x + e.el.offsetWidth)) y += 25;
    occupati.push([x, y, e.el.offsetWidth]);
    e.el.style.transform = `translate(${x}px,${y}px)`;
  }
}

// ---------- periodo ----------
function usaDati(d) {
  dati = d;
  d.max = Math.max(1, ...d.portate.flatMap(p => p.v.filter(x => x != null)));
  let c = 0, s = d.portate.filter(p => !p.stima).length;  // prima i colori delle misure, poi quelli delle stime
  d.portate.forEach(p => {
    p.massimo = Math.max(...p.v.filter(x => x != null));
    p.colore = COLORI[(p.stima ? s++ : c++) % COLORI.length];
  });
  if (!d.portate.some(p => p.id === scelta)) scelta = null;

  // pesi della pioggia: distanza inversa fra ogni punto del rilievo e ogni pluviometro
  const m = d.pluviometri.length, w = new Float32Array(geo.usati.length * m);
  geo.usati.forEach((i, r) => d.pluviometri.forEach((s, j) => {
    w[r * m + j] = 1 / ((geo.vlon[i] - s.lon) ** 2 + (geo.vlat[i] - s.lat) ** 2 + .012);
  }));
  d.pesiPioggia = w;
  // pesi delle portate: distanza lungo la rete fluviale
  const S = geo.stazioni.length, col = d.portate.map(p => geo.stazioni.indexOf(p.id)), q = col.length;
  d.pesiFiumi = new Float32Array(geo.nodi.length * q);
  for (let i = 0; i < geo.nodi.length; i++) for (let j = 0; j < q; j++)
    d.pesiFiumi[i * q + j] = col[j] < 0 ? 0 : 1 / (((geo.d[i * S + col[j]] / 20) ** 2 + 4) ** 1.25);

  etichette.forEach(e => { e.el.remove(); scena.remove(e.palla); });
  etichette = d.portate.filter(p => !p.stima).map(p => {
    let v = 0, best = Infinity;
    geo.nodi.forEach((n, i) => { const z = (n[0] - p.lon) ** 2 + (n[1] - p.lat) ** 2; if (z < best) { best = z; v = i; } });
    const el = document.createElement('div'); el.className = 'nome'; tela.append(el);
    const palla = new Mesh(new SphereGeometry(.0065, 16, 12), new MeshBasicMaterial({color: p.colore})); scena.add(palla);
    return {p, el, palla, nodo: v, punto: new Vector3(px(p.lon), 0, py(p.lat))};
  });
  const cur = $('cursore');
  cur.max = Math.round((d.passi - 1) * d.passo / PASSO_CURSORE);
  righe();
}
const media = (pesi, r, m, v) => {
  let s = 0, w = 0;
  for (let j = 0; j < m; j++) if (v[j] != null) { const p = pesi[r * m + j]; s += p * v[j]; w += p; }
  return w ? s / w : 0;
};
function coloreRadar(mm) {
  if (mm <= 1) return RADAR[0].slice(1);
  for (let i = 1; i < RADAR.length; i++) if (mm <= RADAR[i][0]) {
    const a = RADAR[i - 1], b = RADAR[i], f = (mm - a[0]) / (b[0] - a[0]);
    return [1, 2, 3].map(k => a[k] + (b[k] - a[k]) * f);
  }
  return RADAR.at(-1).slice(1);
}
function vaiA(x) {
  t = Math.max(0, Math.min(dati.passi - 1, x));
  // rilievo colorato dalla pioggia
  const pv = dati.pluviometri.map(s => valore(s.v, t)), m = pv.length, c = terreno.geometry.attributes.color;
  geo.usati.forEach((i, r) => {
    const mm = media(dati.pesiPioggia, r, m, pv), al = Math.max(0, Math.min(1, (mm - .2) / .8)) * PIOGGIA_ALFA, k = coloreRadar(mm);
    for (let j = 0; j < 3; j++) c.array[i * 3 + j] = geo.base[i * 3 + j] * (1 - al) + k[j] * al;
  });
  c.needsUpdate = true;
  // pareti lungo i fiumi
  const qv = dati.portate.map(p => valore(p.v, t)), q = qv.length, alt = .0195 * RILIEVO * PARETE;
  for (let i = 0; i < geo.nodi.length; i++) geo.cima[i] = geo.fondo[i] + Math.min(1, media(dati.pesiFiumi, i, q, qv) / dati.max) * alt;
  const p = pareti.geometry.attributes.position, l = linee.geometry.attributes.instanceStart.data;
  geo.segmenti.forEach((i, s) => {
    p.array[s * 12 + 7] = geo.cima[i + 1]; p.array[s * 12 + 10] = geo.cima[i];
    l.array.set([p.array[s * 12], geo.cima[i], p.array[s * 12 + 2], p.array[s * 12 + 3], geo.cima[i + 1], p.array[s * 12 + 5]], s * 6);
  });
  p.needsUpdate = true; l.needsUpdate = true;
  for (const e of etichette) {
    const v = valore(e.p.v, t);
    e.punto.y = geo.cima[e.nodo]; e.palla.position.copy(e.punto);
    e.el.innerHTML = ''; e.el.append(e.p.nome + ' ', Object.assign(document.createElement('b'), {textContent: v == null ? 'n.d.' : numero.format(v) + ' m³/s'}));
  }
  daDisegnare = true;
  // testi
  const quando = new Date((dati.inizio + t * dati.passo) * 1000), pm = valore(dati.pioggia_media, t);
  $('ora').textContent = fOra.format(quando); $('giorno').textContent = fGiorno.format(quando);
  $('pioggia').textContent = pm == null ? 'n.d.' : decimale.format(pm) + ' mm/h';
  const cur = $('cursore'); cur.value = Math.round(t * dati.passo / PASSO_CURSORE);
  cur.setAttribute('aria-valuetext', `${fGiorno.format(quando)}, ${fOra.format(quando)}`);
  document.querySelectorAll('#righe [data-ora]').forEach((el, i) => { const v = qv[i]; el.textContent = v == null ? 'n.d.' : numero.format(v); });
  grafico();
}

// ---------- tabella ----------
function righe() {
  const corpo = $('righe'); corpo.replaceChildren();
  for (const p of dati.portate) {
    const tr = corpo.insertRow(), nome = tr.insertCell(), b = document.createElement('button'), i = document.createElement('i'), s = document.createElement('span');
    tr.dataset.id = p.id; tr.classList.toggle('scelta', p.id === scelta);
    i.style.borderColor = p.colore; s.append(p.nome);
    const extra = [p.stima && 'stima', p.coeff !== 1 && '×\u00a0' + String(p.coeff).replace('.', ',')].filter(Boolean).join(', ');
    if (extra) s.append(' ', Object.assign(document.createElement('small'), {textContent: extra}));
    b.type = 'button'; b.setAttribute('aria-pressed', p.id === scelta); b.append(i, s);
    b.onclick = () => { scelta = scelta === p.id ? null : p.id; righe(); vaiA(t); };
    nome.className = p.stima ? 'stima' : ''; nome.append(b);
    tr.insertCell().dataset.ora = ''; tr.insertCell().textContent = numero.format(p.colmo ?? p.massimo);
  }
  const corretta = dati.portate.find(p => p.coeff !== 1);
  $('nota').textContent = 'Valori in m³/s. Curve e valori del momento sono medie orarie, il colmo è la lettura più alta fra quelle a 15 minuti. Scegli una stazione per evidenziarla nel grafico.' +
    (corretta ? ` La portata di ${corretta.nome} è il dato della Protezione Civile moltiplicato per ${String(corretta.coeff).replace('.', ',')}, taratura di Noi Siamo Tagliamento.` : '');
}

// ---------- grafico ----------
const tel = $('grafico'), M = {s: 52, d: 46, a: 24, b: 26};
function tacche(max, n) {
  const g = max / n, p = 10 ** Math.floor(Math.log10(g)), k = [1, 2, 2.5, 5, 10].find(x => x * p >= g) * p, r = [];
  for (let v = 0; v <= max * 1.0001; v += k) r.push(v);
  return r;
}
function grafico() {
  const w = tel.clientWidth, h = tel.clientHeight, dpr = Math.min(devicePixelRatio, 2);
  if (tel.width !== w * dpr || tel.height !== h * dpr) { tel.width = w * dpr; tel.height = h * dpr; }
  const c = tel.getContext('2d'); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, w, h);
  const L = w - M.s - M.d, H = h - M.a - M.b, n = dati.passi - 1, X = i => M.s + i / n * L;
  const qMax = dati.max * 1.08, rMax = Math.max(4, ...dati.pioggia_media.map(v => (v || 0) * 1.35));
  const Y = v => M.a + H - v / qMax * H, R = v => M.a + H - v / rMax * H;
  c.fillStyle = '#364154'; c.fillRect(M.s, M.a, L, H);
  c.font = '13px "PT Sans",sans-serif'; c.lineWidth = 1;
  c.fillStyle = '#e7e1d4'; c.textAlign = 'left'; c.fillText('Portata (m³/s)', 0, 13);
  c.fillStyle = '#aeb9d3'; c.textAlign = 'right'; c.fillText('Pioggia media (mm/h)', w, 13);
  c.textBaseline = 'middle';
  for (const v of tacche(qMax, 4)) { c.strokeStyle = '#4a5870'; c.beginPath(); c.moveTo(M.s, Y(v)); c.lineTo(M.s + L, Y(v)); c.stroke(); c.fillStyle = '#e7e1d4'; c.fillText(numero.format(v), M.s - 7, Y(v)); }
  c.textAlign = 'left'; c.fillStyle = '#aeb9d3';
  for (const v of tacche(rMax, 3)) c.fillText(numero.format(v), M.s + L + 7, R(v));
  // mezzanotti italiane
  c.textBaseline = 'alphabetic'; c.textAlign = 'center';
  for (let s = Math.ceil(dati.inizio / 3600) * 3600; s <= dati.inizio + n * dati.passo; s += 3600) {
    const d = new Date(s * 1000), o = fOra.format(d), x = X((s - dati.inizio) / dati.passo);
    if (o === '00:00') { c.strokeStyle = '#5b6b84'; c.beginPath(); c.moveTo(x, M.a); c.lineTo(x, M.a + H); c.stroke(); }
    if (o === '00:00' || (o === '12:00' && L / n * 86400 / dati.passo > 190)) { c.fillStyle = '#aeb9d3'; if (x > M.s + 34 && x < M.s + L - 34) c.fillText(o === '00:00' ? fBreve.format(d) : o, x, h - 8); }
  }
  // pioggia
  c.fillStyle = 'rgba(123,143,186,.42)'; c.beginPath(); c.moveTo(X(0), R(0));
  dati.pioggia_media.forEach((v, i) => c.lineTo(X(i), R(v || 0))); c.lineTo(X(n), R(0)); c.fill();
  // portate
  const linea = p => {
    const su = scelta === p.id, giu = scelta != null && !su;
    c.strokeStyle = p.colore; c.globalAlpha = su ? 1 : giu ? .22 : p.stima ? .45 : 1; c.lineWidth = su ? 3 : p.stima ? 1 : 2.2;
    c.setLineDash(p.stima ? [5, 4] : []); c.beginPath();
    let giuPenna = false;
    p.v.forEach((v, i) => { if (v == null) { giuPenna = false; return; } c[giuPenna ? 'lineTo' : 'moveTo'](X(i), Y(v)); giuPenna = true; });
    c.stroke(); c.setLineDash([]); c.globalAlpha = 1;
  };
  [...dati.portate].sort((a, b) => (a.id === scelta) - (b.id === scelta) || b.stima - a.stima).forEach(linea);
  // momento scelto
  c.strokeStyle = '#fff'; c.lineWidth = 1.6; c.beginPath(); c.moveTo(X(t), M.a - 3); c.lineTo(X(t), M.a + H); c.stroke();
  for (const p of dati.portate) if (!p.stima || p.id === scelta) { const v = valore(p.v, t); if (v == null) continue; c.fillStyle = p.colore; c.beginPath(); c.arc(X(t), Y(v), 4, 0, 7); c.fill(); }
  const cur = $('cursore'); cur.style.marginLeft = M.s - 8 + 'px'; cur.style.width = L + 16 + 'px';
}
let trascina = false;
const daPuntatore = e => { ferma(); const r = tel.getBoundingClientRect(); vaiAlPasso((e.clientX - r.left - M.s) / (r.width - M.s - M.d) * (dati.passi - 1)); };
const vaiAlPasso = x => { const k = PASSO_CURSORE / dati.passo; vaiA(Math.round(x / k) * k); };
tel.addEventListener('pointerdown', e => { if (!dati) return; trascina = true; tel.setPointerCapture(e.pointerId); daPuntatore(e); });
tel.addEventListener('pointermove', e => trascina && daPuntatore(e));
tel.addEventListener('pointerup', () => { trascina = false; });
tel.addEventListener('pointercancel', () => { trascina = false; });
$('cursore').addEventListener('input', e => { ferma(); vaiA(e.target.value * PASSO_CURSORE / dati.passo); });
new ResizeObserver(() => dati && grafico()).observe(tel);

// ---------- animazione ----------
let prima = 0;
function anima(ora) {
  const dt = Math.min(.1, (ora - prima) / 1000 || 0); prima = ora;
  if (!inMoto || !dati) return;
  const nuovo = t + dt * (dati.passi - 1) / 18;            // tutto il periodo in 18 secondi
  vaiA(nuovo); if (nuovo >= dati.passi - 1) ferma();
}
function segna() {
  $('icona').setAttribute('d', inMoto ? 'M6 4h4v16H6zM14 4h4v16h-4z' : 'M7 4l13 8-13 8z');
  $('play').setAttribute('aria-label', inMoto ? 'Ferma l\'animazione' : 'Avvia l\'animazione');
}
function ferma() { if (inMoto) { inMoto = false; segna(); } }
$('play').onclick = () => { if (!dati) return; inMoto = !inMoto; if (inMoto && t >= dati.passi - 1) vaiA(0); segna(); };
$('vista').onclick = () => renderer && vistaIniziale();

// ---------- link, stato e aggiornamento ----------
function stato(testo, avviso) { $('stato').textContent = testo; $('stato').classList.toggle('avviso', !!avviso); }
function descrivi() {
  if (attiva) return stato('');
  const min = Math.round((Date.now() / 1000 - dati.ultimo_dato) / 60), d = new Date(dati.ultimo_dato * 1000);
  const fa = min < 90 ? `${min} minuti fa` : `${Math.round(min / 60)} ore fa`;
  stato(`Ultimo dato: ${fOra.format(d)} di ${fBreve.format(d)} (${fa}).` + (min > 180 ? ' La Protezione Civile è in ritardo.' : ''), min > 180);
}
function menu() {
  const s = $('evento'), g = document.createElement('optgroup');
  s.querySelector('optgroup')?.remove(); g.label = 'Piene';
  eventi.forEach(e => g.append(new Option(e.titolo, e.inizio))); s.append(g); s.value = attiva;
}
$('copia').onclick = async () => {
  if (!dati) return;
  const u = new URL(location.href);
  u.hash = new URLSearchParams({...(attiva && {piena: attiva.slice(0, 10)}), t: Math.round(dati.inizio + t * dati.passo)}).toString();
  history.replaceState(null, '', u);
  let ok = true; try { await navigator.clipboard.writeText(u.href); } catch { ok = false; }
  $('copia').textContent = ok ? 'Link copiato' : 'Link pronto nella barra dell\'indirizzo';
  setTimeout(() => { $('copia').textContent = 'Copia il link a questo momento'; }, 2500);
};
const adesso = () => scarica('Situazione attuale', inizioAttuale, Date.now() / 1000);
let richiesta = 0, inizioAttuale = 0;
async function carica(chiave, istante) {
  const mia = ++richiesta, e = eventi.find(x => x.inizio === chiave);
  const avanza = (i, n) => mia === richiesta && stato(`Scarico i dati della Protezione Civile: ${i} di ${n}`);
  ferma(); stato('Scarico i dati della Protezione Civile…');
  try {
    let d;
    if (e?.file) d = await leggi('eventi/' + e.file);        // piena salvata nel sito
    else if (e) d = await scarica(e.titolo, utc(e.inizio), utc(e.fine), avanza);
    else { inizioAttuale = Date.now() / 1000 - 48 * ORA; d = await scarica('Situazione attuale', inizioAttuale, Date.now() / 1000, avanza); }
    if (mia !== richiesta) return;                         // nel frattempo è stata scelta un'altra piena
    attiva = e ? e.inizio : ''; usaDati(d); $('evento').value = attiva; window.datiPiena = d;
    let x = d.passi - 1;                                   // situazione attuale: si apre sull'ultimo dato
    if (istante) x = (istante - d.inizio) / d.passo;
    else if (e) { const p = d.portate.filter(p => !p.stima).sort((a, b) => b.massimo - a.massimo)[0]; if (p) x = p.v.indexOf(p.massimo); }
    vaiA(x); descrivi();
  } catch (err) {
    console.error(err);
    if (mia !== richiesta) return;
    $('evento').value = attiva;
    stato('La Protezione Civile non risponde o non ha più questi dati. Riprova fra qualche minuto.', true);
  }
}
$('evento').onchange = e => { history.replaceState(null, '', location.pathname + location.search); carica(e.target.value); };
setInterval(async () => {
  if (attiva || !dati || document.hidden) return;
  const mia = richiesta;
  try {
    const d = await adesso();
    if (mia !== richiesta) return;
    if (d.ultimo_dato !== dati.ultimo_dato) {
      const allaFine = t >= dati.passi - 1.01, istante = dati.inizio + t * dati.passo;
      usaDati(d); vaiA(allaFine ? d.passi - 1 : (istante - d.inizio) / d.passo);
    }
  } catch (e) { console.error(e); }
  if (mia === richiesta) descrivi();
}, 15 * 60 * 1000);

(async () => {
  $('anno').textContent = new Date().getFullYear();
  try { geo = await leggi('dati/geografia.json', true); preparaScena(); }
  catch (e) { console.error(e); return stato('La mappa 3D non si carica. Serve un browser con WebGL attivo.', true); }
  try { eventi = await leggi('eventi/indice.json', true); } catch { eventi = []; }
  menu();
  const h = new URLSearchParams(location.hash.slice(1)), e = eventi.find(x => x.inizio.slice(0, 10) === h.get('piena'));
  await carica(e ? e.inizio : '', +h.get('t') || 0);
  cercaPiene().catch(console.error);
})();
