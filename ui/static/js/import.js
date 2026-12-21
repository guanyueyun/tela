/* Tela Studio · 导入提示词（单段 / 多段） */
/* ---------- 导入提示词（单段 / 多段） ---------- */
function setChainSegs(n){
  n = Math.max(1, Math.min(20, parseInt(n, 10) || 1));
  const preset = (n >= 1 && n <= 4);
  const chipVal = preset ? String(n) : "custom";
  document.querySelectorAll("#chainChips .chip").forEach(x => x.classList.toggle("on", x.dataset.segs === chipVal));
  const wrap = $("#customSegsWrap");
  if (wrap) wrap.style.display = chipVal === "custom" ? "block" : "none";
  if (chipVal === "custom") { $("#customSegs").value = n; state.chainSegs = "custom"; }
  else state.chainSegs = n;
  updateChainUI();
}

function parseImportedPrompt(raw, filename){
  const text = String(raw || "").replace(/^\uFEFF/, "");
  const trimmed = text.trim();
  if (!trimmed) return { segments: [] };
  const looksJson = trimmed.startsWith("{") || trimmed.startsWith("[") || /\.json$/i.test(String(filename || ""));
  if (looksJson) {
    try {
      const obj = JSON.parse(trimmed);
      const normSeg = s => {
        if (typeof s === "string") {
          const t = s.trim();
          return t ? { text: t, photos: [] } : null;
        }
        if (s && typeof s === "object") {
          const t = String(s.prompt || s.text || s.content || "").trim();
          const ph = s.photos || s.images || s.refs || [];
          const photos = (Array.isArray(ph) ? ph : (ph ? [ph] : [])).map(x => String(x || "").trim()).filter(Boolean);
          return (t || photos.length) ? { text: t, photos } : null;
        }
        return null;
      };
      const refsOf = v => {
        const arr = Array.isArray(v) ? v : (v ? [v] : []);
        return arr.map(x => String(x || "").trim()).filter(Boolean);
      };
      if (Array.isArray(obj)) {
        const segs = obj.map(normSeg).filter(Boolean);
        return { json: obj, segments: segs.map(s => s.text), segmentPhotos: segs.map(s => s.photos), photos: [], hasRefs: segs.some(s => s.photos.length) };
      }
      const photos = refsOf(obj.photos || obj.images || obj.refs);
      const rawSegs = obj.segments || obj.parts || obj.prompts || obj.shots;
      if (Array.isArray(rawSegs)) {
        const segs = rawSegs.map(normSeg).filter(Boolean);
        return {
          json: obj,
          name: String(obj.name || ""), title: String(obj.title || ""), mode: obj.mode || "",
          segments: segs.map(s => s.text), segmentPhotos: segs.map(s => s.photos), photos,
          frames: obj.frames, merge: obj.merge, chain_continue: obj.chain_continue,
          hasRefs: photos.length > 0 || segs.some(s => s.photos.length)
        };
      }
      const single = normSeg(obj);
      const segs = single ? [single] : [];
      return {
        json: obj,
        name: String(obj.name || ""), title: String(obj.title || ""), mode: obj.mode || "",
        segments: segs.map(s => s.text), segmentPhotos: segs.map(s => s.photos), photos,
        frames: obj.frames, merge: obj.merge, chain_continue: obj.chain_continue,
        hasRefs: photos.length > 0 || segs.some(s => s.photos.length)
      };
    } catch(e) {
      return { jsonError: e && e.message ? e.message : String(e), segments: [] };
    }
  }
  const re = /^[ \t]*(?:-{3,}|={3,})[ \t]*第[ \t]*(\d+)[ \t]*段[ \t]*(?:-{3,}|={3,})[ \t]*$/gm;
  const marks = Array.from(text.matchAll(re));
  if (marks.length) {
    const parts = marks.map((m, i) => {
      const start = m.index + m[0].length;
      const end = i + 1 < marks.length ? marks[i + 1].index : text.length;
      return { idx: parseInt(m[1], 10), text: text.slice(start, end).trim() };
    }).filter(p => p.text);
    parts.sort((a, b) => a.idx - b.idx);
    return { segments: parts.map(p => p.text) };
  }
  const body = text.split(/\r?\n/).filter(l => !/^\s*#/.test(l)).join("\n").trim();
  return { segments: body ? [body] : [] };
}

function applyImportedFrames(frames){
  if (frames === null || frames === undefined || frames === "") return;
  const raw = parseInt(frames, 10);
  if (!Number.isFinite(raw) || raw <= 0) return;
  const f = Math.max(5, Math.min(651, raw));
  const preset = [73, 141, 243, 362].includes(f);
  document.querySelectorAll("#durChips .chip").forEach(c => c.classList.toggle("on", c.dataset.frames === (preset ? String(f) : "custom")));
  if (preset) { state.frames = f; $("#customFramesWrap").style.display = "none"; }
  else { state.frames = "custom"; $("#customFrames").value = f; $("#customFramesWrap").style.display = "block"; }
  updateFramesLabel();
}
function parseBoolOpt(v){
  if (typeof v === "boolean") return v;
  if (typeof v === "number") return v !== 0;
  if (typeof v === "string") {
    const s = v.trim().toLowerCase();
    if (["1","true","on","yes"].includes(s)) return true;
    if (["0","false","off","no"].includes(s)) return false;
  }
  return null;
}
function applyImportedChainOptions(merge, chainContinue){
  const mb = parseBoolOpt(merge);
  if (mb !== null) {
    state.merge = mb;
    document.querySelectorAll("#mergeChips .chip").forEach(c => c.classList.toggle("on", (c.dataset.merge === "1") === mb));
  }
  const cb = parseBoolOpt(chainContinue);
  if (cb !== null) {
    state.chainContinue = cb;
    document.querySelectorAll("#continueChips .chip").forEach(c => c.classList.toggle("on", (c.dataset.continue === "1") === cb));
  }
}

function clearImportWarnings(){
  const box = $("#importWarnBox");
  if (box) { box.style.display = "none"; box.innerHTML = ""; }
}
function closeImportWarnModal(){
  const m = $("#importWarnModal");
  if (m) m.classList.remove("open");
}
function groupMissingPhotos(warnings, missing){
  const byRef = new Map();
  (missing || []).forEach(it => {
    if (!it || !it.ref) return;
    if (!byRef.has(it.ref)) byRef.set(it.ref, []);
    byRef.get(it.ref).push(`${it.where} &lt;Picture ${it.slot}&gt;`);
  });
  (warnings || []).forEach(r => { if (r && !byRef.has(r)) byRef.set(r, []); });
  return Array.from(byRef.entries()).map(([ref, places]) => ({ ref, places }));
}
function showImportWarnings(warnings, missing, boxSelector){
  const groups = groupMissingPhotos(warnings, missing);
  if (!groups.length) return;
  const targetBox = $(boxSelector || "#importWarnBox");
  if (targetBox) {
    targetBox.style.display = "block";
    targetBox.innerHTML = `<div class="iw-head"><span>⚠️ 导入时有 ${groups.length} 张参考图未找到（已跳过）</span><button type="button" class="iw-close" title="关闭提示">✕</button></div>`
      + `<div>请核对各段参考图与提示词中的 <code>&lt;Picture N&gt;</code> 编号，可从图库手动补选或上传后替换：</div>`
      + `<ul>${groups.map(g => `<li><code>${escapeHtml(g.ref)}</code>${g.places.length ? ` — ${g.places.join("、")}` : ""}</li>`).join("")}</ul>`;
    const cls = targetBox.querySelector(".iw-close");
    if (cls) cls.onclick = () => { targetBox.style.display = "none"; };
  }
  const intro = $("#importWarnIntro"), list = $("#importWarnList"), modal = $("#importWarnModal");
  if (intro && list && modal) {
    intro.textContent = `JSON 中引用的以下 ${groups.length} 张参考图在本地图库/姿态库中未找到，已被跳过：`;
    list.innerHTML = groups.map(g => `<div class="iw-row"><b>${escapeHtml(g.ref)}</b>${g.places.length ? `<div class="where">出现位置：${g.places.join("、")}</div>` : ""}</div>`).join("");
    modal.classList.add("open");
  }
}

async function importPromptText(raw, filename){
  clearImportWarnings();
  const parsed = parseImportedPrompt(raw, filename);
  const status = $("#promptImportStatus");
  if (parsed.jsonError) {
    uiAlert({ title: "JSON 格式解析失败", desc: "请检查语法（如多余逗号、引号等）：\n" + parsed.jsonError, type: "error" });
    if (status) status.textContent = "JSON 解析失败";
    return;
  }
  let segs = (parsed.segments || []).map(s => String(s || "").trim());
  let segPhotos = (parsed.segmentPhotos || []).map(a => Array.isArray(a) ? a : []);
  let globalPhotos = [];
  let meta = { name: parsed.name, title: parsed.title, mode: parsed.mode, frames: parsed.frames, merge: parsed.merge, chain_continue: parsed.chain_continue };
  let warnings = [], missing = [];
  const hasRefs = !!parsed.hasRefs;
  if (parsed.json && hasRefs) {
    if (status) status.textContent = "正在解析参考图…";
    try {
      const res = await fetch("/api/import/json", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({ json: parsed.json }) });
      const data = await res.json();
      if (data.error) { uiToast(data.error, "error"); if (status) status.textContent = ""; return; }
      const plan = data.plan || {};
      segs = (plan.segments || []).map(s => String(s || "").trim());
      segPhotos = plan.segment_photos || [];
      globalPhotos = plan.photos || [];
      warnings = plan.warnings || [];
      missing = plan.missing || [];
      meta = { name: plan.name || meta.name, title: plan.title || meta.title, mode: plan.mode || meta.mode, frames: plan.frames, merge: plan.merge, chain_continue: plan.chain_continue };
    } catch(e) { uiToast("解析参考图失败：" + e, "error"); if (status) status.textContent = ""; return; }
  }
  if (!segs.some(s => s)) { uiToast("未识别到提示词内容，请参考「导入模板」的格式", "warn"); return; }
  segs = segs.slice(0, 20);
  segPhotos = segPhotos.slice(0, 20);
  if (meta.mode && ["ref","i2v","t2v"].includes(meta.mode) && meta.mode !== state.mode) setMode(meta.mode, true);
  if (meta.frames !== undefined && meta.frames !== null) applyImportedFrames(meta.frames);
  applyImportedChainOptions(meta.merge, meta.chain_continue);
  $("#prompt").value = segs[0] || "";
  $("#prompt").dataset.auto = "0";
  if (meta.name) $("#promptName").value = meta.name;
  else if (filename) $("#promptName").value = filename.replace(/\.(txt|json)$/i, "");
  if (meta.title && $("#workTitle")) $("#workTitle").value = meta.title;
  // 每次导入都清空旧的分段参考图与主图勾选状态，避免上一次导入残留
  state.segmentPhotos = {};
  state.segUseMain = {};
  let refCount = 0;
  if (hasRefs) {
    const allRefItems = globalPhotos.concat(...segPhotos);
    allRefItems.forEach(it => { if (it && !state.uploads.some(u => u.path === it.path)) state.uploads.unshift(it); });
    const toPhoto = it => ({ path: it.path, url: it.url, name: it.name });
    const seg1 = (segPhotos[0] && segPhotos[0].length) ? segPhotos[0] : [];
    const mainList = seg1.length ? seg1 : globalPhotos;
    if (mainList && mainList.length) state.photos = mainList.map(toPhoto);
    for (let i = 2; i <= segs.length; i++) {
      const own = (segPhotos[i - 1] && segPhotos[i - 1].length) ? segPhotos[i - 1] : [];
      if (own.length) {
        state.segmentPhotos[i] = own.map(toPhoto);
        state.segUseMain[i] = false;
      } else if (globalPhotos.length && seg1.length) {
        state.segmentPhotos[i] = globalPhotos.map(toPhoto);
        state.segUseMain[i] = false;
      } else {
        state.segUseMain[i] = true;
      }
    }
    refCount = new Set(allRefItems.filter(Boolean).map(it => it.path)).size;
    afterPhotosChanged();
  }
  setChainSegs(segs.length);
  if (segs.length > 1) {
    for (let i = 2; i <= segs.length; i++) {
      const t = document.querySelector(`#chainPrompts textarea[data-seg="${i}"]`);
      if (t) t.value = segs[i - 1] || "";
    }
  }
  renderChainPrompts();
  if (warnings.length || missing.length) showImportWarnings(warnings, missing, "#importWarnBox");
  if (status) {
    const missTip = warnings.length ? ` · ⚠️ ${warnings.length} 张参考图未找到` : "";
    status.textContent = `已导入 ${segs.length} 段提示词` +
      (refCount ? `与 ${refCount} 张参考图` : "") + missTip;
  }
}
