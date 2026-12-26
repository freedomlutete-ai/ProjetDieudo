"use strict";
const $ = (id) => document.getElementById(id);
const state = { mode: "photo", view: "source", items: [], current: null };

const SLIDERS = { denoise: "Débruitage", deblock: "Artefacts JPEG / banding", deblur: "Netteté",
                  color: "Couleurs et contraste", grain: "Grain naturel" };
for (const [key, label] of Object.entries(SLIDERS)) {
  const wrap = document.createElement("label");
  wrap.className = "range";
  wrap.innerHTML = `${label} <output id="${key}-out">30 %</output><input type="range" id="${key}" min="0" max="100" value="30">`;
  $("sliders").append(wrap);
}

async function api(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let detail = `Erreur ${response.status}`;
    try { const body = await response.json(); if (typeof body.detail === "string") detail = body.detail; } catch {}
    throw new Error(detail);
  }
  return response.json();
}
const say = (text) => { $("message").textContent = text || ""; };

// --- File d'attente ----------------------------------------------------------
async function addFiles(files) {
  say("");
  for (const file of files) {
    const body = new FormData();
    body.append("file", file);
    try {
      const info = await api("/api/images", { method: "POST", body });
      const item = { ...info, quarter: 0, angle: 0, crop: null, jobs: {} };
      state.items.push(item);
      if (!state.current) select(item);
    } catch (error) { say(`${file.name} : ${error.message}`); }
  }
  renderQueue();
}

function renderQueue() {
  const list = $("queue");
  list.textContent = "";
  for (const item of state.items) {
    const job = item.jobs[state.mode];
    const li = document.createElement("li");
    li.className = item === state.current ? "selected" : "";
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = `${item.name} (${item.width}×${item.height})`;
    const status = document.createElement("span");
    status.className = "muted";
    status.textContent = job ? (job.error || job.step) : "Prête";
    li.append(name, status);
    if (job && (job.status === "queued" || job.status === "running")) {
      const bar = document.createElement("progress");
      bar.max = 1; bar.value = job.progress;
      const stop = document.createElement("button");
      stop.textContent = "Annuler";
      stop.onclick = (e) => { e.stopPropagation(); api(`/api/jobs/${job.id}`, { method: "DELETE" }); };
      li.append(bar, stop);
    }
    li.onclick = () => select(item);
    list.append(li);
  }
  $("run").disabled = !state.current;
  $("run-all").disabled = state.items.length < 2;
}

function select(item) {
  state.current = item;
  $("angle").value = item.angle;
  $("angle-out").textContent = `${item.angle}°`;
  $("analysis").textContent = "";
  refreshSource();
  showResult();
  renderQueue();
  analyze(item).catch(() => {});
}

function refreshSource() {
  const item = state.current;
  if (item) $("source").src = `/api/images/${item.id}?quarter=${item.quarter}&angle=${item.angle}`;
  drawCrop();
}

async function analyze(item) {
  const data = await api(`/api/images/${item.id}/analyze?quarter=${item.quarter}`);
  item.analysis = data;
  if (item !== state.current) return;
  const names = { portrait: "Portrait", archive: "Archive", scene: "Scène", compression: "Compression lourde" };
  $("analysis").textContent = `Détecté : ${names[data.type]} (${data.reason}). ${data.faces} visage(s), bruit ${data.noise}.`;
}

// --- Traitement --------------------------------------------------------------
function options() {
  if (state.mode === "vector") {
    const number = (id) => ($(id).value === "" ? null : Number($(id).value));
    return { preset: $("preset").value, colors: number("colors"), speckle: number("speckle"),
             png_scale: Number($("png-scale").value) };
  }
  const result = { type: $("type").value, scale: Number($("scale").value) };
  if ($("manual").checked) for (const key of Object.keys(SLIDERS)) result[key] = $(key).value / 100;
  if (!$("face-auto").checked) result.face = $("face").value / 100;
  return result;
}

async function submit(item) {
  const mode = state.mode;
  try {
    item.jobs[mode] = await api("/api/jobs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ image_id: item.id, kind: mode, options: options(),
                             geometry: { quarter: item.quarter, angle: item.angle, crop: item.crop } }),
    });
    renderQueue();
    poll(item, mode);
  } catch (error) { say(error.message); }
}

async function poll(item, mode) {
  const id = item.jobs[mode].id;
  while (item.jobs[mode].id === id && ["queued", "running"].includes(item.jobs[mode].status)) {
    await new Promise((resolve) => setTimeout(resolve, 400));
    try {
      const job = await api(`/api/jobs/${id}`);
      if (item.jobs[mode].id !== id) return;
      item.jobs[mode] = job;
    } catch (error) { say(error.message); return; }
    renderQueue();
  }
  if (item === state.current && mode === state.mode) {
    showResult();
    if (item.jobs[mode].status === "done") setView("slider");
  }
}

function showResult() {
  const job = state.current?.jobs[state.mode];
  const done = job?.status === "done";
  $("result").hidden = !done;
  $("loupes").hidden = !done;
  for (const button of document.querySelectorAll("[data-view]"))
    button.disabled = button.dataset.view !== "source" && !done;
  if (!done) { setView("source"); return; }
  const before = `/api/jobs/${job.id}/view/before`, after = `/api/jobs/${job.id}/view/after`;
  clearLoupes();
  // La loupe n'est dessinée qu'une fois les deux nouvelles images chargées.
  const images = [$("before"), $("after")];
  for (const img of images)
    img.onload = () => { if (images.every((i) => i.complete && i.naturalWidth)) drawLoupes(0.5, 0.5); };
  $("before").src = before; $("side-before").src = before;
  $("after").src = after; $("side-after").src = after;
  const r = job.report;
  $("report").textContent = state.mode === "vector"
    ? `${r.paths} tracés <path> · ${(r.bytes / 1024).toFixed(1)} Ko · ${r.colors} couleurs · ${r.seconds} s`
    : [`Sortie ${r.width}×${r.height}`, ...r.steps.map((s) => `• ${s}`), ...r.warnings.map((w) => `⚠ ${w}`)].join("\n");
  renderDownloads();
}

function clearLoupes() {
  for (const id of ["loupe-before", "loupe-after"]) $(id).getContext("2d").clearRect(0, 0, 360, 360);
}

function renderDownloads() {
  const job = state.current?.jobs[state.mode];
  if (job?.status !== "done") return;
  const formats = state.mode === "vector" ? ["svg", "pdf", "png"] : ["png", "jpg", "tiff"];
  const quality = $("quality").value;
  $("quality-row").hidden = state.mode === "vector";
  const box = $("downloads");
  box.textContent = "";
  const link = (href, text) => { const a = document.createElement("a"); a.href = href; a.textContent = text; box.append(a); };
  for (const fmt of formats) link(`/api/jobs/${job.id}/download/${fmt}?quality=${quality}`, `Télécharger .${fmt}`);
  const done = state.items.map((i) => i.jobs[state.mode]).filter((j) => j?.status === "done");
  if (done.length > 1)
    link(`/api/zip?ids=${done.map((j) => j.id).join(",")}&fmt=${formats[0]}&quality=${quality}`, `Tout en ZIP (${done.length})`);
}

// --- Affichage ---------------------------------------------------------------
function setView(view) {
  state.view = view;
  for (const name of ["source", "slider", "side"]) $(`view-${name}`).hidden = name !== view;
  for (const button of document.querySelectorAll("[data-view]")) button.classList.toggle("on", button.dataset.view === view);
  if (view === "slider") applySplit();
}

function applySplit() {
  const value = Number($("split").value);
  $("before").style.clipPath = `inset(0 ${100 - value}% 0 0)`;
  $("divider").style.left = `${value}%`;
}

let lens = { x: 0.5, y: 0.5 };
function drawLoupes(x, y) {
  lens = { x, y };
  const zoom = Number($("zoom").value);
  const reference = $("before");
  if (!reference.naturalWidth) return;
  // Zoom relatif à l'image source : la même zone est montrée des deux côtés.
  const side = 360 / zoom;
  for (const [img, canvas] of [[reference, $("loupe-before")], [$("after"), $("loupe-after")]]) {
    if (!img.naturalWidth) continue;
    const ratio = img.naturalWidth / reference.naturalWidth;
    const size = side * ratio;
    const context = canvas.getContext("2d");
    context.imageSmoothingEnabled = false;
    context.clearRect(0, 0, 360, 360);
    context.drawImage(img, x * img.naturalWidth - size / 2, y * img.naturalHeight - size / 2, size, size, 0, 0, 360, 360);
  }
}

for (const id of ["after", "side-before", "side-after"]) {
  $(id).addEventListener("pointermove", (e) => follow(e));
  $(id).addEventListener("pointerdown", (e) => follow(e));
}
$("before").addEventListener("pointermove", (e) => follow(e));
function follow(event) {
  const box = event.target.getBoundingClientRect();
  drawLoupes((event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height);
}

// --- Recadrage ---------------------------------------------------------------
let cropStart = null;
const point = (e) => {
  const box = $("source").getBoundingClientRect();
  const clamp = (v) => Math.min(1, Math.max(0, v));
  return [clamp((e.clientX - box.left) / box.width), clamp((e.clientY - box.top) / box.height)];
};
function drawCrop() {
  const crop = state.current?.crop;
  $("crop-box").hidden = !crop;
  if (crop) Object.assign($("crop-box").style, { left: `${crop[0] * 100}%`, top: `${crop[1] * 100}%`,
                                                 width: `${crop[2] * 100}%`, height: `${crop[3] * 100}%` });
}
$("source").addEventListener("pointerdown", (e) => {
  if (!state.current) return;
  cropStart = point(e);
  $("source").setPointerCapture(e.pointerId);
});
$("source").addEventListener("pointermove", (e) => {
  if (!cropStart) return;
  const [x, y] = point(e);
  state.current.crop = [Math.min(x, cropStart[0]), Math.min(y, cropStart[1]),
                        Math.abs(x - cropStart[0]), Math.abs(y - cropStart[1])];
  drawCrop();
});
$("source").addEventListener("pointerup", () => {
  cropStart = null;
  const crop = state.current?.crop;
  if (crop && (crop[2] < 0.02 || crop[3] < 0.02)) state.current.crop = null;
  drawCrop();
});

// --- Commandes ---------------------------------------------------------------
$("files").onchange = (e) => { addFiles([...e.target.files]); e.target.value = ""; };
$("drop").ondragover = (e) => { e.preventDefault(); $("drop").classList.add("over"); };
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = (e) => { e.preventDefault(); $("drop").classList.remove("over"); addFiles([...e.dataTransfer.files]); };
$("run").onclick = () => submit(state.current);
$("run-all").onclick = async () => { for (const item of state.items) await submit(item); };

function setMode(mode) {
  state.mode = mode;
  for (const name of ["photo", "vector"]) {
    $(`tab-${name}`).setAttribute("aria-selected", String(name === mode));
    $(`options-${name}`).hidden = name !== mode;
  }
  showResult();
  renderQueue();
}
$("tab-photo").onclick = () => setMode("photo");
$("tab-vector").onclick = () => setMode("vector");
for (const button of document.querySelectorAll("[data-view]")) button.onclick = () => setView(button.dataset.view);
$("split").oninput = applySplit;
$("zoom").onchange = () => drawLoupes(lens.x, lens.y);
$("quality").oninput = () => { $("quality-out").textContent = $("quality").value; renderDownloads(); };
$("manual").onchange = () => { $("sliders").hidden = !$("manual").checked; };
$("face").oninput = () => { $("face-out").textContent = `${$("face").value} %`; $("face-auto").checked = false; };
for (const key of Object.keys(SLIDERS)) $(key).oninput = () => { $(`${key}-out`).textContent = `${$(key).value} %`; };

function geometryChanged() {
  state.current.crop = null;
  $("angle-out").textContent = `${state.current.angle}°`;
  $("angle").value = state.current.angle;
  setView("source");
  refreshSource();
}
$("angle").onchange = () => { if (state.current) { state.current.angle = Number($("angle").value); geometryChanged(); } };
$("rot-left").onclick = () => { if (state.current) { state.current.quarter = (state.current.quarter + 3) % 4; geometryChanged(); } };
$("rot-right").onclick = () => { if (state.current) { state.current.quarter = (state.current.quarter + 1) % 4; geometryChanged(); } };
$("auto-angle").onclick = async () => {
  const item = state.current;
  if (!item) return;
  try {
    await analyze(item);
    item.angle = item.analysis.suggested_angle;
    geometryChanged();
    say(item.angle ? "" : "Aucune inclinaison détectée.");
  } catch (error) { say(error.message); }
};
$("crop-reset").onclick = () => { if (state.current) { state.current.crop = null; drawCrop(); } };

api("/api/status").then((s) => {
  const gpu = s.providers_selected.find((p) => p !== "CPUExecutionProvider");
  const models = Object.values(s.models).filter((m) => m.file).length;
  $("engine").textContent = `${gpu ? gpu.replace("ExecutionProvider", "") : "CPU"} · ${models} modèle(s) installé(s)`;
}).catch(() => {});
renderQueue();
showResult();
