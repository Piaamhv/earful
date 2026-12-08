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
  state.videoFormats = b.video_formats || {};
  state.imageServices = b.image_services || {};
  state.clipServices = b.clip_services || {};
  state.studio = b.studio || { styles: {}, cuts: {}, looks: {} };
  state.settings = b.settings; state.providers = b.providers; state.voiceServices = b.voice_services || {}; state.styles = b.styles; state.projects = b.projects || [];
  $("app-version").textContent = b.version ? `v${b.version}` : "";
  setRate(+b.settings.playback_rate || 1);
  restoreForm();
  renderStyles();
  await loadVoices();
  renderHosts();
  await refreshLibrary();
  pollJobs();
  updateCreateHint();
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
  for (const v of ["new", "episode", "project", "videos", "studio-new", "studio"]) $(`view-${v}`).classList.toggle("hidden", v !== name);
  $("nav-videos").classList.toggle("active", name === "videos" || name === "studio");
  $("nav-studio").classList.toggle("active", name === "studio-new");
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
      applyRecommended(s);
      renderStyles();
    };
    box.appendChild(b);
  }
}

// Picking a style sets the rest of the form to what suits it (you can still change anything).
const MOOD_NAMES = { lofi: "lo-fi", ambient: "ambient", cinematic: "cinematic", jazz: "jazzy", news: "news", playful: "playful", upbeat: "upbeat", calm: "calm", auto: "matched", off: "no" };
function applyRecommended(style) {
  const r = style.recommend;
  if (!r) {
    if (style.hosts) setHostCount(style.hosts);
    $("style-note").classList.add("hidden");
    return;
  }
  if (r.hosts) setHostCount(r.hosts);
  if (r.minutes) $("minutes").value = r.minutes;
  if (r.speed) $("speed").value = r.speed;
  if (r.music) setMusic(r.music);
  if (r.music_use) setMusicUse(r.music_use);
  syncSliders();
  const music = r.music === "off" ? "no music" : `${MOOD_NAMES[r.music] || r.music} music${r.music_use ? ` (${r.music_use === "both" ? "background + breaks" : r.music_use})` : ""}`;
  $("style-note").innerHTML = `<b>Set for ${escapeHtml(style.name)}:</b> ${r.minutes} min · ${r.hosts === 1 ? "solo" : "two hosts"} · ${music} · ${(+r.speed).toFixed(2).replace(/0$/, "")}× speed. Change anything you like.`;
  $("style-note").classList.remove("hidden");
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
  const recommend = { minutes: +$("minutes").value, hosts: state.hostCount, music: state.music, music_use: state.musicUse, speed: +$("speed").value };
  const custom = [...(state.settings.custom_styles || []), { id: "custom-" + Date.now(), name, hosts: state.hostCount, instructions, recommend }];
  const r = await api("/api/settings", { method: "POST", json: { custom_styles: custom } });
  state.settings = r.settings; state.styles = r.styles;
  state.styleId = custom[custom.length - 1].id;
  renderStyles();
  toast(`Saved “${name}”, with your current length, hosts, music and speed.`);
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
    const first = (state.settings.voice_services || []).find((v) => v.key_hint && (v.service !== "azure" || v.region));
    const pairs = { gemini: ["gemini:Sulafat", "gemini:Puck"], openai: ["openai:coral", "openai:ash"],
      elevenlabs: ["elevenlabs:21m00Tcm4TlvDq8ikWAM", "elevenlabs:JBFqnCBsd6RMkjVDRZzb"], azure: ["azure:fa-IR-DilaraNeural", "azure:fa-IR-FaridNeural"] };
    if (first) persian = pairs[first.service];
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
  if ($("language").value === "Persian" && !state.settings.has_voice_service) {
    toast("For the most natural, passionate Persian hosts, add a voice service (e.g. Google Gemini) under Online voices in Settings.", 9000, { label: "Settings", run: openSettings });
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
  if (/^(gemini|openai|elevenlabs|azure):/.test(host.voice) && !state.settings.has_voice_service) {
    btn.classList.remove("loading");
    return toast("Online voices need a voice service. Add one under Online voices in Settings.", 7000, { label: "Settings", run: openSettings });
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
  if (j.kind === "studio" && !j.error) {
    api(`/api/jobs/${j.id}/dismiss`, { method: "POST" }).then(() => { delete state.jobs[j.id]; renderJobs(); });
    const id = j.video.id;
    if (state.view === "studio" && VP?.id === id) openStudioVideo(id);
    else if (state.view === "studio-new" || !state.view) openStudioVideo(id);
    else if (state.view === "videos") renderVideos();
    toast(`Your video “${j.video.title}” is ready 🎬`, 8000, { label: "Open", run: () => openStudioVideo(id) });
    return;
  }
  if (j.kind === "video" && !j.error) {
    api(`/api/jobs/${j.id}/dismiss`, { method: "POST" }).then(() => { delete state.jobs[j.id]; renderJobs(); });
    const v = { ...j.video, episode_id: j.episode.id, episode_title: j.episode.title };
    if (state.view === "videos") renderVideos();
    if (state.view === "episode" && state.episode?.id === v.episode_id) openEpisode(v.episode_id);
    toast(`Your video of “${j.episode.title}” is ready 🎬`, 8000, { label: "Watch", run: () => watchVideo(v) });
    return;
  }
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
  if (audio.paused && (!state.view || state.view === "new")) open(); // nothing playing and you're waiting: show it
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
// ------------------------------------------------------------ what an episode cost (estimate, see costs.py)
const usd = (v) => (v === 0 ? "free" : v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`);
const num = (n) => Math.round(n).toLocaleString();
function renderCost(ep, box = $("ep-cost"), none = "not tracked for episodes made before Earful 0.10") {
  const runs = ep.costs || [];
  if (!runs.length) {
    box.innerHTML = `<summary><span>Cost</span><span class="muted">${none}</span></summary>`;
    return;
  }
  const total = runs.reduce((a, r) => a + (r.total_usd || 0), 0);
  const unknown = runs.some((r) => !r.complete);
  const rows = runs.map((r) => {
    const lines = r.lines.map((l) => {
      const what = l.kind === "writer" ? "Writing" : l.kind === "image" ? "Pictures" : l.kind === "clip" ? "Clips" : "Voices";
      const name = l.model && !l.local ? `${escapeHtml(l.service)} <span class="muted">${escapeHtml(l.model)}</span>` : escapeHtml(l.service);
      let amount = "";
      if (l.kind === "writer") amount = `${l.calls} call${l.calls === 1 ? "" : "s"} · ${num(l.in)} in / ${num(l.out)} out tokens`;
      else if (l.kind === "image") amount = `${l.calls} picture${l.calls === 1 ? "" : "s"}`;
      else if (l.kind === "clip") amount = `${l.calls} clip${l.calls === 1 ? "" : "s"} · ${Math.round(l.seconds)} s`;
      else if (!l.local) amount = `${l.calls} line${l.calls === 1 ? "" : "s"} · ${l.seconds < 90 ? Math.round(l.seconds) + " s" : Math.round(l.seconds / 60) + " min"} · ${num(l.chars)} characters`;
      const price = l.unknown ? `<span class="muted">price unknown</span>` : usd(l.usd);
      return `<div class="cost-line"><span class="cost-what">${what}</span><span class="cost-name">${name}<small>${amount}</small></span><span class="cost-usd">${price}</span></div>`;
    }).join("");
    return `<div class="cost-run"><div class="cost-run-head"><span>${escapeHtml(r.what)}</span><span>${usd(r.total_usd)}</span></div>${lines || '<div class="cost-line muted">Nothing paid: everything ran on your Mac.</div>'}</div>`;
  }).join("");
  box.innerHTML = `<summary><span>Cost</span><b>${total === 0 && !unknown ? "free" : "≈ " + usd(total)}${unknown ? "+" : ""}</b><span class="muted">estimate · tap for details</span></summary>
    ${rows}<p class="footnote">Estimated from public list prices (checked ${escapeHtml(runs[0].prices_checked || "")}). Free tiers, credits and plan allowances aren't counted${unknown ? "; “+” means one model's price isn't known to Earful" : ""}.</p>`;
}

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
  $("ep-video").classList.toggle("hidden", !ep.audio);
  renderCost(ep);
  const vids = (ep.videos || []).map((v) => ({ ...v, episode_id: ep.id, episode_title: ep.title })).reverse();
  $("ep-videos-wrap").classList.toggle("hidden", !vids.length);
  fillVideoGrid($("ep-videos"), vids, false);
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
  if (!$("video-player").classList.contains("hidden")) closeWatch();
  $("video-sheet").classList.add("hidden");
  $("project-sheet").classList.add("hidden");
});

const eye = '<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M1.5 10S4.5 4 10 4s8.5 6 8.5 6-3 6-8.5 6S1.5 10 1.5 10z"/><circle cx="10" cy="10" r="2.6"/></svg>';
const trash = '<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3.5 5.5h13M8 5.5V4h4v1.5M5.5 5.5l.8 10.5h7.4l.8-10.5M8.5 8.5v5M11.5 8.5v5"/></svg>';
function openSettings() {
  const s = state.settings;
  $("s-temp").value = s.temperature;
  $("s-temp-out").textContent = (+s.temperature).toFixed(1);
  $("s-folder").value = s.episodes_dir;
  loadDrafts();
  renderConns("writers");
  renderConns("voice_services");
  renderConns("image_services");
  renderConns("clip_services");
  $("settings").classList.remove("hidden");
  watchEngines();
}
$("s-temp").oninput = () => ($("s-temp-out").textContent = (+$("s-temp").value).toFixed(1));

// ------------------------------------------------------------ connections: complete boxes, tried from the top
// AI writers: provider + model + address + key. Voice services: service + model + (region) + key.
// Box 1 is used for every request; box 2 only when box 1 fails, then box 3.
const CONN = {
  writers: { el: "s-writers", typeKey: "provider", order: ["gemini", "openai", "openrouter_free", "anthropic", "openrouter", "groq", "ollama", "lmstudio", "custom"] },
  voice_services: { el: "s-voices", typeKey: "service", order: ["gemini", "openai", "elevenlabs", "azure"] },
  image_services: { el: "s-images", typeKey: "service", order: ["pollinations", "cloudflare", "gemini", "higgsfield", "openai"] },
  clip_services: { el: "s-clips", typeKey: "service", order: ["higgsfield"] },
};
let drafts = { writers: [], voice_services: [], image_services: [], clip_services: [] };
const testMarks = {};  // connection id -> {ok, text}
const presets = (kind) => ({ writers: state.providers, voice_services: state.voiceServices, image_services: state.imageServices, clip_services: state.clipServices }[kind]);
const isMedia = (kind) => kind === "image_services" || kind === "clip_services";

function loadDrafts() {
  drafts.writers = (state.settings.writers || []).map((c) => ({ ...c, key: "" }));
  drafts.voice_services = (state.settings.voice_services || []).map((c) => ({ ...c, key: "" }));
  drafts.image_services = (state.settings.image_services || []).map((c) => ({ ...c, key: "" }));
  drafts.clip_services = (state.settings.clip_services || []).map((c) => ({ ...c, key: "" }));
}

function newConn(kind) {
  const used = drafts[kind].map((c) => c[CONN[kind].typeKey]);
  const type = CONN[kind].order.find((t) => !used.includes(t)) || CONN[kind].order[0];
  const id = Math.random().toString(36).slice(2, 10);
  if (kind === "writers") { const p = state.providers[type]; return { id, provider: type, model: p.model, base_url: p.base_url, key: "", key_hint: "" }; }
  if (isMedia(kind)) return { id, service: type, model: presets(kind)[type].model, account: "", key: "", key_hint: "" };
  return { id, service: type, model: state.voiceServices[type].model, region: "", key: "", key_hint: "" };
}

function renderConns(kind) {
  const box = $(CONN[kind].el), list = drafts[kind], typeKey = CONN[kind].typeKey;
  const what = { writers: "AI writer", voice_services: "voice service", image_services: "picture service", clip_services: "clip service" }[kind];
  box.innerHTML = "";
  list.forEach((c, i) => {
    const preset = presets(kind)[c[typeKey]];
    const card = document.createElement("div");
    const mark = testMarks[c.id];
    card.className = "conn card" + (mark ? (mark.ok ? " ok" : " bad") : "");
    const options = CONN[kind].order.filter((t) => presets(kind)[t]).map((t) => `<option value="${t}" ${t === c[typeKey] ? "selected" : ""}>${escapeHtml(presets(kind)[t].label)}</option>`).join("");
    const needsKey = kind === "writers" ? preset.needs_key : true;
    const optionalKey = kind === "image_services" && !preset.needs_key;
    const keyPh = c.key_hint ? `••••••••${c.key_hint.replace("…", "")}  (saved, type to replace)` : optionalKey ? "optional: free key for more speed" : (needsKey ? "paste the API key" : "not needed");
    const role = list.length > 1 ? (i === 0 ? "tried first" : "backup, used if the ones above fail") : "";
    const help = kind === "writers" ? (preset.free ? "Free: get a key at openrouter.ai/settings/keys. About 50 requests a day." : "") : preset.help;
    card.innerHTML = `
      <div class="conn-head"><span class="conn-n">${i + 1}</span><b>${escapeHtml(preset.label)}</b><span class="conn-role">${role}</span>
        <span class="conn-tools">${i > 0 ? `<button class="kb" data-act="up" title="Move up: try this one earlier">↑</button>` : ""}<button class="kb danger" data-act="remove" title="Remove this ${what}">${trash}</button></span></div>
      <div class="row between"><span>${kind === "writers" ? "Provider" : "Service"}</span><select data-f="${typeKey}">${options}</select></div>
      ${kind === "voice_services" && c.service === "azure" ? "" : `<div class="row between"><span>Model</span><input data-f="model" list="dl-${c.id}" placeholder="${escapeHtml(kind === "writers" ? preset.model || "model name" : preset.model || "automatic")}" value="${escapeHtml(c.model || "")}"><datalist id="dl-${c.id}"></datalist></div>`}
      ${kind === "writers" ? `<div class="row between"><span>Address</span><input data-f="base_url" placeholder="https://…/v1" value="${escapeHtml(c.base_url || "")}"></div>` : ""}
      ${isMedia(kind) && preset.needs_account ? `<div class="row between"><span>${escapeHtml(preset.account_label || "Account ID")}</span><input data-f="account" placeholder="${preset.account_label ? "from cloud.higgsfield.ai" : "from the Cloudflare dashboard"}" value="${escapeHtml(c.account || "")}"></div>` : ""}
      ${kind === "voice_services" && preset.needs_region ? `<div class="row between"><span>Region</span><input data-f="region" placeholder="e.g. westeurope" value="${escapeHtml(c.region || "")}"></div>` : ""}
      ${needsKey ? `<div class="row between"><span>${escapeHtml(preset.key_label || "API key")}</span><span class="key-field"><input data-f="key" type="password" autocomplete="off" spellcheck="false" placeholder="${escapeHtml(keyPh)}"><button class="kb" data-act="show" title="Show what you type">${eye}</button></span></div>` : ""}
      <div class="row between"><span class="muted conn-out">${escapeHtml(mark ? mark.text : help || "Your key stays on this Mac.")}</span><button class="secondary" data-act="test">Test</button></div>`;
    card.querySelectorAll("[data-f]").forEach((el) => {
      el.onchange = () => {
        const f = el.dataset.f;
        c[f] = el.value.trim();
        if (f === typeKey) {  // new provider/service: start from its defaults
          const p = presets(kind)[c[typeKey]];
          c.model = p.model || "";
          if (kind === "writers") c.base_url = p.base_url;
          c.key = ""; c.key_hint = "";
          delete testMarks[c.id];
          renderConns(kind);
        }
        saveConns(kind);
      };
      if (el.dataset.f === "key") el.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); el.blur(); } };
    });
    card.querySelectorAll("button[data-act]").forEach((b) => {
      b.onclick = async () => {
        const act = b.dataset.act;
        if (act === "show") { const k = card.querySelector('[data-f="key"]'); k.type = k.type === "password" ? "text" : "password"; b.classList.toggle("on"); return k.focus(); }
        if (act === "up") { [list[i - 1], list[i]] = [list[i], list[i - 1]]; renderConns(kind); return saveConns(kind); }
        if (act === "remove") {
          if ((c.key_hint || c.key) && !confirm(`Remove ${what} ${i + 1} (${preset.label})? Its key is deleted.`)) return;
          list.splice(i, 1); renderConns(kind); return saveConns(kind, kind === "writers" ? "AI writer removed." : "Voice service removed.");
        }
        if (act === "test") return testConn(kind, c, card);
      };
    });
    box.appendChild(card);
    if (kind === "writers" && preset.free) fillModelMenu(c.id);
    if (preset.models) { const dl = card.querySelector(`#dl-${c.id}`); if (dl) dl.innerHTML = preset.models.map((m) => `<option value="${escapeHtml(m)}">`).join(""); }
  });
  const plus = document.createElement("button");
  plus.className = "key-plus";
  plus.textContent = list.length ? `+ Add a backup ${what}` : `+ Add a ${what}`;
  plus.onclick = () => {
    list.push(newConn(kind));
    renderConns(kind);
    saveConns(kind);
    box.querySelector(".conn:last-of-type select")?.focus();
  };
  box.appendChild(plus);
}

// The Model menu for OpenRouter's free option: the free models available right now.
async function fillModelMenu(id) {
  try {
    const r = await api("/api/openrouter/free-models");
    const dl = $(`dl-${id}`);
    if (dl) dl.innerHTML = r.models.map((m) => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.name)}</option>`).join("");
  } catch { /* offline: you can still type a model name */ }
}

let saving = Promise.resolve();
function saveConns(kind, message) {
  // Read what's typed right now (keys included), send the whole ordered list; a blank key keeps the saved one.
  document.querySelectorAll(`#${CONN[kind].el} .conn`).forEach((card, i) => {
    const k = card.querySelector('[data-f="key"]');
    if (k && k.value.trim() && drafts[kind][i]) drafts[kind][i].key = k.value.trim();
  });
  const list = drafts[kind].map(({ key_hint, ...c }) => c);
  saving = saving.then(async () => {
    try {
      const hadVoice = state.settings.has_voice_service;
      const r = await api(`/api/connections/${kind}`, { method: "POST", json: { list } });
      state.settings = r.settings;
      const saved = Object.fromEntries((r.settings[kind] || []).map((c) => [c.id, c]));
      drafts[kind].forEach((c, i) => {
        if (!c.key) return;
        c.key = ""; c.key_hint = saved[c.id]?.key_hint || "";
        const card = document.querySelectorAll(`#${CONN[kind].el} .conn`)[i];
        const k = card?.querySelector('[data-f="key"]');
        if (k) { k.value = ""; k.type = "password"; k.placeholder = `••••••••${c.key_hint.replace("…", "")}  (saved, type to replace)`; }
        toast("Key saved.");
      });
      if (message) toast(message);
      updateCreateHint();
      if (kind === "voice_services" && hadVoice !== state.settings.has_voice_service) { state.hosts.forEach((h) => { h.voice = ""; }); }
      if (kind === "voice_services") { await loadVoices(); renderHosts(); }
    } catch (e) { toast(e.message, 6000); }
  });
  return saving;
}

async function testConn(kind, c, card) {
  const out = card.querySelector(".conn-out");
  out.textContent = "Testing…";
  await saveConns(kind);
  const path = { writers: `/api/test-writer/${c.id}`, voice_services: `/api/test-voice-service/${c.id}`, image_services: `/api/test-image-service/${c.id}`, clip_services: `/api/test-clip-service/${c.id}` }[kind];
  const r = await api(path, { method: "POST", json: { language: $("language").value } });
  testMarks[c.id] = { ok: r.ok, text: r.ok ? (kind === "writers" ? `✓ Works: “${r.reply.slice(0, 40)}”` : kind === "image_services" ? "✓ Works: it made a test picture." : kind === "clip_services" ? `✓ ${r.note || "Works."}` : "✓ Works.") : `✕ ${r.error.slice(0, 200)}` };
  card.classList.toggle("ok", r.ok); card.classList.toggle("bad", !r.ok);
  out.textContent = testMarks[c.id].text;
}

function updateCreateHint() {
  $("create-hint").textContent = state.settings.has_writer ? "" : "First, add an AI writer and its key in Settings.";
}

async function saveSettings() {
  const payload = { temperature: +$("s-temp").value, episodes_dir: $("s-folder").value.trim() };
  const folderChanged = payload.episodes_dir !== state.settings.episodes_dir;
  await saveConns("writers");
  await saveConns("voice_services");
  await saveConns("image_services");
  await saveConns("clip_services");
  const r = await api("/api/settings", { method: "POST", json: payload });
  state.settings = r.settings;
  if (folderChanged) refreshLibrary();
  updateCreateHint();
}

async function closeSettings() {
  try { await saveSettings(); } catch (e) { toast(e.message); }
  $("settings").classList.add("hidden");
}

// ------------------------------------------------------------ videos: Reels / TikTok / Shorts, YouTube, square
const CLIP_NAMES = { best30: "best 30 s", best60: "best 60 s", best90: "best 90 s", start60: "first 60 s", full: "whole episode" };
let videoFormat = "reel";
const videoSrc = (v, file) => `/video/${encodeURIComponent(v.episode_id)}/${encodeURIComponent(file)}?t=${TOKEN}`;

$("nav-videos").onclick = () => { showView("videos"); renderVideos(); };
$("vid-new").onclick = () => openVideoSheet();
$("ep-video").onclick = () => openVideoSheet(state.episode?.id);

async function renderVideos() {
  renderStudioGrid();
  const r = await api("/api/videos");
  fillVideoGrid($("videos"), r.videos, true);
  if (!r.videos.length) $("videos").innerHTML = `<div class="card-empty">No clips yet. Use “Clip from an episode”, or “Make video” on any episode.</div>`;
}

function fillVideoGrid(box, list, showEpisode) {
  box.innerHTML = "";
  for (const v of list) {
    const f = state.videoFormats[v.format] || { label: v.format, ratio: "" };
    const card = document.createElement("div");
    card.className = `video-card fmt-${v.format}`;
    card.innerHTML = `<button class="video-thumb" title="Watch"><img loading="lazy" src="${videoSrc(v, v.file.replace(/\.mp4$/, ".jpg"))}" alt=""><span class="video-play">▶</span><span class="video-len">${fmtClock(v.seconds)}</span></button>
      <div class="video-meta"><b>${escapeHtml(f.label)}</b> <span class="muted">${escapeHtml(f.ratio)} · ${escapeHtml(CLIP_NAMES[v.clip] || v.clip)}</span>
      ${showEpisode ? `<small dir="auto">${escapeHtml(v.episode_title)}</small>` : ""}${v.why ? `<small class="muted" dir="auto">Picked: ${escapeHtml(v.why)}</small>` : ""}
      <span class="video-actions"><button class="link" data-act="reveal">Show in Finder</button><button class="link danger" data-act="delete">Delete</button></span></div>`;
    card.querySelector(".video-thumb").onclick = () => watchVideo(v);
    card.querySelector('[data-act="reveal"]').onclick = () => api(`/api/episodes/${encodeURIComponent(v.episode_id)}/videos/${encodeURIComponent(v.file)}/reveal`, { method: "POST" });
    card.querySelector('[data-act="delete"]').onclick = async () => {
      if (!confirm("Delete this video? This can't be undone.")) return;
      await api(`/api/episodes/${encodeURIComponent(v.episode_id)}/videos/${encodeURIComponent(v.file)}`, { method: "DELETE" });
      card.remove();
      toast("Video deleted.");
    };
    box.appendChild(card);
  }
}

function watchVideo(v) {
  if (!audio.paused) audio.pause();
  $("watch-video").src = videoSrc(v, v.file);
  $("watch-video").className = `fmt-${v.format}`;
  $("watch-title").textContent = `${(state.videoFormats[v.format] || {}).label || ""} · ${v.episode_title || ""}`;
  $("watch-reveal").onclick = () => api(`/api/episodes/${encodeURIComponent(v.episode_id)}/videos/${encodeURIComponent(v.file)}/reveal`, { method: "POST" });
  $("video-player").classList.remove("hidden");
  $("watch-video").play().catch(() => {});
}
function closeWatch() { $("watch-video").pause(); $("watch-video").removeAttribute("src"); $("video-player").classList.add("hidden"); }
$("watch-close").onclick = closeWatch;
$("video-player").onclick = (e) => { if (e.target.id === "video-player") closeWatch(); };

async function openVideoSheet(episodeId) {
  const eps = (await api("/api/episodes")).episodes.filter((e) => e.audio);
  if (!eps.length) return toast("Make an episode first: videos are made from an episode's audio.");
  $("vs-episode").innerHTML = eps.map((e) => `<option value="${escapeHtml(e.id)}" ${e.id === episodeId ? "selected" : ""}>${escapeHtml(e.title)}</option>`).join("");
  $("vs-formats").innerHTML = Object.entries(state.videoFormats).map(([id, f]) =>
    `<button class="format${id === videoFormat ? " on" : ""}" data-f="${id}"><span class="shape s-${id}"></span><b>${escapeHtml(f.label)}</b><small>${escapeHtml(f.ratio)}</small></button>`).join("");
  $("vs-formats").querySelectorAll(".format").forEach((b) => (b.onclick = () => {
    videoFormat = b.dataset.f;
    $("vs-formats").querySelectorAll(".format").forEach((x) => x.classList.toggle("on", x === b));
    videoNote();
  }));
  $("vs-episode").onchange = $("vs-clip").onchange = videoNote;
  videoNote();
  $("video-sheet").classList.remove("hidden");
}

async function videoNote() {
  const eps = (state.videoEps ||= {});
  const id = $("vs-episode").value;
  const clip = $("vs-clip").value;
  if (!eps[id]) eps[id] = (await api(`/api/episodes/${encodeURIComponent(id)}`));
  const dur = eps[id].duration_sec || 0;
  const secs = clip === "full" ? dur : Math.min(dur, { best30: 30, best60: 60, best90: 90, start60: 60 }[clip]);
  const notes = [];
  const whole = clip !== "full" && dur <= secs + 2;
  if (whole) notes.push("This episode is short, so the video uses all of it.");
  else if (clip.startsWith("best")) notes.push("Your AI writer reads the transcript and picks the most gripping moment (a tiny cost, shown on the episode).");
  if (videoFormat === "reel" && secs > 180) notes.push("Reels and Shorts are usually 3 minutes at most: a “best” clip suits them better.");
  const length = secs >= 90 ? `${Math.round(secs / 60)} min` : `${Math.round(secs)} s`;
  notes.push(`Video length: ${length}. It takes about ${Math.max(1, Math.round(secs / 3 / 60))} min to make; you can keep working meanwhile.`);
  $("vs-note").textContent = notes.join(" ");
}

$("vs-cancel").onclick = () => $("video-sheet").classList.add("hidden");
$("video-sheet").onclick = (e) => { if (e.target.id === "video-sheet") $("video-sheet").classList.add("hidden"); };
$("vs-create").onclick = async () => {
  try {
    const r = await api(`/api/episodes/${encodeURIComponent($("vs-episode").value)}/videos`, {
      method: "POST", json: { format: videoFormat, clip: $("vs-clip").value, captions: $("vs-captions").checked } });
    $("video-sheet").classList.add("hidden");
    toast("Making your video… you can follow it in the sidebar.");
    pollJobs();
  } catch (e) { toast(e.message, 7000); }
};

// ------------------------------------------------------------ the video studio: a video from scratch
const SV = { style: "storytelling", format: "reel", production: "quick" };
const MUSIC_LABELS = { off: "Off", cinematic: "Cinematic", ambient: "Ambient", lofi: "Lo-fi", upbeat: "Upbeat", calm: "Calm", jazz: "Jazzy", news: "News", playful: "Playful" };
const fmtSecs = (s) => (s >= 90 ? `${Math.floor(s / 60)} min${s % 60 ? " " + Math.round(s % 60) + " s" : ""}` : `${Math.round(s)} s`);

$("nav-studio").onclick = () => openStudioNew();
$("vid-studio").onclick = () => openStudioNew();

function fillSelect(el, entries, value) {
  el.innerHTML = entries.map(([v, label]) => `<option value="${escapeHtml(v)}" ${v === value ? "selected" : ""}>${escapeHtml(label)}</option>`).join("");
}

async function voiceOptions(language, value, withNone = true) {
  let list = [];
  try { list = (await api(`/api/voices?language=${encodeURIComponent(language)}`)).voices; } catch { /* offline */ }
  const entries = (withNone ? [["", "No voice (music and text only)"]] : []).concat(list.map((v) => [v.id, v.label]));
  return { entries, first: list.find((v) => v.ready)?.id || list[0]?.id || "" };
}

async function openStudioNew() {
  showView("studio-new");
  const st = state.studio;
  $("sv-styles").innerHTML = "";
  const order = ["storytelling", "howitworks", "musicvideo", "presentation", "explainer", "toplist", "news", "quotes"];
  const ids = order.filter((k) => st.styles[k]).concat(Object.keys(st.styles).filter((k) => !order.includes(k)));
  SV.order = ids;
  for (const [id, s] of ids.map((k) => [k, st.styles[k]])) {
    const b = document.createElement("button");
    b.className = "chip" + (id === SV.style ? " on" : "");
    b.textContent = s.label;
    b.title = s.desc;
    b.onclick = () => { SV.style = id; applyStudioStyle(); openStudioChips(); };
    $("sv-styles").appendChild(b);
  }
  fillSelect($("sv-look"), Object.entries(st.looks), $("sv-look").value || "cinematic");
  fillSelect($("sv-cuts"), Object.entries(st.cuts), $("sv-cuts").value || "smooth");
  if (!SV.started) { SV.started = true; applyStudioStyle(); }
  await studioVoices();
  updateStudioHint();
}
function openStudioChips() { document.querySelectorAll("#sv-styles .chip").forEach((c, i) => c.classList.toggle("on", SV.order[i] === SV.style)); }

function setProduction(p) {
  SV.production = p;
  document.querySelectorAll("#sv-production button").forEach((b) => b.classList.toggle("on", b.dataset.p === p));
  $("sv-animate-row").classList.toggle("hidden", p !== "pro");
  proNote();
}
document.querySelectorAll("#sv-production button").forEach((b) => (b.onclick = () => setProduction(b.dataset.p)));
$("sv-animate").onchange = proNote;
$("sv-seconds").addEventListener("input", proNote);
function proNote() {
  const box = $("sv-pro-note");
  if (SV.production !== "pro") { box.classList.add("hidden"); return; }
  const st = state.settings;
  const scenes = Math.max(3, Math.round((+$("sv-seconds").value || 60) / (state.studio.styles[SV.style]?.per_scene || 8)));
  const anim = $("sv-animate").value === "all" ? scenes : $("sv-animate").value === "key" ? Math.ceil(scenes / 2) : 0;
  const notes = [`<b>Professional:</b> Earful casts the characters, designs the sets and key props and makes a reference picture of each (kept in the video's assets folder; you can swap in your own), draws every shot from them so they stay the same, then animates ${anim ? `about ${anim} of ~${scenes} shots` : "no shots"}. It takes longer: count on a few minutes per animated shot.`];
  if (!st.has_gemini_images) notes.push("⚠ Add <b>Google Gemini</b> as your first picture service (Settings → Pictures) so characters and places look the same in every shot; other services only get a written description.");
  if (anim && !st.has_clip_service) notes.push("⚠ To animate shots, add <b>Higgsfield</b> under Settings → Video clips. Without it, shots stay pictures with a camera move.");
  if (anim && st.has_clip_service) notes.push(`Clips are paid per second from your Higgsfield balance (roughly $0.10–0.25 a second depending on the model: about $${(anim * 5 * 0.1).toFixed(0)}–${(anim * 5 * 0.25).toFixed(0)} for ${anim} five-second clips). The exact cost shows on the video afterwards.`);
  box.innerHTML = notes.join("<br>");
  box.classList.remove("hidden");
}

function applyStudioStyle() {
  const s = state.studio.styles[SV.style];
  const r = s.recommend;
  const mv = SV.style === "musicvideo";
  // A music video follows the song: no length slider, no narrator, no captions; the song is the soundtrack.
  $("sv-seconds-row").classList.toggle("hidden", mv);
  $("sv-lyrics-row").classList.toggle("hidden", !mv);
  $("sv-captions-row").classList.toggle("hidden", mv);
  $("sv-voice").closest(".row").classList.toggle("hidden", mv);
  $("sv-music").disabled = mv;
  $("sv-production").closest(".row").classList.toggle("hidden", mv);
  if (mv) setProduction("quick"); else proNote();
  $("sv-topic").placeholder = mv ? "Song title, and an idea for the video if you have one (optional)" : "How honeybees tell each other where the flowers are";
  setStudioFormat(r.format);
  $("sv-seconds").value = r.seconds; $("sv-seconds-out").textContent = fmtSecs(r.seconds);
  $("sv-look").value = r.look; $("sv-cuts").value = r.cuts; $("sv-music").value = r.music;
  $("sv-captions").checked = r.captions;
  $("sv-song-row").classList.toggle("hidden", !mv);
  if (!r.narration) $("sv-voice").value = "";
  else if (!$("sv-voice").value && SV.firstVoice) $("sv-voice").value = SV.firstVoice;
  const look = state.studio.looks[r.look], cuts = state.studio.cuts[r.cuts].split(" (")[0].toLowerCase();
  if (mv) {
    $("sv-style-note").innerHTML = `<b>${escapeHtml(s.label)}:</b> ${escapeHtml(s.desc)} Earful listens to the song first (length, tempo, quiet and loud parts), writes a short story idea and a shot list, makes one picture per musical phrase, and cuts on the beat. Set to ${escapeHtml(state.videoFormats[r.format].ratio)} · the whole song · ${escapeHtml(look.toLowerCase())} pictures. Add your song below.`;
    $("sv-style-note").classList.remove("hidden");
    return;
  }
  $("sv-style-note").innerHTML = `<b>${escapeHtml(s.label)}:</b> ${escapeHtml(s.desc)} Set to ${escapeHtml(state.videoFormats[r.format].ratio)} · ${fmtSecs(r.seconds)} · ${escapeHtml(look.toLowerCase())} pictures · ${escapeHtml(cuts)} cuts · ${r.music === "off" ? "no music" : MUSIC_LABELS[r.music].toLowerCase() + " music"}${r.narration ? "" : " · no voice"}. Change anything you like.`;
  $("sv-style-note").classList.remove("hidden");
}

function setStudioFormat(f) {
  SV.format = f;
  document.querySelectorAll("#sv-format button").forEach((b) => b.classList.toggle("on", b.dataset.v === f));
}
document.querySelectorAll("#sv-format button").forEach((b) => (b.onclick = () => setStudioFormat(b.dataset.v)));
$("sv-seconds").oninput = () => ($("sv-seconds-out").textContent = fmtSecs(+$("sv-seconds").value));
$("sv-music").onchange = () => { $("sv-song-row").classList.toggle("hidden", $("sv-music").value !== "own"); if ($("sv-music").value === "own") $("sv-song").click(); };
$("sv-song").onchange = () => ($("sv-song-name").textContent = $("sv-song").files[0]?.name || "Choose a song file…");
$("sv-language").onchange = studioVoices;
$("sv-topic").oninput = updateStudioHint;

async function studioVoices() {
  const keep = $("sv-voice").value;
  const { entries, first } = await voiceOptions($("sv-language").value);
  SV.firstVoice = first;
  const want = state.studio.styles[SV.style].recommend.narration;
  fillSelect($("sv-voice"), entries, entries.some(([v]) => v === keep) && keep ? keep : want ? first : "");
}

function updateStudioHint() {
  const pics = $("sv-pictures").value === "designer" ? "Earful's own designer" : state.settings.has_image_service ? "your picture services" : "free Pollinations (add others in Settings)";
  $("sv-hint").textContent = !state.settings.has_writer ? "First, add an AI writer and its key in Settings." : `Pictures by ${pics}.`;
}
$("sv-pictures").onchange = updateStudioHint;

$("sv-create").onclick = async () => {
  const topic = $("sv-topic").value.trim();
  const mv = SV.style === "musicvideo";
  if (mv && !$("sv-song").files.length) { $("sv-song").click(); return toast("A music video needs your song: choose the audio file."); }
  if (!mv && !topic && !$("sv-notes").value.trim() && !$("sv-files").files.length) return toast("Tell Earful what the video is about.");
  if (!mv && $("sv-music").value === "own" && !$("sv-song").files.length) return toast("Choose your song file, or pick a music mood.");
  const req = {
    topic, extra: $("sv-extra").value.trim(), style: SV.style, format: SV.format, seconds: +$("sv-seconds").value,
    look: $("sv-look").value, cuts: $("sv-cuts").value, pictures: $("sv-pictures").value, language: $("sv-language").value,
    voice: $("sv-voice").value, narration: !!$("sv-voice").value, music: $("sv-music").value, captions: $("sv-captions").checked,
    speed: 1.0, notes: $("sv-notes").value.trim(), urls: $("sv-urls").value.split("\n"),
    lyrics: mv ? $("sv-lyrics").value.trim() : "",
    production: mv ? "quick" : SV.production || "quick", animate: $("sv-animate").value,
  };
  if (mv) Object.assign(req, { music: "own", voice: "", narration: false, captions: false });
  const fd = new FormData();
  fd.append("request", JSON.stringify(req));
  for (const f of $("sv-files").files) fd.append("files", f);
  if (req.music === "own") fd.append("song", $("sv-song").files[0]);
  $("sv-create").disabled = true;
  try {
    const r = await fetch("/api/studio", { method: "POST", body: fd, headers: { "X-Earful-Token": TOKEN } });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || "Couldn't start the video");
    toast("Making your video… follow it in the sidebar. You can keep working.");
    pollJobs();
  } catch (e) { toast(e.message, 7000); }
  $("sv-create").disabled = false;
};

// ------------------------------------------------------------ a studio video: watch, edit scenes, re-render
const studioSrc = (id, name) => `/studio/${encodeURIComponent(id)}/${String(name).split("/").map(encodeURIComponent).join("/")}?t=${TOKEN}`;
let VP = null;

async function openStudioVideo(id) {
  VP = await api(`/api/studio/${encodeURIComponent(id)}`);
  showView("studio");
  renderStudioVideo();
}

function renderStudioVideo() {
  const v = VP, o = v.options, st = state.studio;
  $("vp-title").value = v.title;
  const f = state.videoFormats[o.format];
  $("vp-meta").textContent = `${st.styles[v.style]?.label || v.style} · ${f.label} ${f.ratio}${v.duration ? " · " + fmtSecs(v.duration) : ""} · ${v.scenes.length} scenes`;
  const vid = $("vp-video");
  vid.className = `fmt-${o.format}`;
  if (v.file) {
    const src = studioSrc(v.id, v.file) + "&v=" + (v.rendered || "");
    if (vid.getAttribute("src") !== src) vid.src = src;
    vid.classList.remove("hidden"); $("vp-empty").classList.add("hidden");
  } else { vid.removeAttribute("src"); vid.classList.add("hidden"); $("vp-empty").classList.remove("hidden"); }
  $("vp-render-bar").classList.toggle("hidden", !v.needs_render);
  $("vp-format").value = o.format;
  fillSelect($("vp-look"), Object.entries(st.looks), o.look);
  fillSelect($("vp-cuts"), Object.entries(st.cuts), o.cuts);
  fillSelect($("vp-music"), Object.entries(MUSIC_LABELS).concat(v.song ? [["own", "Your song"]] : []), o.music);
  $("vp-captions").checked = !!o.captions;
  voiceOptions(v.language || "English", o.voice).then(({ entries }) => fillSelect($("vp-voice"), entries, o.narration ? o.voice : ""));
  renderCostInto($("vp-cost"), v.costs || []);
  const mv = v.style === "musicvideo";
  document.querySelectorAll(".vp-not-mv").forEach((el) => el.classList.toggle("hidden", mv));
  document.querySelectorAll(".vp-mv-only").forEach((el) => el.classList.toggle("hidden", !mv));
  $("vp-titlecard").checked = o.title_card !== false;
  renderVerify(v);
  renderMusicInfo(v);
  renderPro(v);
  const drawn = v.drawn || 0;
  $("vp-drawn").classList.toggle("hidden", !drawn || o.pictures === "designer");
  $("vp-drawn-text").textContent = drawn ? `${drawn} of ${v.scenes.length} pictures are Earful's own drawings, because the picture service was busy or failed. A paid service in Settings → Pictures (e.g. your Google Gemini key) avoids this.` : "";
  renderScenes();
}

// What Earful checked in the finished file (size, streams, length; for music videos, the song's ending).
function renderVerify(v) {
  const box = $("vp-verify"), c = v.verify;
  if (!c || !v.file) { box.classList.add("hidden"); return; }
  const bits = [c.video, c.audio, c.duration ? fmtClock(c.duration) : ""].filter(Boolean).join(" · ");
  const tail = c.tail_db !== undefined ? (Math.abs(c.tail_db) <= 3 ? " · song ending intact" : "") : "";
  box.innerHTML = c.ok ? `✓ Checked: ${escapeHtml(bits)}${tail}` : `⚠ ${escapeHtml((c.notes || []).join(" "))} <span class="muted">(${escapeHtml(bits)})</span>`;
  box.classList.toggle("bad", !c.ok);
  box.classList.remove("hidden");
}

// A music video's plan: the song map (sections and energy) and the story idea.
const ENERGY_COLORS = ["#5b7bb5", "#6c8fc7", "#8e7cc3", "#d27a9e", "#e8974f"];
function renderMusicInfo(v) {
  const box = $("vp-mv");
  const m = v.song_map;
  if (v.style !== "musicvideo" || !m) { box.classList.add("hidden"); box.innerHTML = ""; return; }
  const dur = m.duration || 1;
  const bar = (m.sections || []).map((s) => `<span class="mv-sec" style="flex:${(s.end - s.start).toFixed(2)};background:${ENERGY_COLORS[(s.energy || 3) - 1]}" title="${escapeHtml(`${fmtClock(s.start)}–${fmtClock(s.end)} · ${s.label} · energy ${s.energy}/5`)}"><b>${escapeHtml(s.label.split(" /")[0])}</b></span>`).join("");
  const ticks = (v.spans || []).slice(1).map(([a]) => `<i style="left:${(a / dur * 100).toFixed(2)}%"></i>`).join("");
  const t = v.treatment || {};
  const tr = [["About", t.about], ["Changes", t.change], ["Recurring image", t.motif], ["Ending", t.ending]].filter(([, x]) => x)
    .map(([k, x]) => `<div><span class="muted">${k}</span> ${escapeHtml(x)}</div>`).join("");
  box.innerHTML = `<div class="group-title">Song map <span class="muted">measured from your song · section names are guesses</span></div>
    <div class="mv-bar">${bar}<div class="mv-ticks">${ticks}</div></div>
    <p class="footnote">${fmtClock(dur)} · about ${escapeHtml(String(m.bpm))} BPM${m.bpm_confidence < 0.5 ? " (unsure: could be half or double)" : ""} · ${(v.spans || []).length} pictures, one per musical phrase (the white marks) · cuts land on the beat. The song plays complete, from its first second to its last.</p>
    ${tr ? `<div class="group-title">Story idea</div><div class="card mv-treatment">${tr}${v.bible ? `<div><span class="muted">Stays the same in every picture</span> ${escapeHtml(v.bible)}</div>` : ""}</div>` : ""}`;
  box.classList.remove("hidden");
}

function renderScenes() {
  const box = $("vp-scenes");
  box.innerHTML = "";
  const layout = state.studio.styles[VP.style]?.layout;
  const mv = VP.style === "musicvideo";
  const pro = !!VP.production && VP.options.production === "pro";
  const secAt = (t) => (VP.song_map?.sections || []).find((s) => s.start <= t && t < s.end);
  VP.scenes.forEach((sc, i) => {
    const span = mv && VP.spans ? VP.spans[i] : null;
    const when = span ? `${fmtClock(span[0])}–${fmtClock(span[1])} · ${escapeHtml((secAt((span[0] + span[1]) / 2)?.label || "").split(" /")[0])}${sc.shot ? " · " + escapeHtml(sc.shot) : ""}` : "";
    const card = document.createElement("div");
    card.className = `scene fmt-${VP.options.format}`;
    card.innerHTML = `
      <div class="scene-pic">${sc.image ? `<img src="${studioSrc(VP.id, sc.image)}" alt="">` : `<span class="muted">picture made at render</span>`}
        <button class="secondary scene-newpic" data-act="pic">New picture</button><small class="muted scene-by">${escapeHtml(sc.image_by || "")}</small></div>
      <div class="scene-fields">
        <div class="scene-head"><span class="conn-n">${i + 1}</span>
          ${layout === "chapters" ? `<input data-f="chapter" dir="auto" class="scene-chapter" placeholder="Chapter" value="${escapeHtml(sc.chapter || "")}">` : ""}
          ${mv ? `<span class="scene-when">${when}</span>` : layout === "chapters" ? `<input data-f="caption" dir="auto" placeholder="Caption: Key term | short fact" value="${escapeHtml(sc.caption || "")}">` : `<input data-f="heading" dir="auto" placeholder="${layout === "slides" ? "Slide title" : "On-screen heading (optional)"}" value="${escapeHtml(sc.heading || "")}">`}
          <span class="conn-tools">${i > 0 ? `<button class="kb" data-act="up" title="Move up">↑</button>` : ""}<button class="kb danger" data-act="remove" title="Remove this scene">${trash}</button></span></div>
        ${layout === "chapters" ? `<label>Part labels <small class="muted">up to 2, comma between</small><input data-f="labels" dir="auto" value="${escapeHtml((sc.labels || []).join(", "))}"></label>` : ""}
        ${layout === "slides" ? `<label>Key points <small class="muted">one per line</small><textarea data-f="bullets" dir="auto" rows="2">${escapeHtml((sc.bullets || []).join("\n"))}</textarea></label>` : ""}
        <label>${mv ? "What happens <small class=\"muted\">a note for you; the picture idea below makes the picture</small>" : layout === "quote" ? "Words on screen" : "Narration"}<textarea data-f="narration" dir="auto" rows="${mv ? 1 : 3}">${escapeHtml(sc.narration || "")}</textarea></label>
        <label>Picture idea <small class="muted">in English works best</small><textarea data-f="image_prompt" rows="2">${escapeHtml(sc.image_prompt || "")}</textarea></label>
        ${pro ? `<div class="shot-row">
          <label>Framing<input data-f="shot" value="${escapeHtml(sc.shot || "")}" placeholder="medium, close-up…"></label>
          <label>In this shot<span class="shot-cast">${escapeHtml(castNames(sc) || "no cast")}</span></label>
          <label class="shot-animate"><input type="checkbox" data-f="animate" ${sc.animate ? "checked" : ""}> Animate${sc.clip ? ` <span class="clip-badge" title="${escapeHtml(sc.clip_by || "")}">🎬 ${sc.clip_len || ""} s clip</span>` : ""}</label>
        </div>
        <label>Action <small class="muted">what happens in the shot</small><input data-f="action" value="${escapeHtml(sc.action || "")}"></label>
        <label>Movement <small class="muted">for the clip: camera and subject</small><input data-f="motion" value="${escapeHtml(sc.motion || "")}"></label>` : ""}
      </div>`;
    card.querySelectorAll("[data-f]").forEach((el) => (el.onchange = () => {
      const fld = el.dataset.f;
      if (fld === "animate") { sc.animate = el.checked; return saveStudio({ scenes: VP.scenes }); }
      sc[fld] = fld === "bullets" ? el.value.split("\n").map((x) => x.trim()).filter(Boolean)
        : fld === "labels" ? el.value.split(",").map((x) => x.trim()).filter(Boolean).slice(0, 2) : el.value;
      saveStudio({ scenes: VP.scenes });
    }));
    card.querySelectorAll("button[data-act]").forEach((b) => (b.onclick = async () => {
      const act = b.dataset.act;
      if (act === "up") { [VP.scenes[i - 1], VP.scenes[i]] = [VP.scenes[i], VP.scenes[i - 1]]; await saveStudio({ scenes: VP.scenes }); return renderScenes(); }
      if (act === "remove") {
        if (VP.scenes.length <= 1) return toast("A video needs at least one scene.");
        if (!confirm(`Remove scene ${i + 1}?`)) return;
        VP.scenes.splice(i, 1); await saveStudio({ scenes: VP.scenes }); return renderScenes();
      }
      if (act === "pic") {
        b.disabled = true; b.textContent = "Making… (up to ~20 s)";
        try {
          const prompt = card.querySelector('[data-f="image_prompt"]').value;
          VP = await api(`/api/studio/${encodeURIComponent(VP.id)}/scenes/${i}/picture`, { method: "POST", json: { prompt } });
          renderStudioVideo();
          toast("New picture ready. Re-render to put it in the video.");
        } catch (e) { toast(e.message, 7000); b.disabled = false; b.textContent = "New picture"; }
      }
    }));
    box.appendChild(card);
  });
}

function castNames(sc) {
  const a = VP.production?.assets || {};
  const find = (kind, id) => (a[kind] || []).find((x) => x.id === id)?.name;
  return [...(sc.cast || []).map((id) => find("characters", id)), find("locations", sc.location), ...(sc.props || []).map((id) => find("props", id))].filter(Boolean).join(" · ");
}

// Cast & sets: the production's reference pictures (in the video's assets folder), editable and replaceable.
const KIND_NAMES = { characters: "Cast", locations: "Sets", props: "Key props" };
function renderPro(v) {
  const box = $("vp-pro");
  const pro = v.production && v.options.production === "pro";
  $("vp-upsell").classList.toggle("hidden", !!pro || v.style === "musicvideo");
  if (!pro) { box.classList.add("hidden"); box.innerHTML = ""; return; }
  const p = v.production;
  const groups = Object.entries(KIND_NAMES).filter(([k]) => (p.assets[k] || []).length).map(([kind, label]) => `
    <div class="group-title">${label}</div>
    <div class="asset-grid">${p.assets[kind].map((a) => `
      <div class="asset card" data-kind="${kind}" data-id="${escapeHtml(a.id)}">
        <div class="asset-pic">${a.file ? `<img src="${studioSrc(v.id, a.file)}" alt="">` : `<span class="muted">made at render</span>`}</div>
        <input class="asset-name" data-a="name" dir="auto" value="${escapeHtml(a.name)}">
        ${a.role ? `<small class="muted">${escapeHtml(a.role)}</small>` : ""}
        <textarea data-a="look" rows="3" title="Describe exactly how it looks (English works best)">${escapeHtml(a.look)}</textarea>
        <small class="muted">${escapeHtml(a.by === "your picture" ? "Your picture" : a.by ? "Made by " + a.by : "")}</small>
        <span class="asset-actions"><button class="secondary" data-act="regen">New picture</button>
          <label class="secondary button-like">Use my picture…<input type="file" accept="image/*" hidden data-act="replace"></label></span>
      </div>`).join("")}</div>`).join("");
  box.innerHTML = `<div class="group-title">Production <span class="muted">cast, sets and props are kept in the video's folder under assets/</span></div>
    <div class="card pro-style"><label>Visual style <small class="muted">used for every picture</small><textarea id="vp-pro-style" rows="2">${escapeHtml(p.style || "")}</textarea></label></div>
    ${groups}
    ${v.clip_note ? `<p class="drawn-note">${escapeHtml(v.clip_note)}</p>` : ""}
    <p class="footnote">Every shot is drawn with its cast and set pictures as references${v.has_refs === false ? "" : " (with Google Gemini as your first picture service)"}, so faces, clothes and places stay the same. Change a description and re-render, ask for a new picture, or use your own (a photo of the real product, a portrait you may use). Shots that use it are redrawn.</p>`;
  box.classList.remove("hidden");
  $("vp-pro-style").onchange = () => saveStudio({ production: { style: $("vp-pro-style").value } });
  box.querySelectorAll(".asset").forEach((card) => {
    const kind = card.dataset.kind, id = card.dataset.id;
    card.querySelectorAll("[data-a]").forEach((el) => (el.onchange = () =>
      saveStudio({ production: { assets: { [kind]: [{ id, [el.dataset.a]: el.value }] } } })));
    card.querySelector('[data-act="regen"]').onclick = async () => {
      await api(`/api/studio/${encodeURIComponent(v.id)}/assets/${kind}/${encodeURIComponent(id)}/regenerate`, { method: "POST" });
      toast("Making a new picture and redrawing the shots that use it… follow it in the sidebar.", 6000);
      pollJobs();
    };
    card.querySelector('[data-act="replace"]').onchange = async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const form = new FormData(); form.append("file", f);
      try {
        VP = await api(`/api/studio/${encodeURIComponent(v.id)}/assets/${kind}/${encodeURIComponent(id)}/replace`, { method: "POST", body: form });
        renderStudioVideo();
        $("vp-render-bar").classList.remove("hidden");
        toast("Using your picture. Re-render to redraw the shots with it.", 6000);
      } catch (err) { toast(err.message, 7000); }
    };
  });
}

async function saveStudio(changes) {
  try {
    VP = await api(`/api/studio/${encodeURIComponent(VP.id)}`, { method: "POST", json: changes });
    $("vp-render-bar").classList.remove("hidden");
  } catch (e) { toast(e.message, 6000); }
}
$("vp-title").onchange = () => saveStudio({ title: $("vp-title").value.trim() });
for (const [id, key] of [["vp-format", "format"], ["vp-look", "look"], ["vp-cuts", "cuts"], ["vp-music", "music"]]) {
  $(id).onchange = () => saveStudio({ options: { [key]: $(id).value } }).then(renderStudioVideo);
}
$("vp-captions").onchange = () => saveStudio({ options: { captions: $("vp-captions").checked } });
$("vp-titlecard").onchange = () => saveStudio({ options: { title_card: $("vp-titlecard").checked } });
$("vp-voice").onchange = () => saveStudio({ options: { voice: $("vp-voice").value, narration: !!$("vp-voice").value } });
$("vp-add-scene").onclick = async () => {
  VP.scenes.push({ narration: "", heading: "", bullets: [], image_prompt: VP.topic, emoji: "" });
  await saveStudio({ scenes: VP.scenes });
  renderStudioVideo();
  $("vp-scenes").lastElementChild?.querySelector('[data-f="narration"]')?.focus();
};
async function rerender() {
  const r = await api(`/api/studio/${encodeURIComponent(VP.id)}/render`, { method: "POST", json: { new_pictures: $("vp-newpics").checked } });
  $("vp-newpics").checked = false;
  toast("Re-rendering… follow it in the sidebar.");
  pollJobs();
  return r;
}
$("vp-render").onclick = rerender;
$("vp-make-pro").onclick = async () => {
  if (!confirm("Make this video professional? Earful plans the cast, sets and props, makes a reference picture of each, redraws every shot from them and animates the key shots. This uses your picture and clip services (paid ones cost money).")) return;
  await api(`/api/studio/${encodeURIComponent(VP.id)}/professional`, { method: "POST", json: { animate: "key" } });
  toast("Making it professional… follow it in the sidebar.", 6000);
  pollJobs();
};
$("vp-retry-drawn").onclick = async () => {
  await api(`/api/studio/${encodeURIComponent(VP.id)}/render`, { method: "POST", json: { retry_drawn: true } });
  toast("Asking for AI pictures again… follow it in the sidebar.");
  pollJobs();
};
$("vp-rerender").onclick = rerender;
$("vp-reveal").onclick = () => api(`/api/studio/${encodeURIComponent(VP.id)}/reveal`, { method: "POST" });
$("vp-delete").onclick = async () => {
  if (!confirm("Delete this video, its pictures and narration? This can't be undone.")) return;
  await api(`/api/studio/${encodeURIComponent(VP.id)}`, { method: "DELETE" });
  toast("Video deleted.");
  showView("videos"); renderVideos();
};

function renderCostInto(box, runs) { renderCost({ costs: runs }, box, "nothing paid yet"); }

async function renderStudioGrid() {
  const list = (await api("/api/studio")).videos;
  const box = $("studio-videos");
  box.innerHTML = list.length ? "" : `<div class="card-empty">No studio videos yet. Click “+ New video”.</div>`;
  for (const v of list) {
    const f = state.videoFormats[v.options?.format] || { label: "", ratio: "" };
    const card = document.createElement("div");
    card.className = `video-card fmt-${v.options?.format}`;
    card.innerHTML = `<button class="video-thumb" title="Open">${v.thumb ? `<img loading="lazy" src="${studioSrc(v.id, v.thumb)}" alt="">` : ""}<span class="video-play">▶</span>${v.duration ? `<span class="video-len">${fmtClock(v.duration)}</span>` : ""}</button>
      <div class="video-meta"><b dir="auto">${escapeHtml(v.title || "Untitled")}</b><span class="muted">${escapeHtml(state.studio.styles[v.style]?.label || "")} · ${escapeHtml(f.ratio)} · ${v.scenes} scenes</span>${v.needs_render ? '<small class="muted">has changes to render</small>' : ""}</div>`;
    card.querySelector(".video-thumb").onclick = () => openStudioVideo(v.id);
    box.appendChild(card);
  }
}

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
