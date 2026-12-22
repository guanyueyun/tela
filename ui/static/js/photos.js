/* Tela Studio · 参考图片选择、上传列表、替换与图片网格 */
/* ---------- 参考图片管理（支持多人物照片） ---------- */
function maxPhotos(){ return state.mode === "ref" ? 8 : 1; }
function photoIndex(path){ return state.photos.findIndex(p => isValidPhoto(p) && p.path === path); }
function isSelected(path){ return photoIndex(path) >= 0; }

function applyPhotoVisibility(){
  document.body.classList.toggle("photos-hidden", !!state.photosHidden);
  const btn = $("#btnPhotoHide");
  if (btn) btn.textContent = state.photosHidden ? "显示图片" : "隐藏图片";
}

function updatePhotoMapping(){
  const box = $("#photoMapping");
  if (!state.photos.length) { box.innerHTML = ""; return; }
  if (state.mode === "ref") {
    box.innerHTML = "已选参考图对应关系：" + state.photos.map((p, i) => isMissingPhoto(p)
      ? `<b>&lt;Picture ${i + 1}&gt;</b> = <span style="color:var(--warn)">缺失（${escapeHtml(p.ref || p.name)}，点击上方槽位补选）</span>`
      : `<b>&lt;Picture ${i + 1}&gt; / &lt;Subject ${i + 1}&gt;</b> = ${escapeHtml(p.name)}`).join("　")
      + (state.photos.filter(isValidPhoto).length >= 2 ? '　<span style="color:var(--accent)">多人提示词可用模板「双人合唱（多人物参考）」</span>' : "");
  } else {
    const p0 = state.photos[0];
    box.innerHTML = isMissingPhoto(p0)
      ? `<span style="color:var(--warn)">当前图片缺失（${escapeHtml(p0.ref || p0.name)}），请点击上方槽位补选</span>`
      : ("当前图片：" + escapeHtml(p0.name));
  }
}

/* ---------- 上传列表 / 自定义分类与常用分类工具 ---------- */
function syncPinnedCategories(serverPinned){
  const cats = state.uploadCategories || [];
  let src = null;
  if (Array.isArray(serverPinned)) {
    src = serverPinned;
  } else if (state.pinnedCategories && state.pinnedCategories._loaded) {
    src = state.pinnedCategories;
  } else {
    const local = loadLocalPinned();
    src = local !== null ? local : ["人物", "姿势", "场景"];
  }
  const clean = [];
  src.forEach(c => {
    if (cats.includes(c) && !clean.includes(c)) clean.push(c);
  });
  clean._loaded = true;
  state.pinnedCategories = clean;
  saveLocalPinned(clean);
}
function isPinnedCategory(c){ return (state.pinnedCategories || []).includes(c); }
function sortedCategories(){
  const cats = state.uploadCategories || [];
  const pinned = (state.pinnedCategories || []).filter(c => cats.includes(c));
  const rest = cats.filter(c => !pinned.includes(c));
  return pinned.concat(rest);
}
function applyUploadsPayload(data){
  if (data && Array.isArray(data.uploads)) state.uploads = data.uploads;
  if (data && Array.isArray(data.categories)) state.uploadCategories = data.categories;
  if (data && Array.isArray(data.upload_categories)) state.uploadCategories = data.upload_categories;
  const sp = data ? (Array.isArray(data.pinned) ? data.pinned : (Array.isArray(data.upload_pinned) ? data.upload_pinned : null)) : null;
  syncPinnedCategories(sp);
  sanitizeCatFilters();
}
function uploadCatsOf(u){ return (u && Array.isArray(u.cats)) ? u.cats : []; }
function catFilterMatch(u, filter){
  if (!filter) return true;
  const cats = uploadCatsOf(u);
  if (filter === "__none__") return !cats.length;
  return cats.includes(filter);
}
function sanitizeCatFilters(){
  const cats = state.uploadCategories || [];
  if (state.photoCatFilter && state.photoCatFilter !== "__none__" && !cats.includes(state.photoCatFilter)) state.photoCatFilter = "";
  if (state.mgrCatFilter && state.mgrCatFilter !== "__none__" && !cats.includes(state.mgrCatFilter)) state.mgrCatFilter = "";
  if (state.replaceCatFilter && state.replaceCatFilter !== "__none__" && !cats.includes(state.replaceCatFilter)) state.replaceCatFilter = "";
  if (state.segCatFilter && state.segCatFilter !== "__none__" && !cats.includes(state.segCatFilter)) state.segCatFilter = "";
}
function imgSrc(u){
  if (!u || !u.url) return "";
  const up = u.mtime_ms ? u : (state.uploads.find(x => x.path === u.path || x.url === u.url) || u);
  const t = encodeURIComponent((up && (up.mtime_ms || up.mtime)) || "");
  return `${u.url}?t=${t}&v=${state.uploadVer || 0}`;
}
function removeDeletedUploads(names){
  const set = new Set(names || []);
  if (!set.size) return;
  const paths = new Set(state.uploads.filter(u => set.has(u.name)).map(u => u.path));
  state.photos = state.photos.filter(p => isMissingPhoto(p) || (!set.has(p.name) && !paths.has(p.path)));
  Object.keys(state.segmentPhotos).forEach(seg => {
    state.segmentPhotos[seg] = (state.segmentPhotos[seg] || []).filter(p => isMissingPhoto(p) || (!set.has(p.name) && !paths.has(p.path)));
  });
  const rtList = replaceTargetList();
  if (state.replaceTarget && (!rtList || state.replaceTarget.index >= rtList.length)) closeReplaceModal();
  if ($("#segPhotoModal").classList.contains("open")) renderSegPhotoPool();
  if ($("#segApplyMainModal") && $("#segApplyMainModal").classList.contains("open")) closeSegApplyMainModal();
  if ($("#replaceModal").classList.contains("open")) renderReplaceGrid();
}
function refreshPhotoUI(){
  renderPhotoGrid();
  if ($("#photoModal").classList.contains("open")) renderMgrGrid();
  if ($("#replaceModal").classList.contains("open")) renderReplaceGrid();
  if ($("#segApplyMainModal") && $("#segApplyMainModal").classList.contains("open")) renderSegApplyMainModal();
  if ($("#segPhotoModal").classList.contains("open")) renderSegPhotoPool();
  if ($("#catModal").classList.contains("open")) renderCatModalList();
  if ($("#catAddImgModal").classList.contains("open")) renderCatAddGrid();
  if ($("#photoPreviewModal") && $("#photoPreviewModal").classList.contains("open") && typeof renderPhotoPreviewInfo === "function") renderPhotoPreviewInfo();
}

function renderSelected(){
  const drop = $("#drop");
  const n = state.photos.length;
  const validN = state.photos.filter(isValidPhoto).length;
  const missN = n - validN;
  $("#photoName").textContent = n
    ? (state.mode === "ref"
      ? `已选 ${validN} 张` + (missN ? ` · ${missN} 缺失` : "")
      : (missN ? "首帧缺失（待补选）" : "已选 1 张"))
    : "";
  const cap = maxPhotos();
  if (state.mode === "t2v") {
    drop.innerHTML = `<div class="hint" id="dropHint">文生视频模式无需参考图<br><b>直接填写下方提示词即可开始生成</b></div>`;
  } else if (!n) {
    const hintTitle = state.mode === "ref" ? "点击或拖拽上传照片（可多选）" : "点击或拖拽上传首帧图片";
    const hintSub = state.mode === "ref" ? `支持 JPG / PNG / WEBP · 最多 ${cap} 张` : "支持 JPG / PNG / WEBP · 仅 1 张";
    drop.innerHTML = `<div class="hint" id="dropHint">${hintTitle}<br><b>${hintSub}</b></div>`;
  } else {
    drop.innerHTML = `<div class="drop-list">` + state.photos.map((p, i) => {
      const moveBtns = n > 1 ? `<button type="button" data-act="mv" data-d="-1" data-i="${i}" title="前移" ${i === 0 ? "disabled" : ""}>‹</button><button type="button" data-act="mv" data-d="1" data-i="${i}" title="后移" ${i === n - 1 ? "disabled" : ""}>›</button>` : "";
      const pvBtn = isMissingPhoto(p) ? "" : `<button type="button" data-pv-kind="main" data-pv-path="${escapeHtml(p.path)}" title="预览大图">⤢</button>`;
      const mvHtml = `<div class="mv">${moveBtns}${pvBtn}</div>`;
      if (isMissingPhoto(p)) {
        const ref = p.ref || p.name || "缺失图片";
        return `<div class="drop-thumb missing" title="缺失参考图：${escapeHtml(ref)}（保留位置 <Picture ${i + 1}>，点击补选图片）" data-short="${escapeHtml(shortName(ref))}">
          <span class="num miss">${i + 1}</span>
          ${mvHtml}
          <div class="miss-ico">缺失</div>
          <div class="miss-nm">${escapeHtml(shortName(ref))}</div>
          <div class="acts">
            <button type="button" data-act="replace" data-i="${i}" title="选择图片填入该位置">补选</button>
            <button type="button" class="danger" data-act="rm" data-i="${i}" title="移除该缺失占位">删除</button>
          </div>
        </div>`;
      }
      return `<div class="drop-thumb" title="${escapeHtml(p.name)}（点击替换该位置）" data-short="${escapeHtml(shortName(p.name))}">
        <img src="${imgSrc(p)}">
        <span class="num">${i + 1}</span>
        ${voiceMarkHtml(p.name)}
        ${mvHtml}
        <div class="acts">
          ${voiceActHtml(p.name, "音色")}
          <button type="button" data-act="replace" data-i="${i}" title="替换为其他图片">替换</button>
          <button type="button" class="danger" data-act="rm" data-i="${i}" title="移除这张参考图">删除</button>
        </div>
      </div>`;
    }).join("") + (n < cap ? `<div class="drop-add" id="dropAdd" title="添加照片">＋</div>` : "") + `</div>`;
    drop.querySelectorAll("[data-act='rm']").forEach(btn => {
      btn.onclick = (e) => { e.stopPropagation(); state.photos.splice(parseInt(btn.dataset.i, 10), 1); afterPhotosChanged(); };
    });
    drop.querySelectorAll("[data-act='replace']").forEach(btn => {
      btn.onclick = (e) => { e.stopPropagation(); openReplaceModal(parseInt(btn.dataset.i, 10)); };
    });
    drop.querySelectorAll("[data-act='mv']").forEach(btn => {
      btn.onclick = (e) => {
        e.stopPropagation();
        const i = parseInt(btn.dataset.i, 10), j = i + parseInt(btn.dataset.d, 10);
        if (j < 0 || j >= state.photos.length) return;
        [state.photos[i], state.photos[j]] = [state.photos[j], state.photos[i]];
        afterPhotosChanged();
      };
    });
    drop.querySelectorAll(".drop-thumb").forEach((el, i) => el.addEventListener("click", e => { e.stopPropagation(); if (!e.target.closest("button")) openReplaceModal(i); }));
  }
  updatePhotoMapping();
}

function afterPhotosChanged(){
  renderSelected();
  renderPhotoGrid();
  if (currentChainSegs() > 1) renderChainPrompts();
  if ($("#photoModal").classList.contains("open")) renderMgrGrid();
  if ($("#replaceModal").classList.contains("open")) renderReplaceGrid();
  if ($("#segApplyMainModal") && $("#segApplyMainModal").classList.contains("open")) closeSegApplyMainModal();
}

function togglePhoto(path, url, name){
  const idx = photoIndex(path);
  if (state.mode !== "ref") {
    state.photos = idx >= 0 ? [] : [{ path, url, name }];
    afterPhotosChanged();
    return;
  }
  if (idx >= 0) {
    state.photos.splice(idx, 1);
  } else {
    const firstMiss = state.photos.findIndex(isMissingPhoto);
    if (firstMiss >= 0) {
      state.photos[firstMiss] = { path, url, name };
    } else if (state.photos.length >= maxPhotos()) {
      uiToast(`最多选择 ${maxPhotos()} 张参考照片`, "warn");
      return;
    } else {
      state.photos.push({ path, url, name });
    }
  }
  afterPhotosChanged();
}

function clearPhoto(){ state.photos = []; afterPhotosChanged(); }
function shortName(n){ n = String(n || "").replace(/\.[^.]+$/, ""); return n.length > 14 ? n.slice(0, 6) + "…" + n.slice(-6) : n; }

/* ---------- 替换参考图（保持槽位顺序，支持主参考图与任意分段槽位） ---------- */
function replaceTargetList(){
  const t = state.replaceTarget;
  if (!t) return null;
  if (typeof t.seg === "number" && t.seg >= 2) {
    return state.segmentPhotos[t.seg] || (state.segmentPhotos[t.seg] = []);
  }
  return state.photos;
}
function openReplaceModal(index, seg){
  const targetSeg = (typeof seg === "number" && seg >= 2) ? seg : null;
  state.replaceTarget = { index, seg: targetSeg };
  state.replaceCatFilter = state.photoCatFilter || "";
  const list = replaceTargetList();
  const cur = list ? list[index] : null;
  const where = targetSeg ? `第 ${targetSeg} 段` : "主参考";
  $("#replaceTitle").textContent = isMissingPhoto(cur)
    ? `补选${where}位置 ${index + 1}（原缺失：${cur.ref || cur.name}）`
    : `替换${where}第 ${index + 1} 张参考图`;
  $("#replaceStatus").textContent = "";
  renderReplaceGrid();
  $("#replaceModal").classList.add("open");
}
function closeReplaceModal(){
  $("#replaceModal").classList.remove("open");
  state.replaceTarget = null;
}
function renderReplaceGrid(){
  const box = $("#replaceGrid");
  if (!box) return;
  if (!state.uploads.length) {
    box.innerHTML = '<div class="mgr-empty" style="grid-column:1/-1">图片库为空，请点击上方「上传新图片替换」</div>';
    return;
  }
  const bar = $("#replaceCatBar");
  const cats = sortedCategories();
  const rf = state.replaceCatFilter || "";
  if (bar) {
    const mk = (val, label, pin) => `<button type="button" class="cat-chip ${rf === val ? "on" : ""} ${pin ? "pinned" : ""}" data-cat="${escapeHtml(val)}">${pin ? '<span class="star">★</span>' : ""}${escapeHtml(label)}</button>`;
    bar.innerHTML = mk("", "全部", false) + mk("__none__", "未分类", false) + cats.map(c => mk(c, c, isPinnedCategory(c))).join("");
    bar.querySelectorAll(".cat-chip").forEach(b => b.onclick = () => { state.replaceCatFilter = b.dataset.cat; renderReplaceGrid(); });
  }
  const rlist = state.uploads.filter(u => catFilterMatch(u, rf));
  if (!rlist.length) { box.innerHTML = '<div class="mgr-empty" style="grid-column:1/-1">该分类下暂无图片</div>'; return; }
  const list = replaceTargetList();
  const cur = (state.replaceTarget && list) ? list[state.replaceTarget.index] : null;
  box.innerHTML = rlist.slice(0, 200).map(u => {
    const cats = uploadCatsOf(u);
    const isCur = isValidPhoto(cur) && cur.path === u.path;
    return `<div class="mgr-item replace-item ${isCur ? "cur" : ""}" data-path="${escapeHtml(u.path)}" title="${escapeHtml(u.name)}${cats.length ? " · " + escapeHtml(cats.join(" / ")) : ""}">
      <img src="${imgSrc(u)}" loading="lazy" data-pick="${escapeHtml(u.path)}">
      <button type="button" class="pv-btn" data-pv-kind="replace" data-pv-path="${escapeHtml(u.path)}" title="预览大图">⤢</button>
      ${voiceBadgeHtml(u.name)}
      <div class="info"><div class="nm">${escapeHtml(u.name)}</div><div class="mgr-cats">${cats.length ? cats.map(c => `<span class="cat-tag">${escapeHtml(c)}</span>`).join("") : `<span class="cat-tag none">未分类</span>`}</div></div>
    </div>`;
  }).join("");
  box.querySelectorAll(".replace-item").forEach(el => {
    el.style.cursor = "pointer";
    el.onclick = () => pickReplacement(el.dataset.path);
  });
}
function pickReplacement(path){
  const t = state.replaceTarget;
  const list = replaceTargetList();
  if (!t || !list || t.index < 0 || t.index >= list.length) { closeReplaceModal(); return; }
  const u = state.uploads.find(x => x.path === path);
  if (!u) return;
  const item = { path: u.path, url: u.url, name: u.name };
  const curIdx = list.findIndex(p => isValidPhoto(p) && p.path === path);
  if (curIdx === t.index) { closeReplaceModal(); return; }
  if (curIdx >= 0) {
    const old = list[t.index];
    list[curIdx] = old;
    list[t.index] = item;
  } else {
    list[t.index] = item;
  }
  if (t.seg) {
    renderChainPrompts();
    if ($("#segPhotoModal").classList.contains("open")) renderSegPhotoPool();
    if ($("#segApplyMainModal") && $("#segApplyMainModal").classList.contains("open")) renderSegApplyMainModal();
  } else {
    afterPhotosChanged();
  }
  closeReplaceModal();
}
async function replaceByUpload(file){
  const t = state.replaceTarget;
  const list = replaceTargetList();
  if (!t || !list || !file || t.index < 0 || t.index >= list.length) { closeReplaceModal(); return; }
  $("#replaceStatus").textContent = "上传中…";
  try {
    const res = await fetch("/api/upload?name=" + encodeURIComponent(file.name), { method:"POST", body: file });
    const data = await res.json();
    if (!data.path) { $("#replaceStatus").textContent = "上传失败"; return; }
    const ures = await fetch("/api/uploads");
    applyUploadsPayload(await ures.json());
    const curList = replaceTargetList();
    if (!curList || t.index >= curList.length) { closeReplaceModal(); return; }
    curList[t.index] = { path: data.path, url: data.url, name: data.name || file.name };
    if (t.seg) {
      renderChainPrompts();
      if ($("#segPhotoModal").classList.contains("open")) renderSegPhotoPool();
      if ($("#segApplyMainModal") && $("#segApplyMainModal").classList.contains("open")) renderSegApplyMainModal();
    } else {
      afterPhotosChanged();
    }
    closeReplaceModal();
  } catch(e) { $("#replaceStatus").textContent = "上传失败：" + e; }
}

function renderPhotoCatBar(){
  const bar = $("#photoCatBar");
  if (!bar) return;
  sanitizeCatFilters();
  const ordered = sortedCategories();
  const pinned = ordered.filter(c => isPinnedCategory(c));
  const others = ordered.filter(c => !isPinnedCategory(c));
  const canFold = ordered.length > 6 && others.length > 0 && pinned.length > 0;
  const visibleCats = (canFold && !state.photoCatsExpanded)
    ? pinned.concat(others.filter(c => c === state.photoCatFilter))
    : ordered;
  const hiddenCount = ordered.length - visibleCats.length;
  bar.style.display = "flex";
  const cnt = v => state.uploads.filter(u => catFilterMatch(u, v)).length;
  // 分类、常用态、折叠态与数量未变时只更新高亮态，不重建 DOM，确保双击编辑分类正常触发
  const sig = ["", "__none__", ...visibleCats].map(v => `${v}:${isPinnedCategory(v) ? 1 : 0}:${cnt(v)}`).join("|") + `#${hiddenCount}:${state.photoCatsExpanded ? 1 : 0}`;
  if (bar.dataset.sig === sig && bar.children.length) {
    bar.querySelectorAll(".cat-chip[data-cat]").forEach(b => b.classList.toggle("on", b.dataset.cat === state.photoCatFilter));
    return;
  }
  bar.dataset.sig = sig;
  const mk = (val, label, pin) => `<button type="button" class="cat-chip ${state.photoCatFilter === val ? "on" : ""} ${pin ? "pinned" : ""}" data-cat="${escapeHtml(val)}" ${val && val !== "__none__" ? 'title="双击编辑 / 设为常用 / 删除"' : ""}>${pin ? '<span class="star">★</span>' : ""}${escapeHtml(label)}<span class="n">${cnt(val)}</span></button>`;
  let html = mk("", "全部", false) + mk("__none__", "未分类", false) + visibleCats.map(c => mk(c, c, isPinnedCategory(c))).join("");
  if (canFold) {
    html += state.photoCatsExpanded
      ? `<button type="button" class="cat-chip more-btn" id="btnPhotoMoreCats" title="收起非常用分类">收起 ▴</button>`
      : `<button type="button" class="cat-chip more-btn" id="btnPhotoMoreCats" title="展开其他分类">更多 ${hiddenCount} ▾</button>`;
  }
  html += `<button type="button" class="cat-chip add" id="btnPhotoNewCat" title="新建自定义分类">＋ 新建分类</button>`;
  bar.innerHTML = html;
  bar.querySelectorAll(".cat-chip[data-cat]").forEach(b => {
    b.onclick = () => {
      state.photoCatFilter = b.dataset.cat;
      try { localStorage.setItem("tela_photo_cat_v1", state.photoCatFilter); } catch(e) {}
      renderPhotoGrid();
    };
    const c = b.dataset.cat;
    if (c && c !== "__none__") b.ondblclick = (e) => { e.preventDefault(); renameCategory(c); };
  });
  const moreBtn = bar.querySelector("#btnPhotoMoreCats");
  if (moreBtn) moreBtn.onclick = () => { state.photoCatsExpanded = !state.photoCatsExpanded; bar.dataset.sig = ""; renderPhotoCatBar(); };
  const nb = bar.querySelector("#btnPhotoNewCat");
  if (nb) nb.onclick = () => createCategory();
}

function renderPhotoGrid(){
  renderPhotoCatBar();
  const box = $("#photoGrid");
  const all = state.uploads;
  const list = all.filter(u => catFilterMatch(u, state.photoCatFilter));
  const isCustomCat = !!(state.photoCatFilter && state.photoCatFilter !== "__none__");
  const addBtn = $("#btnPhotoAddToCat");
  if (addBtn) {
    addBtn.style.display = isCustomCat ? "" : "none";
    if (isCustomCat) addBtn.title = `向「${state.photoCatFilter}」添加或上传图片`;
  }
  const filterName = state.photoCatFilter === "__none__" ? "未分类" : state.photoCatFilter;
  $("#photoCount").textContent = !all.length ? "" : (state.photoCatFilter
    ? `${filterName} ${list.length} 张` + (list.length > 12 ? "（显示 12）" : "")
    : `${all.length} 张` + (all.length > 12 ? "（显示 12）" : ""));
  if (!all.length && !isCustomCat) { box.innerHTML = '<div class="photo-empty">还没有上传过图片</div>'; return; }
  if (!list.length) {
    if (isCustomCat) {
      box.innerHTML = `<div class="photo-empty-wrap"><span>「${escapeHtml(state.photoCatFilter)}」分类下暂无图片</span><button type="button" class="btn primary small" id="btnEmptyAddToCat">＋ 添加图片到「${escapeHtml(state.photoCatFilter)}」</button></div>`;
      const eb = box.querySelector("#btnEmptyAddToCat");
      if (eb) eb.onclick = () => openCatAddImgModal(state.photoCatFilter);
    } else {
      box.innerHTML = '<div class="photo-empty">该分类下暂无图片</div>';
    }
    return;
  }
  box.innerHTML = list.slice(0, 12).map(u => {
    const idx = photoIndex(u.path);
    const cats = uploadCatsOf(u);
    const isPose = typeof isPosePhotoName === "function" && isPosePhotoName(u.name);
    const tagParts = [];
    if (isPose && !cats.includes("姿势")) tagParts.push("姿势图");
    if (cats.length) tagParts.push(cats[0] + (cats.length > 1 ? "+" + (cats.length - 1) : ""));
    const catTag = tagParts.length ? `<span class="cat-tag${isPose ? " pose-tag" : ""}" title="${isPose ? "姿势参考图：仅参考姿势与机位" : ""}">${escapeHtml(tagParts.join(" · "))}</span>` : "";
    return `<div class="photo-item ${idx >= 0 ? "on" : ""}" data-path="${escapeHtml(u.path)}" data-url="${u.url}" data-name="${escapeHtml(u.name)}" data-short="${escapeHtml(shortName(u.name))}" title="${escapeHtml(u.name)}${cats.length ? " · " + escapeHtml(cats.join(" / ")) : ""} · ${u.mtime}（点击${state.mode === "ref" ? "加入/移出参考" : "设为当前图"}）">
      <img src="${imgSrc(u)}" loading="lazy">
      ${idx >= 0 ? `<span class="num">${idx + 1}</span>` : ""}
      ${catTag}
      ${voiceMarkHtml(u.name)}
      <div class="pacts">
        <button type="button" data-pv-kind="grid" data-pv-path="${escapeHtml(u.path)}" title="预览大图">预览</button>
        ${voiceActHtml(u.name, "音色")}
        <button type="button" data-pact="cat" title="设置分类">分类</button>
        <button type="button" class="danger" data-pact="del" title="从图库删除此图片">删除</button>
      </div>
    </div>`;
  }).join("") + (isCustomCat ? `<button type="button" class="photo-add-tile" id="btnGridAddToCat" title="向「${escapeHtml(state.photoCatFilter)}」添加或上传图片"><span class="plus">＋</span><span class="txt">添加图片</span></button>` : "");
  const gAdd = box.querySelector("#btnGridAddToCat");
  if (gAdd) gAdd.onclick = () => openCatAddImgModal(state.photoCatFilter);
  box.querySelectorAll(".photo-item").forEach(el => {
    el.onclick = (e) => {
      if (e.target.closest(".pacts")) return;
      togglePhoto(el.dataset.path, el.dataset.url, el.dataset.name);
    };
  });
  box.querySelectorAll("[data-pact='cat']").forEach(btn => {
    btn.onclick = (e) => { e.stopPropagation(); openCatModal([btn.closest(".photo-item").dataset.name]); };
  });
  box.querySelectorAll("[data-pact='del']").forEach(btn => {
    btn.onclick = async (e) => {
      e.stopPropagation();
      const name = btn.closest(".photo-item").dataset.name;
      if (!(await confirmDeleteImages([name]))) return;
      const res = await fetch("/api/uploads/delete", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({ names: [name] }) });
      const data = await res.json();
      if (data.error) { uiToast(data.error, "error"); return; }
      removeDeletedUploads(data.deleted || [name]);
      applyUploadsPayload(data);
      afterPhotosChanged();
    };
  });
}

async function uploadFiles(files, onProgress, opts){
  const arr = Array.from(files || []).filter(f => f && f.type.startsWith("image/"));
  if (!arr.length) return 0;
  const fromMgr = !!(opts && opts.fromMgr);
  let added = 0;
  for (let i = 0; i < arr.length; i++) {
    if (onProgress) onProgress(i + 1, arr.length);
    try {
      const res = await fetch("/api/upload?name=" + encodeURIComponent(arr[i].name), { method:"POST", body: arr[i] });
      const data = await res.json();
      if (data.path) {
        added++;
        const savedName = data.name || arr[i].name;
        if (state.mode !== "ref") {
          if (!fromMgr || !state.photos.some(isValidPhoto)) state.photos = [{ path: data.path, url: data.url, name: savedName }];
        } else if (!fromMgr && !isSelected(data.path)) {
          const firstMiss = state.photos.findIndex(isMissingPhoto);
          if (firstMiss >= 0) state.photos[firstMiss] = { path: data.path, url: data.url, name: savedName };
          else if (state.photos.length < maxPhotos()) state.photos.push({ path: data.path, url: data.url, name: savedName });
        }
      }
    } catch(e){}
  }
  applyUploadsPayload(await (await fetch("/api/uploads")).json());
  afterPhotosChanged();
  return added;
}
