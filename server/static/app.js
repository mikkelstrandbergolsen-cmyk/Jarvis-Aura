// JARVIS — "Aura" PWA. Vanilla JS, no build step.
// Voice in/out uses the browser's own Web Speech API (free). Whisper (/api/transcribe) is only a fallback
// for browsers without SpeechRecognition (e.g. Firefox).
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const store = {
  get(k, d = null) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
};

let token = store.get('jarvis.token');
let voiceOn = store.get('jarvis.voice', 'on') !== 'off';
let state = { features: {}, devices: [], user_name: 'Mikkel', timezone: 'Europe/Oslo' };
const aura = { mode: 'idle', level: 0, pulse: 0 };

// ================================================================= AURA (canvas)
const cv = $('#aura'), g = cv.getContext('2d');
let W = 0, H = 0, DPR = 1;
const isPhone = () => innerWidth < 900;
function resize() { DPR = Math.min(devicePixelRatio || 1, 2); W = cv.width = innerWidth * DPR; H = cv.height = innerHeight * DPR; }
addEventListener('resize', resize); resize();

const N = isPhone() ? 520 : 760, GOLD = Math.PI * (3 - Math.sqrt(5));
const pts = Array.from({ length: N }, (_, i) => {
  const y = 1 - (2 * (i + 0.5)) / N, r = Math.sqrt(1 - y * y), phi = i * GOLD;
  return [Math.cos(phi) * r, y, Math.sin(phi) * r, Math.random()];
});
const MODE = { //        scale  spin  wave  glow
  idle:      { s: 1.00, spin: 0.16, wave: 0.62, glow: 0.55 },
  thinking:  { s: 0.94, spin: 0.75, wave: 0.95, glow: 0.75 },
  speaking:  { s: 1.04, spin: 0.30, wave: 0.55, glow: 0.80 },
  listening: { s: 0.52, spin: 0.35, wave: 0.14, glow: 1.15 },
};
const cur = { s: 1, spin: 0.16, wave: 0.62, glow: 0.55, cx: 0, cy: 0, R: 0 };
let rot = 0, last = performance.now();

function target() {
  const a = $('#orb-anchor').getBoundingClientRect();
  let cx = a.left + a.width / 2, cy = a.top + a.height / 2;
  let R = Math.max(70, Math.min(a.width * 0.34, a.height * 0.42, 230));
  if (aura.mode === 'listening') { cx = isPhone() ? innerWidth / 2 : cx; cy = isPhone() ? innerHeight * 0.42 : cy; R = isPhone() ? Math.min(innerWidth * 0.36, 170) : R; }
  return { cx: cx * DPR, cy: cy * DPR, R: R * DPR };
}

function frame(now) {
  requestAnimationFrame(frame);
  if (document.hidden) return;
  const dt = Math.min(0.05, (now - last) / 1000); last = now;
  const m = MODE[aura.mode] || MODE.idle, t = target(), k = 1 - Math.exp(-dt * 5);
  for (const key of ['s', 'spin', 'wave', 'glow']) cur[key] += (m[key] - cur[key]) * k;
  if (!cur.R) Object.assign(cur, t);
  cur.cx += (t.cx - cur.cx) * k; cur.cy += (t.cy - cur.cy) * k; cur.R += (t.R - cur.R) * k;
  const lv = aura.level, time = now / 1000;
  const speakBoost = aura.mode === 'speaking' ? lv : 0;
  const R = cur.R * (cur.s + speakBoost * 0.14 + 0.012 * Math.sin(time * 1.7));
  const { cx, cy } = cur;
  rot += dt * cur.spin * (1 + speakBoost);

  g.clearRect(0, 0, W, H);
  g.globalCompositeOperation = 'lighter';

  // halo
  const halo = g.createRadialGradient(cx, cy, 0, cx, cy, R * 2.1);
  halo.addColorStop(0, `rgba(192,132,252,${0.5 * cur.glow})`);
  halo.addColorStop(0.45, `rgba(124,58,237,${0.22 * cur.glow})`);
  halo.addColorStop(1, 'rgba(60,20,120,0)');
  g.fillStyle = halo; g.beginPath(); g.arc(cx, cy, R * 2.1, 0, 7); g.fill();

  // waves (dotted ribbons flowing through the orb)
  const ribbons = 3, strands = isPhone() ? 3 : 4, step = (isPhone() ? 6 : 5) * DPR, mid = Math.floor(strands / 2);
  const amp = R * 0.55 * (cur.wave + speakBoost * 1.5);
  for (let r = 0; r < ribbons; r++) {
    const freq = (0.0042 + r * 0.0011) / DPR, speed = 0.55 + r * 0.22, ph = r * 2.1;
    for (let s = 0; s < strands; s++) {
      const off = (s - mid) * R * 0.05, main = s === mid, alpha = main ? 0.62 : 0.16 + 0.22 * (1 - Math.abs(s - mid) / strands);
      g.fillStyle = r === 1 ? `rgba(233,213,255,${alpha})` : `rgba(192,132,252,${alpha})`;
      for (let x = 0; x <= W; x += step) {
        const env = 0.12 + 0.88 * Math.exp(-(((x - cx) / (W * 0.32)) ** 2));
        const y = cy + R * 0.18 * (r - 1) + off * (1 + env)
          + Math.sin(x * freq + time * speed + ph + s * 0.12) * amp * env
          + Math.sin(x * freq * 2.3 - time * speed * 0.7) * amp * 0.18 * env;
        const size = (main ? 1.1 + env * 1.6 : 0.7 + env * 1.0) * DPR;
        g.fillRect(x, y, size, size);
      }
    }
  }

  // sphere of particles
  const cosR = Math.cos(rot), sinR = Math.sin(rot), tilt = 0.38, cosT = Math.cos(tilt), sinT = Math.sin(tilt);
  for (const [x, y, z, seed] of pts) {
    const x1 = x * cosR + z * sinR, z1 = -x * sinR + z * cosR;
    const y2 = y * cosT - z1 * sinT, z2 = y * sinT + z1 * cosT;
    const wob = 1 + speakBoost * 0.22 * Math.sin(y * 7 + time * 6 + seed * 3) + (aura.mode === 'thinking' ? 0.03 * Math.sin(time * 9 + seed * 20) : 0);
    const px = cx + x1 * R * wob, py = cy + y2 * R * wob, depth = (z2 + 1) / 2;
    g.fillStyle = `rgba(${205 + depth * 50 | 0},${175 + depth * 70 | 0},255,${0.22 + depth * 0.78})`;
    const sz = (0.8 + depth * 1.8) * DPR;
    g.fillRect(px, py, sz, sz);
  }

  // core
  const coreR = R * (aura.mode === 'listening' ? 0.8 : 0.55 + speakBoost * 0.25);
  const core = g.createRadialGradient(cx, cy, 0, cx, cy, coreR);
  core.addColorStop(0, `rgba(255,255,255,${Math.min(1, 0.95 * cur.glow)})`);
  core.addColorStop(0.18, `rgba(233,213,255,${0.7 * cur.glow})`);
  core.addColorStop(0.5, `rgba(192,132,252,${0.28 * cur.glow})`);
  core.addColorStop(1, 'rgba(168,85,247,0)');
  g.fillStyle = core; g.beginPath(); g.arc(cx, cy, coreR, 0, 7); g.fill();
  g.globalCompositeOperation = 'source-over';
}
requestAnimationFrame(frame);
window.jarvisSetMode = (m) => setMode(m); // handy for testing the aura states from the console

function setMode(mode) {
  aura.mode = mode;
  document.body.dataset.mode = mode;
  $('#mode-label').textContent = mode === 'listening' ? 'Lytter …' : mode === 'thinking' ? 'Tenker …' : '';
}

// ================================================================= API
async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: { Authorization: `Bearer ${token}`, ...(opts.headers || {}) } });
  if (res.status === 401) { logout(); throw new Error('Ugyldig tilgangsnøkkel'); }
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`);
  return res.json();
}
const postJSON = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

// ================================================================= greeting & clock
const tz = () => state.timezone || 'Europe/Oslo';
function osloHour() { return Number(new Intl.DateTimeFormat('no', { hour: 'numeric', hourCycle: 'h23', timeZone: tz() }).format(new Date())); }
function tick() {
  $('#clock').textContent = new Intl.DateTimeFormat('no', { hour: '2-digit', minute: '2-digit', timeZone: tz() }).format(new Date());
  const h = osloHour();
  const hello = h >= 5 && h < 10 ? 'God morgen' : h >= 10 && h < 17 ? 'God dag' : h >= 17 && h < 23 ? 'God kveld' : 'God natt';
  $('#greeting').textContent = `${hello}, ${state.user_name || 'Mikkel'}`;
}
setInterval(tick, 10000); tick();

// ================================================================= widgets
async function loadWeather() {
  try {
    const w = await api('/api/weather');
    $('#w-weather .wx use').setAttribute('href', `#w-${w.kind}`);
    $('#wx-temp').textContent = `${w.temp}°C`;
    $('#wx-place').textContent = w.place;
    $('#w-weather').title = `${w.symbol} · vind ${w.wind ?? '–'} m/s`;
  } catch (e) { $('#wx-temp').textContent = '–°C'; $('#w-weather').title = e.message; }
}

function fmtTime(iso) { return new Intl.DateTimeFormat('no', { hour: '2-digit', minute: '2-digit', timeZone: tz() }).format(new Date(iso)); }
function dayKey(iso) { return new Intl.DateTimeFormat('sv-SE', { timeZone: tz() }).format(new Date(iso)); } // YYYY-MM-DD
async function loadCalendar() {
  const list = $('#cal-list');
  try {
    const c = await api('/api/calendar');
    if (!c.configured) { list.innerHTML = '<li class="muted">Kalender ikke koblet til (CALENDAR_ICS_URLS).</li>'; return; }
    const today = dayKey(new Date().toISOString());
    const now = Date.now();
    const items = c.events.filter((e) => e.all_day || new Date(e.start).getTime() > now - 3600e3).slice(0, 6);
    if (!items.length) { list.innerHTML = '<li class="muted">Ingen avtaler i dag eller i morgen.</li>'; return; }
    let html = '', lastDay = '';
    for (const e of items) {
      const d = dayKey(e.start);
      if (d !== lastDay && d !== today) html += `<li class="day">I morgen</li>`;
      lastDay = d;
      html += `<li><span class="when">${e.all_day ? 'Hele' : fmtTime(e.start)}</span>` +
        `<span class="what">${esc(e.title)}${e.location ? `<span class="where">${esc(e.location)}</span>` : ''}</span></li>`;
    }
    if (c.errors?.length) html += `<li class="muted small">${esc(c.errors.join(', '))}</li>`;
    list.innerHTML = html;
  } catch (e) { list.innerHTML = `<li class="muted">${esc(e.message)}</li>`; }
}

const hist = { cpu: [], ram: [] };
function sparkPath(arr) {
  if (arr.length < 2) return '';
  return arr.map((v, i) => `${i ? 'L' : 'M'}${(i / (arr.length - 1)) * 100},${30 - (v / 100) * 28 - 1}`).join(' ');
}
function onStats(ev) {
  for (const k of ['cpu', 'ram']) {
    if (typeof ev[k] !== 'number') continue;
    hist[k].push(ev[k]); if (hist[k].length > 40) hist[k].shift();
    $(`#${k}`).textContent = `${Math.round(ev[k])}%`;
    $(`#${k}-line`).setAttribute('d', sparkPath(hist[k]));
  }
}
function renderDevices() {
  const d = state.devices[0];
  $('#w-sys').dataset.online = Boolean(d);
  $('#sys-name').textContent = d ? d.name.toUpperCase() : 'PC';
  $('#sys-state').textContent = d ? 'tilkoblet' : 'av / frakoblet';
  if (d?.stats) onStats(d.stats);
  if (!d) { $('#cpu').textContent = '–'; $('#ram').textContent = '–'; }
}

async function loadToggles() {
  try {
    const t = await api('/api/toggles');
    for (const name of ['lys', 'fokus']) {
      const box = document.querySelector(`input[data-toggle="${name}"]`);
      box.disabled = !t[name].available; box.checked = Boolean(t[name].on);
    }
  } catch { /* leave as-is */ }
}
let toggleTimer;
const loadTogglesSoon = () => { clearTimeout(toggleTimer); toggleTimer = setTimeout(loadToggles, 400); };
document.querySelectorAll('input[data-toggle]').forEach((box) => box.addEventListener('change', async () => {
  const want = box.checked; box.disabled = true;
  try { const r = await postJSON('/api/toggle', { name: box.dataset.toggle, on: want }); log(r.message, 'ok'); }
  catch (e) { box.checked = !want; log(e.message, 'error'); }
  finally { loadToggles(); }
}));

let report = null;
function showReport(r) {
  if (!r?.text) return;
  report = r;
  $('#report-text').textContent = r.text;
  $('#w-report').hidden = false;
  if (new URLSearchParams(location.search).has('report')) $('#w-report').scrollIntoView({ behavior: 'smooth' });
}
$('#report-play').addEventListener('click', () => {
  unlockVoice();
  if (report) say(report.text, true);
});

// ================================================================= logs & live socket
function log(msg, level = 'info', ts = Date.now() / 1000) {
  const el = $('#log'), row = document.createElement('div');
  row.className = `row ${level}`;
  row.innerHTML = `<span class="t">${new Date(ts * 1000).toTimeString().slice(0, 8)}</span><span class="m">${esc(msg)}</span>`;
  el.appendChild(row);
  while (el.childElementCount > 200) el.firstElementChild.remove();
  el.scrollTop = el.scrollHeight;
}
let ws, wsRetry = 1000;
function connectLive() {
  if (ws && ws.readyState <= 1) return;
  ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/ui`);
  ws.onopen = () => { ws.send(JSON.stringify({ token })); wsRetry = 1000; setLink(true); };
  ws.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    if (ev.type === 'log') log(ev.msg, ev.level, ev.ts);
    else if (ev.type === 'metrics') { $('#tps').textContent = `${ev.tps.toFixed(1)} tok/s`; setTotals(ev.totals); }
    else if (ev.type === 'devices') { state.devices = ev.devices; renderDevices(); loadTogglesSoon(); }
    else if (ev.type === 'stats') { if (!state.devices[0] || state.devices[0].name === ev.device) onStats(ev); }
    else if (ev.type === 'toggles') loadTogglesSoon();
    else if (ev.type === 'report') showReport({ date: ev.date, text: ev.text });
    else if (ev.type === 'game') { if (!gameJob || ev.job.id === gameJob.id || ev.job.created >= gameJob.created) renderGame(ev.job); }
    else if (ev.type === 'state' && ev.brain && aura.mode !== 'speaking' && aura.mode !== 'listening') setMode(ev.brain === 'thinking' ? 'thinking' : 'idle');
  };
  ws.onclose = (e) => {
    setLink(false);
    if (e.code === 4401) return logout();
    setTimeout(connectLive, wsRetry); wsRetry = Math.min(wsRetry * 2, 30000);
  };
}
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && token) { connectLive(); refresh().catch(() => {}); }
});
const setLink = (ok) => { const el = $('#link'); el.dataset.ok = ok; el.title = ok ? 'Tilkoblet' : 'Frakoblet'; };
const setTotals = (t) => { if (t) $('#tok').textContent = (t.input + t.output).toLocaleString('no'); };

// ================================================================= voice out (Web Speech API)
const synth = 'speechSynthesis' in window ? window.speechSynthesis : null;
const voicePick = $('#voice-pick');
let voices = [], speakId = 0, voiceUnlocked = false;

function loadVoices() {
  if (!synth) { voicePick.innerHTML = '<option>Ikke støttet i denne nettleseren</option>'; voicePick.disabled = true; return; }
  voices = synth.getVoices();
  const rank = (v) => (/^(nb|no|nn)\b/i.test(v.lang) ? 0 : /^(da|sv)\b/i.test(v.lang) ? 1 : /^en\b/i.test(v.lang) ? 2 : 3);
  const list = [...voices].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
  voicePick.innerHTML = list.length
    ? list.map((v) => `<option value="${esc(v.name)}">${esc(v.name)} · ${esc(v.lang)}${v.localService ? '' : ' (nett)'}</option>`).join('')
    : '<option value="">Standardstemme</option>';
  const saved = store.get('jarvis.voiceName');
  voicePick.value = saved && list.some((v) => v.name === saved) ? saved : (list[0]?.name || '');
}
if (synth) { loadVoices(); synth.addEventListener?.('voiceschanged', loadVoices); }
voicePick.addEventListener('change', () => { store.set('jarvis.voiceName', voicePick.value); say('Hei, jeg er Jarvis.', true); });
$('#voice-rate').value = store.get('jarvis.rate', '1');
$('#voice-rate').addEventListener('change', (e) => store.set('jarvis.rate', e.target.value));

// iOS/Safari only allow speech that is first started from a tap. Call this inside every tap handler.
function unlockVoice() {
  if (!synth || voiceUnlocked) return;
  voiceUnlocked = true;
  const u = new SpeechSynthesisUtterance(' '); u.volume = 0; synth.speak(u);
}
function speakable(text) {
  return String(text).replace(/```[\s\S]*?```/g, ' ').replace(/[*_#`>|]/g, '').replace(/^\s*[-•]\s+/gm, '')
    .replace(/https?:\/\/\S+/g, 'lenken').replace(/\s+/g, ' ').trim().slice(0, 2500);
}
// Chrome stops long utterances after ~15 s, so speak sentence by sentence (max ~220 chars each).
function sentences(text) {
  const out = [];
  for (const part of text.match(/[^.!?…]+[.!?…]*\s*/g) || []) {
    let p = part.trim();
    while (p.length > 220) { const cut = p.lastIndexOf(' ', 220) > 60 ? p.lastIndexOf(' ', 220) : 220; out.push(p.slice(0, cut)); p = p.slice(cut).trim(); }
    if (p) out.push(p);
  }
  return out;
}
function stopSpeaking() {
  speakId++;
  if (synth && (synth.speaking || synth.pending)) synth.cancel();
  if (aura.mode === 'speaking') setMode('idle');
}
function say(text, force = false) {
  if (!synth || (!voiceOn && !force)) { if (aura.mode !== 'listening') setMode('idle'); return; }
  stopSpeaking();
  const id = ++speakId, parts = sentences(speakable(text));
  if (!parts.length) return setMode('idle');
  const voice = voices.find((v) => v.name === voicePick.value);
  const rate = Math.min(1.6, Math.max(0.6, Number(store.get('jarvis.rate', '1')) || 1));
  const done = () => { if (id === speakId) setMode('idle'); };
  parts.forEach((p, i) => {
    const u = new SpeechSynthesisUtterance(p);
    if (voice) { u.voice = voice; u.lang = voice.lang; } else u.lang = 'nb-NO';
    u.rate = rate;
    u.onstart = () => { if (id === speakId) setMode('speaking'); };
    u.onboundary = () => { if (id === speakId) aura.pulse = 1; }; // word boundary -> aura "syllable" kick
    u.onend = () => { if (i === parts.length - 1) done(); };
    u.onerror = (e) => {
      if (id !== speakId) return;
      if (!['interrupted', 'canceled'].includes(e.error)) log(`Stemme: ${e.error}`, 'warn');
      if (i === parts.length - 1 || e.error === 'not-allowed') done();
    };
    synth.speak(u);
  });
}
// Some browsers never fire onend (Safari after backgrounding). Watchdog keeps the aura honest.
setInterval(() => { if (aura.mode === 'speaking' && synth && !synth.speaking && !synth.pending) setMode('idle'); }, 1000);

// The browser gives no audio samples for synthesized speech, so the aura level is driven by a
// syllable-like envelope plus a kick on every word boundary event.
(function meter() {
  requestAnimationFrame(meter);
  if (aura.mode !== 'speaking') { aura.level *= 0.9; aura.pulse = 0; return; }
  const t = performance.now() / 1000;
  aura.pulse *= 0.9;
  const syllable = 0.28 + 0.3 * Math.abs(Math.sin(t * 8.7)) * (0.65 + 0.35 * Math.sin(t * 1.9));
  aura.level = aura.level * 0.8 + Math.min(1, syllable + aura.pulse * 0.45) * 0.2;
})();

$('#voice').checked = voiceOn;
$('#voice').addEventListener('change', (e) => {
  voiceOn = e.target.checked; store.set('jarvis.voice', voiceOn ? 'on' : 'off');
  if (!voiceOn) stopSpeaking(); else { unlockVoice(); say('Stemmen er på.', true); }
});
$('#voice-test').addEventListener('click', () => { unlockVoice(); say('God dag. Alle systemer er klare.', true); });

// ================================================================= chat
const chat = $('#chat');
function bubble(cls, html) {
  const el = document.createElement('div'); el.className = `msg ${cls}`; el.innerHTML = html;
  chat.appendChild(el);
  chat.scrollTop = chat.scrollHeight;
  if (isPhone()) el.scrollIntoView({ behavior: 'smooth', block: 'end' });
  while (chat.childElementCount > 40) chat.firstElementChild.remove();
  return el;
}
const aiHTML = (body, acts = '') => `<svg class="spark"><use href="#i-spark"/></svg><div><span class="body">${body}</span>${acts}</div>`;
let busy = false;
async function send(text) {
  text = text.trim();
  if (!text || busy) return;
  busy = true;
  bubble('me', esc(text));
  const pending = bubble('ai glass pending', aiHTML(''));
  setMode('thinking');
  try {
    const r = await postJSON('/api/command', { text });
    pending.className = 'msg ai glass';
    pending.innerHTML = aiHTML(esc(r.reply), r.actions?.length ? `<span class="acts">${esc(r.actions.join(' · '))}</span>` : '');
    say(r.reply); // sets 'speaking' on start, 'idle' when done (or immediately when voice is off)
    if (r.actions?.some((a) => ['set_light', 'set_focus'].includes(a))) loadToggles();
    if (r.actions?.some((a) => a.startsWith('game_'))) loadGame();
    for (const url of r.images || []) showImage(url);
    for (const d of r.drafts || []) showDraft(d);
  } catch (e) {
    pending.className = 'msg ai glass err'; pending.innerHTML = aiHTML(esc(e.message)); setMode('idle');
  } finally { busy = false; }
}
// Generated images: shown in the chat (same-origin /img/<random>.png, rendered as <img>, never as HTML)
function showImage(url) {
  const safe = esc(url);
  bubble('ai glass img', `<a href="${safe}" target="_blank" rel="noopener"><img src="${safe}" alt="Generert bilde" loading="lazy"></a>`);
}
// E-mail drafts: nothing is sent until you tap Send (or say "ja, send" in a new message)
function showDraft(d) {
  const el = bubble('ai glass draft', `<div class="draft-head">E-postutkast</div>
    <div class="draft-meta"><b>Til:</b> ${esc(d.to.join(', '))}<br><b>Emne:</b> ${esc(d.subject)}</div>
    <div class="draft-body">${esc(d.body)}</div>
    <div class="draft-actions"><button class="pill" data-act="send">Send</button><button class="pill danger" data-act="discard">Forkast</button></div>`);
  el.addEventListener('click', async (e) => {
    const act = e.target.closest('button')?.dataset.act;
    if (!act) return;
    el.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    try {
      if (act === 'send') { await postJSON(`/api/email/drafts/${encodeURIComponent(d.id)}/send`, {}); el.querySelector('.draft-actions').textContent = 'Sendt ✓'; log(`E-post sendt til ${d.to.join(', ')}`, 'ok'); }
      else { await api(`/api/email/drafts/${encodeURIComponent(d.id)}`, { method: 'DELETE' }); el.querySelector('.draft-actions').textContent = 'Forkastet'; }
    } catch (err) { log(err.message, 'error'); el.querySelectorAll('button').forEach((b) => { b.disabled = false; }); }
  });
}
async function loadDrafts() {
  try { const r = await api('/api/email/drafts'); for (const d of r.drafts) showDraft(d); } catch { /* optional feature */ }
}

const input = $('#text');
input.addEventListener('input', () => $('#bar').classList.toggle('has-text', input.value.length > 0));
$('#bar').addEventListener('submit', (e) => {
  e.preventDefault(); unlockVoice();
  const t = input.value; input.value = ''; $('#bar').classList.remove('has-text'); input.blur(); send(t);
});

// ================================================================= microphone
// 1st choice: SpeechRecognition (Chrome, Edge, Safari/iOS). NB: the browser vendor processes the audio
//             (Google for Chrome, Apple for Safari) – free for you, but not on-device in every browser.
// Fallback:   record + /api/transcribe (Whisper) if the server has OPENAI_API_KEY.
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let recog = null, heard = '';
function startRecognition() {
  heard = '';
  recog = new SR();
  recog.lang = 'nb-NO'; recog.interimResults = true; recog.continuous = false; recog.maxAlternatives = 1;
  recog.onresult = (e) => {
    let fin = '', interim = '';
    for (let i = 0; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) fin += r[0].transcript; else interim += r[0].transcript;
    }
    heard = (fin || interim).trim();
    if (heard) $('#mode-label').textContent = `«${heard}»`;
  };
  recog.onerror = (e) => {
    if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
      log('Talegjenkjenning ble ikke tillatt i nettleseren' + (state.features.stt ? ' – bytter til Whisper' : ''), 'error');
      if (state.features.stt) { store.set('jarvis.stt', 'whisper'); sttPick.value = 'whisper'; }
    }
    else if (!['no-speech', 'aborted'].includes(e.error)) log(`Tale: ${e.error}`, 'warn');
  };
  recog.onend = () => {
    recog = null;
    if (heard) send(heard); else setMode('idle');
  };
  try { recog.start(); setMode('listening'); }
  catch (e) { recog = null; log(`Tale: ${e.message}`, 'error'); setMode('idle'); }
}

let rec = null, chunks = [];
function pickMime() {
  for (const m of ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm', 'audio/ogg']) if (window.MediaRecorder?.isTypeSupported?.(m)) return m;
  return '';
}
async function startWhisper() {
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch { return log('Fikk ikke tilgang til mikrofonen', 'error'); }
  const mime = pickMime();
  rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined); chunks = [];
  rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  rec.onstop = async () => {
    stream.getTracks().forEach((t) => t.stop());
    const blob = new Blob(chunks, { type: rec.mimeType || mime || 'audio/mp4' });
    rec = null;
    if (blob.size < 1500) { setMode('idle'); return; } // accidental tap
    setMode('thinking');
    try {
      const { text } = await api('/api/transcribe', { method: 'POST', headers: { 'Content-Type': blob.type }, body: blob });
      if (text) send(text); else setMode('idle');
    } catch (e) { log(e.message, 'error'); setMode('idle'); }
  };
  rec.start(); setMode('listening');
  setTimeout(() => rec?.state === 'recording' && rec.stop(), 30000);
}
// iOS home-screen apps have historically had unreliable SpeechRecognition, so 'auto' prefers Whisper there.
const sttPick = $('#stt-pick');
sttPick.value = store.get('jarvis.stt', 'auto');
sttPick.addEventListener('change', () => store.set('jarvis.stt', sttPick.value));
function useWhisper() {
  const pref = store.get('jarvis.stt', 'auto');
  if (!state.features.stt) return false;
  if (pref === 'whisper' || !SR) return true;
  return pref === 'auto' && navigator.standalone === true;
}
function toggleMic() {
  unlockVoice();
  if (recog) { recog.stop(); return; }                       // tap again = done talking
  if (rec?.state === 'recording') { rec.stop(); return; }
  if (aura.mode === 'speaking') stopSpeaking();               // barge-in
  if (busy) return;
  if (useWhisper()) return startWhisper();
  if (SR) return startRecognition();
  log('Denne nettleseren har ikke talegjenkjenning. Bruk Chrome/Safari, eller sett OPENAI_API_KEY på serveren.', 'warn');
}
$('#mic').addEventListener('click', toggleMic);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { recog?.abort(); if (rec?.state === 'recording') rec.stop(); stopSpeaking(); closeSettings(); }
});

// ================================================================= game agent widget
const GAME_STATE = { queued: 'i kø', running: 'jobber', done: 'ferdig', failed: 'feilet', cancelled: 'avbrutt',
  stopped: 'stoppet (budsjett)', interrupted: 'avbrutt (omstart)' };
let gameJob = null;
function renderGame(job) {
  const prev = gameJob;
  gameJob = job;
  const active = job && ['queued', 'running'].includes(job.status);
  $('#w-game').dataset.state = job?.status || 'idle';
  $('#game-state').textContent = !job ? 'ledig'
    : active ? `runde ${job.round || 1} · ${job.tool_calls} steg`
    : (GAME_STATE[job.status] || job.status) + (job.status === 'done' && job.open_issues ? ' (med åpne funn)' : '');
  $('#game-summary').textContent = job ? (job.summary || `«${job.instruction}»`) : 'Ingen jobber ennå. Beskriv hva du vil ha i spillet.';
  $('#game-changed').innerHTML = (job?.changed || []).slice(0, 8).map((p) => `<li>${esc(p)}</li>`).join('');
  $('#game-cancel').hidden = !active;
  $('#game-start').disabled = Boolean(active);
  const rv = job?.review;
  $('#game-review').hidden = !rv;
  if (rv) $('#game-review-text').textContent = rv;
  // Announce when a job we watched finishes (but never talk over the user)
  if (prev && job && prev.id === job.id && ['queued', 'running'].includes(prev.status) && !active) {
    loadGameFiles();
    if (aura.mode === 'idle' && document.visibilityState === 'visible') {
      const first = (job.summary || '').split(/(?<=[.!?])\s/)[0];
      say(`Spillagenten er ${GAME_STATE[job.status] || job.status}. ${first}`);
    }
  }
}
async function loadGameFiles() {
  try { const f = await api('/api/game/files'); $('#game-files').textContent = `${f.files.length} filer · ${(f.bytes / 1024).toFixed(0)} KB`; }
  catch { /* ignore */ }
}
async function loadGame() {
  try { const j = await api('/api/game/jobs'); renderGame(j.jobs[0] || null); } catch (e) { $('#game-summary').textContent = e.message; }
  loadGameFiles();
}
$('#game-form').addEventListener('submit', async (e) => {
  e.preventDefault(); unlockVoice();
  const text = $('#game-text').value.trim();
  if (text.length < 3) return;
  $('#game-start').disabled = true;
  try { renderGame(await postJSON('/api/game/task', { instruction: text })); $('#game-text').value = ''; }
  catch (err) { log(err.message, 'error'); $('#game-start').disabled = false; }
});
$('#game-cancel').addEventListener('click', async () => {
  if (!gameJob) return;
  try { await postJSON(`/api/game/jobs/${encodeURIComponent(gameJob.id)}/cancel`, {}); } catch (e) { log(e.message, 'error'); }
});
$('#game-zip').addEventListener('click', async () => {
  try {
    const res = await fetch('/api/game/download', { headers: { Authorization: `Bearer ${token}` } });
    if (!res.ok) throw new Error(`Nedlasting feilet (HTTP ${res.status})`);
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement('a'), { href: url, download: 'mitt-3d-spill.zip' });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (e) { log(e.message, 'error'); }
});

// ================================================================= settings drawer & push
const openSettings = () => { $('#drawer').hidden = false; $('#log').scrollTop = $('#log').scrollHeight; };
const closeSettings = () => { $('#drawer').hidden = true; };
$('#open-settings').addEventListener('click', openSettings);
$('#close-settings').addEventListener('click', closeSettings);
$('#drawer').addEventListener('click', (e) => { if (e.target.id === 'drawer') closeSettings(); });
$('#logout').addEventListener('click', logout);

function b64ToBytes(b64) {
  const s = atob((b64 + '='.repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/'));
  return Uint8Array.from(s, (c) => c.charCodeAt(0));
}
$('#wa-test').addEventListener('click', async () => {
  try { await postJSON('/api/whatsapp/test', {}); log('WhatsApp-testmelding sendt', 'ok'); }
  catch (e) { log(`WhatsApp: ${e.message}`, 'error'); }
});
$('#push').addEventListener('click', async () => {
  try {
    if (!('serviceWorker' in navigator) || !('PushManager' in window))
      return log('Push krever at appen er lagt til på Hjem-skjermen (iOS 16.4+)', 'warn');
    if (!state.vapid_public_key) return log('Serveren mangler VAPID-nøkler', 'warn');
    if (await Notification.requestPermission() !== 'granted') return log('Varsler ble ikke tillatt', 'warn');
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription() ||
      await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(state.vapid_public_key) });
    await postJSON('/api/push/subscribe', sub.toJSON());
    const r = await postJSON('/api/push/test', {});
    $('#push').textContent = 'Aktivert'; log(`Varsler aktivert (${r.sent} enhet)`, 'ok');
  } catch (e) { log(`Push: ${e.message}`, 'error'); }
});

// ================================================================= login / boot
function logout() { store.del('jarvis.token'); token = null; ws?.close(); stopSpeaking(); closeSettings(); $('#login').showModal(); }
$('#login-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  token = $('#token').value.trim();
  try { await refresh(); store.set('jarvis.token', token); $('#login').close(); connectLive(); }
  catch (err) { $('#login-err').textContent = err.message; }
});

async function refresh() {
  state = { ...state, ...(await api('/api/state')) };
  tick(); renderDevices(); setTotals(state.totals);
  if (state.report) showReport(state.report);
  const canHear = Boolean(SR) || Boolean(state.features.stt);
  $('#mic').disabled = !canHear;
  $('#mic').title = canHear ? 'Snakk med Jarvis' : 'Nettleseren mangler talegjenkjenning';
  $('#features').textContent = Object.entries(state.features).filter(([, v]) => v).map(([k]) => k).join(' · ') || 'ingen';
  loadWeather(); loadCalendar(); loadToggles(); loadGame();
  if (state.features.email_send && !$('#chat .draft')) loadDrafts();
}
setInterval(() => token && loadWeather(), 10 * 60e3);
setInterval(() => token && loadCalendar(), 5 * 60e3);

if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
if (!token) $('#login').showModal();
else refresh().then(connectLive).catch((e) => log(e.message, 'error'));
