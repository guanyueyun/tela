/* Tela Studio · 音色库管理与参考图-音色绑定 */
const VOICE_REF_EXTS = ["wav", "mp3", "m4a", "aac", "flac", "ogg"];
const VOICE_REF_MAX_BYTES = 50 * 1024 * 1024;

function voiceImgName(v){ return String(v || "").split(/[\\/]/).pop(); }
function voiceBound(imageName){
  const vn = state.voiceBindings[voiceImgName(imageName)];
  return vn ? (state.voices.find(v => v.name === vn) || null) : null;
}
// 统计某张图片当前在主参考图与各分段中的使用位置（音色绑定按文件名共享）
function imageUsageList(imageName){
  const bn = voiceImgName(imageName);
  if (!bn) return [];
  const out = [];
  (state.photos || []).forEach((p, i) => {
    if (isValidPhoto(p) && voiceImgName(p.name) === bn) out.push(`主参考图第 ${i + 1} 张`);
  });
  const n = typeof currentChainSegs === "function" ? currentChainSegs() : 1;
  for (let seg = 2; seg <= n; seg++) {
    const rs = typeof resolveSegPhotos === "function" ? resolveSegPhotos(seg) : (state.segmentPhotos[seg] || []);
    const idx = rs.findIndex(p => isValidPhoto(p) && voiceImgName(p.name) === bn);
    if (idx >= 0) out.push(`第 ${seg} 段 <Picture ${idx + 1}>`);
  }
  return out;
}
function voiceBindTip(imageName){
  const v = voiceBound(imageName);
  const i2vNote = state.mode === "i2v" ? "（首帧图模式不引用参考音色）" : "";
  return v ? `已绑定音色：${escapeHtml(v.title)}${i2vNote}（点击更换）` : "未绑定音色，点击选择" + i2vNote;
}
function voiceMarkHtml(imageName){
  const v = voiceBound(imageName);
  return v ? `<span class="voice-mark" title="已绑定音色：${escapeHtml(v.title)}">♪</span>` : "";
}
function voiceActHtml(imageName, label){
  const v = voiceBound(imageName);
  return `<button type="button" class="voice-act ${v ? "on" : ""}" data-voice-bind="${escapeHtml(voiceImgName(imageName))}" title="${voiceBindTip(imageName)}">${escapeHtml(label || "音色")}</button>`;
}
function voiceBadgeHtml(imageName, compact){
  const v = voiceBound(imageName);
  const text = compact ? "♪" : (v ? "♪ " + v.title : "♪ 音色");
  return `<button type="button" class="voice-badge ${v ? "on" : ""}" data-voice-bind="${escapeHtml(voiceImgName(imageName))}" title="${voiceBindTip(imageName)}">${escapeHtml(text)}</button>`;
}

function applyVoicePayload(data){
  if (data && Array.isArray(data.voices)) state.voices = data.voices;
  if (data && data.bindings && typeof data.bindings === "object" && !Array.isArray(data.bindings)) state.voiceBindings = data.bindings;
  refreshVoiceBindingsUI();
}

function refreshVoiceBindingsUI(){
  if (typeof renderSelected === "function") renderSelected();
  if (typeof renderPhotoGrid === "function") renderPhotoGrid();
  if ($("#photoModal") && $("#photoModal").classList.contains("open") && typeof renderMgrGrid === "function") renderMgrGrid();
  if ($("#replaceModal") && $("#replaceModal").classList.contains("open") && typeof renderReplaceGrid === "function") renderReplaceGrid();
  if ($("#segPhotoModal") && $("#segPhotoModal").classList.contains("open") && typeof renderSegPhotoPool === "function") renderSegPhotoPool();
  if ($("#qPromptModal") && $("#qPromptModal").classList.contains("open") && typeof renderQEditPhotos === "function") renderQEditPhotos();
  if (typeof currentChainSegs === "function" && currentChainSegs() > 1 && typeof renderChainPrompts === "function") renderChainPrompts();
  if ($("#voiceModal").classList.contains("open")) renderVoiceManagerList();
  if ($("#voicePickModal").classList.contains("open")) renderVoicePickList();
  if ($("#photoPreviewModal") && $("#photoPreviewModal").classList.contains("open") && typeof renderPhotoPreviewInfo === "function") renderPhotoPreviewInfo();
  if ($("#aiPromptModal") && $("#aiPromptModal").classList.contains("open") && typeof renderAiSegCards === "function") renderAiSegCards();
}

async function loadVoiceLibrary(){
  try {
    const res = await fetch("/api/voices");
    const data = await res.json();
    if (data && !data.error) applyVoicePayload(data);
  } catch(e) {}
}

function _pauseModalAudios(modal){
  if (!modal) return;
  modal.querySelectorAll("audio").forEach(a => { try { a.pause(); } catch(e) {} });
}

/* ---------- 音色管理弹框 ---------- */
function openVoiceModal(){
  renderVoiceManagerList();
  if (typeof setModalFullscreen === "function") setModalFullscreen("voiceModal", "btnVoiceFullscreen", false);
  $("#voiceModal").classList.add("open");
}
function closeVoiceModal(){
  const modal = $("#voiceModal");
  _pauseModalAudios(modal);
  if (modal) modal.classList.remove("open");
  if (typeof setModalFullscreen === "function") setModalFullscreen("voiceModal", "btnVoiceFullscreen", false);
}

function renderVoiceManagerList(){
  const list = $("#voiceList"), cnt = $("#voiceCount");
  if (!list) return;
  if (cnt) cnt.textContent = state.voices.length ? `共 ${state.voices.length} 个音色` : "";
  if (!state.voices.length) {
    list.innerHTML = '<div class="voice-empty">还没有音色。点击上方「上传音色音频」直接上传，或点击「提取音色」从视频 / 音频中提取。支持 WAV / MP3 / M4A / AAC / FLAC / OGG，单个最大 50 MB。</div>';
    return;
  }
  list.innerHTML = state.voices.map(v => {
    const bound = Array.isArray(v.bound_images) ? v.bound_images : [];
    const boundTxt = bound.length
      ? bound.map(n => `<span class="voice-bound-chip" title="${escapeHtml(n)}">${escapeHtml(shortName(n))}</span>`).join("")
      : '<span class="voice-unbound">暂未绑定到参考图</span>';
    return `<div class="voice-item" data-name="${escapeHtml(v.name)}">
      <div class="voice-item-head">
        <div class="voice-item-title"><b title="${escapeHtml(v.title)}">${escapeHtml(v.title)}</b><span>${escapeHtml(v.name)} · ${v.size_kb} KB · ${escapeHtml(v.mtime || "")}</span></div>
        <button type="button" class="btn red small" data-voice-del="${escapeHtml(v.name)}" title="删除该音色">删除</button>
      </div>
      <audio controls preload="metadata" src="${escapeHtml(v.url)}"></audio>
      <div class="voice-item-bind">已绑定图片：${boundTxt}</div>
    </div>`;
  }).join("");
  list.querySelectorAll("[data-voice-del]").forEach(btn => btn.onclick = () => deleteVoice(btn.dataset.voiceDel));
}

async function uploadVoiceFiles(files){
  const arr = Array.from(files || []);
  if (!arr.length) return null;
  const status = $("#voiceStatus");
  let last = null, uploaded = 0;
  for (let i = 0; i < arr.length; i++) {
    const file = arr[i];
    const ext = file.name.includes(".") ? file.name.split(".").pop().toLowerCase() : "";
    if (!VOICE_REF_EXTS.includes(ext)) { uiToast(`「${file.name}」格式不支持，仅支持 WAV / MP3 / M4A / AAC / FLAC / OGG`, "warn"); continue; }
    if (file.size > VOICE_REF_MAX_BYTES) { uiToast(`「${file.name}」超过 50 MB`, "warn"); continue; }
    if (status) status.textContent = `上传中 ${i + 1}/${arr.length}…`;
    try {
      const res = await fetch("/api/voice-ref/upload?name=" + encodeURIComponent(file.name), {
        method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
      });
      const data = await res.json();
      if (data.error) { uiToast(data.error, "error"); continue; }
      last = data;
      uploaded++;
    } catch(e) {
      uiToast("音色上传失败：" + e, "error");
    }
  }
  if (status) status.textContent = uploaded ? `已上传 ${uploaded} 个音色` : "";
  if (last) { applyVoicePayload(last); uiToast(`已上传 ${uploaded} 个音色`, "ok"); }
  return last;
}

async function deleteVoice(name){
  const v = state.voices.find(x => x.name === name);
  const bound = (v && Array.isArray(v.bound_images)) ? v.bound_images : [];
  const ok = await uiConfirm({
    title: "删除音色",
    desc: `确定删除音色「${v ? v.title : name}」？`,
    note: bound.length ? `有 ${bound.length} 张参考图绑定了该音色，删除后这些图片将改用 AI 自动音色。` : "",
    icon: "♪",
    danger: true,
    okText: "删除",
  });
  if (!ok) return;
  try {
    const res = await fetch("/api/voices/delete", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ names: [name] }),
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    applyVoicePayload(data);
    uiToast("已删除音色", "ok");
  } catch(e) { uiToast("删除失败：" + e, "error"); }
}

/* ---------- 图片音色选择弹框 ---------- */
function openVoicePickModal(imageName){
  const name = voiceImgName(imageName);
  if (!name) return;
  state.voiceTarget = name;
  renderVoicePickList();
  $("#voicePickModal").classList.add("open");
}
function closeVoicePickModal(){
  state.voiceTarget = "";
  const modal = $("#voicePickModal");
  _pauseModalAudios(modal);
  if (modal) modal.classList.remove("open");
}
function renderVoicePickList(){
  const target = state.voiceTarget;
  const list = $("#voicePickList");
  if (!list) return;
  const cur = voiceBound(target);
  const usages = imageUsageList(target);
  const tEl = $("#voicePickTarget");
  if (tEl) {
    tEl.textContent = `目标图片：${shortName(target)} · 当前：${cur ? cur.title : "AI 自动音色"}`
      + (usages.length > 1 ? ` · 主图与分段共用（${usages.length} 处）` : "");
    tEl.title = usages.length ? "使用位置：" + usages.join("、") : "";
  }
  const noteEl = $("#voicePickNote");
  if (noteEl) {
    const notes = ["音色绑定跟随图片文件：同一张图用于主参考图或任一分段时共用同一个音色，套用主图到分段后无需重复绑定。"];
    if (usages.length > 1) notes.push(`这张图当前被 ${usages.length} 处使用：${usages.join("、")}；绑定或解除会同时影响这些位置。`);
    if (state.mode === "i2v") notes.push("当前为「首帧图生视频」模式：首帧图不引用参考音色，绑定会保存但仅在「人物参考」模式生效。");
    noteEl.textContent = notes.join(" ");
    noteEl.style.display = "block";
  }
  if (!state.voices.length) {
    list.innerHTML = '<div class="voice-empty">音色库为空。点击上方「上传新音色」，上传后会自动绑定到这张图片。</div>';
    return;
  }
  list.innerHTML = state.voices.map(v => {
    const on = cur && cur.name === v.name;
    return `<div class="voice-item ${on ? "cur" : ""}" data-name="${escapeHtml(v.name)}">
      <div class="voice-item-head">
        <div class="voice-item-title"><b title="${escapeHtml(v.title)}">${escapeHtml(v.title)}</b><span>${escapeHtml(v.name)} · ${v.size_kb} KB</span></div>
        <button type="button" class="btn ${on ? "gray" : "primary"} small" data-voice-pick="${escapeHtml(v.name)}">${on ? "已绑定" : "绑定此音色"}</button>
      </div>
      <audio controls preload="metadata" src="${escapeHtml(v.url)}"></audio>
    </div>`;
  }).join("");
  list.querySelectorAll("[data-voice-pick]").forEach(btn => btn.onclick = () => pickVoiceForTarget(btn.dataset.voicePick));
}

let _voiceBinding = false;
async function pickVoiceForTarget(voiceName){
  if (_voiceBinding) return;
  const target = state.voiceTarget;
  if (!target) return;
  if (voiceName) {
    const cur = voiceBound(target);
    if (cur && cur.name === voiceName) { closeVoicePickModal(); return; }
  }
  const usages = imageUsageList(target);
  if (!voiceName && usages.length > 1) {
    const ok = await uiConfirm({
      title: "解除音色绑定",
      desc: `图片「${shortName(target)}」当前被 ${usages.length} 处共用：${usages.join("、")}。\n解除绑定后这些位置都会改用 AI 自动音色。`,
      danger: true,
      okText: "解除绑定",
    });
    if (!ok) return;
  }
  _voiceBinding = true;
  try {
    const res = await fetch("/api/voices/bind", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ image: target, voice: voiceName || "" }),
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    applyVoicePayload(data);
    const v = voiceName ? state.voices.find(x => x.name === voiceName) : null;
    let msg;
    if (v) {
      msg = `已绑定音色：${v.title}` + (usages.length > 1 ? `（${usages.length} 处共用将同时生效）` : "");
      if (state.mode === "i2v") msg += "；当前首帧图模式不引用参考音色，切到人物参考模式后生效";
    } else {
      msg = "已解除绑定，将使用 AI 自动音色" + (usages.length > 1 ? `（${usages.length} 处共用位置均已解除）` : "");
    }
    uiToast(msg, "ok");
    closeVoicePickModal();
  } catch(e) { uiToast("绑定失败：" + e, "error"); }
  finally { _voiceBinding = false; }
}

async function uploadVoiceForTarget(files){
  const target = state.voiceTarget;
  const data = await uploadVoiceFiles(files);
  if (data && data.voice && target) {
    try {
      const res = await fetch("/api/voices/bind", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ image: target, voice: data.voice.name }),
      });
      const b = await res.json();
      if (b.error) { uiToast(b.error, "error"); return; }
      applyVoicePayload(b);
      const usages = imageUsageList(target);
      let msg = `已上传并绑定音色：${data.voice.title}`;
      if (usages.length > 1) msg += `（${usages.length} 处共用将同时生效）`;
      if (state.mode === "i2v") msg += "；当前首帧图模式不引用参考音色";
      uiToast(msg, "ok");
      closeVoicePickModal();
    } catch(e) { uiToast("绑定失败：" + e, "error"); }
  }
}

function initVoiceRef(){
  // 捕获阶段统一处理所有图片上的音色按钮，避免触发图片选中 / 替换 / 弹框选择
  document.addEventListener("click", e => {
    const btn = e.target && e.target.closest ? e.target.closest("[data-voice-bind]") : null;
    if (!btn) return;
    e.preventDefault();
    e.stopPropagation();
    openVoicePickModal(btn.dataset.voiceBind);
  }, true);

  const libBtn = $("#btnVoiceLib");
  if (libBtn) libBtn.onclick = openVoiceModal;
  const modal = $("#voiceModal");
  if (modal) {
    const fsBtn = $("#btnVoiceFullscreen");
    if (fsBtn) fsBtn.onclick = () => toggleModalFullscreen("voiceModal", "btnVoiceFullscreen");
    $("#btnVoiceModalClose").onclick = closeVoiceModal;
    $("#btnVoiceUpload").onclick = () => { const inp = $("#voiceUploadInput"); inp.value = ""; inp.click(); };
    $("#voiceUploadInput").onchange = async () => {
      const files = $("#voiceUploadInput").files;
      if (files && files.length) await uploadVoiceFiles(files);
      $("#voiceUploadInput").value = "";
    };
  }
  const pick = $("#voicePickModal");
  if (pick) {
    $("#btnVoicePickClose").onclick = closeVoicePickModal;
    $("#btnVoicePickUnbind").onclick = () => pickVoiceForTarget("");
    $("#btnVoicePickUpload").onclick = () => { const inp = $("#voicePickInput"); inp.value = ""; inp.click(); };
    $("#voicePickInput").onchange = async () => {
      const files = $("#voicePickInput").files;
      if (files && files.length) await uploadVoiceForTarget(files);
      $("#voicePickInput").value = "";
    };
  }
  loadVoiceLibrary();
}
