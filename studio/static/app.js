/* Hau AI Video Studio — studio UI.
   Every control calls a real endpoint. No decorative buttons. */
"use strict";

const $ = (id) => document.getElementById(id);

const state = {
  token: "",
  config: null,
  view: "dashboard",
  jobs: [],
  selected: null,
  previewURL: null,
  storyboards: [],
  activeStoryboard: null,
  templates: {},
  pollTimer: null,
  loading: false,
};

/* ---------------------------------------------------------------- transport */
async function api(path, options = {}) {
  const headers = { Authorization: "Bearer " + state.token, ...(options.headers || {}) };
  if (options.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  const response = await fetch("/api/v1" + path, { ...options, headers });
  if (!response.ok) {
    let detail = "HTTP " + response.status;
    let code = null;
    try {
      const data = await response.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      code = data.code || null;
    } catch { /* non-JSON error body */ }
    const error = new Error(detail);
    error.status = response.status;
    error.code = code;
    throw error;
  }
  if (response.status === 204) return null;
  return response;
}
const json = (path, options) => api(path, options).then((r) => r.json());

/* ---------------------------------------------------------------- helpers */
function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function notice(message, kind = "") {
  const box = $("notice");
  box.textContent = message;
  box.className = "notice " + kind;
  box.hidden = !message;
  if (message) {
    clearTimeout(notice._t);
    notice._t = setTimeout(() => { box.hidden = true; }, kind === "error" ? 12000 : 5000);
  }
}

function fmtBytes(n) {
  if (n === null || n === undefined) return "—";
  if (n < 1024) return n + " B";
  if (n < 1048576) return (n / 1024).toFixed(1) + " KB";
  if (n < 1073741824) return (n / 1048576).toFixed(1) + " MB";
  return (n / 1073741824).toFixed(2) + " GB";
}

function fmtDuration(s) {
  if (!s && s !== 0) return "—";
  const m = Math.floor(s / 60);
  const r = Math.round(s % 60);
  return m ? `${m}m ${r}s` : `${(s).toFixed(1)}s`;
}

function fmtDate(epoch) {
  if (!epoch) return "—";
  return new Date(epoch * 1000).toLocaleString();
}

function statusPill(status) {
  return el("span", status, "status " + status);
}

function showDialog(title, content) {
  $("dialog-title").textContent = title;
  $("dialog-content").textContent =
    typeof content === "string" ? content : JSON.stringify(content, null, 2);
  $("detail-dialog").showModal();
}

function selectOptions(select, values, { valueKey = "id", labelKey = "label" } = {}) {
  select.replaceChildren(
    ...values.map((item) => {
      // Accept plain strings or plain {value,label} objects as well as
      // config objects that use id/label keys.
      let value;
      let label;
      if (typeof item === "string") {
        value = item;
        label = item;
      } else {
        value = item[valueKey] ?? item.value;
        label = item[labelKey] ?? item.label ?? value;
      }
      const option = el("option", label);
      option.value = value;
      return option;
    })
  );
}

/* ---------------------------------------------------------------- auth */
async function connect() {
  const token = $("token").value.trim();
  if (token.length < 24) {
    $("login-error").textContent = "Token must be at least 24 characters.";
    return;
  }
  $("login-btn").disabled = true;
  $("login-error").textContent = "";
  try {
    state.token = token;
    const config = await json("/config");
    state.config = config;
    $("login").hidden = true;
    $("app").hidden = false;
    hydrateControls(config);
    setConnection(true, config.harouter_configured);
    switchView("dashboard");
    startPolling();
  } catch (error) {
    state.token = "";
    $("login-error").textContent =
      error.status === 401 ? "Token rejected. Check STUDIO_API_TOKEN in your .env." : error.message;
  } finally {
    $("login-btn").disabled = false;
    $("token").value = "";
  }
}

function disconnect() {
  stopPolling();
  state.token = "";
  state.config = null;
  state.jobs = [];
  state.selected = null;
  state.activeStoryboard = null;
  clearPreview();
  setConnection(false);
  $("app").hidden = true;
  $("login").hidden = false;
  $("token").focus();
}

function setConnection(connected, aiAvailable = false) {
  const pill = $("conn-state");
  if (!connected) {
    pill.textContent = "Disconnected";
    pill.className = "pill muted-pill";
    return;
  }
  pill.textContent = aiAvailable ? "Connected · AI ready" : "Connected · demo";
  pill.className = "pill";
}

function hydrateControls(config) {
  const models = config.models.map((id) => ({ id, label: id }));
  selectOptions($("model"), models);
  $("model").value = config.default_model;
  const aiModel = config.model_registry.find((m) => m.default) || config.model_registry[0];
  if (aiModel) $("model").value = aiModel.id;

  selectOptions($("theme"), config.themes);
  $("theme").value = "ink";
  selectOptions($("transition"), config.transitions);
  $("transition").value = "fade";
  selectOptions($("captions"), config.caption_modes);
  $("captions").value = "burn";

  // Templates are behaviours, not palettes: picking one changes reveal motion,
  // framing, grade and whether an intro/outro card is rendered.
  const templates = config.templates || [];
  selectOptions($("template"), templates.map((t) => ({ value: t.key, label: t.label })));
  state.templates = Object.fromEntries(templates.map((t) => [t.key, t]));
  $("template").value = templates.some((t) => t.key === "explainer") ? "explainer" : templates[0]?.key || "";
  $("template").onchange = () => {
    const tpl = state.templates[$("template").value];
    $("template-hint").textContent = tpl ? tpl.note : "";
    // A template's default aspect is a hint, not a lock: the operator can still
    // override it, so only pre-select when the template has a clear preference.
    if (tpl && tpl.default_aspect) $("aspect").value = tpl.default_aspect;
    if (tpl && tpl.default_theme) $("theme").value = tpl.default_theme;
    if (tpl && tpl.default_transition) $("transition").value = tpl.default_transition;
  };
  $("template").onchange();
  selectOptions($("tone"), config.tones);
  $("tone").value = "neutral";
  selectOptions($("scenes"), Array.from({ length: config.max_scenes - 1 }, (_, i) => String(i + 2)));
  $("scenes").value = "3";

  const voices = [{ value: "none", label: "No voice-over" }];
  const usable = config.voices.filter((v) => v.available);
  for (const engine of config.voices) {
    voices.push({
      value: engine.name,
      label: `${engine.name}${engine.available ? "" : " (not installed)"}`,
    });
  }
  if (usable.length) voices.unshift({ value: "auto", label: "Auto (best installed)" });
  selectOptions($("voice"), voices);
  $("voice").value = usable.length ? "auto" : "none";

  const aiAvailable = config.harouter_configured;
  const aiOption = $("mode").querySelector('option[value="harouter"]');
  aiOption.disabled = !aiAvailable;
  aiOption.textContent = aiAvailable ? "AI via HAROUTER" : "AI via HAROUTER (no API key)";
  $("mode-hint").textContent = aiAvailable
    ? "AI mode sends the topic to HAROUTER once per job. Demo mode never calls a paid API."
    : "Demo mode writes deterministic illustrative copy. Set HAROUTER_API_KEY to enable AI storyboards.";
}

/* ---------------------------------------------------------------- polling */
function startPolling() {
  stopPolling();
  state.pollTimer = setInterval(() => {
    if (document.hidden) return;
    if (["queue", "dashboard"].includes(state.view)) {
      refreshQueue({ silent: true }).catch(() => {});
    }
  }, 3000);
}
function stopPolling() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = null;
}

/* ---------------------------------------------------------------- navigation */
const VIEW_META = {
  dashboard: ["Dashboard", "Queue health, recent work and production capability"],
  new: ["New project", "Brief the studio and queue a render"],
  storyboards: ["Storyboards", "Generate, edit, version and approve scripts"],
  assets: ["Asset library", "Upload media with licence and provenance metadata"],
  queue: ["Render queue", "Progress, preview, download and retry"],
  automation: ["Automation", "n8n workflows and MCP server"],
  providers: ["Providers", "Model capabilities, voice engines and usage"],
  health: ["System health", "Workers, storage, pipeline and maintenance"],
};

function switchView(view) {
  state.view = view;
  document.querySelectorAll(".view").forEach((section) => {
    section.hidden = section.id !== "view-" + view;
  });
  document.querySelectorAll(".nav-item").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === view);
  });
  const [title, sub] = VIEW_META[view];
  $("view-title").textContent = title;
  $("view-sub").textContent = sub;
  $("sidebar").classList.remove("open");
  loadView(view).catch((error) => notice(error.message, "error"));
}

async function loadView(view) {
  switch (view) {
    case "dashboard": return loadDashboard();
    case "new": return loadNewProject();
    case "storyboards": return loadStoryboards();
    case "assets": return loadAssets();
    case "queue": return refreshQueue();
    case "automation": return loadAutomation();
    case "providers": return loadProviders();
    case "health": return loadHealth();
  }
}

/* ---------------------------------------------------------------- dashboard */
async function loadDashboard() {
  const [jobs, health] = await Promise.all([
    json("/jobs?limit=8"),
    json("/system/health"),
  ]);
  state.jobs = jobs.jobs;
  const counts = jobs.counts;
  const stats = [
    { k: "Active jobs", v: (counts.queued || 0) + (counts.running || 0), s: `${counts.queued || 0} queued · ${counts.running || 0} running` },
    { k: "Succeeded", v: counts.succeeded || 0, s: "rendered outputs", cls: "good" },
    { k: "Failed", v: counts.failed || 0, s: "need attention", cls: counts.failed ? "bad" : "" },
    { k: "Workers online", v: health.worker.alive, s: `${health.worker.count} registered`, cls: health.worker.healthy ? "good" : "bad" },
    { k: "Storage used", v: fmtBytes(health.storage.used_bytes), s: `limit ${health.storage.limit_mb} MB` },
  ];
  $("stats").replaceChildren(
    ...stats.map((stat) => {
      const box = el("div", "", "stat " + (stat.cls || ""));
      box.append(el("div", stat.k, "k"), el("div", stat.v, "v"), el("div", stat.s, "s"));
      return box;
    })
  );

  const recent = $("dash-recent");
  if (!jobs.jobs.length) {
    recent.replaceChildren(el("p", "No projects yet. Create one from New project.", "muted"));
  } else {
    recent.replaceChildren(
      ...jobs.jobs.map((job) => {
        const row = el("div", "", "row");
        const left = el("div");
        left.append(
          el("div", job.request.topic, "title"),
          el("div", `${job.request.mode} · ${job.request.aspect} · ${fmtDate(job.created)}`, "sub")
        );
        const right = el("div", "", "inline");
        right.append(statusPill(job.status));
        const open = el("button", "Open", "ghost small");
        open.onclick = () => { switchView("queue"); selectJob(job.id).catch((e) => notice(e.message, "error")); };
        right.append(open);
        row.append(left, right);
        return row;
      })
    );
  }

  const capability = health.classification;
  const rows = [
    ["AI-assisted motion graphics", capability.motion_graphics, "Procedural typographic cards rendered by FFmpeg."],
    ["Licensed asset composition", capability.stock_composition, "Uploaded images and clips composited with captions."],
    ["Native generative video", capability.native_generative_video, "No verified text-to-video provider is configured."],
  ];
  $("dash-capability").replaceChildren(
    ...rows.map(([name, status, note]) => {
      const row = el("div", "", "cap-row");
      const left = el("div");
      const noteNode = el("div", note, "sub");
      noteNode.style.color = "var(--text-faint)";
      noteNode.style.fontSize = "12px";
      left.append(el("div", name), noteNode);
      const badge = el(
        "span",
        status,
        "status " +
          (status === "available" ? "succeeded" : status === "upload-only" ? "running" : "cancelled")
      );
      row.append(left, badge);
      return row;
    })
  );
  $("queue-badge").textContent = `${(counts.queued || 0) + (counts.running || 0)} active`;
}

/* ---------------------------------------------------------------- new project */
async function loadNewProject() {
  const [assets] = await Promise.all([json("/assets?limit=100")]);
  const images = assets.assets.filter((a) => a.kind === "image" || a.kind === "video");
  $("assets").replaceChildren(
    ...images.map((asset) => {
      const option = el("option", `${asset.kind} · ${asset.filename} (${asset.license})`);
      option.value = asset.id;
      return option;
    })
  );
  if (!images.length) {
    $("assets").append(el("option", "No image or video assets uploaded yet", "muted"));
    $("assets").firstChild.disabled = true;
  }
}

function newPayload() {
  const assetIds = Array.from($("assets").selectedOptions)
    .map((option) => option.value)
    .filter((value) => value && value.length > 30);
  return {
    topic: $("topic").value.trim(),
    language: $("language").value,
    mode: $("mode").value,
    model: $("model").value,
    aspect: $("aspect").value,
    resolution: $("resolution").value,
    scenes: Number($("scenes").value),
    voice: $("voice").value,
    theme: $("theme").value,
    transition: $("transition").value,
    captions: $("captions").value,
    tone: $("tone").value,
    template: $("template").value,
    audience: $("audience").value.trim(),
    objective: $("objective").value.trim(),
    asset_ids: assetIds,
  };
}

/* ---------------------------------------------------------------- queue */
async function refreshQueue({ silent = false } = {}) {
  if (state.loading) return;
  state.loading = true;
  try {
    const status = $("queue-filter").value;
    const data = await json("/jobs?limit=60" + (status ? "&status=" + encodeURIComponent(status) : ""));
    state.jobs = data.jobs;
    renderQueue();
    $("queue-badge").textContent = `${(data.counts.queued || 0) + (data.counts.running || 0)} active`;
    if (state.selected) await syncSelected();
  } catch (error) {
    if (!silent) notice(error.message, "error");
  } finally {
    state.loading = false;
  }
}

function renderQueue() {
  const table = $("queue-table");
  if (!state.jobs.length) {
    table.replaceChildren(el("p", "No jobs match this filter.", "muted"));
    return;
  }
  table.replaceChildren(
    ...state.jobs.map((job) => {
      const row = el("div", "", "qrow" + (job.id === state.selected ? " sel" : ""));
      const main = el("div");
      main.append(
        el("div", job.request.topic, "topic"),
        el("div", `${job.request.mode} · ${job.request.aspect} · ${job.request.resolution} · ${fmtDate(job.created)}`, "meta")
      );
      if (job.error) main.append(el("div", job.error, "meta"));
      const progress = el("div", "", "progress-cell");
      const bar = document.createElement("progress");
      bar.max = 100;
      bar.value = job.progress;
      progress.append(bar, el("div", job.stage, "meta"));
      const actions = el("div", "", "actions");
      const open = el("button", "Open", "ghost small");
      open.onclick = () => selectJob(job.id).catch((e) => notice(e.message, "error"));
      actions.append(open);
      if (job.status === "failed" || job.status === "cancelled") {
        const retry = el("button", "Retry", "small");
        retry.onclick = () => act(`/jobs/${job.id}/retry`, "Job requeued.").catch((e) => notice(e.message, "error"));
        actions.append(retry);
      }
      if (job.status === "queued" || job.status === "running") {
        const cancel = el("button", "Cancel", "ghost small danger");
        cancel.onclick = () => act(`/jobs/${job.id}/cancel`, "Cancellation requested.").catch((e) => notice(e.message, "error"));
        actions.append(cancel);
      }
      row.append(main, statusPill(job.status), progress, actions);
      return row;
    })
  );
}

async function act(path, message) {
  await api(path, { method: "POST" });
  notice(message, "ok");
  await refreshQueue({ silent: true });
  if (state.view === "dashboard") await loadDashboard();
}

async function selectJob(id) {
  state.selected = id;
  renderQueue();
  await syncSelected(true);
}

async function syncSelected(force = false) {
  if (!state.selected) return;
  const job = await json("/jobs/" + state.selected);
  $("preview-status").textContent = job.status;
  $("preview-status").className = "status " + job.status;
  renderJobDetail(job);

  if (job.status === "succeeded") {
    if (force || !state.previewURL) await loadPreview(job);
    $("preview-actions").hidden = false;
  } else {
    clearPreview();
  }
}

function renderJobDetail(job) {
  const box = $("job-detail");
  const rows = [
    ["Status", job.status],
    ["Stage", job.stage],
    ["Progress", job.progress + "%"],
    ["Attempt", String(job.attempt)],
    ["Mode", job.request.mode],
    ["Format", `${job.request.aspect} · ${job.request.resolution}`],
    ["Scenes", String(job.request.scenes)],
    ["Voice", job.request.voice],
    ["Theme", job.request.theme],
    ["Created", fmtDate(job.created)],
    ["Updated", fmtDate(job.updated)],
  ];
  if (job.error) rows.push(["Error", `${job.error} (${job.error_code || "unknown"})`]);
  if (job.storyboard_id) rows.push(["Storyboard", `v${job.storyboard_version} · ${job.storyboard_id.slice(0, 8)}`]);

  const table = el("table");
  for (const [key, value] of rows) {
    const tr = el("tr");
    tr.append(el("th", key), el("td", value));
    table.append(tr);
  }
  box.replaceChildren(table);

  if (job.events && job.events.length) {
    const eventsHead = el("h4", "Event trail");
    eventsHead.style.margin = "16px 0 8px";
    box.append(eventsHead);
    const list = el("div");
    for (const event of job.events.slice(0, 8)) {
      const row = el("div", "", "cap-row");
      row.append(
        el("span", `${event.stage} · ${event.status}`, "muted"),
        el("span", fmtDate(event.created), "muted")
      );
      list.append(row);
    }
    box.append(list);
  }
}

async function loadPreview(job) {
  const blob = await api(`/jobs/${job.id}/artifact/video`).then((r) => r.blob());
  if (state.selected !== job.id) return;
  if (state.previewURL) URL.revokeObjectURL(state.previewURL);
  state.previewURL = URL.createObjectURL(blob);
  const video = $("preview");
  video.src = state.previewURL;
  video.hidden = false;
  $("preview-empty").hidden = true;

  $("dl-video").onclick = () => {
    const link = document.createElement("a");
    link.href = state.previewURL;
    link.download = `hau-${job.id.slice(0, 8)}.mp4`;
    link.click();
  };
  const base = `/api/v1/jobs/${job.id}/artifact/`;
  $("dl-srt").href = base + "captions-srt";
  $("dl-vtt").href = base + "captions-vtt";
  $("dl-srt").setAttribute("download", "");
  $("dl-vtt").setAttribute("download", "");
}

function clearPreview() {
  if (state.previewURL) {
    URL.revokeObjectURL(state.previewURL);
    state.previewURL = null;
  }
  const video = $("preview");
  video.removeAttribute("src");
  video.load();
  video.hidden = true;
  $("preview-empty").hidden = false;
  $("preview-actions").hidden = true;
  if (!state.selected) $("preview-status").textContent = "Select a job";
}

/* ---------------------------------------------------------------- storyboards */
async function loadStoryboards() {
  const data = await json("/storyboards?limit=50");
  state.storyboards = data.storyboards;
  const list = $("sb-list");
  if (!data.storyboards.length) {
    list.replaceChildren(el("p", "No storyboards yet. Create one from New project.", "muted"));
    $("sb-body").replaceChildren(el("p", "Generate a storyboard first.", "muted"));
    return;
  }
  list.replaceChildren(
    ...data.storyboards.map((board) => {
      const row = el("div", "", "row");
      const left = el("div");
      left.append(
        el("div", board.storyboard.meta.title, "title"),
        el("div", `v${board.version} · ${board.storyboard.scenes.length} scenes · ${board.status}`, "sub")
      );
      const right = el("div", "", "inline");
      const badge = statusPill(board.status === "approved" ? "succeeded" : "queued");
      badge.textContent = board.status;
      right.append(badge);
      const open = el("button", "Edit", "ghost small");
      open.onclick = () => openStoryboard(board.id, board.version);
      right.append(open);
      row.append(left, right);
      return row;
    })
  );
  if (state.activeStoryboard) {
    await openStoryboard(state.activeStoryboard.id, state.activeStoryboard.version, true);
  } else {
    // Auto-open the newest board so the editor is never a blank panel.
    const first = data.storyboards[0];
    await openStoryboard(first.id, first.version, true);
  }
}

async function openStoryboard(id, version, quiet = false) {
  const board = await json(`/storyboards/${id}${version ? "?version=" + version : ""}`);
  state.activeStoryboard = board;
  renderStoryboardEditor(board);
  if (!quiet) notice(`Editing “${board.storyboard.meta.title}” v${board.version}.`, "ok");
}

function renderStoryboardEditor(board) {
  $("sb-title").textContent = board.storyboard.meta.title;
  $("sb-version").textContent = `v${board.version} · ${board.status}`;
  $("sb-version").hidden = false;
  const body = $("sb-body");
  body.replaceChildren();

  const meta = board.storyboard.meta;
  const metaBox = el("div", "", "sb-scene");
  const metaHead = el("div", "", "head");
  metaHead.append(el("strong", "Storyboard meta"));
  metaBox.append(metaHead);
  const metaFields = el("div", "", "fields");
  for (const [key, label] of [["objective", "Objective"], ["audience", "Audience"], ["hook", "Hook"]]) {
    const wrap = el("div");
    wrap.append(el("label", label));
    const input = el("input");
    input.value = meta[key] || "";
    input.maxLength = key === "objective" ? 300 : 220;
    input.dataset.meta = key;
    wrap.append(input);
    metaFields.append(wrap);
  }
  metaBox.append(metaFields);
  body.append(metaBox);

  board.storyboard.scenes.forEach((scene, index) => {
    const card = el("div", "", "sb-scene");
    const head = el("div", "", "head");
    head.append(el("strong", `Scene ${index + 1}`), el("span", `${scene.seconds}s`, "muted"));
    card.append(head);
    const fields = el("div", "", "fields");
    for (const [key, label, max, multiline] of [
      ["heading", "Heading", 70, false],
      ["body", "On-card body", 145, true],
      ["narration", "Narration", 220, true],
      ["on_screen_text", "On-screen text", 120, false],
    ]) {
      const wrap = el("div");
      wrap.append(el("label", label));
      const input = multiline ? el("textarea") : el("input");
      input.value = scene[key] || "";
      input.maxLength = max;
      input.dataset.scene = index;
      input.dataset.field = key;
      wrap.append(input);
      fields.append(wrap);
    }
    const secondsWrap = el("div");
    secondsWrap.append(el("label", "Duration (s)"));
    const seconds = el("input");
    seconds.type = "number";
    seconds.min = 3;
    seconds.max = state.config.max_scene_seconds;
    seconds.value = scene.seconds;
    seconds.dataset.scene = index;
    seconds.dataset.field = "seconds";
    secondsWrap.append(seconds);
    fields.append(secondsWrap);
    card.append(fields);

    const actions = el("div", "", "sb-actions");
    const save = el("button", "Save scene", "small");
    save.onclick = () => saveScene(index).catch((e) => notice(e.message, "error"));
    const regen = el("button", "Regenerate", "ghost small");
    regen.disabled = !state.config.harouter_configured;
    regen.title = state.config.harouter_configured ? "Rewrite this scene with AI" : "Requires HAROUTER_API_KEY";
    regen.onclick = () => regenerateScene(index).catch((e) => notice(e.message, "error"));
    actions.append(save, regen);
    card.append(actions);
    body.append(card);
  });

  const footer = el("div", "", "sb-actions");
  const approve = el("button", board.status === "approved" ? "Approved" : "Approve storyboard");
  approve.disabled = board.status === "approved";
  approve.onclick = () => approveStoryboard(board).catch((e) => notice(e.message, "error"));
  const render = el("button", "Render this storyboard", "ghost");
  render.disabled = board.status !== "approved";
  render.title = board.status === "approved" ? "" : "Approve this version first";
  render.onclick = () => renderStoryboard(board).catch((e) => notice(e.message, "error"));
  footer.append(approve, render);
  body.append(footer);
}

async function saveScene(index) {
  const board = state.activeStoryboard;
  const patch = {};
  document.querySelectorAll(`[data-scene="${index}"]`).forEach((input) => {
    const value = input.dataset.field === "seconds" ? Number(input.value) : input.value.trim();
    if (value !== "" && value !== undefined) patch[input.dataset.field] = value;
  });
  const result = await json(`/storyboards/${board.id}/scenes/${index}?version=${board.version}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
  state.activeStoryboard = result;
  renderStoryboardEditor(result);
  notice(`Scene ${index + 1} saved as v${result.version}.`, "ok");
}

async function regenerateScene(index) {
  const board = state.activeStoryboard;
  const result = await json(
    `/storyboards/${board.id}/scenes/${index}/regenerate?version=${board.version}&model=${encodeURIComponent($("model").value)}`,
    { method: "POST", body: JSON.stringify({ instruction: "", keep_heading: true }) }
  );
  state.activeStoryboard = result;
  renderStoryboardEditor(result);
  notice(`Scene ${index + 1} regenerated as v${result.version}.`, "ok");
}

async function approveStoryboard(board) {
  const result = await json(`/storyboards/${board.id}/approve?version=${board.version}`, {
    method: "POST",
    body: JSON.stringify({ approved: true, approved_by: "studio-ui" }),
  });
  state.activeStoryboard = result;
  renderStoryboardEditor(result);
  notice("Storyboard approved and ready to render.", "ok");
}

async function renderStoryboard(board) {
  const payload = {
    topic: board.storyboard.meta.title,
    language: board.storyboard.meta.language,
    mode: "demo",
    scenes: board.storyboard.scenes.length,
    aspect: $("aspect").value,
    resolution: $("resolution").value,
    voice: $("voice").value,
    theme: $("theme").value,
    transition: $("transition").value,
    captions: $("captions").value,
    template: $("template").value,
    storyboard_id: board.id,
    storyboard_version: board.version,
  };
  const job = await json("/jobs", { method: "POST", body: JSON.stringify(payload) });
  notice("Render queued from the approved storyboard.", "ok");
  switchView("queue");
  await selectJob(job.id);
}

/* ---------------------------------------------------------------- assets */
async function loadAssets() {
  const data = await json("/assets?limit=200");
  $("asset-usage").textContent = `${data.assets.length} assets · ${fmtBytes(data.bytes_used)} of ${data.limit_mb} MB`;
  const grid = $("asset-grid");
  if (!data.assets.length) {
    grid.replaceChildren(el("p", "No assets yet.", "muted"));
    return;
  }
  grid.replaceChildren(
    ...data.assets.map((asset) => {
      const card = el("div", "", "asset");
      const thumb = el("div", "", "thumb");
      if (asset.kind === "image") {
        thumb.style.backgroundImage = `url("/api/v1/assets/${asset.id}/file")`;
        thumb.textContent = "";
      } else {
        thumb.textContent = asset.kind;
      }
      const meta = el("div", "", "meta");
      meta.append(
        el("b", asset.filename),
        el("span", `${asset.license}${asset.attribution ? " · " + asset.attribution : ""}`),
        el("span", asset.duration ? `${asset.width}×${asset.height} · ${fmtDuration(asset.duration)}` : `${asset.width || "?"}×${asset.height || "?"} · ${fmtBytes(asset.bytes)}`)
      );
      const actions = el("div", "", "inline");
      const remove = el("button", "Delete", "ghost small danger");
      remove.onclick = async () => {
        await api("/assets/" + asset.id, { method: "DELETE" });
        notice("Asset deleted.", "ok");
        await loadAssets();
      };
      actions.append(remove);
      meta.append(actions);
      card.append(thumb, meta);
      return card;
    })
  );
}

async function uploadAsset() {
  const file = $("asset-file").files[0];
  const license = $("asset-license").value.trim();
  if (!file) return notice("Choose a file first.", "error");
  if (!license) return notice("A licence declaration is required.", "error");
  const button = $("upload-btn");
  button.disabled = true;
  try {
    await api("/assets", {
      method: "POST",
      body: file,
      headers: {
        "Content-Type": file.type || "application/octet-stream",
        "X-Filename": file.name,
        "X-License": license,
        "X-License-Url": $("asset-url").value.trim(),
        "X-Attribution": $("asset-attr").value.trim(),
      },
    });
    notice(`Uploaded ${file.name}.`, "ok");
    $("asset-file").value = "";
    $("asset-license").value = "";
    $("asset-attr").value = "";
    $("asset-url").value = "";
    await loadAssets();
  } catch (error) {
    notice(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

/* ---------------------------------------------------------------- automation */
async function loadAutomation() {
  const data = await json("/automation/workflows");
  $("automation-note").textContent = data.note;
  $("workflow-list").replaceChildren(
    ...data.workflows.map((flow) => {
      const row = el("div", "", "row");
      const left = el("div");
      left.append(
        el("div", flow.name, "title"),
        el("div", `${flow.node_count} nodes · ${flow.triggers.join(", ") || "manual"} · ${flow.active ? "ACTIVE" : "inactive"}`, "sub"),
        el("div", flow.description, "sub")
      );
      const right = el("div", "", "inline");
      const download = el("a", "Download JSON", "btn ghost small");
      download.href = flow.download;
      download.setAttribute("download", flow.file);
      right.append(download);
      row.append(left, right);
      return row;
    })
  );
}

/* ---------------------------------------------------------------- providers */
async function loadProviders() {
  const [models, config, usage] = await Promise.all([
    json("/models"),
    Promise.resolve(state.config),
    json("/system/usage"),
  ]);
  const table = el("table");
  const head = el("tr");
  ["Model", "Allowed", "Chat", "JSON", "Vision", "Image", "Audio", "Video"].forEach((label) =>
    head.append(el("th", label))
  );
  table.append(head);
  const cell = (value) => {
    const text = value === true ? "yes" : value === false ? "no" : String(value);
    const cls = value === true ? "yes" : value === false ? "no" : "unv";
    const td = el("td", text, cls);
    return td;
  };
  for (const model of models.models) {
    const tr = el("tr");
    tr.append(el("td", model.id, model.default ? "mono" : "mono"));
    tr.append(cell(model.allowed));
    ["chat", "json", "vision", "image", "audio", "video"].forEach((key) => tr.append(cell(model[key])));
    table.append(tr);
  }
  $("model-table").replaceChildren(table);

  const voiceTable = el("table");
  const vhead = el("tr");
  ["Engine", "Available", "Licence", "Note"].forEach((l) => vhead.append(el("th", l)));
  voiceTable.append(vhead);
  for (const engine of config.voices) {
    const tr = el("tr");
    tr.append(
      el("td", engine.name, "mono"),
      cell(engine.available),
      el("td", engine.license),
      el("td", engine.note || "—")
    );
    voiceTable.append(tr);
  }
  $("voice-table").replaceChildren(voiceTable);

  // Native generative video: always rendered, always honest about its state.
  const native = config.native_video_status || {};
  const statePill = $("native-state");
  statePill.textContent = native.state || "BLOCKED";
  statePill.className = native.available ? "pill" : "pill warn-pill";
  $("native-note").textContent = native.summary || "No native video provider is available.";
  const nativeTable = el("table");
  const nhead = el("tr");
  ["Provider", "Available", "Tested", "Requires GPU", "Reason"].forEach((l) => nhead.append(el("th", l)));
  nativeTable.append(nhead);
  for (const provider of native.providers || []) {
    const tr = el("tr");
    tr.append(
      el("td", provider.label, "mono"),
      cell(provider.available),
      cell(provider.tested),
      el("td", provider.requires_gpu ? (provider.gpu_present ? "yes (present)" : "yes (absent)") : "no"),
      el("td", provider.reason || "—")
    );
    nativeTable.append(tr);
  }
  $("native-providers").replaceChildren(nativeTable);

  const usageBox = $("usage-block");
  const summary = el("div", "", "stat-grid");
  const calls = el("div", "", "stat");
  calls.append(el("div", "Calls today", "k"), el("div", usage.calls_today, "v"), el("div", `budget ${usage.daily_budget}`, "s"));
  summary.append(calls);
  if (usage.recent.length) {
    const last = usage.recent[0];
    const latency = el("div", "", "stat");
    latency.append(el("div", "Last latency", "k"), el("div", last.latency_ms ? last.latency_ms + "ms" : "—", "v"), el("div", `${last.model} · ${last.ok ? "ok" : "failed"}`, "s"));
    summary.append(latency);
  }
  usageBox.replaceChildren(summary);
}

/* ---------------------------------------------------------------- health */
async function loadHealth() {
  const health = await json("/system/health");
  const stats = [
    { k: "API", v: health.api.version, s: health.api.platform },
    { k: "Workers alive", v: health.worker.alive, s: `${health.worker.count} registered`, cls: health.worker.healthy ? "good" : "bad" },
    { k: "Provider", v: health.provider.state, s: health.provider.configured ? health.provider.base_url : "no API key", cls: health.provider.state === "ok" ? "good" : "warn" },
    { k: "FFmpeg", v: health.render.ffmpeg ? "ready" : "missing", s: `${health.render.fps} fps · ${health.render.threads} threads`, cls: health.render.ffmpeg ? "good" : "bad" },
    { k: "Font", v: health.render.font ? "found" : "missing", s: (health.render.font || "").split(/[\\/]/).pop() || "—", cls: health.render.font ? "good" : "bad" },
    { k: "Storage", v: fmtBytes(health.storage.used_bytes), s: `free ${fmtBytes(health.storage.disk_free_bytes)}`, cls: "" },
  ];
  $("health-grid").replaceChildren(
    ...stats.map((stat) => {
      const box = el("div", "", "stat " + (stat.cls || ""));
      box.append(el("div", stat.k, "k"), el("div", stat.v, "v"), el("div", stat.s, "s"));
      return box;
    })
  );

  const pipeline = el("table");
  const phead = el("tr");
  ["Stage", "Progress band", "Timeout", "Retries"].forEach((l) => phead.append(el("th", l)));
  pipeline.append(phead);
  for (const stage of health.pipeline) {
    const tr = el("tr");
    tr.append(
      el("td", stage.label),
      el("td", `${stage.progress[0]}–${stage.progress[1]}%`, "num"),
      el("td", stage.timeout_seconds + "s", "num"),
      el("td", stage.max_attempts > 1 ? String(stage.max_attempts) : "none")
    );
    pipeline.append(tr);
  }
  $("pipeline-block").replaceChildren(pipeline);

  const maint = el("div");
  const purge = el("div", "", "sb-actions");
  const dry = el("button", "Preview purge (90 days)", "ghost small");
  dry.onclick = async () => {
    const result = await json("/system/purge?days=90&dry_run=true", { method: "POST" });
    showDialog("Purge preview", result);
  };
  purge.append(dry);
  maint.append(purge);
  const voice = health.voice;
  maint.append(el("p", `Voice engines usable: ${voice.usable.join(", ") || "none"}`, "muted"));
  if (voice.limitation) maint.append(el("p", voice.limitation, "hint"));
  $("maintenance-block").replaceChildren(maint);
}

/* ---------------------------------------------------------------- wiring */
$("login-form").onsubmit = (event) => { event.preventDefault(); connect(); };
$("disconnect").onclick = disconnect;
$("menu").onclick = () => $("sidebar").classList.toggle("open");
document.querySelectorAll(".nav-item").forEach((button) => {
  button.onclick = () => switchView(button.dataset.view);
});
document.querySelectorAll("[data-goto]").forEach((button) => {
  button.onclick = () => switchView(button.dataset.goto);
});
$("refresh-view").onclick = () => loadView(state.view).catch((e) => notice(e.message, "error"));
$("reload-queue").onclick = () => refreshQueue().catch((e) => notice(e.message, "error"));
$("queue-filter").onchange = () => refreshQueue().catch((e) => notice(e.message, "error"));
$("reload-assets").onclick = () => loadAssets().catch((e) => notice(e.message, "error"));
$("upload-btn").onclick = uploadAsset;
/* Voice preview: synthesises a short local sample so the operator hears the
   engine before committing a full render. Nothing is uploaded anywhere. */
$("voice-preview-btn").onclick = async () => {
  const button = $("voice-preview-btn");
  const note = $("voice-preview-note");
  const audio = $("voice-preview-audio");
  const engine = $("voice").value;
  if (engine === "none") return notice("Choose a voice-over engine to preview.", "error");
  button.disabled = true;
  note.textContent = "Synthesising…";
  try {
    const response = await api("/voice/preview", {
      method: "POST",
      body: JSON.stringify({ language: $("language").value, engine: engine === "auto" ? null : engine }),
    });
    const blob = await response.blob();
    if (audio.dataset.url) URL.revokeObjectURL(audio.dataset.url);
    const url = URL.createObjectURL(blob);
    audio.dataset.url = url;
    audio.src = url;
    audio.hidden = false;
    const used = response.headers.get("X-Voice-Engine") || engine;
    const robotic = response.headers.get("X-Voice-Robotic") === "true";
    note.textContent = robotic
      ? `${used} — offline fallback voice, noticeably robotic.`
      : `${used} — neural voice.`;
  } catch (error) {
    note.textContent = "";
    notice(error.message, "error");
  } finally {
    button.disabled = false;
  }
};

$("discover-models").onclick = async () => {  try {
    const result = await json("/models/discover", { method: "POST" });
    showDialog("Provider /models discovery", result);
  } catch (error) { notice(error.message, "error"); }
};
$("show-qc").onclick = () => {
  if (!state.selected) return;
  json(`/jobs/${state.selected}/artifact/qc`)
    .then((data) => showDialog("Quality control report", data))
    .catch((e) => notice(e.message, "error"));
};
$("show-plan").onclick = () => {
  if (!state.selected) return;
  json(`/jobs/${state.selected}/artifact/plan`)
    .then((data) => showDialog("Storyboard", data))
    .catch((e) => notice(e.message, "error"));
};
$("storyboard-first").onclick = async () => {
  const payload = newPayload();
  if (payload.topic.length < 3) return notice("Enter a topic of at least 3 characters.", "error");
  const button = $("storyboard-first");
  button.disabled = true;
  try {
    const board = await json("/storyboards", {
      method: "POST",
      body: JSON.stringify({
        topic: payload.topic,
        language: payload.language,
        scenes: payload.scenes,
        mode: payload.mode,
        model: payload.model,
        tone: payload.tone,
        audience: payload.audience,
        objective: payload.objective,
        aspect: payload.aspect,
        template: payload.template,
      }),
    });
    state.activeStoryboard = board;
    notice("Draft storyboard created. Review it before rendering.", "ok");
    switchView("storyboards");
  } catch (error) {
    notice(error.message, "error");
  } finally {
    button.disabled = false;
  }
};
$("new-form").onsubmit = async (event) => {
  event.preventDefault();
  const payload = newPayload();
  if (payload.topic.length < 3) return notice("Enter a topic of at least 3 characters.", "error");
  const button = $("create-btn");
  button.disabled = true;
  try {
    const job = await json("/jobs", { method: "POST", body: JSON.stringify(payload) });
    notice("Job queued. Watch it in the render queue.", "ok");
    switchView("queue");
    await selectJob(job.id);
  } catch (error) {
    notice(error.message, "error");
  } finally {
    button.disabled = false;
  }
};

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && state.token && ["queue", "dashboard"].includes(state.view)) {
    refreshQueue({ silent: true }).catch(() => {});
  }
});

$("token").focus();
