// talão — one photo in, one printed slip out.
"use strict";

const $ = (selector) => document.querySelector(selector);
const body = document.body;
const els = {
  drop: $("#drop"), file: $("#fileInput"), photo: $("#photo"), photoImg: $("#photoImg"),
  photoCaption: $("#photoCaption"), status: $("#status"), slip: $("#slip"), actions: $("#actions"),
  items: $("#itemsToggle"), modelButton: $("#modelButton"), modelName: $("#modelName"), menu: $("#modelMenu"),
  archive: $("#archive"), archiveList: $("#archiveList"),
};
const ARCHIVE_KEY = "talao.archive.v1";
const ARCHIVE_SIZE = 24;
const PREFS_KEY = "talao.prefs.v1";
const prefs = (() => {
  try { const raw = localStorage.getItem(PREFS_KEY); const value = raw ? JSON.parse(raw) : {}; return value && typeof value === "object" ? value : {}; } catch { return {}; }
})();
const ACCEPTED = ["image/jpeg", "image/png", "image/webp"];
const FIELD_LABELS = {
  company: "emitente", nif_seller: "nif", date: "data", invoice_number: "fatura nº",
  nif_buyer: "nif cliente", address: "morada", total: "total", iva_amount: "iva",
};

let status = null;      // last /api/status
let current = null;     // the record on the slip
let photoUrl = null;
let timer = null;

// ---------- small helpers ----------
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const seconds = (value) => `${Number(value).toFixed(1).replace(".", ",")} s`;

function storageGet(key, fallback) {
  try { const raw = localStorage.getItem(key); return raw ? JSON.parse(raw) : fallback; } catch { return fallback; }
}
function storageSet(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); return true; } catch { return false; }
}

function toast(message) {
  const node = document.createElement("div");
  node.className = "toast";
  node.textContent = message;
  document.body.append(node);
  setTimeout(() => node.remove(), 2300);
}

// Portuguese tax ID checksum (same rule as src/invoice_nif_fallback.py).
function nifValid(value) {
  const digits = String(value || "").replace(/\D/g, "");
  if (digits.length !== 9 || new Set(digits).size === 1) return false;
  let sum = 0;
  for (let i = 0; i < 8; i += 1) sum += Number(digits[i]) * (9 - i);
  let check = 11 - (sum % 11);
  if (check >= 10) check = 0;
  return Number(digits[8]) === check;
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  let payload = null;
  try { payload = await response.json(); } catch { /* not JSON */ }
  if (!response.ok) throw new Error(payload?.error || `Erro ${response.status}`);
  return payload;
}

// ---------- model / server status ----------
function modelById(id) { return status?.models.find((m) => m.id === id); }

function renderStatus() {
  if (!status) return;
  const served = modelById(status.served);
  body.dataset.server = status.switching ? "switching" : status.server_running ? (served ? "up" : "unknown") : "down";
  els.modelName.textContent = status.switching
    ? `a carregar ${status.switching}…`
    : served ? served.name : status.server_running ? "modelo desconhecido" : "servidor parado";
  els.modelButton.title = served ? served.note : "Escolhe um modelo para o arrancar";
  if (!els.menu.hidden) renderMenu();
}

function renderMenu() {
  const canSwitch = status?.can_switch && !status.switching && !status.busy && body.dataset.state !== "reading";
  els.menu.innerHTML = status.models.map((m) => {
    const serving = m.id === status.served;
    const disabled = !m.available || (!serving && !canSwitch);
    return `<li><button type="button" role="option" data-model="${m.id}" aria-selected="${serving}" ${disabled ? "disabled" : ""}>
      <span class="name">${escapeHtml(m.name)}</span>
      <span class="tag">${serving ? "a servir" : m.available ? "" : "em falta"}</span>
      <span class="note">${escapeHtml(m.note)}</span></button></li>`;
  }).join("") + `<li class="foot">${status.can_switch
    ? "trocar fecha o llama-server e arranca o escolhido (~1 min)"
    : "só o computador que corre a app pode trocar de modelo"}</li>`;
}

async function refreshStatus() {
  try { status = await api("/api/status"); } catch { status = status && { ...status, server_running: false, served: null }; }
  renderStatus();
}

function toggleMenu(open = els.menu.hidden) {
  if (open && !status) return;
  els.menu.hidden = !open;
  els.modelButton.setAttribute("aria-expanded", String(open));
  if (open) { renderMenu(); els.menu.querySelector("button:not(:disabled)")?.focus(); }
}

async function switchModel(id) {
  toggleMenu(false);
  if (id === status?.served) return;
  const model = modelById(id);
  status = { ...status, switching: model.name };
  renderStatus();
  setStatus(`a fechar o modelo atual e a carregar <b>${escapeHtml(model.name)}</b>… pode levar um minuto`);
  try {
    status = { ...(await api("/api/model", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }),
    })), can_switch: status.can_switch };
    setStatus(`<b>${escapeHtml(model.name)}</b> pronto.`);
    toast(`${model.name} pronto`);
  } catch (error) {
    setStatus(`<span class="err">${escapeHtml(error.message)}</span>`);
  }
  await refreshStatus();
}

// ---------- reading ----------
function setStatus(html) { els.status.innerHTML = html; }

function setState(state) {
  body.dataset.state = state;
  if (state !== "done" && typeof setMagnifying === "function" && magnifying) setMagnifying(false);
  if (state !== "done") { clearTimeout(printTimer); body.classList.remove("printing"); }
  if (state !== "reading" && timer) { clearInterval(timer); timer = null; }
}

// The photo as the model read it: EXIF orientation applied (as the browser shows
// it), then the server's turn (rotation_ccw, counterclockwise, as PIL's ROTATE_90).
async function uprightCanvas(file, rotationCcw, maxSide) {
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const width = Math.round(bitmap.width * scale);
  const height = Math.round(bitmap.height * scale);
  const turned = rotationCcw === 90 || rotationCcw === 270;
  const canvas = document.createElement("canvas");
  canvas.width = turned ? height : width;
  canvas.height = turned ? width : height;
  const context = canvas.getContext("2d");
  context.translate(canvas.width / 2, canvas.height / 2);
  context.rotate((-rotationCcw * Math.PI) / 180);
  context.drawImage(bitmap, -width / 2, -height / 2, width, height);
  bitmap.close?.();
  return canvas;
}

// rotation_ccw as the reader sees it: counter-clockwise ↺, clockwise ↻.
const turnLabel = (ccw) => ({ 90: "90° ↺", 180: "180°", 270: "90° ↻" }[ccw] || `${ccw}°`);

async function isLandscape(file) {
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const landscape = bitmap.width > bitmap.height;
    bitmap.close?.();
    return landscape;
  } catch { return false; }
}

async function makeThumb(file, rotationCcw = 0) {
  try { return (await uprightCanvas(file, rotationCcw, 480)).toDataURL("image/jpeg", 0.7); } catch { return ""; }
}

async function uprightPhotoUrl(file, rotationCcw) {
  try {
    const canvas = await uprightCanvas(file, rotationCcw, 2400);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
    return blob ? URL.createObjectURL(blob) : null;
  } catch { return null; }
}

function showPhoto(src, caption) {
  if (photoUrl && photoUrl !== src) URL.revokeObjectURL(photoUrl);
  photoUrl = src.startsWith("blob:") ? src : null;
  els.photoImg.src = src;
  els.photo.hidden = false;
  els.photoCaption.innerHTML = caption;
  if (typeof magnifying !== "undefined" && magnifying) lens.style.backgroundImage = `url("${src}")`;
}

// ---------- the photo: a loupe to hold, and a full-size viewer ----------
// The photo is always shown whole. The loupe button (or L) puts a loupe in
// your hand: the pointer becomes a small loupe, and over the photo a real one
// magnifies the photo itself (the full-resolution file, not the shrunken
// picture); the wheel changes how much. On a touch screen the glass sits above
// the finger, so the finger does not hide what it magnifies. Without the loupe,
// a click (a tap) opens the photo at its own size, scrolling.
const lens = $("#lens");
const viewer = $("#viewer");
const viewerImg = $("#viewerImg");
const loupeButton = $("#loupeButton");
const LENS_SIZE = 210;
const LENS_BORDER = 5;
const TOUCH_LIFT = 130; // px above the finger
let zoom = 3;
let lastLensEvent = null;
let magnifying = false;

function renderPhotoHint() {
  const hint = $("#photoHint");
  const touch = window.matchMedia?.("(pointer: coarse)").matches;
  hint.textContent = magnifying
    ? (touch ? "arrasta o dedo na foto · toca na lupa para a largar" : "roda para mais ou menos zoom · Esc ou L para largar a lupa")
    : (touch ? "toca na lupa para ampliar · toca na foto para a ver em grande"
             : "clica na lupa (ou L) para ampliar · clica na foto para a ver em grande");
}

function setMagnifying(on) {
  magnifying = on;
  body.classList.toggle("magnifying", on);
  loupeButton.setAttribute("aria-pressed", String(on));
  loupeButton.title = on ? "Largar a lupa (L)" : "Pegar na lupa (L)";
  if (on) {
    lens.style.setProperty("--lens", `${LENS_SIZE}px`);
    lens.style.backgroundImage = `url("${els.photoImg.currentSrc || els.photoImg.src}")`;
  } else {
    lens.hidden = true;
  }
  renderPhotoHint();
}

function placeLens(event) {
  const image = els.photoImg;
  const box = image.getBoundingClientRect();
  const lift = event.pointerType === "touch" ? TOUCH_LIFT : 0;
  const x = event.clientX - box.left;
  const y = event.clientY - lift - box.top;
  if (!magnifying || !image.src || !viewer.hidden || x < 0 || y < 0 || x > box.width || y > box.height) {
    lens.hidden = true;
    return;
  }
  lastLensEvent = event;
  lens.hidden = false;
  lens.style.left = `${event.clientX}px`;
  lens.style.top = `${event.clientY - lift}px`;
  const centre = LENS_SIZE / 2 - LENS_BORDER;
  lens.style.backgroundSize = `${box.width * zoom}px ${box.height * zoom}px`;
  lens.style.backgroundPosition = `${centre - x * zoom}px ${centre - y * zoom}px`;
  lens.dataset.zoom = `${String(Math.round(zoom * 10) / 10).replace(".", ",")}×`;
}

loupeButton.addEventListener("click", (event) => {
  event.stopPropagation();
  setMagnifying(!magnifying);
});
els.photoImg.addEventListener("pointerdown", (event) => {
  if (!magnifying) return;
  if (event.pointerType === "touch") {
    try { els.photoImg.setPointerCapture(event.pointerId); } catch { /* ignore */ }
  }
  placeLens(event);
});
els.photoImg.addEventListener("pointermove", (event) => {
  if (event.pointerType !== "touch" || event.buttons) placeLens(event);
});
els.photoImg.addEventListener("pointerleave", (event) => { if (event.pointerType !== "touch") lens.hidden = true; });
els.photoImg.addEventListener("pointerup", (event) => { if (event.pointerType === "touch") lens.hidden = true; });
els.photoImg.addEventListener("wheel", (event) => {
  if (!magnifying || lens.hidden) return;
  event.preventDefault();
  zoom = Math.min(8, Math.max(1.5, zoom * (event.deltaY < 0 ? 1.2 : 1 / 1.2)));
  placeLens(lastLensEvent || event);
}, { passive: false });

function openViewer() {
  if (!els.photoImg.src) return;
  lens.hidden = true;
  viewerImg.src = els.photoImg.src;
  viewer.classList.remove("fit");
  $("#viewerFit").textContent = "ajustar ao ecrã";
  viewer.hidden = false;
  viewer.scrollTop = 0;
  document.documentElement.style.overflow = "hidden";
  $("#viewerClose").focus();
}
function closeViewer() {
  viewer.hidden = true;
  document.documentElement.style.overflow = "";
}
els.photoImg.addEventListener("click", () => { if (!magnifying) openViewer(); });
viewerImg.addEventListener("click", closeViewer);
$("#viewerClose").addEventListener("click", closeViewer);
$("#viewerFit").addEventListener("click", () => {
  const fit = viewer.classList.toggle("fit");
  $("#viewerFit").textContent = fit ? "tamanho real" : "ajustar ao ecrã";
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !viewer.hidden) { closeViewer(); return; }
  if (event.key === "Escape" && magnifying) { setMagnifying(false); return; }
  const typing = event.target.closest?.("input, textarea, [contenteditable]");
  if (!typing && !event.ctrlKey && !event.metaKey && !event.altKey && (event.key === "l" || event.key === "L")
      && !els.photo.hidden && body.dataset.state !== "reading") {
    setMagnifying(!magnifying);
  }
});
renderPhotoHint();

async function readFile(file) {
  if (!file) return;
  if (body.dataset.state === "reading" || status?.switching) { toast("Espera que acabe."); return; }
  if (!ACCEPTED.includes(file.type)) { toast("Usa uma foto JPG, PNG ou WebP."); return; }
  if (file.size > 25 * 1024 * 1024) { toast("A imagem tem mais de 25 MB."); return; }
  toggleMenu(false);
  const served = modelById(status?.served);
  const withItems = els.items.checked;
  showPhoto(URL.createObjectURL(file), `<span>${escapeHtml(file.name || "imagem colada")}</span><span>${Math.round(file.size / 1024)} KB</span>`);
  els.slip.hidden = true;
  els.actions.hidden = true;
  setState("reading");
  const started = performance.now();
  // The server turns a landscape photo upright before reading it (a small
  // orientation classifier; the invoice model only when that one is unsure).
  const landscape = await isLandscape(file);
  const tick = () => setStatus(`${landscape ? "foto na horizontal: a endireitar · " : ""}a ler${withItems ? " campos e artigos" : ""} com <b>${escapeHtml(served?.name ?? "o modelo")}</b> · ${seconds((performance.now() - started) / 1000)}`);
  tick();
  timer = setInterval(tick, 100);
  try {
    const result = await api(`/api/extract?items=${withItems ? 1 : 0}`, {
      method: "POST", headers: { "Content-Type": file.type }, body: file,
    });
    current = {
      id: `${Date.now()}`, when: new Date().toISOString(), name: file.name || "imagem colada",
      thumb: await makeThumb(file, result.rotation), ...result,
    };
    if (result.rotation) {
      const upright = await uprightPhotoUrl(file, result.rotation);
      if (upright) {
        showPhoto(upright, `<span>${escapeHtml(current.name)}</span><span>endireitada · ${turnLabel(result.rotation)}</span>`);
      }
    }
    setState("done");
    const fixed = result.rotation === 180 ? " · estava de pernas para o ar, endireitei-a"
      : result.rotation ? " · estava deitada, endireitei-a" : "";
    setStatus(`lido em <b>${seconds(result.seconds.total)}</b>${fixed}`);
    renderSlip(current, true);
    saveToArchive(current);
  } catch (error) {
    setState("error");
    setStatus(`<span class="err">${escapeHtml(error.message)}</span>`);
    refreshStatus();
  }
}

// ---------- the slip ----------
function editable(field, value, tag = "span", extra = "") {
  return `<${tag} data-field="${field}" contenteditable="true" spellcheck="false" ${extra}>${escapeHtml(value)}</${tag}>`;
}

function nifCheck(value) {
  if (!value) return "";
  return nifValid(value) ? `<span class="check ok">✓ válido</span>` : `<span class="check bad">✕ inválido</span>`;
}

function renderSlip(record, animate) {
  const f = record.fields;
  const items = record.items;
  const check = record.items_check;
  let itemsHtml = "";
  if (items) {
    itemsHtml = `<hr class="perf">
      <div class="items-head"><p class="label">artigos · ${items.length}</p>${record.receipt_category ? `<span class="cat">${escapeHtml(record.receipt_category)}</span>` : ""}</div>
      ${items.length ? `<ol class="items">${items.map((item) => {
        // Only what the line does not already say: a quantity not printed at its
        // start, and a category other than the receipt's.
        const quantity = item.quantity && !["1", "1,000", "1.000"].includes(item.quantity)
          && !item.description.startsWith(`${item.quantity} `) ? `${item.quantity} ×` : "";
        const category = item.category && item.category !== record.receipt_category ? item.category : "";
        const sub = [quantity, category].filter(Boolean).join(" · ");
        return `<li><span class="desc">${escapeHtml(item.description)}</span><span class="lead"></span><span class="amt">${escapeHtml(item.amount || "—")}</span>
          ${sub ? `<span class="sub">${escapeHtml(sub)}</span>` : ""}</li>`;
      }).join("")}</ol>` : `<p class="items-empty">Não encontrei linhas de artigos.</p>`}`;
  }
  let stamp = "";
  if (check && check.matches_total === true) {
    stamp = `<div class="stamp on" title="A soma dos artigos é igual ao total">confere</div>`;
  } else if (check && check.matches_total === false) {
    stamp = `<div class="stamp on miss" title="A soma dos artigos não é igual ao total (descontos ou uma linha mal lida)">não bate<small>soma ${escapeHtml(check.items_sum)}</small></div>`;
  }
  const meta = [
    `${escapeHtml(record.model.name)}`,
    `${seconds(record.seconds.total)}`,
    record.rotation ? `endireitada ${turnLabel(record.rotation)}` : "",
    new Date(record.when).toLocaleString("pt-PT", { dateStyle: "short", timeStyle: "short" }),
  ].filter(Boolean).map((part) => `<span>${part}</span>`).join("");

  els.slip.innerHTML = `
    <p class="label">${FIELD_LABELS.company}</p>
    ${editable("company", f.company, "h2", 'class="company"')}
    <dl class="facts">
      <div><dt>${FIELD_LABELS.nif_seller}</dt><dd>${editable("nif_seller", f.nif_seller)}<span data-check="nif_seller">${nifCheck(f.nif_seller)}</span></dd></div>
      <div><dt>${FIELD_LABELS.date}</dt><dd>${editable("date", f.date)}</dd></div>
      <div><dt>${FIELD_LABELS.invoice_number}</dt><dd>${editable("invoice_number", f.invoice_number)}</dd></div>
      <div><dt>${FIELD_LABELS.nif_buyer}</dt><dd>${editable("nif_buyer", f.nif_buyer)}<span data-check="nif_buyer">${nifCheck(f.nif_buyer)}</span></dd></div>
      <div class="wide"><dt>${FIELD_LABELS.address}</dt><dd>${editable("address", f.address)}</dd></div>
    </dl>
    ${itemsHtml}
    <hr class="perf">
    <div class="sum">
      <p class="label">total</p>
      <p class="total">${editable("total", f.total)}<span class="eur">€</span></p>
      <p class="vat"><span class="label">iva</span>${editable("iva_amount", f.iva_amount)}</p>
      ${stamp}
    </div>
    <p class="meta">${meta}</p>`;
  els.slip.hidden = false;
  els.slip.classList.remove("printing", "torn");
  body.classList.remove("printing");
  if (animate) printSlip();
  else {
    els.slip.classList.add("torn");
    els.slip.style.setProperty("--stamp-delay", "0s");
    els.actions.hidden = false;
  }
}

// The slip comes out of the printer line by line: the longer the receipt, the
// longer it prints (about a line of thermal paper every 8 px), then it is torn
// off the roll and the stamp lands on it.
let printTimer = null;
function printSlip() {
  clearTimeout(printTimer);
  els.actions.hidden = true;
  const height = els.slip.offsetHeight;
  const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const ms = still ? 0 : Math.round(Math.min(3800, Math.max(1100, height * 2.3)));
  els.slip.style.setProperty("--print-ms", `${ms}ms`);
  const steps = Math.max(12, Math.round(height / 8));
  els.slip.style.setProperty("--print-steps", String(steps));
  // The stamp element exists from the start, so its delay counts from now.
  const stampAt = ms + 550;
  els.slip.style.setProperty("--stamp-delay", `${stampAt}ms`);
  void els.slip.offsetWidth;
  els.slip.classList.add("printing");
  body.classList.add("printing");
  if (ms) sound.print(ms, steps);
  const stamped = Boolean(els.slip.querySelector(".stamp.on"));
  printTimer = setTimeout(() => {
    body.classList.remove("printing");
    els.slip.classList.remove("printing");
    els.slip.classList.add("torn");
    els.actions.hidden = false;
    if (ms) sound.tear();
    // The stamp lands at about 60% of its 0.32 s animation.
    if (ms && stamped) printTimer = setTimeout(() => sound.stamp(), 550 + 190);
  }, ms);
}

// ---------- sound: a thermal printer, made in the browser (Web Audio) ----------
const sound = (() => {
  let context = null;
  let noise = null;
  const enabled = () => prefs.sound !== false;

  function ready() {
    if (!enabled()) return null;
    try {
      context ??= new (window.AudioContext || window.webkitAudioContext)();
      if (context.state === "suspended") context.resume();
      if (!noise) {
        noise = context.createBuffer(1, context.sampleRate, context.sampleRate);
        const data = noise.getChannelData(0);
        for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1;
      }
      return context;
    } catch { return null; }
  }

  function noiseSource(ctx) {
    const source = ctx.createBufferSource();
    source.buffer = noise;
    source.loop = true;
    return source;
  }

  return {
    // Motor hum plus one head "tick" per printed line.
    print(ms, steps) {
      const ctx = ready();
      if (!ctx) return;
      const start = ctx.currentTime + 0.02;
      const duration = ms / 1000;
      const end = start + duration;
      const master = ctx.createGain();
      master.gain.value = 0.55;
      master.connect(ctx.destination);

      const motor = ctx.createOscillator();
      motor.type = "sawtooth";
      motor.frequency.setValueAtTime(88, start);
      motor.frequency.linearRampToValueAtTime(96, end);
      const motorFilter = ctx.createBiquadFilter();
      motorFilter.type = "lowpass";
      motorFilter.frequency.value = 380;
      const motorGain = ctx.createGain();
      motorGain.gain.setValueAtTime(0, start);
      motorGain.gain.linearRampToValueAtTime(0.05, start + 0.06);
      motorGain.gain.setValueAtTime(0.05, end - 0.06);
      motorGain.gain.linearRampToValueAtTime(0, end);
      motor.connect(motorFilter).connect(motorGain).connect(master);
      motor.start(start);
      motor.stop(end + 0.05);

      const head = noiseSource(ctx);
      const headFilter = ctx.createBiquadFilter();
      headFilter.type = "bandpass";
      headFilter.frequency.value = 3200;
      headFilter.Q.value = 0.8;
      const headGain = ctx.createGain();
      headGain.gain.setValueAtTime(0.0001, start);
      const step = duration / steps;
      for (let i = 0; i < steps; i += 1) {
        const t = start + i * step;
        headGain.gain.setValueAtTime(0.0001, t);
        headGain.gain.linearRampToValueAtTime(0.16 + Math.random() * 0.1, t + 0.003);
        headGain.gain.exponentialRampToValueAtTime(0.0001, t + Math.min(step * 0.75, 0.028));
      }
      head.connect(headFilter).connect(headGain).connect(master);
      head.start(start);
      head.stop(end + 0.05);
    },

    // A short paper rip: noise swept downwards, with a crackle.
    tear() {
      const ctx = ready();
      if (!ctx) return;
      const start = ctx.currentTime + 0.01;
      const rip = noiseSource(ctx);
      const filter = ctx.createBiquadFilter();
      filter.type = "bandpass";
      filter.Q.value = 1.4;
      filter.frequency.setValueAtTime(5200, start);
      filter.frequency.exponentialRampToValueAtTime(1300, start + 0.24);
      const gain = ctx.createGain();
      gain.gain.setValueAtTime(0.0001, start);
      for (let i = 0; i < 9; i += 1) {
        const t = start + i * 0.026;
        gain.gain.linearRampToValueAtTime(0.35 + Math.random() * 0.25, t + 0.006);
        gain.gain.linearRampToValueAtTime(0.08, t + 0.02);
      }
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.3);
      rip.connect(filter).connect(gain).connect(ctx.destination);
      rip.start(start);
      rip.stop(start + 0.32);
    },

    // The rubber stamp: a low thud and a dry click.
    stamp() {
      const ctx = ready();
      if (!ctx) return;
      const start = ctx.currentTime + 0.005;
      const thud = ctx.createOscillator();
      thud.type = "sine";
      thud.frequency.setValueAtTime(150, start);
      thud.frequency.exponentialRampToValueAtTime(48, start + 0.14);
      const thudGain = ctx.createGain();
      thudGain.gain.setValueAtTime(0.5, start);
      thudGain.gain.exponentialRampToValueAtTime(0.0001, start + 0.18);
      thud.connect(thudGain).connect(ctx.destination);
      thud.start(start);
      thud.stop(start + 0.2);
      const click = noiseSource(ctx);
      const clickFilter = ctx.createBiquadFilter();
      clickFilter.type = "highpass";
      clickFilter.frequency.value = 1800;
      const clickGain = ctx.createGain();
      clickGain.gain.setValueAtTime(0.25, start);
      clickGain.gain.exponentialRampToValueAtTime(0.0001, start + 0.025);
      click.connect(clickFilter).connect(clickGain).connect(ctx.destination);
      click.start(start);
      click.stop(start + 0.03);
    },

    // Crumpling: a burst of dry crackles. Unfolding: fewer, softer ones.
    crumple() { this.crackle(16, 0.38, 0.32, 1800, 6200); },
    unfold() { this.crackle(7, 0.45, 0.16, 900, 3200); },
    crackle(count, span, loudness, low, high) {
      const ctx = ready();
      if (!ctx) return;
      const start = ctx.currentTime + 0.01;
      for (let i = 0; i < count; i += 1) {
        const t = start + Math.random() * span;
        const source = noiseSource(ctx);
        const filter = ctx.createBiquadFilter();
        filter.type = "bandpass";
        filter.frequency.value = low + Math.random() * (high - low);
        filter.Q.value = 1.2 + Math.random() * 2;
        const gain = ctx.createGain();
        gain.gain.setValueAtTime(0.0001, t);
        gain.gain.linearRampToValueAtTime(loudness * (0.5 + Math.random() * 0.5), t + 0.004);
        gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.03 + Math.random() * 0.05);
        source.connect(filter).connect(gain).connect(ctx.destination);
        source.start(t, Math.random() * 0.5);
        source.stop(t + 0.1);
      }
    },

    // Browsers allow audio only after a user gesture; unlock on the first one.
    unlock() { ready(); },
  };
})();

els.slip.addEventListener("input", (event) => {
  const field = event.target.closest("[data-field]")?.dataset.field;
  if (!field || !current) return;
  current.fields[field] = event.target.textContent.trim();
  const checkSlot = els.slip.querySelector(`[data-check="${field}"]`);
  if (checkSlot) checkSlot.innerHTML = nifCheck(current.fields[field]);
  current.edited = true;
  saveToArchive(current);
});
els.slip.addEventListener("paste", (event) => { // keep edits plain text
  if (!event.target.closest("[data-field]")) return;
  event.preventDefault();
  event.stopPropagation();
  document.execCommand("insertText", false, (event.clipboardData?.getData("text/plain") || "").replace(/\s+/g, " "));
});
els.slip.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && event.target.matches("[data-field]")) { event.preventDefault(); event.target.blur(); }
});

// ---------- export ----------
function exportRecord(record) {
  return {
    fields: record.fields, items: record.items, receipt_category: record.receipt_category,
    items_check: record.items_check, model: record.model.id, file: record.name, read_at: record.when,
    edited: Boolean(record.edited),
  };
}

$("#copyJson").addEventListener("click", async () => {
  if (!current) return;
  const text = JSON.stringify(exportRecord(current), null, 2);
  try { await navigator.clipboard.writeText(text); toast("JSON copiado"); } catch {
    const area = Object.assign(document.createElement("textarea"), { value: text });
    document.body.append(area); area.select(); document.execCommand("copy"); area.remove(); toast("JSON copiado");
  }
});

$("#downloadCsv").addEventListener("click", () => {
  if (!current) return;
  const cell = (value) => (/[;"\n]/.test(String(value ?? "")) ? `"${String(value).replace(/"/g, '""')}"` : String(value ?? ""));
  const rows = [["campo", "valor"], ...Object.entries(FIELD_LABELS).map(([key, label]) => [label, current.fields[key]])];
  if (current.items) {
    rows.push([], ["artigo", "quantidade", "valor", "categoria"]);
    current.items.forEach((item) => rows.push([item.description, item.quantity, item.amount, item.category]));
  }
  const csv = "﻿" + rows.map((row) => row.map(cell).join(";")).join("\r\n");
  const link = Object.assign(document.createElement("a"), {
    href: URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" })),
    download: `${(current.fields.company || "fatura").replace(/[^\p{L}\p{N}]+/gu, "-").slice(0, 40)}-${current.fields.date || "sem-data"}.csv`,
  });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});

$("#again").addEventListener("click", () => {
  current = null;
  els.slip.hidden = true;
  els.actions.hidden = true;
  els.photo.hidden = true;
  setStatus("");
  setState("empty");
  els.file.value = "";
  window.scrollTo({ top: 0, behavior: "smooth" });
});

// ---------- archive (this browser only) ----------
function loadArchive() { const list = storageGet(ARCHIVE_KEY, []); return Array.isArray(list) ? list : []; }

function saveToArchive(record) {
  let list = loadArchive().filter((entry) => entry.id !== record.id);
  list.unshift(record);
  list = list.slice(0, ARCHIVE_SIZE);
  // Drop the oldest entries until it fits the browser's storage.
  while (list.length && !storageSet(ARCHIVE_KEY, list)) list.pop();
  renderArchive();
}

function renderArchive() {
  const list = loadArchive();
  els.archive.hidden = list.length === 0;
  els.archiveList.innerHTML = list.map((entry) => `
    <li><button type="button" data-id="${escapeHtml(entry.id)}" title="${escapeHtml(entry.name)}">
      ${entry.thumb ? `<img src="${entry.thumb}" alt="">` : `<img alt="">`}
      <span class="a-company">${escapeHtml(entry.fields.company || "sem emitente")}</span>
      <span class="a-meta"><span>${escapeHtml(entry.fields.date || "—")}</span><b>${escapeHtml(entry.fields.total || "—")} €</b></span>
    </button></li>`).join("");
}

els.archiveList.addEventListener("click", (event) => {
  const id = event.target.closest("[data-id]")?.dataset.id;
  const entry = loadArchive().find((item) => item.id === id);
  if (!entry || body.dataset.state === "reading") return;
  current = entry;
  if (entry.thumb) showPhoto(entry.thumb, `<span>${escapeHtml(entry.name)}</span><span>do arquivo</span>`);
  else els.photo.hidden = true;
  setState("done");
  setStatus(`do arquivo · lido com <b>${escapeHtml(entry.model.name)}</b>`);
  renderSlip(entry, true);
  window.scrollTo({ top: 0, behavior: "smooth" });
});

$("#clearArchive").addEventListener("click", () => {
  if (!confirm("Apagar o arquivo deste browser?")) return;
  try { localStorage.removeItem(ARCHIVE_KEY); } catch { /* ignore */ }
  renderArchive();
});

// ---------- input: pick, drop, paste ----------
els.file.addEventListener("change", () => readFile(els.file.files[0]));

let dragDepth = 0;
window.addEventListener("dragenter", (event) => {
  if (!event.dataTransfer?.types.includes("Files")) return;
  dragDepth += 1; body.classList.add("dragging");
});
window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) body.classList.remove("dragging"); });
window.addEventListener("dragover", (event) => event.preventDefault());
window.addEventListener("drop", (event) => {
  event.preventDefault();
  dragDepth = 0; body.classList.remove("dragging");
  readFile(event.dataTransfer?.files?.[0]);
});
window.addEventListener("paste", (event) => {
  if (event.target.closest?.("[contenteditable]")) return;
  const file = [...(event.clipboardData?.files || [])].find((item) => item.type.startsWith("image/"));
  if (file) readFile(file);
});

// ---------- menu ----------
els.modelButton.addEventListener("click", () => toggleMenu());
els.menu.addEventListener("click", (event) => {
  const button = event.target.closest("[data-model]");
  if (button && !button.disabled) switchModel(button.dataset.model);
});
document.addEventListener("click", (event) => {
  if (!els.menu.hidden && !event.target.closest(".model")) toggleMenu(false);
});
document.addEventListener("keydown", (event) => { if (event.key === "Escape") toggleMenu(false); });

// ---------- start ----------
if (typeof prefs.items === "boolean") els.items.checked = prefs.items;
els.items.addEventListener("change", () => { prefs.items = els.items.checked; storageSet(PREFS_KEY, prefs); });

const soundButton = $("#soundToggle");
function renderSound() {
  const on = prefs.sound !== false;
  soundButton.setAttribute("aria-pressed", String(on));
  soundButton.title = on ? "Desligar o som da impressora" : "Ligar o som da impressora";
}
soundButton.addEventListener("click", () => {
  prefs.sound = prefs.sound === false;
  storageSet(PREFS_KEY, prefs);
  renderSound();
  if (prefs.sound) { sound.unlock(); sound.stamp(); } // a small sample
});
renderSound();
["pointerdown", "keydown", "drop", "paste"].forEach((type) =>
  window.addEventListener(type, () => sound.unlock(), { once: true, capture: true }));

// ---------- the table: sample receipts around the empty page ----------
// Made-up shops; every total is the sum of its lines.
const SCRAPS = [
  { shop: "padaria do largo", meta: "fatura simplificada", lines: [["pão de forma", "1,85"], ["croissant ×2", "2,40"], ["galão", "1,10"]], total: "5,35",
    x: "-1%", y: "9%", r: "6deg", d: .8, w: "188px", o: .6, push: ["-50px", "-30px"] },
  { shop: "mercearia rosa", meta: "fatura · 2026", lines: [["maçãs", "2,13"], ["leite meio-gordo", "0,89"], ["arroz agulha", "1,29"], ["ovos (12)", "2,79"]], total: "7,10",
    x: "4%", y: "60%", r: "-9deg", d: .55, w: "200px", o: .55, push: ["-60px", "40px"], stamp: true, desktopOnly: true },
  { shop: "café central", meta: "talão", lines: [["bica", "0,80"], ["pastel de nata", "1,20"], ["água 0,5", "0,90"]], total: "2,90",
    x: "79%", y: "11%", r: "9deg", d: .95, w: "176px", o: .62, push: ["60px", "-40px"] },
  { shop: "farmácia avenida", meta: "fatura-recibo", lines: [["paracetamol", "2,45"], ["protetor solar", "12,90"]], total: "15,35",
    x: "86%", y: "50%", r: "-7deg", d: .5, w: "184px", o: .5, push: ["70px", "20px"], desktopOnly: true },
  { shop: "livraria do bairro", meta: "fatura simplificada", lines: [["caderno A5", "3,50"], ["lápis HB ×3", "1,80"]], total: "5,30",
    x: "33%", y: "79%", r: "5deg", d: .35, w: "182px", o: .5, push: ["-20px", "70px"], desktopOnly: true },
  { shop: "bomba da estrada", meta: "fatura", lines: [["gasóleo 21,6 l", "32,40"]], total: "32,40",
    x: "56%", y: "86%", r: "11deg", d: .3, w: "176px", o: .45, push: ["40px", "70px"] },
];

function renderTable() {
  const table = $("#table");
  if (!table) return;
  table.innerHTML = SCRAPS.map((s, i) => `
    <div class="scrap${s.desktopOnly ? " desktop-only" : ""}" data-index="${i}" style="--d:${s.d};--push-x:${s.push[0]};--push-y:${s.push[1]}">
      <div class="scrap-float">
        <div class="scrap-paper" style="--w:${s.w};--o:${s.o};--delay:${(0.15 + i * 0.11).toFixed(2)}s;--from-x:${i % 2 ? "40px" : "-40px"}">
          <span class="scrap-shop">${escapeHtml(s.shop)}</span>
          <span class="scrap-meta">${escapeHtml(s.meta)}</span>
          ${s.lines.map(([item, value]) => `<span class="scrap-line"><span>${escapeHtml(item)}</span><i></i><span>${value}</span></span>`).join("")}
          <span class="scrap-total"><span>total</span><b>${s.total} €</b></span>
          ${s.stamp ? `<span class="scrap-stamp">confere</span>` : ""}
          <span class="scrap-creases"></span>
        </div>
      </div>
    </div>`).join("");
  const fine = window.matchMedia?.("(pointer: fine)").matches;
  const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  startTablePhysics(table, still);
  if (!fine || still) return;
  // The receipts drift with the pointer, the nearer ones (larger --d) more.
  let frame = 0;
  window.addEventListener("pointermove", (event) => {
    if (frame || body.dataset.state !== "empty") return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      table.style.setProperty("--mx", ((event.clientX / window.innerWidth) * 2 - 1).toFixed(3));
      table.style.setProperty("--my", ((event.clientY / window.innerHeight) * 2 - 1).toFixed(3));
    });
  }, { passive: true });
}

// ---------- paper physics ----------
// Each receipt is a rigid body on the table. Dragging pulls the point you
// grabbed towards the pointer with a damped spring, so the force acts off
// centre and turns the paper (grab a corner and it swings round). Let go and
// it slides on with its momentum until the table's friction stops it, and it
// bounces softly off the screen edges. A crumpled ball is lighter on friction,
// rolls (its spin follows its speed) and bounces more.
function startTablePhysics(table, still) {
  const SPRING = 900;            // 1/s², pointer spring
  const SPRING_DAMPING = 42;     // 1/s, on the grabbed point's velocity
  const FLAT = { linear: 5.5, angular: 6, bounce: .35 };
  const BALL = { linear: 1.7, angular: 1.5, bounce: .62 };
  const HEADER = 70;
  let topZ = 1;
  let running = false;
  let last = 0;

  const bodies = [...table.querySelectorAll(".scrap")].map((node) => {
    const spec = SCRAPS[Number(node.dataset.index)];
    const paper = node.querySelector(".scrap-paper");
    const width = paper.offsetWidth || 190;
    const height = (paper.offsetHeight || 220) + 9; // with the torn edge
    const b = {
      node, paper, width, height,
      x: parseFloat(spec.x) / 100 * window.innerWidth + width / 2,   // centre, px
      y: parseFloat(spec.y) / 100 * window.innerHeight + height / 2,
      angle: parseFloat(spec.r) * Math.PI / 180,
      vx: 0, vy: 0, va: 0,
      held: null, crumpled: false, creased: false,
      inertia: (width * width + height * height) / 12,
    };
    shapePaper(b);
    paper.addEventListener("animationend", () => paper.classList.add("dealt"), { once: true });
    return b;
  });

  function place(b) {
    b.node.style.transform =
      `translate(${(b.x - b.width / 2).toFixed(1)}px, ${(b.y - b.height / 2).toFixed(1)}px) rotate(${b.angle.toFixed(4)}rad)`;
  }
  bodies.forEach(place);

  // One outline per state, all with the same angles, so clip-path morphs between
  // them: the flat sheet (the four corners are among the angles, so it stays
  // square), the crumpled ball, and the sheet smoothed out again, whose edges
  // keep small dents. Each crumpling adds folds and facets to the paper.
  function shapePaper(b) {
    if (!b.paper.offsetWidth) return; // hidden (a phone, or not on the empty page)
    const w = b.paper.offsetWidth;
    const h = b.paper.offsetHeight + 9;
    const cx = w / 2;
    const cy = h / 2;
    const corners = [[w, h], [0, h], [0, 0], [w, 0]].map(([px, py]) => Math.atan2(py - cy, px - cx));
    const count = 56;
    const angles = [...Array.from({ length: count }, (_, i) => -Math.PI + (i / count) * 2 * Math.PI), ...corners]
      .sort((a, c) => a - c);
    const radius = 0.4 * Math.min(w, h);
    // big lumps (low frequencies), small irregularity, and now and then a
    // corner where a fold sticks out; smoothed so the outline stays a ball
    const phase = Array.from({ length: 3 }, () => Math.random() * Math.PI * 2);
    const rough = angles.map(() => (Math.random() < .14 ? 1.07 + Math.random() * .05 : .96 + Math.random() * .05));
    const smooth = rough.map((value, i) => (rough[(i + rough.length - 1) % rough.length] + 2 * value + rough[(i + 1) % rough.length]) / 4);
    const flat = [];
    const ball = [];
    const dented = [];
    angles.forEach((theta, i) => {
      const cos = Math.cos(theta);
      const sin = Math.sin(theta);
      const reach = Math.min(Math.abs(cos) > 1e-6 ? cx / Math.abs(cos) : Infinity,
                             Math.abs(sin) > 1e-6 ? cy / Math.abs(sin) : Infinity);
      flat.push(`${(cx + cos * reach).toFixed(1)}px ${(cy + sin * reach).toFixed(1)}px`);
      const lumps = 1 + 0.07 * Math.sin(2 * theta + phase[0]) + 0.045 * Math.sin(3 * theta + phase[1])
        + 0.025 * Math.sin(5 * theta + phase[2]);
      const r = radius * lumps * (rough[i] > 1.06 ? rough[i] : smooth[i]);
      ball.push(`${(cx + cos * r).toFixed(1)}px ${(cy + sin * r).toFixed(1)}px`);
      const dent = reach * (1 - Math.random() * 0.025) - Math.random() * 1.5;
      dented.push(`${(cx + cos * dent).toFixed(1)}px ${(cy + sin * dent).toFixed(1)}px`);
    });
    b.paper.style.setProperty("--flat-shape", `polygon(${flat.join(",")})`);
    b.paper.style.setProperty("--ball-shape", `polygon(${ball.join(",")})`);
    b.paper.style.setProperty("--dented-shape", `polygon(${dented.join(",")})`);
    b.ballRadius = radius * 0.55;
  }

  // Folds: long lines at random angles, dark on one side and catching the light
  // on the other; some fan out from a point, as where a fist pressed the paper.
  function addFolds(b) {
    const fold = (angle, at, strength) =>
      `linear-gradient(${angle}deg, transparent calc(${at}% - 1.6px), rgba(0,0,0,${(.12 * strength).toFixed(3)}) ${at}%, ` +
      `rgba(255,255,255,${(.32 * strength).toFixed(3)}) calc(${at}% + .9px), transparent calc(${at}% + 3px))`;
    const added = [];
    for (let i = 0; i < 9; i += 1) added.push(fold(Math.round(Math.random() * 180), (8 + Math.random() * 84).toFixed(1), .7 + Math.random() * .6));
    const fan = Math.random() * 180;
    for (let i = 0; i < 4; i += 1) added.push(fold(Math.round(fan + i * (14 + Math.random() * 10)), (40 + Math.random() * 20).toFixed(1), .6));
    b.folds = [...(b.folds || []), ...added].slice(-30);
    // Facets: overlapping half-planes, each a touch darker or lighter, split
    // the paper into flat polygons that take the light differently.
    const facets = (alpha) => Array.from({ length: 9 }, () => {
      const angle = Math.round(Math.random() * 360);
      const at = (25 + Math.random() * 50).toFixed(1);
      const tone = Math.random() < .55
        ? `rgba(0,0,0,${(alpha * (.5 + Math.random() * .5)).toFixed(3)})`
        : `rgba(255,255,255,${(alpha * 1.5 * (.5 + Math.random() * .5)).toFixed(3)})`;
      return `linear-gradient(${angle}deg, ${tone} ${at}%, transparent calc(${at}% + .5px))`;
    });
    b.paper.style.setProperty("--creases", b.folds.join(","));
    b.paper.style.setProperty("--facets", facets(.12).join(","));
    b.paper.style.setProperty("--facets-soft", facets(.035).join(","));
    b.paper.style.setProperty("--ball-turn", `${Math.round(Math.random() * 50 - 25)}deg`);
  }

  function crumple(b) {
    b.crumpled = !b.crumpled;
    clearTimeout(b.unfoldTimer);
    if (b.crumpled) {
      shapePaper(b); // a new ball every time
      addFolds(b);
      b.creased = true;
      b.va += (Math.random() < .5 ? -1 : 1) * 9;
      sound.crumple();
      b.paper.classList.remove("unfolding");
    } else {
      b.va *= .2;
      sound.unfold();
      b.paper.classList.add("unfolding");
      b.unfoldTimer = setTimeout(() => b.paper.classList.remove("unfolding"), 700);
    }
    b.paper.classList.toggle("crumpled", b.crumpled);
    b.paper.classList.toggle("creased", b.creased && !b.crumpled);
    wake();
  }

  function grabPoint(b) {
    const cos = Math.cos(b.angle);
    const sin = Math.sin(b.angle);
    const { lx, ly } = b.held;
    return { rx: lx * cos - ly * sin, ry: lx * sin + ly * cos };
  }

  function step(dt) {
    const width = window.innerWidth;
    const height = window.innerHeight;
    let moving = false;
    for (const b of bodies) {
      const kind = b.crumpled ? BALL : FLAT;
      let ax = 0;
      let ay = 0;
      let aa = 0;
      if (b.held) {
        const { rx, ry } = grabPoint(b);
        // velocity of the grabbed point = centre velocity + spin × arm
        const pvx = b.vx - b.va * ry;
        const pvy = b.vy + b.va * rx;
        const fx = SPRING * (b.held.px - (b.x + rx)) - SPRING_DAMPING * pvx;
        const fy = SPRING * (b.held.py - (b.y + ry)) - SPRING_DAMPING * pvy;
        ax += fx;
        ay += fy;
        // a ball has no lever arm worth the name; a sheet turns about the grab
        if (!b.crumpled) aa += (rx * fy - ry * fx) / b.inertia;
        aa -= 4 * b.va; // the hand steadies it
      }
      b.vx += ax * dt;
      b.vy += ay * dt;
      b.va += aa * dt;
      const linear = Math.exp(-kind.linear * dt);
      b.vx *= linear;
      b.vy *= linear;
      if (b.crumpled && !b.held) {
        // rolling: the spin follows the speed along the table
        const roll = b.vx / Math.max(20, b.ballRadius);
        b.va += (roll - b.va) * Math.min(1, 6 * dt);
      }
      b.va *= Math.exp(-kind.angular * dt);
      b.x += b.vx * dt;
      b.y += b.vy * dt;
      b.angle += b.va * dt;
      // the screen edges: the centre stays on screen, below the header
      const margin = b.crumpled ? b.ballRadius : 24;
      if (b.x < margin) { b.x = margin; b.vx = Math.abs(b.vx) * kind.bounce; }
      if (b.x > width - margin) { b.x = width - margin; b.vx = -Math.abs(b.vx) * kind.bounce; }
      if (b.y < HEADER + margin) { b.y = HEADER + margin; b.vy = Math.abs(b.vy) * kind.bounce; }
      if (b.y > height - margin) { b.y = height - margin; b.vy = -Math.abs(b.vy) * kind.bounce; }
      if (b.held || Math.hypot(b.vx, b.vy) > 1.5 || Math.abs(b.va) > 0.01) moving = true;
    }
    return moving;
  }

  function frame(now) {
    if (body.dataset.state !== "empty") { running = false; return; }
    let elapsed = Math.min(0.05, (now - last) / 1000 || 0.016);
    last = now;
    let moving = false;
    while (elapsed > 0) {
      const dt = Math.min(1 / 240, elapsed);
      moving = step(dt) || moving;
      elapsed -= dt;
    }
    bodies.forEach(place);
    if (moving) requestAnimationFrame(frame);
    else running = false;
  }

  function wake() {
    if (running || still) return;
    running = true;
    last = performance.now();
    requestAnimationFrame(frame);
  }

  bodies.forEach((b) => {
    b.paper.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || still) return;
      event.preventDefault();
      try { b.paper.setPointerCapture(event.pointerId); } catch { /* synthetic pointer */ }
      // where the paper was grabbed, in its own (unrotated) frame
      const dx = event.clientX - b.x;
      const dy = event.clientY - b.y;
      const cos = Math.cos(-b.angle);
      const sin = Math.sin(-b.angle);
      b.held = { lx: dx * cos - dy * sin, ly: dx * sin + dy * cos, px: event.clientX, py: event.clientY, id: event.pointerId };
      if (b.crumpled) { b.held.lx = 0; b.held.ly = 0; }
      b.node.style.zIndex = String(++topZ);
      b.node.classList.add("held", "touched");
      wake();
    });
    b.paper.addEventListener("pointermove", (event) => {
      if (!b.held || event.pointerId !== b.held.id) return;
      b.held.px = event.clientX;
      b.held.py = event.clientY;
    });
    const release = (event) => {
      if (!b.held || event.pointerId !== b.held.id) return;
      b.held = null;
      b.node.classList.remove("held");
      wake();
    };
    b.paper.addEventListener("pointerup", release);
    b.paper.addEventListener("pointercancel", release);
    b.paper.addEventListener("dblclick", (event) => { event.preventDefault(); crumple(b); });
  });

  window.addEventListener("resize", () => { bodies.forEach((b) => { b.held = null; }); wake(); });
}

renderTable();
renderArchive();
refreshStatus();
setInterval(() => { if (!document.hidden && body.dataset.state !== "reading") refreshStatus(); }, 6000);
