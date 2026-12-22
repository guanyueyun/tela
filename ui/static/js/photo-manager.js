/* Tela Studio · 参考图批量管理与分类管理 */
/* ---------- 参考图片批量管理 ---------- */
async function refreshUploads(){
  try { applyUploadsPayload(await (await fetch("/api/uploads")).json()); } catch(e){}
  renderPhotoGrid();
  if ($("#photoModal").classList.contains("open")) renderMgrGrid();
}

function openPhotoModal(){
  state.mgrSelected.clear();
  state.mgrKeyword = "";
  state.mgrCatFilter = "";
  $("#mgrSearch").value = "";
  $("#mgrStatus").textContent = "";
  if (typeof setModalFullscreen === "function") setModalFullscreen("photoModal", "btnPhotoFullscreen", false);
  renderMgrGrid();
  $("#photoModal").classList.add("open");
}
function closePhotoModal(){
  $("#photoModal").classList.remove("open");
  if (typeof setModalFullscreen === "function") setModalFullscreen("photoModal", "btnPhotoFullscreen", false);
}

function mgrFiltered(){
  const kw = state.mgrKeyword.trim().toLowerCase();
  return state.uploads.filter(u => (!kw || u.name.toLowerCase().includes(kw)) && catFilterMatch(u, state.mgrCatFilter));
}

function renderMgrQuickCats(){
  const box = $("#mgrQuickCats");
  if (!box) return;
  const n = state.mgrSelected.size;
  const pinned = (state.pinnedCategories || []).filter(c => (state.uploadCategories || []).includes(c));
  if (!n || !pinned.length) { box.classList.remove("show"); box.innerHTML = ""; return; }
  box.classList.add("show");
  box.innerHTML = `<span>★ 一键归入常用分类（已选 ${n} 张）：</span>`
    + pinned.map(c => `<button type="button" class="qtag" data-qcat="${escapeHtml(c)}">＋ ${escapeHtml(c)}</button>`).join("");
  box.querySelectorAll("[data-qcat]").forEach(btn => btn.onclick = () => mgrQuickAssignCat(btn.dataset.qcat));
}

async function mgrQuickAssignCat(cat){
  const names = Array.from(state.mgrSelected);
  if (!names.length || !cat) return;
  const res = await fetch("/api/uploads/categories/assign", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({ names, add: [cat], remove: [] })
  });
  const data = await res.json();
  if (data.error) { uiToast(data.error, "error"); return; }
  applyUploadsPayload(data);
  refreshPhotoUI();
  $("#mgrStatus").textContent = `已将 ${names.length} 张图片归入「${cat}」`;
}

function updateMgrToolbar(list){
  list = list || mgrFiltered();
  const n = state.mgrSelected.size;
  $("#btnMgrDelete").disabled = n === 0;
  $("#btnMgrDelete").textContent = n ? `删除所选 (${n})` : "删除所选";
  const sc = $("#btnMgrSetCat");
  if (sc) { sc.disabled = n === 0; sc.textContent = n ? `设置分类 (${n})` : "设置分类"; }
  $("#mgrSelectAll").checked = list.length > 0 && list.every(u => state.mgrSelected.has(u.name));
  $("#mgrCount").textContent = `共 ${state.uploads.length} 张` + (state.mgrKeyword || state.mgrCatFilter ? ` · 匹配 ${list.length} 张` : "") + (n ? ` · 已选 ${n} 张` : "");
  renderMgrQuickCats();
}

function renderMgrCatBar(){
  const bar = $("#mgrCatBar");
  if (!bar) return;
  sanitizeCatFilters();
  const cats = sortedCategories();
  const cnt = c => state.uploads.filter(u => uploadCatsOf(u).includes(c)).length;
  const noneCnt = state.uploads.filter(u => !uploadCatsOf(u).length).length;
  let html = `<button type="button" class="cat-chip ${state.mgrCatFilter === "" ? "on" : ""}" data-cat="">全部 ${state.uploads.length}</button>`;
  html += `<button type="button" class="cat-chip ${state.mgrCatFilter === "__none__" ? "on" : ""}" data-cat="__none__">未分类 ${noneCnt}</button>`;
  html += cats.map(c => {
    const pin = isPinnedCategory(c);
    return `<span class="cat-chip-wrap">
      <button type="button" class="cat-chip ${state.mgrCatFilter === c ? "on" : ""} ${pin ? "pinned" : ""}" data-cat="${escapeHtml(c)}">${escapeHtml(c)} ${cnt(c)}</button>
      <button type="button" class="cat-ico pin ${pin ? "on" : ""}" data-pincat="${escapeHtml(c)}" title="${pin ? "取消常用分类" : "设为常用分类"}">${pin ? "★" : "☆"}</button>
      <button type="button" class="cat-ico" data-rename="${escapeHtml(c)}" title="重命名分类">✎</button>
      <button type="button" class="cat-ico danger" data-delcat="${escapeHtml(c)}" title="删除分类">✕</button>
    </span>`;
  }).join("");
  html += `<button type="button" class="cat-new" id="btnMgrNewCat" title="新建分类">＋ 新建分类</button>`;
  bar.innerHTML = html;
  bar.querySelectorAll("button[data-cat]").forEach(b => b.onclick = () => {
    state.mgrCatFilter = b.dataset.cat;
    renderMgrGrid();
  });
  bar.querySelectorAll("[data-pincat]").forEach(b => b.onclick = (e) => { e.stopPropagation(); togglePinCategory(b.dataset.pincat); });
  bar.querySelectorAll("[data-rename]").forEach(b => b.onclick = (e) => { e.stopPropagation(); renameCategory(b.dataset.rename); });
  bar.querySelectorAll("[data-delcat]").forEach(b => b.onclick = (e) => { e.stopPropagation(); deleteCategory(b.dataset.delcat); });
  const nb = bar.querySelector("#btnMgrNewCat");
  if (nb) nb.onclick = () => createCategory();
}

async function uploadFilesToCategory(files, cat, onProgress){
  const arr = Array.from(files || []).filter(f => f && f.type.startsWith("image/"));
  if (!arr.length) return 0;
  const savedNames = [];
  for (let i = 0; i < arr.length; i++) {
    if (onProgress) onProgress(i + 1, arr.length);
    try {
      const res = await fetch("/api/upload?name=" + encodeURIComponent(arr[i].name), { method:"POST", body: arr[i] });
      const data = await res.json();
      if (data.name) savedNames.push(data.name);
    } catch(e){}
  }
  if (savedNames.length && cat && cat !== "__none__") {
    try {
      const ares = await fetch("/api/uploads/categories/assign", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({ names: savedNames, add: [cat], remove: [] })
      });
      const adata = await ares.json();
      if (!adata.error) { applyUploadsPayload(adata); refreshPhotoUI(); return savedNames.length; }
    } catch(e){}
  }
  applyUploadsPayload(await (await fetch("/api/uploads")).json());
  refreshPhotoUI();
  return savedNames.length;
}

async function setUploadPoseFlag(name, poseOn){
  if (!name) return false;
  try {
    const res = await fetch("/api/uploads/pose", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ names: [name], pose: !!poseOn }),
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return false; }
    applyUploadsPayload(data);
    refreshPhotoUI();
    afterPhotosChanged();
    uiToast(poseOn
      ? `已将「${shortName(name)}」设为姿势参考图（生成提示词时会按姿势与机位参考处理）`
      : `已取消「${shortName(name)}」的姿势参考图标记`, "ok");
    return true;
  } catch(e) {
    uiToast("设置姿势标记失败：" + e, "error");
    return false;
  }
}

function renderMgrGrid(){
  renderMgrCatBar();
  const isCustomCat = !!(state.mgrCatFilter && state.mgrCatFilter !== "__none__");
  const addBtn = $("#btnMgrAddToCat");
  if (addBtn) {
    addBtn.style.display = isCustomCat ? "" : "none";
    if (isCustomCat) addBtn.textContent = `＋ 添图到「${state.mgrCatFilter}」`;
  }
  const md = $("#mgrDrop");
  if (md) md.textContent = isCustomCat ? `点击或拖拽多张图片到这里，批量上传并自动归入「${state.mgrCatFilter}」` : "也可以把多张图片拖到这里批量上传";
  const list = mgrFiltered();
  const box = $("#mgrGrid");
  if (!list.length) {
    box.innerHTML = `<div class="mgr-empty" style="grid-column:1/-1">${state.uploads.length ? "没有匹配的图片" : "还没有上传过图片，点击上方「批量上传图片」或拖拽图片到这里"}</div>`;
  } else {
    box.innerHTML = list.map(u => {
      const cats = uploadCatsOf(u);
      const voice = voiceBound(u.name);
      const autoPose = typeof isAutoPosePhotoName === "function" && isAutoPosePhotoName(u.name);
      const isPose = autoPose || u.pose === true;
      const voiceTitle = voice
        ? ("已绑定音色：" + voice.title + (isPose ? "（姿势图不引用音色）" : (state.mode === "i2v" ? "（首帧图模式不引用）" : "")))
        : "未绑定音色，点击下方「音色」选择";
      return `<div class="mgr-item ${state.mgrSelected.has(u.name) ? "sel" : ""} ${isSelected(u.path) ? "cur" : ""}" data-name="${escapeHtml(u.name)}">
        <input type="checkbox" class="chk" ${state.mgrSelected.has(u.name) ? "checked" : ""} data-chk="${escapeHtml(u.name)}">
        <button type="button" class="pv-btn" data-pv-kind="mgr" data-pv-path="${escapeHtml(u.path)}" title="预览大图">⤢</button>
        <img src="${imgSrc(u)}" loading="lazy" data-pick="${escapeHtml(u.path)}" data-url="${u.url}" data-pname="${escapeHtml(u.name)}" title="点击加入/移出参考图">
        <div class="info">
          <div class="nm" title="${escapeHtml(u.name)}">${escapeHtml(u.name)}</div>
          <div>${u.mtime} · ${u.size_kb} KB</div>
          <div class="mgr-cats">${cats.length ? cats.map(c => `<span class="cat-tag">${escapeHtml(c)}</span>`).join("") : `<span class="cat-tag none">未分类</span>`}${(isPose && !cats.includes("姿势")) ? '<span class="cat-tag pose-tag" title="姿势参考图：仅参考姿势与机位">姿势图</span>' : ""}</div>
          <div class="mgr-voice ${voice ? "on" : ""}" title="${escapeHtml(voiceTitle)}">♪ ${voice ? escapeHtml(voice.title) : "未绑定音色"}${(voice && isPose) ? "（姿势图不引用）" : ""}</div>
        </div>
        <div class="mgr-acts">
          <button type="button" class="${voice ? "voice-on" : ""}" data-voice-bind="${escapeHtml(u.name)}" title="${voice ? "已绑定：" + escapeHtml(voice.title) + "（点击更换）" : "绑定音色"}">音色</button>
          ${autoPose
            ? `<button type="button" class="pose-on" disabled title="已按文件名或「姿势」分类识别为姿势参考图">✓ 姿势</button>`
            : `<button type="button" class="${isPose ? "pose-on" : ""}" data-act="pose" title="${isPose ? "已手动设为姿势参考图（点击取消）" : "设为姿势参考图：AI 生成提示词时仅参考姿势与机位，不作为人物外观或音色参考"}">${isPose ? "✓ 姿势" : "姿势"}</button>`}
          <button type="button" data-act="cat" title="设置分类">分类</button>
          <button type="button" data-act="replace" title="用新图片替换此文件（文件名不变）">替换</button>
          <button type="button" data-act="del" class="danger" title="删除此图片">删除</button>
        </div>
      </div>`;
    }).join("");
  }
  box.querySelectorAll(".chk").forEach(chk => {
    chk.onchange = () => {
      const n = chk.dataset.chk;
      if (chk.checked) state.mgrSelected.add(n); else state.mgrSelected.delete(n);
      chk.closest(".mgr-item").classList.toggle("sel", chk.checked);
      updateMgrToolbar(list);
    };
  });
  box.querySelectorAll("img[data-pick]").forEach(img => {
    img.onclick = () => togglePhoto(img.dataset.pick, img.dataset.url, img.dataset.pname);
  });
  box.querySelectorAll(".mgr-acts button").forEach(btn => btn.onclick = (e) => {
    e.stopPropagation();
    const item = btn.closest(".mgr-item");
    const name = item ? item.dataset.name : "";
    if (!name) return;
    const act = btn.dataset.act;
    if (act === "cat") return openCatModal([name]);
    if (act === "pose") {
      const u = state.uploads.find(x => x.name === name);
      return setUploadPoseFlag(name, !(u && u.pose === true));
    }
    if (act === "replace") {
      state.mgrReplaceName = name;
      const inp = $("#mgrReplaceFile");
      inp.value = "";
      inp.click();
      return;
    }
    if (act === "del") return mgrDeleteNames([name]);
  });
  updateMgrToolbar(list);
}

async function mgrUploadFiles(files){
  const arr = Array.from(files || []).filter(f => f && f.type.startsWith("image/"));
  if (!arr.length) { $("#mgrStatus").textContent = "没有可上传的图片"; return; }
  const targetCat = (state.mgrCatFilter && state.mgrCatFilter !== "__none__") ? state.mgrCatFilter : "";
  if (targetCat) {
    const added = await uploadFilesToCategory(arr, targetCat, (i, n) => { $("#mgrStatus").textContent = `上传到「${targetCat}」 ${i}/${n}…`; });
    $("#mgrStatus").textContent = `已上传 ${added} 张并归入「${targetCat}」`;
    return;
  }
  const added = await uploadFiles(arr, (i, n) => { $("#mgrStatus").textContent = `上传中 ${i}/${n}…`; }, { fromMgr: true });
  $("#mgrStatus").textContent = `已上传 ${added} 张`;
}

async function mgrDeleteNames(names){
  names = (names || []).filter(Boolean);
  if (!names.length) return;
  if (!(await confirmDeleteImages(names))) return;
  const res = await fetch("/api/uploads/delete", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({ names }) });
  const data = await res.json();
  if (data.error) { uiToast(data.error, "error"); $("#mgrStatus").textContent = data.error; return; }
  const deleted = data.deleted || [];
  removeDeletedUploads(deleted);
  names.forEach(n => state.mgrSelected.delete(n));
  applyUploadsPayload(data);
  afterPhotosChanged();
  if ($("#photoModal").classList.contains("open")) renderMgrGrid();
  $("#mgrStatus").textContent = `已删除 ${deleted.length} 张`;
}

async function mgrDeleteSelected(){
  if (!state.mgrSelected.size) return;
  await mgrDeleteNames(Array.from(state.mgrSelected));
}

async function mgrReplaceByFile(file){
  const name = state.mgrReplaceName;
  if (!file || !name) return;
  $("#mgrStatus").textContent = `正在替换 ${name}…`;
  try {
    const res = await fetch("/api/uploads/replace?name=" + encodeURIComponent(name), { method:"POST", body: file });
    const data = await res.json();
    if (data.error) { $("#mgrStatus").textContent = data.error; uiToast(data.error, "error"); return; }
    state.uploadVer = (state.uploadVer || 0) + 1;
    applyUploadsPayload(data);
    afterPhotosChanged();
    if ($("#photoModal").classList.contains("open")) renderMgrGrid();
    renderChainPrompts();
    $("#mgrStatus").textContent = `已替换 ${name}`;
  } catch(e) {
    $("#mgrStatus").textContent = "替换失败：" + e;
  }
}

/* ---------- 参考图分类：新建 / 重命名 / 删除 / 常用 / 赋值 ---------- */
async function saveCategories(cats, rename, pinned){
  const body = { categories: cats };
  if (rename) body.rename = rename;
  if (Array.isArray(pinned)) body.pinned = pinned;
  else if (Array.isArray(state.pinnedCategories)) body.pinned = state.pinnedCategories.slice();
  const res = await fetch("/api/uploads/categories", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body) });
  const data = await res.json();
  if (data.error) { uiToast(data.error, "error"); return false; }
  // 若旧服务尚未重启而不返回 pinned，则本地先行同步，保证立即生效
  if (!Array.isArray(data.pinned)) {
    let nextP = Array.isArray(pinned) ? pinned.slice() : (state.pinnedCategories || []).slice();
    if (rename && rename.from && rename.to) nextP = nextP.map(x => x === rename.from ? rename.to : x);
    data.pinned = nextP.filter(x => (data.categories || cats).includes(x));
  }
  applyUploadsPayload(data);
  refreshPhotoUI();
  return true;
}
async function togglePinCategory(name){
  if (!name || !(state.uploadCategories || []).includes(name)) return;
  const cur = (state.pinnedCategories || []).slice();
  const idx = cur.indexOf(name);
  if (idx >= 0) cur.splice(idx, 1); else cur.push(name);
  await saveCategories(state.uploadCategories.slice(), null, cur);
}

function updateCatEditCounter(){
  const inp = $("#catEditInput");
  const c = $("#catEditCounter");
  if (inp && c) c.textContent = `${inp.value.length} / 20`;
}
function renderCatEditPresets(){
  const wrap = $("#catEditPresetsWrap");
  const box = $("#catEditPresets");
  if (!wrap || !box) return;
  const st = state.catEditState;
  if (!st || st.mode !== "create") { wrap.style.display = "none"; return; }
  wrap.style.display = "block";
  const existing = new Set(state.uploadCategories || []);
  box.innerHTML = PRESET_CATS.map(p => {
    const ex = existing.has(p);
    return `<button type="button" class="preset-chip ${ex ? "exists" : ""}" data-preset="${escapeHtml(p)}" ${ex ? "disabled" : ""}>${ex ? "✓ " : "＋ "}${escapeHtml(p)}</button>`;
  }).join("");
  box.querySelectorAll(".preset-chip:not(.exists)").forEach(btn => btn.onclick = () => {
    const inp = $("#catEditInput");
    inp.value = btn.dataset.preset;
    $("#catEditErr").textContent = "";
    updateCatEditCounter();
    inp.focus();
  });
}
function openCatEditModal(mode, oldName){
  state.catEditState = { mode, oldName: oldName || "" };
  const isRename = mode === "rename";
  $("#catEditTitle").textContent = isRename ? `编辑分类 · ${oldName}` : "新建参考图分类";
  const inp = $("#catEditInput");
  inp.value = isRename ? oldName : "";
  $("#catEditErr").textContent = "";
  updateCatEditCounter();
  $("#catEditPin").checked = isRename ? isPinnedCategory(oldName) : ((state.pinnedCategories || []).length < 6);
  const delBtn = $("#btnCatEditDelete");
  if (delBtn) delBtn.style.display = isRename ? "inline-flex" : "none";
  const addImgBtn = $("#btnCatEditAddImg");
  if (addImgBtn) addImgBtn.style.display = isRename ? "inline-flex" : "none";
  $("#btnCatEditSave").textContent = isRename ? "保存修改" : "立即创建";
  renderCatEditPresets();
  $("#catEditModal").classList.add("open");
  setTimeout(() => { inp.focus(); if (isRename) inp.select(); }, 30);
}
function closeCatEditModal(){
  $("#catEditModal").classList.remove("open");
  state.catEditState = null;
}
async function submitCatEditModal(){
  const st = state.catEditState;
  if (!st) return;
  const inp = $("#catEditInput");
  const errEl = $("#catEditErr");
  const name = (inp.value || "").trim().slice(0, 20);
  if (!name) { errEl.textContent = "请输入分类名称"; inp.focus(); return; }
  const cats = state.uploadCategories || [];
  const wantPin = !!$("#catEditPin").checked;
  if (st.mode === "create") {
    if (cats.includes(name)) { errEl.textContent = `分类「${name}」已存在，请换一个名称`; inp.focus(); return; }
    const nextPinned = (state.pinnedCategories || []).slice();
    if (wantPin && !nextPinned.includes(name)) nextPinned.push(name);
    const ok = await saveCategories([...cats, name], null, nextPinned);
    if (ok) closeCatEditModal();
    return;
  }
  const oldName = st.oldName;
  if (name !== oldName && cats.includes(name)) { errEl.textContent = `分类「${name}」已存在，请换一个名称`; inp.focus(); return; }
  let nextPinned = (state.pinnedCategories || []).map(c => c === oldName ? name : c);
  if (wantPin && !nextPinned.includes(name)) nextPinned.push(name);
  if (!wantPin) nextPinned = nextPinned.filter(c => c !== name);
  const nextCats = cats.map(c => c === oldName ? name : c);
  const ok = await saveCategories(nextCats, name !== oldName ? { from: oldName, to: name } : null, nextPinned);
  if (!ok) return;
  if (name !== oldName) {
    if (state.photoCatFilter === oldName) state.photoCatFilter = name;
    if (state.mgrCatFilter === oldName) state.mgrCatFilter = name;
    if (state.replaceCatFilter === oldName) state.replaceCatFilter = name;
    if (state.segCatFilter === oldName) state.segCatFilter = name;
    refreshPhotoUI();
  }
  closeCatEditModal();
}
function createCategory(){ openCatEditModal("create", ""); }
function renameCategory(oldName){ openCatEditModal("rename", oldName); }

/* ---------- 向指定分类添加图片（上传 + 从已有图库多选加入） ---------- */
function openCatAddImgModal(cat){
  if (!cat || cat === "__none__" || !(state.uploadCategories || []).includes(cat)) return;
  const hasUnassigned = state.uploads.some(u => !uploadCatsOf(u).length);
  state.catAddImg = { cat, scope: hasUnassigned ? "unassigned" : "all", keyword: "", selected: new Set() };
  $("#catAddImgTitle").textContent = `向分类「${cat}」添加图片`;
  $("#catAddDrop").textContent = `点击或拖拽本地图片到这里，上传并自动归入「${cat}」（支持多选）`;
  $("#catAddSearch").value = "";
  $("#catAddStatus").textContent = "";
  document.querySelectorAll("#catAddScope .chip").forEach(c => c.classList.toggle("on", c.dataset.scope === state.catAddImg.scope));
  renderCatAddGrid();
  $("#catAddImgModal").classList.add("open");
}
function closeCatAddImgModal(){
  $("#catAddImgModal").classList.remove("open");
  state.catAddImg = null;
}
function catAddCandidates(){
  const st = state.catAddImg;
  if (!st) return [];
  const kw = (st.keyword || "").trim().toLowerCase();
  return state.uploads.filter(u => {
    const cats = uploadCatsOf(u);
    if (cats.includes(st.cat)) return false;
    if (st.scope === "unassigned" && cats.length > 0) return false;
    if (kw && !u.name.toLowerCase().includes(kw)) return false;
    return true;
  });
}
function updateCatAddFooter(list){
  const st = state.catAddImg;
  if (!st) return;
  list = list || catAddCandidates();
  const n = st.selected.size;
  const unCnt = state.uploads.filter(u => !uploadCatsOf(u).length).length;
  const allCnt = state.uploads.filter(u => !uploadCatsOf(u).includes(st.cat)).length;
  document.querySelectorAll("#catAddScope .chip").forEach(c => {
    if (c.dataset.scope === "unassigned") c.textContent = `仅看未分类 (${unCnt})`;
    else c.textContent = `全部未在此分类 (${allCnt})`;
  });
  $("#catAddSelectAll").checked = list.length > 0 && list.every(u => st.selected.has(u.name));
  $("#catAddCount").textContent = n ? `已选 ${n} 张图片准备加入「${st.cat}」` : `勾选图库图片或上方上传新图片加入「${st.cat}」`;
  const btn = $("#btnCatAddImgConfirm");
  btn.disabled = n === 0;
  btn.textContent = n ? `添加到「${st.cat}」 (${n})` : `添加到「${st.cat}」`;
}
function renderCatAddGrid(){
  const st = state.catAddImg;
  const box = $("#catAddGrid");
  if (!st || !box) return;
  // 清理已经加入目标分类或被删除的选中项
  const validSet = new Set(state.uploads.filter(u => !uploadCatsOf(u).includes(st.cat)).map(u => u.name));
  Array.from(st.selected).forEach(n => { if (!validSet.has(n)) st.selected.delete(n); });
  const list = catAddCandidates();
  if (!list.length) {
    box.innerHTML = `<div class="mgr-empty" style="grid-column:1/-1">${st.scope === "unassigned" ? "当前没有未分类的图片，可切换到「全部未在此分类」或点击上方直接上传" : "图库中所有图片都已在当前分类中，可直接点击上方上传新图片"}</div>`;
  } else {
    box.innerHTML = list.map(u => {
      const sel = st.selected.has(u.name);
      const cats = uploadCatsOf(u);
      return `<div class="cat-add-item ${sel ? "sel" : ""}" data-name="${escapeHtml(u.name)}" title="${escapeHtml(u.name)}">
        <span class="ck">✓</span>
        <img src="${imgSrc(u)}" loading="lazy">
        <div class="nm">${escapeHtml(u.name)}</div>
        <div class="tags">${cats.length ? cats.map(c => `<span>${escapeHtml(c)}</span>`).join("") : '<span class="none">未分类</span>'}</div>
      </div>`;
    }).join("");
    box.querySelectorAll(".cat-add-item").forEach(el => el.onclick = () => {
      const n = el.dataset.name;
      if (st.selected.has(n)) st.selected.delete(n); else st.selected.add(n);
      el.classList.toggle("sel", st.selected.has(n));
      updateCatAddFooter(list);
    });
  }
  updateCatAddFooter(list);
}
async function confirmCatAddImg(){
  const st = state.catAddImg;
  if (!st || !st.selected.size) return;
  const names = Array.from(st.selected);
  const res = await fetch("/api/uploads/categories/assign", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({ names, add: [st.cat], remove: [] })
  });
  const data = await res.json();
  if (data.error) { uiToast(data.error, "error"); return; }
  applyUploadsPayload(data);
  st.selected.clear();
  refreshPhotoUI();
  $("#catAddStatus").textContent = `已将 ${names.length} 张图片添加到「${st.cat}」`;
}
async function catAddUploadFiles(files){
  const st = state.catAddImg;
  if (!st) return;
  const arr = Array.from(files || []).filter(f => f && f.type.startsWith("image/"));
  if (!arr.length) { $("#catAddStatus").textContent = "没有可上传的图片"; return; }
  const added = await uploadFilesToCategory(arr, st.cat, (i, n) => { $("#catAddStatus").textContent = `上传中 ${i}/${n}…`; });
  $("#catAddStatus").textContent = `已上传 ${added} 张并自动归入「${st.cat}」`;
}
async function deleteCategory(name){
  const usedCnt = state.uploads.filter(u => uploadCatsOf(u).includes(name)).length;
  const ok = await uiConfirm({
    title: `删除分类「${name}」`,
    desc: `确定删除分类「${name}」吗？`,
    note: usedCnt
      ? `该分类下当前有 ${usedCnt} 张图片，删除后仅移除这些图片的「${name}」标签，不会删除任何图片文件。`
      : "该分类下暂无图片，删除后不可撤销。",
    danger: true,
    okText: "确认删除",
  });
  if (!ok) return false;
  const nextPinned = (state.pinnedCategories || []).filter(c => c !== name);
  const saved = await saveCategories((state.uploadCategories || []).filter(c => c !== name), null, nextPinned);
  if (saved && state.catEditState && state.catEditState.oldName === name) closeCatEditModal();
  return saved;
}

function openCatModal(names){
  names = (names || []).filter(Boolean);
  if (!names.length) return;
  state.catTarget = names;
  const cats = state.uploadCategories || [];
  if (names.length === 1) {
    state.catTriState = null;
    const u = state.uploads.find(x => x.name === names[0]);
    state.catChecked = new Set(uploadCatsOf(u));
  } else {
    const tri = {};
    const counts = {};
    names.forEach(n => {
      const u = state.uploads.find(x => x.name === n);
      uploadCatsOf(u).forEach(c => { counts[c] = (counts[c] || 0) + 1; });
    });
    cats.forEach(c => {
      const k = counts[c] || 0;
      tri[c] = k === 0 ? "none" : (k === names.length ? "all" : "mixed");
    });
    state.catTriState = tri;
    state.catChecked = new Set(cats.filter(c => tri[c] === "all"));
  }
  $("#catModalTitle").textContent = names.length === 1 ? `设置分类 · ${names[0]}` : `批量设置分类 · 已选 ${names.length} 张（虚线表示部分已选，不改则保留原状）`;
  $("#catNewName").value = "";
  renderCatModalList();
  $("#catModal").classList.add("open");
}
function closeCatModal(){
  $("#catModal").classList.remove("open");
  state.catTarget = null;
  state.catChecked = new Set();
  state.catTriState = null;
}
function renderCatModalList(){
  const box = $("#catModalList");
  const ordered = sortedCategories();
  const tri = state.catTriState;
  const mkItem = c => {
    const pin = isPinnedCategory(c);
    const st = tri ? (tri[c] || "none") : (state.catChecked.has(c) ? "all" : "none");
    return `<label class="cat-check ${st === "mixed" ? "mixed" : ""} ${pin ? "pinned" : ""}">
      <input type="checkbox" data-cat="${escapeHtml(c)}" ${st === "all" ? "checked" : ""}>
      <span class="cname" title="${escapeHtml(c)}">${escapeHtml(c)}</span>
      ${st === "mixed" ? '<span class="sub-tag">部分</span>' : ""}
      <button type="button" class="pin-btn ${pin ? "on" : ""}" data-pin="${escapeHtml(c)}" title="${pin ? "取消常用" : "设为常用"}">${pin ? "★" : "☆"}</button>
    </label>`;
  };
  if (!ordered.length) {
    box.innerHTML = '<div class="hintline" style="margin-bottom:12px">还没有分类，请在下方输入名称或点击推荐分类一键添加。</div>';
  } else {
    const pinned = ordered.filter(c => isPinnedCategory(c));
    const others = ordered.filter(c => !isPinnedCategory(c));
    let html = "";
    if (pinned.length) {
      html += `<div class="cat-sec-title"><span class="star">★</span><span>常用分类</span></div><div class="cat-check-list">${pinned.map(mkItem).join("")}</div>`;
    }
    if (others.length) {
      if (pinned.length) html += `<div class="cat-sec-title"><span>其他分类</span></div>`;
      html += `<div class="cat-check-list">${others.map(mkItem).join("")}</div>`;
    }
    box.innerHTML = html;
    box.querySelectorAll("input[data-cat]").forEach(chk => {
      const c = chk.dataset.cat;
      if (tri && tri[c] === "mixed") chk.indeterminate = true;
      chk.onchange = () => {
        if (tri) {
          tri[c] = chk.checked ? "all" : "none";
          const lbl = chk.closest(".cat-check");
          if (lbl) { lbl.classList.remove("mixed"); const st = lbl.querySelector(".sub-tag"); if (st) st.remove(); }
        }
        if (chk.checked) state.catChecked.add(c); else state.catChecked.delete(c);
      };
    });
    box.querySelectorAll(".pin-btn[data-pin]").forEach(btn => {
      btn.onclick = (e) => { e.preventDefault(); e.stopPropagation(); togglePinCategory(btn.dataset.pin); };
    });
  }
  const pbox = $("#catModalPresets");
  if (pbox) {
    const ex = new Set(state.uploadCategories || []);
    const avail = PRESET_CATS.filter(p => !ex.has(p)).slice(0, 8);
    if (!avail.length) { pbox.innerHTML = ""; }
    else {
      pbox.innerHTML = `<span class="hintline" style="align-self:center">快速新建：</span>` + avail.map(p => `<button type="button" class="preset-chip" data-qadd="${escapeHtml(p)}">＋ ${escapeHtml(p)}</button>`).join("");
      pbox.querySelectorAll("[data-qadd]").forEach(b => b.onclick = () => addCatFromModal(b.dataset.qadd));
    }
  }
}
async function addCatFromModal(presetName){
  const inp = $("#catNewName");
  const name = (typeof presetName === "string" ? presetName : (inp.value || "")).trim().slice(0, 20);
  if (!name) return;
  const wantPin = $("#catNewPin") ? !!$("#catNewPin").checked : true;
  if ((state.uploadCategories || []).includes(name)) {
    state.catChecked.add(name);
    if (state.catTriState) state.catTriState[name] = "all";
    inp.value = "";
    renderCatModalList();
    return;
  }
  const nextPinned = (state.pinnedCategories || []).slice();
  if (wantPin && !nextPinned.includes(name)) nextPinned.push(name);
  const ok = await saveCategories([...(state.uploadCategories || []), name], null, nextPinned);
  if (!ok) return;
  state.catChecked.add(name);
  if (state.catTriState) state.catTriState[name] = "all";
  if (typeof presetName !== "string") inp.value = "";
  renderCatModalList();
}
async function saveCatModal(){
  const names = state.catTarget || [];
  if (!names.length) return;
  let body;
  if (state.catTriState && names.length > 1) {
    const add = [], remove = [];
    Object.keys(state.catTriState).forEach(c => {
      if (state.catTriState[c] === "all") add.push(c);
      else if (state.catTriState[c] === "none") remove.push(c);
    });
    body = { names, add, remove };
  } else {
    body = { names, categories: Array.from(state.catChecked) };
  }
  const res = await fetch("/api/uploads/categories/assign", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body) });
  const data = await res.json();
  if (data.error) { uiToast(data.error, "error"); return; }
  applyUploadsPayload(data);
  closeCatModal();
  refreshPhotoUI();
}
