/* Tela Studio · 参考图大图预览（切换 / 缩放 / 信息 / 快捷绑定音色） */
let _pv = { list: [], index: 0, title: "参考图预览", zoomed: false };

function pvFromUpload(u){ return { path: u.path, url: u.url, name: u.name }; }
function pvFromPhoto(p){ return { path: p.path, url: p.url, name: p.name }; }

function openPhotoPreview(list, index, opts){
  const items = (list || []).filter(x => x && x.url);
  if (!items.length) return;
  const idx = Math.max(0, Math.min(items.length - 1, index || 0));
  _pv = { list: items, index: idx, title: (opts && opts.title) || "参考图预览", zoomed: false };
  renderPhotoPreview();
  $("#photoPreviewModal").classList.add("open");
}

function closePhotoPreview(){
  const modal = $("#photoPreviewModal");
  if (modal) modal.classList.remove("open");
  _pv = { list: [], index: 0, title: "参考图预览", zoomed: false };
}

function stepPhotoPreview(delta){
  if (_pv.list.length < 2) return;
  _pv.index = (_pv.index + delta + _pv.list.length) % _pv.list.length;
  _pv.zoomed = false;
  renderPhotoPreview();
}

function openPreviewBy(kind, path){
  let list = [], title = "参考图预览";
  if (kind === "main") {
    list = (state.photos || []).filter(isValidPhoto).map(pvFromPhoto);
    title = "主参考图预览";
  } else if (kind === "grid") {
    list = (state.uploads || []).filter(u => catFilterMatch(u, state.photoCatFilter)).map(pvFromUpload);
    title = "参考图片库预览";
  } else if (kind === "mgr") {
    list = (typeof mgrFiltered === "function" ? mgrFiltered() : (state.uploads || [])).map(pvFromUpload);
    title = "参考图管理预览";
  } else if (kind === "replace") {
    list = (state.uploads || []).filter(u => catFilterMatch(u, state.replaceCatFilter || "")).map(pvFromUpload);
    title = "替换图片预览";
  } else if (kind === "seg") {
    list = (state.uploads || []).filter(u => catFilterMatch(u, state.segCatFilter || "")).map(pvFromUpload);
    title = "分段参考图库预览";
  } else if (kind === "queue-pool") {
    list = (state.uploads || []).slice(0, 120).map(pvFromUpload);
    title = "队列图片库预览";
  } else if (kind === "queue-sel") {
    list = (state.editingPhotos || []).filter(isValidPhoto).map(pvFromPhoto);
    title = "任务参考图预览";
  }
  const bn = voiceImgName(path);
  const idx = list.findIndex(x => x.path === path || voiceImgName(x.name) === bn);
  if (idx < 0) return;
  openPhotoPreview(list, idx, { title });
}

function renderPhotoPreview(){
  const modal = $("#photoPreviewModal");
  if (!modal || !_pv.list.length) return;
  const item = _pv.list[_pv.index];
  $("#pvTitle").textContent = _pv.title || "参考图预览";
  $("#pvCounter").textContent = `${_pv.index + 1} / ${_pv.list.length}`;
  const img = $("#pvImg");
  const src = typeof imgSrc === "function" ? imgSrc(item) : item.url;
  if (img.getAttribute("src") !== src) img.src = src;
  img.alt = item.name || "参考图预览";
  const stage = $("#pvStage");
  stage.classList.toggle("zoomed", !!_pv.zoomed);
  const multi = _pv.list.length > 1;
  $("#btnPvPrev").style.display = multi ? "" : "none";
  $("#btnPvNext").style.display = multi ? "" : "none";
  renderPhotoPreviewInfo();
}

function renderPhotoPreviewInfo(){
  const box = $("#pvInfo");
  if (!box || !_pv.list.length) return;
  const item = _pv.list[_pv.index];
  const u = (state.uploads || []).find(x => x.path === item.path || x.name === voiceImgName(item.name)) || {};
  const cats = (typeof uploadCatsOf === "function") ? uploadCatsOf(u) : [];
  const metaParts = [];
  if (u.mtime) metaParts.push(u.mtime);
  if (u.size_kb) metaParts.push(u.size_kb + " KB");
  const catsHtml = cats.length ? cats.map(c => `<span class="pv-cat">${escapeHtml(c)}</span>`).join("") : "";
  const mainIdx = (state.photos || []).findIndex(p => isValidPhoto(p) && p.path === item.path);
  const usages = (typeof imageUsageList === "function") ? imageUsageList(item.name) : [];
  const status = (mainIdx >= 0
    ? `已选入主参考图 · 第 ${mainIdx + 1} 张（<Picture ${mainIdx + 1}>）`
    : "未加入主参考图") + (usages.length > 1 ? ` · 主图/分段共用 ${usages.length} 处` : "");
  const v = (typeof voiceBound === "function") ? voiceBound(item.name) : null;
  const autoPose = (typeof isAutoPosePhotoName === "function") && isAutoPosePhotoName(item.name);
  const isPose = autoPose || u.pose === true || ((typeof isPosePhotoName === "function") && isPosePhotoName(item.name));
  let voiceText = v ? "♪ 音色：" + escapeHtml(v.title) : "♪ 未绑定音色（AI 自动）";
  if (v && isPose) voiceText += "（姿势图不引用）";
  else if (v && state.mode === "i2v") voiceText += "（首帧图模式不引用）";
  const usageTip = usages.length ? `使用位置：${usages.join("、")}（音色绑定跟随图片文件，多处共用）` : "";
  box.innerHTML = `
    <div class="pv-main">
      <div class="pv-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</div>
      <div class="pv-meta">${escapeHtml(metaParts.join(" · "))}${catsHtml}${isPose ? '<span class="pv-cat pose">姿势参考图</span>' : ""}</div>
      <div class="pv-status">${escapeHtml(status)}</div>
    </div>
    <div class="pv-voice">
      <span class="pv-voice-tag ${v ? "on" : ""}" title="${escapeHtml(usageTip)}">${voiceText}</span>
      <button type="button" class="btn gray small" id="btnPvVoice">${v ? "更换音色" : "绑定音色"}</button>
      ${autoPose
        ? `<span class="pv-pose-tag on" title="已按文件名或「姿势」分类识别为姿势参考图">姿势参考图</span>`
        : `<button type="button" class="btn ${isPose ? "primary" : "gray"} small" id="btnPvPose" title="设为姿势参考图：AI 生成提示词时仅参考姿势与机位，不作为人物外观或音色参考">${isPose ? "✓ 已设为姿势图" : "设为姿势图"}</button>`}
    </div>`;
  const vb = $("#btnPvVoice");
  if (vb) vb.onclick = () => openVoicePickModal(item.name);
  const pb = $("#btnPvPose");
  if (pb) pb.onclick = () => setUploadPoseFlag(item.name, !(u && u.pose === true));
}

function initPhotoPreview(){
  const modal = $("#photoPreviewModal");
  if (!modal) return;
  // 捕获阶段统一处理各处的预览按钮，避免触发图片选中 / 替换等操作
  document.addEventListener("click", e => {
    const btn = e.target && e.target.closest ? e.target.closest("[data-pv-kind]") : null;
    if (!btn) return;
    e.preventDefault();
    e.stopPropagation();
    openPreviewBy(btn.dataset.pvKind, btn.dataset.pvPath);
  }, true);
  $("#btnPvClose").onclick = closePhotoPreview;
  $("#btnPvPrev").onclick = () => stepPhotoPreview(-1);
  $("#btnPvNext").onclick = () => stepPhotoPreview(1);
  $("#pvImg").onclick = () => {
    if (!_pv.list.length) return;
    _pv.zoomed = !_pv.zoomed;
    renderPhotoPreview();
  };
}
