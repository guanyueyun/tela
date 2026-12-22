/* Tela Studio · 姿态库选择 */
/* ---------- 姿态库选择 ---------- */
const POSE_PAGE = 20;
const POSE_DEFAULT_SYSTEM = "双人缠绵";
let poseSearchTimer = null;
function applyPoseVisibility(){
  document.body.classList.toggle("pose-hidden", !!state.poseHidden);
  const btn = $("#btnPoseHide");
  if (btn) btn.textContent = state.poseHidden ? "显示图片" : "隐藏图片";
}
function openPoseModal(targetSeg){
  state.poseTarget = (typeof targetSeg === "number" && targetSeg >= 2) ? targetSeg : null;
  const th = $("#poseTargetHint");
  if (th) th.textContent = state.poseTarget ? `· 选择到：第 ${state.poseTarget} 段参考图` : "· 选择到：主参考照片";
  state.poseLib.q = ""; state.poseLib.system = POSE_DEFAULT_SYSTEM; state.poseLib.category = "";
  $("#poseSearch").value = "";
  $("#poseSystem").value = POSE_DEFAULT_SYSTEM;
  $("#poseCategory").value = "";
  if (typeof setModalFullscreen === "function") setModalFullscreen("poseModal", "btnPoseFullscreen", false);
  $("#poseModal").classList.add("open");
  loadPoseLibrary(true);
}
function closePoseModal(){
  $("#poseModal").classList.remove("open");
  if (typeof setModalFullscreen === "function") setModalFullscreen("poseModal", "btnPoseFullscreen", false);
  state.poseTarget = null;
}
async function loadPoseLibrary(reset){
  const pl = state.poseLib;
  if (pl.loading && !reset) return;
  if (reset) { pl.items = []; pl.offset = 0; }
  pl.loading = true;
  const token = ++pl.token;
  const params = new URLSearchParams({ q: pl.q, system: pl.system, category: pl.category, offset: String(pl.offset), limit: String(POSE_PAGE) });
  $("#poseStatus").textContent = "加载中…";
  try {
    const res = await fetch("/api/poselib/poses?" + params.toString());
    const data = await res.json();
    if (token !== pl.token) return;
    if (data.error) { $("#poseStatus").textContent = data.error; return; }
    if (data.available === false) {
      $("#poseCount").textContent = "";
      $("#poseStatus").textContent = "未找到姿态库数据，请确认 D:\\AI\\姿态库\\data\\pose-zh.json 是否存在";
      $("#poseGrid").innerHTML = '<div class="mgr-empty" style="grid-column:1/-1">姿态库数据不可用</div>';
      $("#btnPoseMore").style.display = "none";
      return;
    }
    pl.items = reset ? (data.items || []) : pl.items.concat(data.items || []);
    pl.total = data.total || 0;
    pl.offset = pl.items.length;
    fillPoseFilters(data);
    renderPoseGrid();
  } catch(e) {
    if (token === pl.token) $("#poseStatus").textContent = "加载失败：" + e;
  } finally {
    if (token === pl.token) pl.loading = false;
  }
}
function fillPoseFilters(data){
  const sysSel = $("#poseSystem"), catSel = $("#poseCategory");
  if (sysSel.options.length <= 1 && data.systems && data.systems.length) {
    sysSel.innerHTML = '<option value="">全部体系</option>' + data.systems.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("");
  }
  if (catSel.options.length <= 1 && data.categories && data.categories.length) {
    catSel.innerHTML = '<option value="">全部分类</option>' + data.categories.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("");
  }
  const wantSys = state.poseLib.system || "";
  if (wantSys && Array.from(sysSel.options).some(o => o.value === wantSys)) {
    sysSel.value = wantSys;
  } else {
    sysSel.value = "";
    state.poseLib.system = "";
  }
  const wantCat = state.poseLib.category || "";
  if (wantCat && Array.from(catSel.options).some(o => o.value === wantCat)) {
    catSel.value = wantCat;
  } else {
    catSel.value = "";
    state.poseLib.category = "";
  }
}
function poseUploadFor(id){
  return state.uploads.find(u => u.name.indexOf("pose_" + id + ".") === 0) || null;
}
function poseTargetList(){
  const t = state.poseTarget;
  if (typeof t === "number" && t >= 2) {
    if (!state.segmentPhotos[t]) state.segmentPhotos[t] = [];
    return state.segmentPhotos[t];
  }
  return state.photos;
}
function poseAngleOf(g){
  const pl = state.poseLib;
  const want = pl.anglesByKey[g.key];
  return g.angles.find(a => a.angle === want) || g.angles[0] || null;
}
function updatePoseStatus(){
  const pl = state.poseLib;
  if (!pl.total) return;
  const t = state.poseTarget;
  const where = (typeof t === "number" && t >= 2) ? `第 ${t} 段` : "主参考";
  const list = poseTargetList();
  const validCnt = list.filter(isValidPhoto).length;
  const missCnt = list.length - validCnt;
  $("#poseStatus").textContent = `点击「加入配方」导入为参考照片 · ${where}已选 ${validCnt}/${maxPhotos()} 张` + (missCnt ? `（${missCnt} 缺失占位将优先补入）` : "");
}
function applyPoseAngleToCard(card, g, angleLabel){
  if (!card || !g) return;
  const a = g.angles.find(x => x.angle === angleLabel) || g.angles[0];
  if (!a) return;
  state.poseLib.anglesByKey[g.key] = a.angle;
  const mainImg = card.querySelector(".pose-main img");
  if (mainImg && mainImg.getAttribute("src") !== a.full_url) mainImg.src = a.full_url;
  const angleEl = card.querySelector(".pose-angle");
  if (angleEl) angleEl.textContent = a.angle;
  card.querySelectorAll(".pose-angle-btn").forEach(b => b.classList.toggle("on", b.dataset.angle === a.angle));
  const up = poseUploadFor(a.id);
  const sel = up ? poseTargetList().some(p => isValidPhoto(p) && p.path === up.path) : false;
  const addBtn = card.querySelector(".pose-add");
  if (addBtn) {
    addBtn.classList.toggle("on", sel);
    addBtn.textContent = sel ? "✓ 已选" : "＋ 加入配方";
  }
}
function refreshPoseCard(card){
  if (!card) return;
  const g = state.poseLib.items.find(x => x.key === card.dataset.key);
  if (!g) return;
  const cur = poseAngleOf(g);
  applyPoseAngleToCard(card, g, cur ? cur.angle : "");
  updatePoseStatus();
}
function renderPoseGrid(){
  const pl = state.poseLib;
  const box = $("#poseGrid");
  $("#poseCount").textContent = pl.total ? `共 ${pl.total} 组姿势 · 每组 5 个角度` : "";
  if (!pl.items.length) {
    box.innerHTML = '<div class="mgr-empty" style="grid-column:1/-1">没有匹配的姿势</div>';
  } else {
    box.innerHTML = pl.items.map(g => {
      const cur = poseAngleOf(g);
      if (!cur) return "";
      const up = poseUploadFor(cur.id);
      const sel = up ? poseTargetList().some(p => isValidPhoto(p) && p.path === up.path) : false;
      const angleBtns = g.angles.map(a => `<button type="button" class="pose-angle-btn ${a.angle === cur.angle ? "on" : ""}" data-angle="${escapeHtml(a.angle)}" title="${escapeHtml(a.angle)}">
          <img src="${a.thumb_url}" loading="lazy" alt="${escapeHtml(a.angle)}"><span>${escapeHtml(a.angle)}</span>
        </button>`).join("");
      return `<div class="pose-card" data-key="${escapeHtml(g.key)}">
        <div class="pose-main" data-act="toggle">
          <img src="${cur.full_url}" loading="lazy" alt="${escapeHtml(g.name || g.key)}">
          <div class="pose-badges">
            <span class="pose-code">${escapeHtml(g.code || "—")}</span>
            <span class="pose-angle">${escapeHtml(cur.angle)}</span>
          </div>
          <button type="button" class="pose-add ${sel ? "on" : ""}" data-act="toggle">${sel ? "✓ 已选" : "＋ 加入配方"}</button>
        </div>
        <div class="pose-info">
          <div class="pose-name" title="${escapeHtml(g.name || g.key)}">${escapeHtml(g.name || g.key)}</div>
          <div class="pose-meta"><span class="sys">${escapeHtml(g.system || "")}</span><span class="cat">${escapeHtml(g.category || "")}</span></div>
        </div>
        <div class="pose-angles">${angleBtns}</div>
      </div>`;
    }).join("");
    box.querySelectorAll(".pose-card").forEach(card => {
      const g = pl.items.find(x => x.key === card.dataset.key);
      if (!g) return;
      card.querySelectorAll(".pose-angle-btn").forEach(btn => {
        const switchAngle = (e) => {
          if (e) e.stopPropagation();
          applyPoseAngleToCard(card, g, btn.dataset.angle);
        };
        btn.onmouseenter = () => switchAngle();
        btn.onclick = (e) => switchAngle(e);
      });
      card.querySelectorAll("[data-act='toggle']").forEach(el => {
        el.onclick = (e) => {
          e.stopPropagation();
          const cur = poseAngleOf(g);
          if (cur) pickPoseFromLib(g, cur.angle, card);
        };
      });
    });
  }
  const more = $("#btnPoseMore");
  more.style.display = pl.items.length < pl.total ? "" : "none";
  more.textContent = `加载更多（已显示 ${pl.items.length} / ${pl.total}）`;
  updatePoseStatus();
}
async function pickPoseFromLib(g, angleLabel, card){
  const pl = state.poseLib;
  if (!g || pl.importing) return;
  const a = g.angles.find(x => x.angle === angleLabel) || g.angles[0];
  if (!a) return;
  const t = state.poseTarget;
  const isSeg = (typeof t === "number" && t >= 2);
  const list = poseTargetList();
  const up = poseUploadFor(a.id);
  if (up && list.some(p => isValidPhoto(p) && p.path === up.path)) {
    const idx = list.findIndex(p => isValidPhoto(p) && p.path === up.path);
    list.splice(idx, 1);
    if (isSeg) renderChainPrompts(); else afterPhotosChanged();
    refreshPoseCard(card);
    return;
  }
  const hasMissSlot = list.some(isMissingPhoto);
  if (state.mode === "ref" && !hasMissSlot && list.length >= maxPhotos()) {
    uiToast(`最多选择 ${maxPhotos()} 张参考照片`, "warn");
    return;
  }
  pl.importing = true;
  $("#poseStatus").textContent = "导入中…";
  try {
    const res = await fetch("/api/poselib/import", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({ id: a.id }) });
    const data = await res.json();
    if (data.error) { $("#poseStatus").textContent = data.error; uiToast(data.error, "error"); return; }
    const u = data.item;
    if (!state.uploads.some(x => x.path === u.path)) state.uploads.unshift(u);
    if (!isSeg && state.mode !== "ref") state.photos = [{ path: u.path, url: u.url, name: u.name }];
    else if (isSeg && state.mode !== "ref") {
      state.segmentPhotos[t] = [{ path: u.path, url: u.url, name: u.name }];
      state.segUseMain[t] = false;
    } else if (!list.some(p => isValidPhoto(p) && p.path === u.path)) {
      if (isSeg && typeof state.segUseMain[t] !== "boolean") state.segUseMain[t] = segUsesMain(t);
      const firstMiss = list.findIndex(isMissingPhoto);
      if (firstMiss >= 0) list[firstMiss] = { path: u.path, url: u.url, name: u.name };
      else list.push({ path: u.path, url: u.url, name: u.name });
    }
    if (isSeg) renderChainPrompts(); else afterPhotosChanged();
    refreshPoseCard(card);
  } catch(e) {
    $("#poseStatus").textContent = "导入失败";
    uiToast("导入失败：" + e, "error");
  } finally {
    pl.importing = false;
  }
}
