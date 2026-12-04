// Earful front end: plain JavaScript, no build step.
const TOKEN = new URLSearchParams(location.hash.slice(1)).get("t") || "";
const $ = (id) => document.getElementById(id);
const state = { settings: {}, providers: {}, styles: [], voices: [], styleId: "educational", hostCount: 2, files: [], episode: null };

const DEFAULT_HOSTS = [
  { name: "Maya", voice: "af_heart" },
  { name: "Sam", voice: "am_michael" },
];

async function api(path, opts = {}) {
  const headers = { "X-Earful-Token": TOKEN, ...(opts.headers || {}) };
  if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.json); }
  const r = await fetch(path, { ...opts, headers });
  const type = r.headers.get("content-type") || "";
  const data = type.includes("json") ? await r.json() : await r.blob();
  if (!r.ok) throw new Error((data && data.error) || `Error ${r.status}`);
  return data;
}

function toast(msg, ms = 3200) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add("hidden"), ms);
}

const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ------------------------------------------------------------ start up
async function boot() {
  const b = await api("/api/bootstrap");
  state.settings = b.settings; state.providers = b.providers; state.styles = b.styles;
  state.engines = b.engines;
  setRate(+b.settings.playback_rate || 1);
  restoreForm();
  renderStyles();
  await loadVoices();
  renderHosts();
  await refreshLibrary();
  if (!b.settings.has_key?.[b.settings.provider] && b.providers[b.settings.provider]?.needs_key) {
    $("create-hint").textContent = "First, add your AI provider and key in Settings.";
  }
}

function restoreForm() {
  const last = state.settings.last || {};
  if (last.styleId) state.styleId = last.styleId;
  if (last.hostCount) state.hostCount = last.hostCount;
  state.hosts = last.hosts && last.hosts.length ? last.hosts : DEFAULT_HOSTS.map((h) => ({ ...h }));
  if (last.minutes) $("minutes").value = last.minutes;
  if (last.speed) $("speed").value = last.speed;
  if (last.language) $("language").value = last.language;
  syncSliders();
  document.querySelectorAll("#host-count button").forEach((b) => b.classList.toggle("on", +b.dataset.n === state.hostCount));
}

function syncSliders() {
  $("minutes-out").textContent = `${$("minutes").value} min`;
  $("speed-out").textContent = `${(+$("speed").value).toFixed(2).replace(/0$/, "")}×`;
}
$("minutes").oninput = $("speed").oninput = syncSliders;

// ------------------------------------------------------------ styles
function renderStyles() {
  const box = $("styles");
  box.innerHTML = "";
  for (const s of state.styles) {
    const b = document.createElement("button");
    b.className = "chip" + (s.id === state.styleId ? " on" : "");
    b.textContent = s.name;
    b.title = s.instructions;
    b.onclick = () => {
      state.styleId = s.id;
      if (s.hosts) setHostCount(s.hosts);
      renderStyles();
    };
    box.appendChild(b);
  }
}

$("save-style").onclick = async () => {
  const base = state.styles.find((s) => s.id === state.styleId);
  const name = prompt("Name your style:", "My style");
  if (!name) return;
  const instructions = prompt(
    "Describe how the show should sound (you can edit this text):",
    [base?.instructions, $("extra").value].filter(Boolean).join(" ")
  );
  if (!instructions) return;
  const custom = [...(state.settings.custom_styles || []), { id: "custom-" + Date.now(), name, hosts: state.hostCount, instructions }];
  const r = await api("/api/settings", { method: "POST", json: { custom_styles: custom } });
  state.settings = r.settings; state.styles = r.styles;
  state.styleId = custom[custom.length - 1].id;
  renderStyles();
  toast(`Saved “${name}”`);
};

// ------------------------------------------------------------ hosts & voices
async function loadVoices() {
  try { state.voices = (await api("/api/voices")).voices; } catch { state.voices = []; }
  // If the saved voices don't exist in this engine (e.g. after switching), pick sensible ones.
  const ids = state.voices.map((v) => v.id);
  state.hosts.forEach((h, i) => { if (!ids.includes(h.voice)) h.voice = ids[i] || ids[0] || ""; });
}

function setHostCount(n) {
  state.hostCount = n;
  document.querySelectorAll("#host-count button").forEach((b) => b.classList.toggle("on", +b.dataset.n === n));
  renderHosts();
}
document.querySelectorAll("#host-count button").forEach((b) => (b.onclick = () => setHostCount(+b.dataset.n)));

function renderHosts() {
  const box = $("hosts");
  box.innerHTML = "";
  while (state.hosts.length < 2) state.hosts.push({ ...DEFAULT_HOSTS[state.hosts.length] });
  state.hosts.slice(0, state.hostCount).forEach((h, i) => {
    const row = document.createElement("div");
    row.className = "host";
    const options = state.voices.map((v) => `<option value="${escapeHtml(v.id)}" ${v.id === h.voice ? "selected" : ""}>${escapeHtml(v.label)}</option>`).join("");
    row.innerHTML = `<input value="${escapeHtml(h.name)}" placeholder="Host name"><select>${options}</select><button class="play" title="Hear this voice">▶</button>`;
    const [name, select, play] = row.children;
    name.oninput = () => (h.name = name.value);
    select.onchange = () => (h.voice = select.value);
    play.onclick = () => previewVoice(h, play);
    box.appendChild(row);
  });
}

let previewAudio;
async function previewVoice(host, btn) {
  btn.classList.add("loading");
  try {
    const blob = await api("/api/preview-voice", { method: "POST", json: { voice: host.voice, name: host.name, speed: +$("speed").value } });
    previewAudio?.pause();
    previewAudio = new Audio(URL.createObjectURL(blob));
    previewAudio.play();
  } catch (e) {
    toast(e.message.includes("download") ? "Downloading voices the first time… try again in a minute." : e.message);
  } finally {
    btn.classList.remove("loading");
  }
}

// ------------------------------------------------------------ files
const drop = $("drop");
$("files").onchange = (e) => addFiles(e.target.files);
drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
drop.ondragleave = () => drop.classList.remove("over");
drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); addFiles(e.dataTransfer.files); };
function addFiles(list) { state.files.push(...list); renderFiles(); }
function renderFiles() {
  const box = $("file-list");
  box.innerHTML = "";
  state.files.forEach((f, i) => {
    const pill = document.createElement("span");
    pill.className = "file-pill";
    pill.innerHTML = `${escapeHtml(f.name)} <button title="Remove">✕</button>`;
    pill.querySelector("button").onclick = () => { state.files.splice(i, 1); renderFiles(); };
    box.appendChild(pill);
  });
}

// ------------------------------------------------------------ create
$("create").onclick = async () => {
  const style = state.styles.find((s) => s.id === state.styleId) || state.styles[0];
  const hosts = state.hosts.slice(0, state.hostCount).map((h, i) => ({ name: h.name.trim() || `Host ${i + 1}`, voice: h.voice }));
  const req = {
    topic: $("topic").value.trim(),
    style_name: style.name,
    style_instructions: style.instructions,
    extra: $("extra").value.trim(),
    hosts,
    minutes: +$("minutes").value,
    speed: +$("speed").value,
    language: $("language").value,
    urls: $("urls").value.split("\n"),
    notes: $("notes").value.trim(),
  };
  if (!req.topic && !state.files.length && !req.notes && !req.urls.some((u) => u.trim())) {
    $("topic").focus();
    return toast("Tell Earful what the episode should be about.");
  }
  // Remember the form for next time.
  api("/api/settings", { method: "POST", json: { last: { styleId: state.styleId, hostCount: state.hostCount, hosts: state.hosts, minutes: req.minutes, speed: req.speed, language: req.language } } });

  const form = new FormData();
  form.append("request", JSON.stringify(req));
  state.files.forEach((f) => form.append("files", f));
  showProgress("Creating your episode", "Reading your material…");
  try {
    const { job } = await api("/api/generate", { method: "POST", body: form });
    await followJob(job);
  } catch (e) {
    hideProgress();
    toast(e.message, 6000);
  }
};

function showProgress(title, msg) {
  $("progress-title").textContent = title;
  $("progress-msg").textContent = msg;
  $("progress-bar").style.width = "2%";
  $("progress").classList.remove("hidden");
}
const hideProgress = () => $("progress").classList.add("hidden");

async function followJob(jobId) {
  $("progress-cancel").onclick = () => api(`/api/jobs/${jobId}/cancel`, { method: "POST" });
  while (true) {
    await new Promise((r) => setTimeout(r, 700));
    const j = await api(`/api/jobs/${jobId}`);
    $("progress-msg").textContent = j.message;
    $("progress-bar").style.width = `${Math.max(2, j.progress * 100)}%`;
    if (j.done) {
      hideProgress();
      if (j.error) return toast(j.error, 7000);
      await refreshLibrary();
      openEpisode(j.episode.id);
      return toast("Your episode is ready 🎧");
    }
  }
}

// ------------------------------------------------------------ library & episodes
async function refreshLibrary() {
  const { episodes } = await api("/api/episodes");
  const box = $("library");
  box.innerHTML = episodes.length ? "" : `<div class="empty">Your episodes will appear here.</div>`;
  for (const ep of episodes) {
    const b = document.createElement("button");
    b.className = "nav-item" + (state.episode?.id === ep.id ? " active" : "") + (player.ep?.id === ep.id && !audio.paused ? " playing" : "");
    b.dataset.id = ep.id;
    const date = new Date(ep.created).toLocaleDateString(undefined, { month: "short", day: "numeric" });
    b.innerHTML = `<span>${escapeHtml(ep.title)}</span><small>${date} · ${fmtDuration(ep.duration_sec)}</small>`;
    b.onclick = () => openEpisode(ep.id);
    box.appendChild(b);
  }
}

const fmtDuration = (s) => (s ? `${Math.round(s / 60)} min` : "no audio");

function coverStyle(title) {
  let h = 0;
  for (const c of title) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `linear-gradient(145deg, hsl(${h} 70% 58%), hsl(${(h + 50) % 360} 75% 45%))`;
}

function setActiveNav(id) {
  $("nav-new").classList.toggle("active", !id);
  document.querySelectorAll("#library .nav-item").forEach((b) => b.classList.toggle("active", b.dataset.id === id));
}

async function openEpisode(id) {
  const ep = await api(`/api/episodes/${id}`);
  state.episode = ep;
  setActiveNav(id);
  $("view-new").classList.add("hidden");
  $("view-episode").classList.remove("hidden");
  $("ep-title").textContent = ep.title;
  $("ep-summary").textContent = ep.summary;
  const date = new Date(ep.created).toLocaleDateString(undefined, { dateStyle: "medium" });
  $("ep-meta").textContent = [date, fmtDuration(ep.duration_sec), ep.style].filter(Boolean).join(" · ");
  $("ep-cover").style.background = coverStyle(ep.title);
  $("ep-cover").textContent = ep.title.split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  $("ep-play").classList.toggle("hidden", !ep.audio);
  $("ep-noaudio").classList.toggle("hidden", !!ep.audio);
  renderTranscript(false);
  syncPlayButtons();
  document.querySelector(".main").scrollTo(0, 0);
}

function renderTranscript(editing) {
  const ep = state.episode;
  const names = { A: ep.hosts[0].name, B: ep.hosts[ep.hosts.length - 1].name };
  const times = lineTimes(ep);
  $("ep-transcript").innerHTML = ep.lines
    .map((l, i) => `<div class="line ${l.speaker}${editing ? " editing" : ""}" data-i="${i}"><div class="who">${escapeHtml(names[l.speaker])}${ep.audio && !editing ? `<span class="ts">${fmtClock(times[i])}</span>` : ""}</div><div class="text" data-i="${i}" ${editing ? 'contenteditable="true"' : ""}>${escapeHtml(l.text)}</div></div>`)
    .join("");
  $("edit-bar").classList.toggle("hidden", !editing);
  state.editing = editing;
  lastLine = -1;
  if (!editing) highlightLine();
}

$("nav-new").onclick = () => {
  state.episode = null;
  setActiveNav(null);
  $("view-episode").classList.add("hidden");
  $("view-new").classList.remove("hidden");
};
$("ep-reveal").onclick = () => api(`/api/episodes/${state.episode.id}/reveal`, { method: "POST" }).then((r) => navigator.platform.startsWith("Mac") || toast(r.path));
$("ep-edit").onclick = () => renderTranscript(true);
$("edit-cancel").onclick = () => renderTranscript(false);
$("edit-save").onclick = async () => {
  const lines = state.episode.lines.map((l, i) => ({ speaker: l.speaker, text: document.querySelector(`.text[data-i="${i}"]`).innerText.trim() })).filter((l) => l.text);
  showProgress("Re-recording", "Warming up the voices…");
  try {
    const { job } = await api(`/api/revoice/${state.episode.id}`, { method: "POST", json: { lines, speed: +$("speed").value } });
    await followJob(job);
  } catch (e) { hideProgress(); toast(e.message); }
};
$("ep-delete").onclick = async () => {
  if (!confirm(`Delete “${state.episode.title}”? This removes its audio and transcript.`)) return;
  if (player.ep?.id === state.episode.id) stopPlayer();
  await api(`/api/episodes/${state.episode.id}`, { method: "DELETE" });
  await refreshLibrary();
  $("nav-new").onclick();
};


// ------------------------------------------------------------ player
// One audio element for the whole app, so an episode keeps playing while you browse.
const audio = $("audio");
const player = { ep: null, times: [], dragging: false, lastSaved: 0 };
const SPEEDS = [1, 1.25, 1.5, 1.75, 2, 0.8];
let lastLine = -1;

const ICONS = {
  play: '<svg viewBox="0 0 16 16"><path d="M4 2.5v11a.6.6 0 0 0 .9.5l9-5.5a.6.6 0 0 0 0-1l-9-5.5a.6.6 0 0 0-.9.5z"/></svg>',
  pause: '<svg viewBox="0 0 16 16"><rect x="3.5" y="2.5" width="3" height="11" rx="1"/><rect x="9.5" y="2.5" width="3" height="11" rx="1"/></svg>',
  back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12a8 8 0 1 0 2.5-5.8"/><path d="M4 4v4h4"/><text x="12" y="15.5" font-size="7.5" font-weight="700" text-anchor="middle" fill="currentColor" stroke="none" font-family="-apple-system">15</text></svg>',
  fwd: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M20 12a8 8 0 1 1-2.5-5.8"/><path d="M20 4v4h-4"/><text x="12" y="15.5" font-size="7.5" font-weight="700" text-anchor="middle" fill="currentColor" stroke="none" font-family="-apple-system">30</text></svg>',
};
$("pl-back").innerHTML = ICONS.back;
$("pl-fwd").innerHTML = ICONS.fwd;

function fmtClock(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = String(sec % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

// When each transcript line starts. New episodes store exact times; older ones get a fair estimate.
function lineTimes(ep) {
  if (Array.isArray(ep.times) && ep.times.length === ep.lines.length) return ep.times;
  const total = ep.duration_sec || audio.duration || 0;
  const chars = ep.lines.map((l) => l.text.length + 25);
  const sum = chars.reduce((a, b) => a + b, 0) || 1;
  let acc = 0;
  return chars.map((c) => { const t = (acc / sum) * total; acc += c; return t; });
}

function loadEpisode(ep, startAt) {
  if (player.ep?.id === ep.id) return;
  savePosition();
  player.ep = ep;
  player.times = lineTimes(ep);
  audio.src = `/audio/${ep.id}/${encodeURIComponent(ep.audio)}?t=${TOKEN}`;
  audio.playbackRate = state.rate || 1;
  const resume = startAt ?? (ep.position && ep.position < (ep.duration_sec || 1e9) - 5 ? ep.position : 0);
  if (resume) audio.addEventListener("loadedmetadata", () => { audio.currentTime = resume; }, { once: true });
  $("pl-title").textContent = ep.title;
  $("pl-sub").textContent = ep.hosts.map((h) => h.name).join(" & ");
  $("pl-cover").style.background = coverStyle(ep.title);
  $("pl-cover").textContent = initials(ep.title);
  $("player").classList.remove("hidden");
}

const initials = (title) => title.split(/\s+/).slice(0, 2).map((w) => w[0] || "").join("").toUpperCase();

function playEpisode(ep, startAt) {
  if (!ep?.audio) return;
  const same = player.ep?.id === ep.id;
  loadEpisode(ep, startAt);
  if (same && startAt !== undefined) audio.currentTime = startAt;
  audio.play().catch((e) => toast(`Couldn't play: ${e.message}`));
}

function togglePlay() {
  if (!player.ep) return state.episode?.audio && playEpisode(state.episode);
  audio.paused ? audio.play().catch((e) => toast(`Couldn't play: ${e.message}`)) : audio.pause();
}

function stopPlayer() {
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  player.ep = null;
  $("player").classList.add("hidden");
  syncPlayButtons();
}

function syncPlayButtons() {
  const playing = !audio.paused && !!player.ep;
  $("pl-toggle").innerHTML = playing ? ICONS.pause : ICONS.play;
  const here = state.episode && player.ep?.id === state.episode.id && playing;
  $("ep-play").querySelector(".ic").innerHTML = here ? ICONS.pause : ICONS.play;
  $("ep-play").querySelector(".lbl").textContent = here ? "Pause" : (player.ep?.id === state.episode?.id && audio.currentTime > 1 ? "Resume" : "Play");
  document.querySelectorAll("#library .nav-item").forEach((b) => b.classList.toggle("playing", playing && b.dataset.id === player.ep?.id));
}

function highlightLine() {
  if (!state.episode || state.editing || player.ep?.id !== state.episode.id) {
    if (lastLine !== -1) document.querySelectorAll(".line.now").forEach((el) => el.classList.remove("now"));
    lastLine = -1;
    return;
  }
  const t = audio.currentTime;
  let i = player.times.length - 1;
  while (i > 0 && player.times[i] > t + 0.05) i--;
  if (i === lastLine) return;
  const box = $("ep-transcript");
  const prev = box.querySelector(`.line[data-i="${lastLine}"]`);
  const next = box.querySelector(`.line[data-i="${i}"]`);
  prev?.classList.remove("now");
  next?.classList.add("now");
  // Follow along, but only while the previous line was on screen (so we don't fight your scrolling).
  if (next && !audio.paused) {
    const main = document.querySelector(".main").getBoundingClientRect();
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.top >= main.top && r.bottom <= main.bottom - 80; };
    if ((!prev || visible(prev)) && !visible(next)) next.scrollIntoView({ block: "center", behavior: "smooth" });
  }
  lastLine = i;
}

function savePosition(force) {
  if (!player.ep || !audio.duration) return;
  const now = Date.now();
  if (!force && now - player.lastSaved < 8000) return;
  player.lastSaved = now;
  const pos = audio.ended ? 0 : Math.round(audio.currentTime);
  player.ep.position = pos;
  if (state.episode?.id === player.ep.id) state.episode.position = pos;
  api(`/api/episodes/${player.ep.id}/position`, { method: "POST", json: { seconds: pos } }).catch(() => {});
}

audio.addEventListener("play", syncPlayButtons);
audio.addEventListener("pause", () => { syncPlayButtons(); savePosition(true); });
audio.addEventListener("ended", () => { syncPlayButtons(); savePosition(true); });
audio.addEventListener("error", () => { if (player.ep) toast("Couldn't load this episode's audio file.", 6000); });
audio.addEventListener("timeupdate", () => {
  const d = audio.duration || player.ep?.duration_sec || 0;
  if (!player.dragging) {
    const p = d ? (audio.currentTime / d) * 1000 : 0;
    $("pl-range").value = p;
    $("pl-range").style.setProperty("--p", `${p / 10}%`);
    $("pl-cur").textContent = fmtClock(audio.currentTime);
  }
  $("pl-left").textContent = "-" + fmtClock(d - audio.currentTime);
  highlightLine();
  savePosition();
});
audio.addEventListener("loadedmetadata", () => {
  // Older episodes estimate line times from the length, which is only exact once the file is loaded.
  if (player.ep && !(player.ep.times && player.ep.times.length === player.ep.lines.length)) {
    player.ep.duration_sec = player.ep.duration_sec || audio.duration;
    player.times = lineTimes(player.ep);
  }
});

$("pl-range").addEventListener("input", (e) => {
  player.dragging = true;
  const d = audio.duration || 0;
  e.target.style.setProperty("--p", `${e.target.value / 10}%`);
  $("pl-cur").textContent = fmtClock((e.target.value / 1000) * d);
});
$("pl-range").addEventListener("change", (e) => {
  if (audio.duration) audio.currentTime = (e.target.value / 1000) * audio.duration;
  player.dragging = false;
});
$("pl-toggle").onclick = togglePlay;
$("pl-back").onclick = () => { audio.currentTime = Math.max(0, audio.currentTime - 15); };
$("pl-fwd").onclick = () => { audio.currentTime = Math.min(audio.duration || 0, audio.currentTime + 30); };
$("pl-speed").onclick = () => {
  const i = (SPEEDS.indexOf(state.rate || 1) + 1) % SPEEDS.length;
  setRate(SPEEDS[i]);
  api("/api/settings", { method: "POST", json: { playback_rate: state.rate } }).catch(() => {});
};
function setRate(r) {
  state.rate = r;
  audio.playbackRate = r;
  $("pl-speed").textContent = `${r}×`;
}
$("pl-info").onclick = () => player.ep && openEpisode(player.ep.id);
$("ep-play").onclick = () => {
  const ep = state.episode;
  if (player.ep?.id === ep.id) togglePlay(); else playEpisode(ep);
};
$("ep-transcript").addEventListener("click", (e) => {
  const line = e.target.closest(".line");
  if (!line || state.editing || !state.episode?.audio) return;
  if (window.getSelection().toString()) return; // let people select text
  const i = +line.dataset.i;
  const times = player.ep?.id === state.episode.id ? player.times : lineTimes(state.episode);
  playEpisode(state.episode, times[i] || 0);
});
document.addEventListener("keydown", (e) => {
  if (e.code !== "Space" || e.metaKey || e.ctrlKey) return;
  const t = e.target;
  if (t.closest && t.closest("input, textarea, select, [contenteditable=true], button")) return;
  if (!$("settings").classList.contains("hidden") || !$("progress").classList.contains("hidden")) return;
  e.preventDefault();
  togglePlay();
});
window.addEventListener("beforeunload", () => savePosition(true));
syncPlayButtons();

// ------------------------------------------------------------ settings
$("nav-settings").onclick = openSettings;
$("settings-done").onclick = closeSettings;
$("settings").onclick = (e) => { if (e.target.id === "settings") closeSettings(); };
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("settings").classList.contains("hidden")) closeSettings(); });

function openSettings() {
  const s = state.settings;
  $("s-provider").innerHTML = Object.entries(state.providers).map(([id, p]) => `<option value="${id}" ${id === s.provider ? "selected" : ""}>${escapeHtml(p.label)}</option>`).join("");
  fillProvider(false);
  $("s-temp").value = s.temperature;
  $("s-temp-out").textContent = (+s.temperature).toFixed(1);
  $("s-folder").value = s.episodes_dir;
  document.querySelectorAll("#s-engine button").forEach((b) => {
    b.classList.toggle("on", b.dataset.v === s.voice_engine);
    b.disabled = b.dataset.v === "macos" && !state.engines.macos;
  });
  $("s-test-out").textContent = "Your key stays on this Mac.";
  $("settings").classList.remove("hidden");
}

function fillProvider(resetToPreset) {
  const id = $("s-provider").value;
  const p = state.providers[id];
  const sameAsSaved = id === state.settings.provider && !resetToPreset;
  $("s-model").value = sameAsSaved ? state.settings.model : p.model;
  $("s-base").value = sameAsSaved ? state.settings.base_url : p.base_url;
  $("s-key").value = "";
  const hasKey = state.settings.has_key?.[id];
  $("s-key").placeholder = p.needs_key ? (hasKey ? "Saved ✓ (type to replace)" : "paste your key") : "not needed";
}
$("s-provider").onchange = () => fillProvider(true);
$("s-temp").oninput = () => ($("s-temp-out").textContent = (+$("s-temp").value).toFixed(1));
document.querySelectorAll("#s-engine button").forEach((b) => (b.onclick = () => {
  document.querySelectorAll("#s-engine button").forEach((x) => x.classList.toggle("on", x === b));
}));

async function saveSettings() {
  const payload = {
    provider: $("s-provider").value,
    model: $("s-model").value.trim(),
    base_url: $("s-base").value.trim(),
    temperature: +$("s-temp").value,
    episodes_dir: $("s-folder").value.trim(),
    voice_engine: document.querySelector("#s-engine button.on")?.dataset.v || "kokoro",
  };
  if ($("s-key").value.trim()) payload.api_key = $("s-key").value.trim();
  const engineChanged = payload.voice_engine !== state.settings.voice_engine;
  const r = await api("/api/settings", { method: "POST", json: payload });
  state.settings = r.settings;
  $("s-key").value = "";
  fillProvider(false);
  if (engineChanged) { await loadVoices(); renderHosts(); }
  const p = state.providers[state.settings.provider];
  $("create-hint").textContent = p.needs_key && !state.settings.has_key?.[state.settings.provider] ? "First, add your AI provider and key in Settings." : "";
}

async function closeSettings() {
  try { await saveSettings(); } catch (e) { toast(e.message); }
  $("settings").classList.add("hidden");
}

$("s-test").onclick = async () => {
  $("s-test-out").textContent = "Testing…";
  await saveSettings();
  const r = await api("/api/test-llm", { method: "POST" });
  $("s-test-out").textContent = r.ok ? `✓ Connected: “${r.reply.slice(0, 40)}”` : `✕ ${r.error.slice(0, 120)}`;
};

boot().catch((e) => toast(e.message, 8000));
