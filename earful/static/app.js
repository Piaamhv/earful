// Earful front end: plain JavaScript, no build step.
const TOKEN = new URLSearchParams(location.hash.slice(1)).get("t") || "";
const $ = (id) => document.getElementById(id);
const state = {
  settings: {}, providers: {}, styles: [], voices: [], projects: [], episodes: [], jobs: {},
  styleId: "educational", hostCount: 2, files: [], music: "off", musicUse: "both", episode: null, projectId: null, editing: false,
};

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

function toast(msg, ms = 3200, action) {
  const t = $("toast");
  t.innerHTML = "";
  t.append(document.createTextNode(msg));
  if (action) {
    const b = document.createElement("button");
    b.className = "toast-action";
    b.textContent = action.label;
    b.onclick = () => { t.classList.add("hidden"); action.run(); };
    t.append(b);
  }
  t.classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add("hidden"), ms);
}

const escapeHtml = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ------------------------------------------------------------ start up
async function boot() {
  const b = await api("/api/bootstrap");
  state.settings = b.settings; state.providers = b.providers; state.styles = b.styles; state.projects = b.projects || [];
  $("app-version").textContent = b.version ? `v${b.version}` : "";
  setRate(+b.settings.playback_rate || 1);
  restoreForm();
  renderStyles();
  await loadVoices();
  renderHosts();
  await refreshLibrary();
  pollJobs();
  const slot0 = b.providers[b.settings.provider]?.key_slot || b.settings.provider;
  if (!b.settings.has_key?.[slot0] && b.providers[b.settings.provider]?.needs_key) {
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
  setMusicUse(last.music_use || "both");
  setMusic(last.music || "auto");
  syncSliders();
  document.querySelectorAll("#host-count button").forEach((b) => b.classList.toggle("on", +b.dataset.n === state.hostCount));
}

function syncSliders() {
  $("minutes-out").textContent = `${$("minutes").value} min`;
  $("speed-out").textContent = `${(+$("speed").value).toFixed(2).replace(/0$/, "")}×`;
}
$("minutes").oninput = $("speed").oninput = syncSliders;

function setMusic(m) {
  if (![...$("music").options].some((o) => o.value === m)) m = "auto";
  state.music = m;
  $("music").value = m;
  $("music-use-row").classList.toggle("hidden", m === "off");
  musicNote();
}
function setMusicUse(u) {
  state.musicUse = u;
  document.querySelectorAll("#music-use button").forEach((b) => b.classList.toggle("on", b.dataset.u === u));
  musicNote();
}
function musicNote() {
  const notes = {
    background: "Music plays quietly under the talking, with an intro and outro.",
    breaks: "Short music breaks between topics, like a radio show. Ask for specific breaks in “Anything else?”.",
    both: "Quiet music under the talking, plus music breaks between topics.",
  };
  const auto = state.music === "auto" ? " Each episode gets its own music, matched to its style." : "";
  $("music-note").textContent = state.music === "off" ? "" : notes[state.musicUse] + auto;
  $("music-note").classList.toggle("hidden", state.music === "off");
}
$("music").onchange = () => setMusic($("music").value);
document.querySelectorAll("#music-use button").forEach((b) => (b.onclick = () => setMusicUse(b.dataset.u)));

// ------------------------------------------------------------ views
function showView(name) {
  for (const v of ["new", "episode", "project"]) $(`view-${v}`).classList.toggle("hidden", v !== name);
  state.view = name;
  $("nav-new").classList.toggle("active", name === "new");
  document.querySelectorAll("#library .nav-item").forEach((b) => b.classList.toggle("active", name === "episode" && b.dataset.id === state.episode?.id));
  document.querySelectorAll("#projects .nav-item").forEach((b) => b.classList.toggle("active", name === "project" && b.dataset.id === state.projectId));
  document.querySelector(".main").scrollTo(0, 0);
}

function openNew(projectId) {
  state.episode = null;
  if (projectId !== undefined) $("project-select").value = projectId || "";
  showView("new");
}
$("nav-new").onclick = () => openNew(state.view === "project" ? state.projectId : undefined);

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

// ------------------------------------------------------------ hosts & voices (matched to the language)
async function loadVoices() {
  const language = $("language").value;
  try { state.voices = (await api(`/api/voices?language=${encodeURIComponent(language)}`)).voices; } catch { state.voices = []; }
  const ids = state.voices.map((v) => v.id);
  // Default picks: a female and a male voice where we can tell, otherwise the first two.
  const female = ids.find((id) => id[1] === "f") || ids[0];
  const male = ids.find((id) => id[1] === "m") || ids[1] || ids[0];
  // Persian: Azure if you set a key; Chatterbox (two different voices) once installed; otherwise Ava + a second voice.
  const ready = (id) => state.voices.find((v) => v.id === id)?.ready;
  let persian = null;
  if (language === "Persian") {
    const azure = ids.filter((id) => id.startsWith("azure:"));
    if (state.settings.has_gemini_key) persian = ["gemini:Sulafat", "gemini:Puck"];
    else if (state.settings.has_azure_key && azure.length) persian = [azure[0], azure[1] || azure[0]];
    else if (ready("chatterbox:conversational")) persian = ["chatterbox:conversational", ids.includes("chatterbox:ava") ? "chatterbox:ava" : "ava:ava"];
    else persian = ["ava:ava", "piper:fa_IR-amir-medium"];
  }
  state.hosts.forEach((h, i) => {
    if (!ids.includes(h.voice)) h.voice = persian ? persian[i % 2] : (i === 0 ? female : male) || "";
  });
}
$("language").onchange = async () => {
  await loadVoices();
  renderHosts();
  if ($("language").value === "Persian" && !state.settings.has_gemini_key) {
    toast("For the most natural, passionate Persian hosts, add your Gemini key under Gemini voices in Settings.", 9000, { label: "Settings", run: openSettings });
  }
};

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
  state.hosts.slice(0, state.hostCount).forEach((h) => {
    const row = document.createElement("div");
    row.className = "host";
    const options = state.voices.map((v) => `<option value="${escapeHtml(v.id)}" ${v.id === h.voice ? "selected" : ""}>${escapeHtml(v.label)}</option>`).join("");
    row.innerHTML = `<input value="${escapeHtml(h.name)}" placeholder="Host name" dir="auto"><select>${options}</select><button class="play" title="Hear this voice">▶</button>`;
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
  if (host.voice.startsWith("piper:")) toast("Getting this Persian voice ready (the first time downloads it, about 60 MB)…", 6000);
  if (host.voice.startsWith("chatterbox:")) toast("Chatterbox is thinking… (it takes a little while)", 6000);
  if (host.voice.startsWith("gemini:") && !state.settings.has_gemini_key) {
    btn.classList.remove("loading");
    return toast("Gemini voices need your Gemini key. Add it in Settings.", 7000, { label: "Settings", run: openSettings });
  }
  if (host.voice.startsWith("azure:") && !state.settings.has_azure_key) {
    btn.classList.remove("loading");
    return toast("Dilara and Farid need your Azure key. Add it in Settings.", 7000, { label: "Settings", run: openSettings });
  }
  try {
    const blob = await api("/api/preview-voice", { method: "POST", json: { voice: host.voice, name: host.name, speed: +$("speed").value, language: $("language").value } });
    previewAudio?.pause();
    previewAudio = new Audio(URL.createObjectURL(blob));
    previewAudio.play();
  } catch (e) {
    if (e.message.startsWith("Installing")) { toast(e.message, 9000, { label: "Settings", run: openSettings }); watchEngines(); }
    else toast(e.message.includes("download") ? "Downloading voices the first time… try again in a minute." : e.message, 6000);
  } finally {
    btn.classList.remove("loading");
  }
}

// ------------------------------------------------------------ files (new episode)
function dropZone(zone, input, onFiles) {
  input.onchange = (e) => { onFiles([...e.target.files]); input.value = ""; };
  zone.ondragover = (e) => { e.preventDefault(); zone.classList.add("over"); };
  zone.ondragleave = () => zone.classList.remove("over");
  zone.ondrop = (e) => { e.preventDefault(); zone.classList.remove("over"); onFiles([...e.dataTransfer.files]); };
}
dropZone($("drop"), $("files"), (list) => { state.files.push(...list); renderFiles(); });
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

// ------------------------------------------------------------ create (runs in the background)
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
    music: state.music,
    music_use: state.musicUse,
    project_id: $("project-select").value || null,
    urls: $("urls").value.split("\n"),
    notes: $("notes").value.trim(),
  };
  if (!req.topic && !state.files.length && !req.notes && !req.urls.some((u) => u.trim()) && !req.project_id) {
    $("topic").focus();
    return toast("Tell Earful what the episode should be about.");
  }
  // Remember the form for next time.
  api("/api/settings", { method: "POST", json: { last: { styleId: state.styleId, hostCount: state.hostCount, hosts: state.hosts, minutes: req.minutes, speed: req.speed, language: req.language, music: state.music, music_use: state.musicUse } } });

  const form = new FormData();
  form.append("request", JSON.stringify(req));
  state.files.forEach((f) => form.append("files", f));
  $("create").disabled = true;
  try {
    const { job } = await api("/api/generate", { method: "POST", body: form });
    state.jobs[job] = { id: job, title: req.topic || "New episode", progress: 0, message: "Starting…", done: false };
    renderJobs();
    // Clear the topic and material so the next idea can go in straight away.
    $("topic").value = ""; $("notes").value = ""; $("urls").value = ""; state.files = []; renderFiles();
    toast(audio.paused ? "Creating your episode. Its progress is in the sidebar." : "Creating your episode. Keep listening, it's in the sidebar.", 4500);
    pollJobs();
  } catch (e) {
    toast(e.message, 6000);
  } finally {
    $("create").disabled = false;
  }
};

// Episodes being made show as cards in the sidebar, so you can keep listening and browsing.
let jobTimer;
async function pollJobs() {
  clearTimeout(jobTimer);
  let list = [];
  try { list = (await api("/api/jobs")).jobs; } catch { /* app is closing */ }
  const before = state.jobs;
  state.jobs = {};
  for (const j of list) {
    state.jobs[j.id] = j;
    const was = before[j.id];
    if (j.done && (!was || !was.done)) onJobDone(j);
  }
  renderJobs();
  if (list.some((j) => !j.done)) jobTimer = setTimeout(pollJobs, 900);
}

async function onJobDone(j) {
  if (j.error) {
    if (j.error !== "Cancelled.") toast(`Couldn't make “${j.title}”: ${j.error}`, 9000);
    else api(`/api/jobs/${j.id}/dismiss`, { method: "POST" });
    return;
  }
  await refreshLibrary();
  api(`/api/jobs/${j.id}/dismiss`, { method: "POST" }).then(() => { delete state.jobs[j.id]; renderJobs(); });
  if (player.ep?.id === `preview-${j.id}`) {  // you were listening to it: carry on in the finished episode
    const wasPlaying = !audio.paused;
    const at = audio.currentTime + (j.episode.music_mood ? 4 : 0);  // the music intro comes first
    const full = await api(`/api/episodes/${j.episode.id}`);
    player.ep = null;
    if (wasPlaying) playEpisode(full, at); else loadEpisode(full, at);
  }
  const open = () => openEpisode(j.episode.id);
  if (audio.paused && state.view === "new") open(); // nothing playing and you're waiting: show it
  toast(`“${j.episode.title}” is ready 🎧`, 7000, { label: "Open", run: open });
}

function renderJobs() {
  const box = $("jobs");
  const jobs = Object.values(state.jobs).filter((j) => !j.done || j.error);
  box.innerHTML = "";
  for (const j of jobs) {
    const card = document.createElement("div");
    card.className = "job" + (j.error ? " failed" : "");
    const waiting = !j.done && j.progress === 0 && /Waiting/.test(j.message || "");
    const listening = player.ep?.id === `preview-${j.id}` && !audio.paused;
    const canListen = !j.done && !j.error && j.recorded_sec >= 3;
    card.innerHTML = `<div class="job-title" dir="auto">${escapeHtml(j.title)}</div>
      <div class="job-msg">${escapeHtml(j.error ? j.error : j.message)}</div>
      ${j.error ? "" : `<div class="bar"><div style="width:${Math.max(3, j.progress * 100)}%"></div></div>`}
      ${canListen ? `<div class="job-actions"><button class="job-listen${listening ? " on" : ""}" title="Hear what's recorded so far (voices only; music is added at the end)">${listening ? "❚❚ Pause" : "▶ Listen so far"}</button><span class="job-listen-note">${fmtClock(j.recorded_sec)} ready</span></div>` : ""}
      <button class="link job-btn">${j.error ? "Dismiss" : waiting ? "Remove" : "Cancel"}</button>`;
    card.querySelector(".job-listen")?.addEventListener("click", () => listenSoFar(j));
    card.querySelector(".job-btn").onclick = async () => {
      if (j.error) await api(`/api/jobs/${j.id}/dismiss`, { method: "POST" });
      else {
        card.querySelector(".job-btn").disabled = true;
        card.querySelector(".job-msg").textContent = "Cancelling…";
        await api(`/api/jobs/${j.id}/cancel`, { method: "POST" });
        if (player.ep?.id === `preview-${j.id}`) stopPlayer();
      }
      pollJobs();
    };
    if (!j.error && !waiting) card.querySelector(".job-msg").insertAdjacentHTML("afterbegin", `<span class="spin"></span>`);
    box.appendChild(card);
  }
}

// ------------------------------------------------------------ library & projects (sidebar)
async function refreshLibrary() {
  const [{ episodes }, { projects }] = await Promise.all([api("/api/episodes"), api("/api/projects")]);
  state.episodes = episodes;
  state.projects = projects;
  renderProjectsNav();
  renderProjectSelects();
  const box = $("library");
  box.innerHTML = episodes.length ? "" : `<div class="empty">Your episodes will appear here.</div>`;
  for (const ep of episodes) box.appendChild(episodeNavItem(ep));
  syncPlayButtons();
  if (state.view === "project") renderProjectEpisodes();
}

function episodeNavItem(ep) {
  const b = document.createElement("button");
  b.className = "nav-item" + (state.view === "episode" && state.episode?.id === ep.id ? " active" : "");
  b.dataset.id = ep.id;
  const date = new Date(ep.created).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  const project = state.projects.find((p) => p.id === ep.project);
  b.innerHTML = `<span dir="auto">${escapeHtml(ep.title)}</span><small>${date} · ${fmtDuration(ep.duration_sec)}${project ? ` · ${escapeHtml(project.name)}` : ""}</small>`;
  b.onclick = () => openEpisode(ep.id);
  return b;
}

const FOLDER = '<svg viewBox="0 0 20 20" class="folder"><path d="M2.5 5.5A1.5 1.5 0 0 1 4 4h3.6c.4 0 .8.2 1.1.5L10 6h6a1.5 1.5 0 0 1 1.5 1.5v7A1.5 1.5 0 0 1 16 16H4a1.5 1.5 0 0 1-1.5-1.5z"/></svg>';

function renderProjectsNav() {
  const box = $("projects");
  box.innerHTML = state.projects.length ? "" : `<div class="empty">Group related episodes. Click + to start one.</div>`;
  for (const p of state.projects) {
    const count = state.episodes.filter((e) => e.project === p.id).length;
    const b = document.createElement("button");
    b.className = "nav-item project-item" + (state.view === "project" && state.projectId === p.id ? " active" : "");
    b.dataset.id = p.id;
    b.innerHTML = `${FOLDER}<span dir="auto">${escapeHtml(p.name)}</span><small>${count}</small>`;
    b.onclick = () => openProject(p.id);
    box.appendChild(b);
  }
}

function renderProjectSelects() {
  const opts = `<option value="">No project</option>` + state.projects.map((p) => `<option value="${p.id}">${escapeHtml(p.name)}</option>`).join("");
  for (const id of ["project-select", "ep-project"]) {
    const sel = $(id);
    const keep = sel.value;
    sel.innerHTML = opts;
    sel.value = state.projects.some((p) => p.id === keep) ? keep : "";
  }
  if (state.episode) $("ep-project").value = state.episode.project || "";
}

const fmtDuration = (s) => (s ? `${Math.max(1, Math.round(s / 60))} min` : "no audio");

function coverStyle(title) {
  let h = 0;
  for (const c of title) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `linear-gradient(145deg, hsl(${h} 70% 58%), hsl(${(h + 50) % 360} 75% 45%))`;
}
// Two initials for Latin-script titles; one letter for scripts like Persian, where letters join up.
const initials = (title) => /^[\x00-\u024f\s]*$/.test(title)
  ? title.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase()
  : [...title.trim()][0] || "";

// ------------------------------------------------------------ project page
$("new-project").onclick = () => {
  $("np-name").value = ""; $("np-desc").value = "";
  $("project-sheet").classList.remove("hidden");
  setTimeout(() => $("np-name").focus(), 50);
};
$("np-cancel").onclick = () => $("project-sheet").classList.add("hidden");
$("project-sheet").onclick = (e) => { if (e.target.id === "project-sheet") $("project-sheet").classList.add("hidden"); };
$("np-name").onkeydown = (e) => { if (e.key === "Enter") $("np-create").onclick(); };
$("np-create").onclick = async () => {
  const name = $("np-name").value.trim();
  if (!name) return $("np-name").focus();
  const p = await api("/api/projects", { method: "POST", json: { name, description: $("np-desc").value.trim() } });
  $("project-sheet").classList.add("hidden");
  await refreshLibrary();
  openProject(p.id);
  setTimeout(() => $("pj-instructions").focus(), 100);
};

function openProject(id) {
  const p = state.projects.find((x) => x.id === id);
  if (!p) return;
  state.projectId = id;
  state.episode = null;
  $("pj-name").value = p.name;
  $("pj-desc").value = p.description || "";
  $("pj-instructions").value = p.instructions || "";
  $("pj-saved").textContent = "";
  renderKnowledge(p.knowledge || []);
  renderProjectEpisodes();
  showView("project");
}

let saveTimer;
function saveProject(field, value) {
  clearTimeout(saveTimer);
  $("pj-saved").textContent = "Saving…";
  saveTimer = setTimeout(async () => {
    const p = await api(`/api/projects/${state.projectId}`, { method: "PUT", json: { [field]: value } });
    Object.assign(state.projects.find((x) => x.id === p.id), p);
    $("pj-saved").textContent = "Saved ✓";
    if (field === "name") { renderProjectsNav(); renderProjectSelects(); }
  }, 500);
}
$("pj-name").oninput = () => saveProject("name", $("pj-name").value);
$("pj-desc").oninput = () => saveProject("description", $("pj-desc").value);
$("pj-instructions").oninput = () => saveProject("instructions", $("pj-instructions").value);
$("pj-new-episode").onclick = () => openNew(state.projectId);
$("pj-delete").onclick = async () => {
  const p = state.projects.find((x) => x.id === state.projectId);
  if (!confirm(`Delete the project “${p.name}”? Its instructions and files are removed. Its episodes stay in your library.`)) return;
  await api(`/api/projects/${p.id}`, { method: "DELETE" });
  state.projectId = null;
  await refreshLibrary();
  openNew(null);
};

dropZone($("pj-drop"), $("pj-files"), async (list) => {
  if (!list.length) return;
  const form = new FormData();
  list.forEach((f) => form.append("files", f));
  try {
    const r = await api(`/api/projects/${state.projectId}/knowledge`, { method: "POST", body: form });
    renderKnowledge(r.knowledge);
    state.projects.find((x) => x.id === state.projectId).knowledge = r.knowledge;
    toast(`Added ${r.added.length} file${r.added.length === 1 ? "" : "s"} to the project`);
  } catch (e) { toast(e.message, 6000); }
});

function renderKnowledge(items) {
  const box = $("pj-knowledge");
  box.innerHTML = items.length ? "" : `<div class="empty">No files yet. Episodes in this project will read everything you add here.</div>`;
  for (const k of items) {
    const row = document.createElement("div");
    row.className = "k-item";
    row.innerHTML = `<span class="k-name" dir="auto">${escapeHtml(k.name.replace(/\.txt$/, ""))}</span><small>${k.chars < 1000 ? k.chars : Math.round(k.chars / 1000) + "k"} characters</small><button title="Remove">✕</button>`;
    row.querySelector("button").onclick = async () => {
      const r = await api(`/api/projects/${state.projectId}/knowledge/${encodeURIComponent(k.name)}`, { method: "DELETE" });
      renderKnowledge(r.knowledge);
      state.projects.find((x) => x.id === state.projectId).knowledge = r.knowledge;
    };
    box.appendChild(row);
  }
}

function renderProjectEpisodes() {
  const box = $("pj-episodes");
  const eps = state.episodes.filter((e) => e.project === state.projectId);
  box.innerHTML = eps.length ? "" : `<div class="empty card-empty">No episodes yet. Make the first one with “New episode in this project”, or move an existing episode here from its page.</div>`;
  for (const ep of eps) {
    const row = document.createElement("button");
    row.className = "ep-row";
    const date = new Date(ep.created).toLocaleDateString(undefined, { dateStyle: "medium" });
    row.innerHTML = `<span class="ep-thumb" style="background:${coverStyle(ep.title)}">${escapeHtml(initials(ep.title))}</span>
      <span class="ep-row-text"><span class="ep-row-title" dir="auto">${escapeHtml(ep.title)}</span><small dir="auto">${date} · ${fmtDuration(ep.duration_sec)}${ep.summary ? " · " + escapeHtml(ep.summary) : ""}</small></span>
      ${ep.audio ? `<span class="ep-row-play" title="Play">${ICONS.play}</span>` : ""}`;
    row.onclick = (e) => {
      if (e.target.closest(".ep-row-play")) api(`/api/episodes/${ep.id}`).then((full) => playEpisode(full));
      else openEpisode(ep.id);
    };
    box.appendChild(row);
  }
}

// ------------------------------------------------------------ episode page
async function openEpisode(id) {
  const ep = await api(`/api/episodes/${id}`);
  state.episode = ep;
  $("ep-title").textContent = ep.title;
  $("ep-summary").textContent = ep.summary;
  const date = new Date(ep.created).toLocaleDateString(undefined, { dateStyle: "medium" });
  const lang = ep.language && ep.language !== "English" ? (ep.language === "Persian" ? "Persian" : ep.language) : "";
  $("ep-meta").textContent = [date, fmtDuration(ep.duration_sec), ep.style, lang].filter(Boolean).join(" · ");
  $("ep-cover").style.background = coverStyle(ep.title);
  $("ep-cover").textContent = initials(ep.title);
  $("ep-play").classList.toggle("hidden", !ep.audio);
  $("ep-noaudio").classList.toggle("hidden", !!ep.audio);
  $("ep-project").value = ep.project || "";
  $("ep-transcript").dir = ep.language === "Persian" ? "rtl" : "ltr";
  renderTranscript(false);
  showView("episode");
  syncPlayButtons();
}

$("ep-project").onchange = async () => {
  const r = await api(`/api/episodes/${state.episode.id}/project`, { method: "POST", json: { project_id: $("ep-project").value || null } });
  state.episode.project = r.project;
  const p = state.projects.find((x) => x.id === r.project);
  toast(p ? `Moved to “${p.name}”` : "Removed from its project");
  refreshLibrary();
};

function renderTranscript(editing) {
  const ep = state.episode;
  const names = { A: ep.hosts[0].name, B: ep.hosts[ep.hosts.length - 1].name };
  const times = lineTimes(ep);
  $("ep-transcript").innerHTML = ep.lines
    .map((l, i) => `<div class="line ${l.speaker}${editing ? " editing" : ""}" data-i="${i}"><div class="who" dir="auto">${escapeHtml(names[l.speaker])}${ep.audio && !editing ? `<span class="ts">${fmtClock(times[i])}</span>` : ""}</div><div class="text" dir="auto" data-i="${i}" ${editing ? 'contenteditable="true"' : ""}>${escapeHtml(l.text)}</div></div>`)
    .join("");
  $("edit-bar").classList.toggle("hidden", !editing);
  state.editing = editing;
  lastLine = -1;
  if (!editing) highlightLine();
}

$("ep-reveal").onclick = () => api(`/api/episodes/${state.episode.id}/reveal`, { method: "POST" }).then((r) => navigator.platform.startsWith("Mac") || toast(r.path));
$("ep-edit").onclick = () => renderTranscript(true);
$("edit-cancel").onclick = () => renderTranscript(false);
$("edit-save").onclick = async () => {
  const lines = state.episode.lines
    .map((l, i) => ({ ...l, text: document.querySelector(`.text[data-i="${i}"]`).innerText.trim() }))
    .filter((l) => l.text);
  try {
    const { job } = await api(`/api/revoice/${state.episode.id}`, { method: "POST", json: { lines, speed: +$("speed").value } });
    state.jobs[job] = { id: job, title: state.episode.title, progress: 0, message: "Starting…", done: false };
    renderTranscript(false);
    renderJobs();
    toast("Re-recording in the background. It's in the sidebar.");
    pollJobs();
  } catch (e) { toast(e.message); }
};
$("ep-delete").onclick = async () => {
  if (!confirm(`Delete “${state.episode.title}”? This removes its audio and transcript.`)) return;
  if (player.ep?.id === state.episode.id) stopPlayer();
  await api(`/api/episodes/${state.episode.id}`, { method: "DELETE" });
  await refreshLibrary();
  openNew();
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

// Listen to an episode while it's still being made. Each click picks up the newest audio and carries on
// from where you were, so you can decide early whether to keep it or cancel it.
function listenSoFar(job) {
  const id = `preview-${job.id}`;
  if (player.ep?.id === id && !audio.paused) { audio.pause(); renderJobs(); return; }
  const resumeAt = player.ep?.id === id ? audio.currentTime : 0;
  savePosition(true);
  player.ep = { id, preview: true, jobId: job.id, title: job.title, hosts: [], lines: [], times: [] };
  player.times = [];
  audio.src = `/preview/${job.id}.wav?t=${TOKEN}&n=${Date.now()}`;
  audio.playbackRate = state.rate || 1;
  if (resumeAt) audio.addEventListener("loadedmetadata", () => { audio.currentTime = Math.min(resumeAt, Math.max(0, audio.duration - 0.5)); }, { once: true });
  $("pl-title").textContent = job.title;
  $("pl-sub").textContent = "Still being made · voices only, music comes at the end";
  $("pl-cover").style.background = coverStyle(job.title);
  $("pl-cover").textContent = initials(job.title);
  $("player").classList.remove("hidden");
  audio.play().then(renderJobs).catch((e) => toast(`Couldn't play: ${e.message}`));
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
  if (next && !audio.paused && state.view === "episode") {
    const main = document.querySelector(".main").getBoundingClientRect();
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.top >= main.top && r.bottom <= main.bottom - 80; };
    if ((!prev || visible(prev)) && !visible(next)) next.scrollIntoView({ block: "center", behavior: "smooth" });
  }
  lastLine = i;
}

function savePosition(force) {
  if (!player.ep || player.ep.preview || !audio.duration) return;
  const now = Date.now();
  if (!force && now - player.lastSaved < 8000) return;
  player.lastSaved = now;
  const pos = audio.ended ? 0 : Math.round(audio.currentTime);
  player.ep.position = pos;
  if (state.episode?.id === player.ep.id) state.episode.position = pos;
  api(`/api/episodes/${player.ep.id}/position`, { method: "POST", json: { seconds: pos } }).catch(() => {});
}

audio.addEventListener("play", () => { syncPlayButtons(); if (player.ep?.preview) renderJobs(); });
audio.addEventListener("pause", () => { syncPlayButtons(); savePosition(true); if (player.ep?.preview) renderJobs(); });
audio.addEventListener("ended", () => {
  syncPlayButtons(); savePosition(true);
  const job = player.ep?.preview && state.jobs[player.ep.jobId];
  if (job && !job.done && job.recorded_sec > audio.duration + 2) listenSoFar(job);  // more is ready: keep going
  else renderJobs();
});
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
$("pl-info").onclick = () => player.ep && !player.ep.preview && openEpisode(player.ep.id);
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
  if (document.querySelector(".overlay:not(.hidden)")) return;
  e.preventDefault();
  togglePlay();
});
window.addEventListener("beforeunload", () => savePosition(true));
syncPlayButtons();

// ------------------------------------------------------------ settings
$("nav-settings").onclick = openSettings;
$("settings-done").onclick = closeSettings;
$("settings").onclick = (e) => { if (e.target.id === "settings") closeSettings(); };
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!$("settings").classList.contains("hidden")) closeSettings();
  $("project-sheet").classList.add("hidden");
});

function openSettings() {
  const s = state.settings;
  $("s-provider").innerHTML = Object.entries(state.providers).map(([id, p]) => `<option value="${id}" ${id === s.provider ? "selected" : ""}>${escapeHtml(p.label)}</option>`).join("");
  fillProvider(false);
  $("s-temp").value = s.temperature;
  $("s-temp-out").textContent = (+s.temperature).toFixed(1);
  $("s-folder").value = s.episodes_dir;
  $("s-test-out").textContent = "Your key stays on this Mac.";
  $("s-az-region").value = s.azure_region || "";
  $("s-az-out").textContent = "Used only for Persian voices Dilara and Farid.";
  $("s-gem-out").textContent = "Hosts act out every line: excitement, surprise, warmth.";
  newBoxes = {}; keyTests = {};
  renderKeyLists();
  $("settings").classList.remove("hidden");
  watchEngines();
}

function fillProvider(resetToPreset) {
  const id = $("s-provider").value;
  const p = state.providers[id];
  const sameAsSaved = id === state.settings.provider && !resetToPreset;
  $("s-model").value = sameAsSaved ? state.settings.model : p.model;
  $("s-base").value = sameAsSaved ? state.settings.base_url : p.base_url;
  $("s-keys-row").classList.toggle("hidden", !p.needs_key);
  $("s-free-note").hidden = !p.free;
  renderKeyLists();
  fillModelMenu(id);
}
$("s-provider").onchange = () => { newBoxes = {}; fillProvider(true); };

// The Model menu: for OpenRouter's free option, the free models available right now.
async function fillModelMenu(provider) {
  const list = $("s-model-list");
  list.innerHTML = "";
  if (!state.providers[provider]?.free) return;
  try {
    const r = await api("/api/openrouter/free-models");
    list.innerHTML = r.models.map((m) => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.name)}</option>`).join("");
  } catch { /* offline: you can still type a model name */ }
}

// ------------------------------------------------------------ API key lists (several keys, tried in order)
const keySlot = (provider) => state.providers[provider]?.key_slot || provider;
const KEY_LISTS = [
  { el: "s-keys", slot: () => keySlot($("s-provider").value), what: "API key" },
  { el: "s-gem-keys", slot: () => "gemini", what: "Gemini API key" },
  { el: "s-az-keys", slot: () => "azure", what: "Speech key" },
];
let keyTests = {};   // slot -> [{key, ok, error}] from the last Test, to mark each key ✓ or ✕
let newBoxes = {};   // slot -> number of empty boxes opened with "+ Add API key"
const eye = '<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M1.5 10S4.5 4 10 4s8.5 6 8.5 6-3 6-8.5 6S1.5 10 1.5 10z"/><circle cx="10" cy="10" r="2.6"/></svg>';
const trash = '<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3.5 5.5h13M8 5.5V4h4v1.5M5.5 5.5l.8 10.5h7.4l.8-10.5M8.5 8.5v5M11.5 8.5v5"/></svg>';

// One box per key: saved keys show ••••abcd (type in the box to replace it); "+ Add API key" opens an empty box.
function renderKeyLists() {
  for (const k of KEY_LISTS) {
    const box = $(k.el), slot = k.slot();
    const hints = state.settings.key_hints?.[slot] || [];
    const tests = keyTests[slot] || [];
    let extra = newBoxes[slot] || 0;
    if (!hints.length && !extra) extra = 1;  // always at least one box to paste into
    const total = hints.length + extra;
    let html = "";
    for (let i = 0; i < total; i++) {
      const saved = i < hints.length;
      const t = saved && tests.find((x) => x.key === i + 1);
      const mark = t ? (t.ok ? " ok" : " bad") : "";
      const role = total > 1 ? (i === 0 ? "tried first" : "backup, used if the keys above fail") : "";
      const ph = saved ? `••••••••${hints[i].replace("…", "")}  (saved, type to replace)` : `paste your ${k.what}`;
      html += `<div class="key-box${saved ? " saved" : " new"}${mark}" data-i="${i}" title="${t && !t.ok ? escapeHtml(t.error || "") : ""}">
        <div class="key-label">Key ${i + 1}${role ? ` <span>· ${role}</span>` : ""}${t ? (t.ok ? ' <b class="ok">✓ works</b>' : ' <b class="bad">✕ failed</b>') : ""}</div>
        <div class="key-field">
          <input type="password" autocomplete="off" spellcheck="false" placeholder="${escapeHtml(ph)}">
          <button class="kb" data-act="show" title="Show what you type">${eye}</button>
          ${saved && i > 0 ? `<button class="kb" data-act="up" title="Move up: try this key earlier">↑</button>` : ""}
          <button class="kb danger" data-act="remove" title="${saved ? "Delete this key" : "Close this box"}">${trash}</button>
        </div></div>`;
    }
    html += `<button class="key-plus" data-act="plus">+ Add ${hints.length ? "another" : "an"} ${k.what}</button>`;
    box.innerHTML = html;

    box.querySelectorAll(".key-box").forEach((row) => {
      const i = +row.dataset.i, saved = i < hints.length, input = row.querySelector("input");
      const commit = () => {
        const v = input.value.trim();
        if (!v) return;
        input.value = "";
        if (saved) editKeys(slot, { action: "replace", index: i, key: v }, "Key replaced.");
        else { newBoxes[slot] = Math.max(0, (newBoxes[slot] || 1) - 1); editKeys(slot, { action: "add", key: v }, "Key saved."); }
      };
      input.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } };
      input.onchange = commit;  // pasting and leaving the box saves it too
      row.querySelectorAll("button[data-act]").forEach((b) => {
        b.onclick = () => {
          const act = b.dataset.act;
          if (act === "show") { input.type = input.type === "password" ? "text" : "password"; b.classList.toggle("on"); input.focus(); return; }
          if (act === "up") return editKeys(slot, { action: "up", index: i });
          if (act === "remove") {
            if (!saved) { newBoxes[slot] = Math.max(0, (newBoxes[slot] || 1) - 1); return renderKeyLists(); }
            if (!confirm(`Delete key ${i + 1} (••••${hints[i].replace("…", "")})?`)) return;
            editKeys(slot, { action: "remove", index: i }, "Key deleted.");
          }
        };
      });
    });
    box.querySelector(".key-plus").onclick = () => {
      newBoxes[slot] = (newBoxes[slot] || 0) + (hints.length || newBoxes[slot] ? 1 : 2);
      renderKeyLists();
      const boxes = $(k.el).querySelectorAll(".key-box.new input");
      boxes[boxes.length - 1]?.focus();
    };
  }
}

// Keys typed into boxes but not yet saved (when Settings closes or Test is pressed).
async function savePendingKeys() {
  for (const k of KEY_LISTS) {
    const slot = k.slot(), hints = state.settings.key_hints?.[slot] || [];
    const rows = [...$(k.el).querySelectorAll(".key-box")];
    for (const row of rows) {
      const v = row.querySelector("input").value.trim();
      if (!v) continue;
      row.querySelector("input").value = "";
      const i = +row.dataset.i;
      await editKeys(slot, i < hints.length ? { action: "replace", index: i, key: v } : { action: "add", key: v }, null, true);
    }
  }
  newBoxes = {};
  renderKeyLists();
}

async function editKeys(slot, body, message, quiet) {
  if ((body.action === "add" || body.action === "replace") && !body.key?.trim()) return;
  try {
    const r = await api(`/api/keys/${encodeURIComponent(slot)}`, { method: "POST", json: body });
    const hadGemini = state.settings.has_gemini_key;
    state.settings = r.settings;
    delete keyTests[slot];
    if (!quiet) renderKeyLists();
    if (message) toast(message);
    if (!hadGemini && state.settings.has_gemini_key && $("language").value === "Persian") {
      state.hosts.forEach((h) => { h.voice = ""; });
      await loadVoices(); renderHosts();
    }
  } catch (e) { toast(e.message, 6000); }
}

// "✓ key 1 · ✕ key 2: not accepted" after a Test, and marks on the key list.
function showTestResult(out, slot, r, okText) {
  keyTests[slot] = r.results || [];
  renderKeyLists();
  const res = r.results || [];
  if (res.length > 1) {
    out.textContent = res.map((x) => `${x.ok ? "✓" : "✕"} key ${x.key}`).join(" · ") + (r.ok ? "" : `: ${r.error.slice(0, 100)}`);
  } else {
    out.textContent = r.ok ? okText(r) : `✕ ${(r.error || "").slice(0, 160)}`;
  }
}
$("s-temp").oninput = () => ($("s-temp-out").textContent = (+$("s-temp").value).toFixed(1));

async function saveSettings() {
  const payload = {
    provider: $("s-provider").value,
    model: $("s-model").value.trim(),
    base_url: $("s-base").value.trim(),
    temperature: +$("s-temp").value,
    episodes_dir: $("s-folder").value.trim(),
    azure_region: $("s-az-region").value.trim(),
  };
  const hadGemini = state.settings.has_gemini_key;
  const hadAzure = state.settings.has_azure_key;
  const folderChanged = payload.episodes_dir !== state.settings.episodes_dir;
  const r = await api("/api/settings", { method: "POST", json: payload });
  state.settings = r.settings;
  await savePendingKeys();  // after the provider is saved, so the AI writer's keys go to the right list
  fillProvider(false);
  if (!hadGemini && state.settings.has_gemini_key && $("language").value === "Persian") {
    state.hosts.forEach((h) => { h.voice = ""; });
    await loadVoices();
    renderHosts();
  }
  if (folderChanged) refreshLibrary();
  if (!hadAzure && state.settings.has_azure_key && $("language").value === "Persian") {
    state.hosts.forEach((h) => { if (h.voice.startsWith("piper:")) h.voice = ""; });
    await loadVoices();
    renderHosts();
  }
  const p = state.providers[state.settings.provider];
  $("create-hint").textContent = p.needs_key && !state.settings.has_key?.[keySlot(state.settings.provider)] ? "First, add your AI provider and key in Settings." : "";
}

async function closeSettings() {
  try { await saveSettings(); } catch (e) { toast(e.message); }
  $("settings").classList.add("hidden");
}

$("s-test").onclick = async () => {
  $("s-test-out").textContent = "Testing…";
  await saveSettings();
  const r = await api("/api/test-llm", { method: "POST" });
  showTestResult($("s-test-out"), keySlot(state.settings.provider), r, (x) => `✓ Connected: “${x.reply.slice(0, 40)}”`);
};

$("s-gem-test").onclick = async () => {
  $("s-gem-out").textContent = "Testing…";
  await saveSettings();
  const r = await api("/api/test-gemini-voice", { method: "POST" });
  showTestResult($("s-gem-out"), "gemini", r, () => "✓ Gemini voices work.");
};

$("s-az-test").onclick = async () => {
  $("s-az-out").textContent = "Testing…";
  await saveSettings();
  const r = await api("/api/test-azure", { method: "POST" });
  showTestResult($("s-az-out"), "azure", r, () => "✓ Azure works. Dilara and Farid are ready.");
};

boot().catch((e) => toast(e.message, 8000));


// ------------------------------------------------------------ local Persian engines (Ava, Chatterbox)
let engineTimer = null;
async function refreshEngines() {
  let r;
  try { r = await api("/api/engines"); } catch { return false; }
  let busy = false;
  document.querySelectorAll("#engines .engine").forEach((row) => {
    const e = r.engines[row.dataset.engine];
    const btn = row.querySelector("button"), msg = row.querySelector(".engine-msg"), bar = row.querySelector(".bar");
    btn.disabled = e.state === "installing" || e.state === "ready";
    btn.textContent = e.state === "ready" ? "Installed ✓" : e.state === "installing" ? "Installing…" : e.state === "error" ? "Try again" : "Install";
    msg.textContent = e.state === "installing" ? e.message : e.state === "error" ? `✕ ${e.message.slice(0, 220)}` : "";
    bar.classList.toggle("hidden", e.state !== "installing");
    bar.firstElementChild.style.width = `${Math.round((e.fraction || 0) * 100)}%`;
    if (e.state === "installing") busy = true;
  });
  const box = $("clip-list");
  box.innerHTML = "";
  r.clips.forEach((c) => {
    const pill = document.createElement("span");
    pill.className = "file-pill";
    const builtIn = ["conversational", "canonical", "codeswitch"].includes(c.id);
    pill.innerHTML = `${escapeHtml(c.label)}${builtIn ? "" : ' <button title="Remove">✕</button>'}`;
    pill.querySelector("button")?.addEventListener("click", async () => {
      await api(`/api/voice-clips/${encodeURIComponent(c.id)}`, { method: "DELETE" });
      refreshEngines(); loadVoices().then(renderHosts);
    });
    box.appendChild(pill);
  });
  return busy;
}
async function watchEngines() {
  clearTimeout(engineTimer);
  const busy = await refreshEngines();
  if (busy) engineTimer = setTimeout(watchEngines, 1500);
  else { await loadVoices(); renderHosts(); }
}
document.querySelectorAll("#engines .engine button").forEach((btn) => {
  btn.onclick = async () => {
    await api(`/api/engines/${btn.closest(".engine").dataset.engine}/install`, { method: "POST" });
    watchEngines();
  };
});
$("clip-file").onchange = async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const name = file.name.replace(/\.[^.]+$/, "");  // the file name becomes the voice name, e.g. Sara.m4a → Sara
  const form = new FormData();
  form.append("file", file);
  form.append("name", name || file.name);
  try {
    await api("/api/voice-clips", { method: "POST", body: form });
    toast(`Added the voice “${name}”. Pick it for a host in a Persian episode.`, 5000);
    refreshEngines(); await loadVoices(); renderHosts();
  } catch (err) { toast(err.message, 6000); }
};
