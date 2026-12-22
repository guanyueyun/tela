/* Tela Studio · 音色提取（从本地视频/音频或历史作品提取音轨到音色库） */
const VOICE_EXTRACT_EXTS = ["mp4", "mov", "mkv", "webm", "avi", "m4v", "flv", "wmv", "ts", "3gp", "wav", "mp3", "m4a", "aac", "flac", "ogg"];
const VOICE_EXTRACT_MAX_BYTES = 120 * 1024 * 1024;
let _veMode = "local";
let _veFile = null;
let _veBusy = false;
let _veSourcesLoaded = false;
let _veSourcesLoading = false;

function _veStatus(text){
  const el = $("#voiceExtractStatus");
  if (el) el.textContent = text || "";
}

function switchVeMode(mode){
  _veMode = mode === "history" ? "history" : "local";
  document.querySelectorAll("#voiceExtractModeChips [data-ve-mode]").forEach(btn => {
    btn.classList.toggle("on", btn.dataset.veMode === _veMode);
  });
  const local = $("#vePaneLocal"), hist = $("#vePaneHistory");
  if (local) local.hidden = _veMode !== "local";
  if (hist) hist.hidden = _veMode !== "history";
  _veStatus("");
  if (_veMode === "history") loadVeSources(false);
}

function openVoiceExtractModal(){
  const modal = $("#voiceExtractModal");
  if (!modal) return;
  _veFile = null;
  const fi = $("#voiceExtractFile");
  if (fi) fi.value = "";
  const nameEl = $("#voiceExtractFileName");
  if (nameEl) nameEl.textContent = "点击选择或拖拽视频 / 音频文件";
  const drop = $("#voiceExtractDrop");
  if (drop) drop.classList.remove("has-file", "over");
  const titleEl = $("#voiceExtractTitle");
  if (titleEl) titleEl.value = "";
  const startEl = $("#voiceExtractStart");
  if (startEl) startEl.value = "";
  const endEl = $("#voiceExtractEnd");
  if (endEl) endEl.value = "";
  switchVeMode("local");
  modal.classList.add("open");
  loadVeSources(true);
}

function closeVoiceExtractModal(){
  if (_veBusy) return;
  const modal = $("#voiceExtractModal");
  if (modal) modal.classList.remove("open");
  _veStatus("");
}

function renderVeSourceOptions(sources){
  const sel = $("#voiceExtractSource");
  const hint = $("#voiceExtractSourceHint");
  if (!sel) return;
  if (!sources.length) {
    sel.innerHTML = '<option value="">暂无历史作品视频</option>';
    if (hint) hint.textContent = "输出目录中还没有视频作品，可先生成或使用「本地文件」";
    return;
  }
  sel.innerHTML = sources.map(s => {
    const name = s.title && s.title !== s.name ? `${s.title} · ${s.name}` : s.name;
    const label = `${name}（${s.size_mb} MB · ${s.mtime}）`;
    return `<option value="${escapeHtml(s.name)}">${escapeHtml(label)}</option>`;
  }).join("");
  if (hint) hint.textContent = `共 ${sources.length} 个视频，按时间倒序`;
}

async function loadVeSources(force){
  if (_veSourcesLoaded && !force) return;
  if (_veSourcesLoading) return;
  _veSourcesLoading = true;
  const sel = $("#voiceExtractSource");
  if (sel && !_veSourcesLoaded) sel.innerHTML = '<option value="">加载中…</option>';
  try {
    const res = await fetch("/api/voices/extract/sources");
    const data = await res.json();
    if (data && data.error) throw new Error(data.error);
    _veSourcesLoaded = true;
    renderVeSourceOptions(Array.isArray(data.sources) ? data.sources : []);
  } catch(e) {
    _veSourcesLoaded = false;
    if (sel) sel.innerHTML = '<option value="">加载失败</option>';
    const hint = $("#voiceExtractSourceHint");
    if (hint) hint.textContent = "加载历史作品失败，可点击「历史作品」重试";
  } finally {
    _veSourcesLoading = false;
  }
}

function pickVeFile(file){
  if (!file) return;
  const ext = file.name.includes(".") ? file.name.split(".").pop().toLowerCase() : "";
  if (!VOICE_EXTRACT_EXTS.includes(ext)) {
    uiToast(`「${file.name}」格式不支持，请选择视频（MP4 / MOV / MKV / WEBM / AVI 等）或音频文件`, "warn");
    return;
  }
  if (file.size > VOICE_EXTRACT_MAX_BYTES) {
    uiToast(`「${file.name}」超过 120 MB，请截取更小的文件`, "warn");
    return;
  }
  _veFile = file;
  const nameEl = $("#voiceExtractFileName");
  if (nameEl) nameEl.textContent = `${file.name} · ${(file.size / 1048576).toFixed(1)} MB`;
  const drop = $("#voiceExtractDrop");
  if (drop) drop.classList.add("has-file");
  _veStatus("");
}

function _veReadTime(sel, label){
  const el = $(sel);
  const raw = el ? String(el.value || "").trim() : "";
  if (!raw) return { ok: true, val: "" };
  const n = Number(raw);
  if (!Number.isFinite(n) || n < 0) {
    uiToast(`${label}必须为不小于 0 的秒数`, "warn");
    return { ok: false, val: "" };
  }
  return { ok: true, val: String(n) };
}

async function runVoiceExtract(){
  if (_veBusy) return;
  const title = ($("#voiceExtractTitle").value || "").trim();
  const s = _veReadTime("#voiceExtractStart", "开始时间");
  if (!s.ok) return;
  const e = _veReadTime("#voiceExtractEnd", "结束时间");
  if (!e.ok) return;
  if (s.val !== "" && e.val !== "" && Number(e.val) <= Number(s.val)) {
    uiToast("结束时间必须大于开始时间", "warn");
    return;
  }
  if (s.val !== "" && e.val !== "" && Number(e.val) - Number(s.val) > 540) {
    uiToast("提取时长不能超过 9 分钟，请缩短时间范围", "warn");
    return;
  }
  let url = "", opts = {};
  if (_veMode === "local") {
    if (!_veFile) {
      uiToast("请先选择要提取音色的视频或音频文件", "warn");
      return;
    }
    const qs = new URLSearchParams();
    qs.set("name", _veFile.name);
    if (title) qs.set("title", title);
    if (s.val !== "") qs.set("start", s.val);
    if (e.val !== "") qs.set("end", e.val);
    url = "/api/voices/extract?" + qs.toString();
    opts = { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: _veFile };
  } else {
    const src = $("#voiceExtractSource").value || "";
    if (!src) {
      uiToast("请选择要提取音色的历史作品视频", "warn");
      return;
    }
    url = "/api/voices/extract/source";
    opts = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source: src, title, start: s.val, end: e.val }),
    };
  }
  _veBusy = true;
  const runBtn = $("#btnVoiceExtractRun"), closeBtn = $("#btnVoiceExtractClose"), cancelBtn = $("#btnVoiceExtractCancel");
  if (runBtn) { runBtn.disabled = true; runBtn.textContent = "正在提取…"; }
  if (closeBtn) closeBtn.disabled = true;
  if (cancelBtn) cancelBtn.disabled = true;
  _veStatus(_veMode === "local" ? "正在上传并提取音轨，请稍候…" : "正在从历史作品提取音轨，请稍候…");
  try {
    const res = await fetch(url, opts);
    let data = {};
    try { data = await res.json(); } catch(err) {}
    if (!res.ok || data.error) {
      const msg = data.error || `提取失败（HTTP ${res.status}）`;
      _veStatus(msg);
      uiToast(msg, "error");
      return;
    }
    applyVoicePayload(data);
    uiToast(data.voice ? `已提取音色：${data.voice.title}` : "已提取音色", "ok");
    _veBusy = false;
    closeVoiceExtractModal();
  } catch(err) {
    const msg = "音色提取失败：" + err;
    _veStatus(msg);
    uiToast(msg, "error");
  } finally {
    _veBusy = false;
    if (runBtn) { runBtn.disabled = false; runBtn.textContent = "开始提取"; }
    if (closeBtn) closeBtn.disabled = false;
    if (cancelBtn) cancelBtn.disabled = false;
  }
}

function initVoiceExtract(){
  const modal = $("#voiceExtractModal");
  if (!modal) return;
  const openBtn = $("#btnVoiceExtract");
  if (openBtn) openBtn.onclick = openVoiceExtractModal;
  $("#btnVoiceExtractClose").onclick = closeVoiceExtractModal;
  $("#btnVoiceExtractCancel").onclick = closeVoiceExtractModal;
  modal.onclick = e => { if (e.target.id === "voiceExtractModal") closeVoiceExtractModal(); };
  document.querySelectorAll("#voiceExtractModeChips [data-ve-mode]").forEach(btn => {
    btn.onclick = () => switchVeMode(btn.dataset.veMode);
  });
  const drop = $("#voiceExtractDrop"), fi = $("#voiceExtractFile");
  if (drop && fi) {
    drop.onclick = e => {
      if (_veBusy || (e.target && e.target.id === "voiceExtractFile")) return;
      fi.click();
    };
    fi.onchange = () => {
      const f = fi.files && fi.files[0];
      if (f) pickVeFile(f);
      fi.value = "";
    };
    drop.ondragover = e => { e.preventDefault(); if (!_veBusy) drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = e => {
      e.preventDefault();
      drop.classList.remove("over");
      if (_veBusy) return;
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) pickVeFile(f);
    };
  }
  const runBtn = $("#btnVoiceExtractRun");
  if (runBtn) runBtn.onclick = runVoiceExtract;
}
