/* Tela Studio · 自定义提示 / 轻提示 / 确认弹框 / 输入弹框（严禁使用浏览器原生 alert / confirm / prompt） */
/* ---------- 顶部悬浮轻提示（非阻塞 Toast） ---------- */
function uiToast(message, typeOrOpts){
  const text = String(message == null ? "" : message).trim();
  if (!text) return;
  const opts = (typeof typeOrOpts === "string") ? { type: typeOrOpts } : (typeOrOpts || {});
  const type = ["info", "ok", "warn", "error"].includes(opts.type) ? opts.type : "warn";
  const duration = Number.isFinite(opts.duration) ? opts.duration : (type === "error" ? 5200 : 3600);
  let stack = $("#uiToastStack");
  if (!stack) {
    stack = document.createElement("div");
    stack.id = "uiToastStack";
    stack.className = "ui-toast-stack";
    stack.setAttribute("aria-live", "polite");
    document.body.appendChild(stack);
  }
  const icons = { info: "ℹ", ok: "✓", warn: "⚠", error: "✕" };
  // 相同文案已显示时只刷新计时，不重复堆叠
  const existing = Array.from(stack.children).find(el => el.dataset.msg === text && el.dataset.type === type);
  if (existing && typeof existing._resetTimer === "function") {
    existing.classList.remove("pulse");
    void existing.offsetWidth;
    existing.classList.add("pulse");
    existing._resetTimer();
    return;
  }
  while (stack.children.length >= 4) {
    const first = stack.firstElementChild;
    if (first && typeof first._close === "function") first._close(true);
    else if (first) first.remove();
  }
  const el = document.createElement("div");
  el.className = `ui-toast ${type}`;
  el.dataset.msg = text;
  el.dataset.type = type;
  el.innerHTML = `<span class="ut-ico">${icons[type]}</span><div class="ut-msg">${escapeHtml(text)}</div><button type="button" class="ut-close" title="关闭">✕</button>`;
  let timer = null;
  let closed = false;
  const close = (immediate) => {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    if (immediate) { el.remove(); return; }
    el.classList.remove("show");
    setTimeout(() => el.remove(), 180);
  };
  const resetTimer = () => {
    clearTimeout(timer);
    if (duration > 0) timer = setTimeout(() => close(false), duration);
  };
  el._close = close;
  el._resetTimer = resetTimer;
  el.querySelector(".ut-close").onclick = () => close(false);
  el.onmouseenter = () => clearTimeout(timer);
  el.onmouseleave = resetTimer;
  stack.appendChild(el);
  requestAnimationFrame(() => el.classList.add("show"));
  resetTimer();
}

/* ---------- 自定义删除确认弹框 / 提示弹框 / 输入弹框 ---------- */
let _confirmResolve = null;
function closeConfirmModal(val){
  const m = $("#confirmModal");
  if (m) m.classList.remove("open");
  const r = _confirmResolve;
  _confirmResolve = null;
  if (r) r(!!val);
}
function uiConfirm(opts){
  opts = opts || {};
  if (_confirmResolve) closeConfirmModal(false);
  return new Promise(resolve => {
    _confirmResolve = resolve;
    const danger = opts.danger !== false;
    const tone = opts.tone || (danger ? "danger" : "info");
    const box = $("#confirmBox");
    box.classList.toggle("danger", tone === "danger");
    box.classList.toggle("warn", tone === "warn");
    const defaultIco = tone === "danger" ? "🗑" : (tone === "warn" ? "⚠" : "ℹ");
    $("#confirmIco").textContent = opts.icon || defaultIco;
    $("#confirmTitle").textContent = opts.title || "请确认";
    $("#confirmDesc").textContent = opts.desc || "";
    const thumbsEl = $("#confirmThumbs");
    const thumbs = Array.isArray(opts.thumbs) ? opts.thumbs : [];
    if (thumbs.length) {
      const show = thumbs.slice(0, 6);
      const extra = thumbs.length - show.length;
      thumbsEl.style.display = "flex";
      thumbsEl.innerHTML = show.map(u => `<div class="cfm-thumb" title="${escapeHtml(u.name || "")}"><img src="${imgSrc(u)}"></div>`).join("")
        + (extra > 0 ? `<div class="cfm-thumb more">+${extra}</div>` : "");
    } else {
      thumbsEl.style.display = "none";
      thumbsEl.innerHTML = "";
    }
    const namesEl = $("#confirmNames");
    const names = Array.isArray(opts.names) ? opts.names : [];
    if (names.length) {
      const showN = names.slice(0, 4);
      const extraN = names.length - showN.length;
      namesEl.style.display = "flex";
      namesEl.innerHTML = showN.map(n => `<span title="${escapeHtml(n)}">${escapeHtml(n)}</span>`).join("")
        + (extraN > 0 ? `<span>等共 ${names.length} 项</span>` : "");
    } else {
      namesEl.style.display = "none";
      namesEl.innerHTML = "";
    }
    const noteEl = $("#confirmNote");
    if (opts.note) {
      noteEl.style.display = "block";
      noteEl.className = "cfm-note" + (opts.noteErr ? " err" : "");
      noteEl.textContent = opts.note;
    } else {
      noteEl.style.display = "none";
      noteEl.textContent = "";
    }
    const okBtn = $("#btnConfirmOk");
    const cancelBtn = $("#btnConfirmCancel");
    const single = !!opts.single;
    cancelBtn.style.display = single ? "none" : "";
    cancelBtn.textContent = opts.cancelText || "取消";
    okBtn.textContent = opts.okText || (single ? "知道了" : (danger ? "确认删除" : "确定"));
    okBtn.className = "btn small " + (tone === "danger" && !single ? "red-solid" : "primary");
    $("#confirmModal").classList.add("open");
    setTimeout(() => (single || !danger ? okBtn : cancelBtn).focus(), 30);
  });
}
function uiAlert(msgOrOpts){
  const opts = (typeof msgOrOpts === "string") ? { desc: msgOrOpts } : (msgOrOpts || {});
  const type = opts.type || "warn";
  const tone = type === "error" ? "danger" : (type === "warn" ? "warn" : "info");
  const defaultTitle = type === "error" ? "操作失败" : (type === "ok" ? "操作完成" : "提示");
  const defaultIcon = type === "error" ? "✕" : (type === "ok" ? "✓" : (type === "info" ? "ℹ" : "⚠"));
  return uiConfirm({
    single: true,
    danger: type === "error",
    tone,
    icon: opts.icon || defaultIcon,
    title: opts.title || defaultTitle,
    desc: opts.desc != null ? String(opts.desc) : "",
    note: opts.note || "",
    noteErr: type === "error",
    okText: opts.okText || "知道了",
  });
}
function confirmDeleteImages(names){
  names = (names || []).filter(Boolean);
  if (!names.length) return Promise.resolve(false);
  const nameSet = new Set(names);
  const items = names.map(n => state.uploads.find(u => u.name === n)).filter(Boolean);
  const pathSet = new Set(items.map(u => u.path));
  const usedMain = state.photos.filter(p => isValidPhoto(p) && (nameSet.has(p.name) || pathSet.has(p.path))).length;
  let usedSeg = 0;
  Object.values(state.segmentPhotos || {}).forEach(arr => {
    if ((arr || []).some(p => isValidPhoto(p) && (nameSet.has(p.name) || pathSet.has(p.path)))) usedSeg++;
  });
  let note = "删除后文件将从本地 uploads 目录永久移除，此操作不可恢复。";
  if (usedMain || usedSeg) {
    const parts = [];
    if (usedMain) parts.push(`当前主参考图（${usedMain} 张）`);
    if (usedSeg) parts.push(`${usedSeg} 个分段参考图`);
    note = `注意：所选图片正在被${parts.join("和")}使用，删除后会一并从参考槽位移除；且磁盘文件不可恢复。`;
  }
  return uiConfirm({
    title: names.length === 1 ? "删除参考图片" : `批量删除 ${names.length} 张参考图片`,
    desc: names.length === 1 ? "确定要永久删除这张参考图片吗？" : `确定要永久删除已选中的 ${names.length} 张参考图片吗？`,
    thumbs: items,
    names,
    note,
    noteErr: !!(usedMain || usedSeg),
    danger: true,
    okText: names.length === 1 ? "确认删除" : `删除 ${names.length} 张`,
  });
}

let _inputResolve = null;
function closeInputModal(val){
  const m = $("#inputModal");
  if (m) m.classList.remove("open");
  const r = _inputResolve;
  _inputResolve = null;
  if (r) r(val);
}
function uiPrompt(opts){
  opts = opts || {};
  if (_inputResolve) closeInputModal(null);
  return new Promise(resolve => {
    _inputResolve = resolve;
    $("#inputModalTitle").textContent = opts.title || "请输入";
    $("#inputModalHint").textContent = opts.hint || "";
    const inp = $("#inputModalField");
    inp.maxLength = opts.maxLen || 80;
    inp.placeholder = opts.placeholder || "";
    inp.value = opts.value || "";
    $("#inputModal").classList.add("open");
    setTimeout(() => { inp.focus(); inp.select(); }, 30);
  });
}
