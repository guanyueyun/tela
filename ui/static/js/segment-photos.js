/* Tela Studio · 逐段续写的单段参考图选择 */
/* ---------- 单段参考图选择（逐段续写） ---------- */
// ref 模式默认使用主参考图（主图 + 本段图叠加）；i2v 仅支持 1 张，未选本段图时用主图、选了本段图则用本段图
function segUsesMain(i){
  const v = state.segUseMain[i];
  if (typeof v === "boolean") return v;
  if (state.mode !== "ref") return !(state.segmentPhotos[i] || []).length;
  return true;
}
function resolveSegPhotos(i){
  const own = state.segmentPhotos[i] || [];
  if (state.mode !== "ref") {
    if (segUsesMain(i)) return state.photos.slice(0, 1);
    return own.length ? own.slice(0, 1) : state.photos.slice(0, 1);
  }
  if (!segUsesMain(i)) return own.length ? own.slice(0, maxPhotos()) : state.photos.slice(0, maxPhotos());
  const out = [], seen = new Set();
  state.photos.forEach(p => {
    if (!p) return;
    if (isMissingPhoto(p)) { out.push(p); return; }
    if (!seen.has(p.path)) { seen.add(p.path); out.push(p); }
  });
  own.forEach(p => {
    if (!isValidPhoto(p)) return;
    if (!seen.has(p.path)) { seen.add(p.path); out.push(p); }
  });
  return out.slice(0, maxPhotos());
}
function segPhotoSummary(i){
  const ownList = state.segmentPhotos[i] || [];
  const own = ownList.length;
  const ownValid = ownList.filter(isValidPhoto).length;
  const ownMiss = own - ownValid;
  const mainValid = state.photos.filter(isValidPhoto).length;
  const mainMiss = state.photos.length - mainValid;
  if (state.mode !== "ref") {
    if (segUsesMain(i)) return mainValid ? `使用主首帧图（单图模式，本段图不生效）` : (mainMiss ? `主首帧图缺失（请先补选）` : `未选择首帧图`);
    if (ownValid) return `仅用本段首帧图（1 张）`;
    if (ownMiss) return `⚠️ 本段首帧图缺失（点击缺失槽位补选）`;
    return `❗ 未选本段图，将仍使用主首帧图`;
  }
  if (segUsesMain(i)) {
    const total = resolveSegPhotos(i).length;
    if (!ownValid) return `沿用全部主图（${mainValid} 张${mainMiss ? ` · ${mainMiss} 缺失` : ""}）`;
    return `全部主图 ${mainValid} + 本段 ${ownValid} → 共 ${total} 张` + (mainValid + ownValid > total ? `（重复或超出 ${maxPhotos()} 张已去除）` : "");
  }
  if (ownMiss) return `本段参考图：${ownValid} 张有效 · ${ownMiss} 缺失占位（点缺失槽位补选或用「一键使用主参考图」）`;
  return ownValid ? `本段独立参考图（${ownValid} 张）` : `❗ 未选本段图，将仍使用主参考图；请点「选择参考图」`;
}
function setSegUseMain(i, v){
  state.segUseMain[i] = !!v;
  renderChainPrompts();
  if (state.segPick && state.segPick.seg === i) renderSegPhotoPool();
}
function openSegPhotoModal(seg){
  state.segPick = { seg };
  state.segCatFilter = "";
  if (!state.segmentPhotos[seg]) state.segmentPhotos[seg] = [];
  $("#segPhotoTitle").textContent = `第 ${seg} 段参考图`;
  renderSegPhotoPool();
  $("#segPhotoModal").classList.add("open");
}
function closeSegPhotoModal(){
  $("#segPhotoModal").classList.remove("open");
  state.segPick = null;
  renderChainPrompts();
}
function renderSegPhotoPool(){
  if (!state.segPick) return;
  const seg = state.segPick.seg;
  const list = state.segmentPhotos[seg] || [];
  const resolved = resolveSegPhotos(seg);
  const useMain = segUsesMain(seg);
  const missSlots = [];
  list.forEach((p, idx) => { if (isMissingPhoto(p)) missSlots.push(idx + 1); });
  const validCnt = list.filter(isValidPhoto).length;
  $("#segPhotoCount").textContent = `本段已选 ${validCnt}/${maxPhotos()} 张`
    + (missSlots.length ? `（位置 ${missSlots.join("、")} 缺失，点击下方图片按顺序自动补入）` : "")
    + " · " + segPhotoSummary(seg);
  const um = $("#segUseMain");
  if (um) um.checked = useMain;
  const bar = $("#segCatBar");
  const sf = state.segCatFilter || "";
  if (bar) {
    const cats = sortedCategories();
    const mk = (val, label, pin) => `<button type="button" class="cat-chip ${sf === val ? "on" : ""} ${pin ? "pinned" : ""}" data-cat="${escapeHtml(val)}">${pin ? '<span class="star">★</span>' : ""}${escapeHtml(label)}</button>`;
    bar.innerHTML = mk("", "全部", false) + mk("__none__", "未分类", false) + cats.map(c => mk(c, c, isPinnedCategory(c))).join("");
    bar.querySelectorAll(".cat-chip").forEach(b => b.onclick = () => { state.segCatFilter = b.dataset.cat; renderSegPhotoPool(); });
  }
  const box = $("#segPhotoPool");
  if (!state.uploads.length) {
    box.innerHTML = '<div class="hintline">没有已上传的图片，请先上传参考图或从姿态库导入</div>';
    return;
  }
  const filtered = state.uploads.filter(u => catFilterMatch(u, sf));
  if (!filtered.length) {
    box.innerHTML = '<div class="hintline">该分类下暂无图片</div>';
    return;
  }
  box.innerHTML = filtered.slice(0, 120).map(u => {
    const ownIdx = list.findIndex(p => isValidPhoto(p) && p.path === u.path);
    const mainIdx = state.photos.findIndex(p => isValidPhoto(p) && p.path === u.path);
    const realIdx = resolved.findIndex(p => isValidPhoto(p) && p.path === u.path);
    const numBadge = ownIdx >= 0
      ? (realIdx >= 0 ? `<span class="num">${realIdx + 1}</span>` : `<span class="num" style="background:var(--err)" title="超出上限不会生效">超</span>`)
      : "";
    const mainTag = (useMain && mainIdx >= 0) ? `<span class="mtag">主${mainIdx + 1}</span>` : "";
    return `<div class="q-photo ${ownIdx >= 0 ? "on" : ""}" data-path="${escapeHtml(u.path)}" title="${escapeHtml(u.name)}"><img src="${imgSrc(u)}" loading="lazy">${numBadge}${mainTag}${voiceBadgeHtml(u.name, true)}<button type="button" class="pv-btn" data-pv-kind="seg" data-pv-path="${escapeHtml(u.path)}" title="预览大图">⤢</button></div>`;
  }).join("");
  box.querySelectorAll(".q-photo").forEach(el => el.onclick = () => {
    const path = el.dataset.path;
    const u = state.uploads.find(x => x.path === path);
    if (!u) return;
    const arr = state.segmentPhotos[seg] || (state.segmentPhotos[seg] = []);
    const idx = arr.findIndex(p => isValidPhoto(p) && p.path === path);
    if (idx >= 0) {
      arr.splice(idx, 1);
    } else if (state.mode !== "ref") {
      state.segmentPhotos[seg] = [{ path: u.path, url: u.url, name: u.name }];
      state.segUseMain[seg] = false;
    } else {
      const firstMiss = arr.findIndex(isMissingPhoto);
      if (firstMiss >= 0) {
        if (typeof state.segUseMain[seg] !== "boolean") state.segUseMain[seg] = segUsesMain(seg);
        arr[firstMiss] = { path: u.path, url: u.url, name: u.name };
      } else if (arr.length >= maxPhotos()) {
        uiToast(`最多选择 ${maxPhotos()} 张参考照片`, "warn");
        return;
      } else {
        if (typeof state.segUseMain[seg] !== "boolean") state.segUseMain[seg] = segUsesMain(seg);
        arr.push({ path: u.path, url: u.url, name: u.name });
      }
    }
    renderSegPhotoPool();
    renderChainPrompts();
  });
}
