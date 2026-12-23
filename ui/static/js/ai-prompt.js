/* Tela Studio · AI 生成提示词（支持分段参数配置、单段生成/修改与多段进度重试） */
const AI_BATCH_THRESHOLD = 4;
const AI_BATCH_CONCURRENCY = 3;
let _aiGenerating = false;
let _aiLastOptimize = false;
let _aiDescribing = false;
let _aiPreparing = false;
let _aiStatusInfo = null;
let _aiResultTarget = "all";
let _aiResultCache = {};
let _aiCacheMode = "";
let _aiLastResultKey = "";
let _aiFailedSegs = [];
let _aiCfgSaving = false;
let _aiAbortCtrl = null;

function aiDurationText(frames){
  const f = parseInt(frames, 10) || 73;
  const sec = (f / 24).toFixed(2);
  const grid = f >= 124 && f <= 362 && ((f - 5) % 17 === 0);
  return grid ? `${f} 帧 = ${sec}s（17k+5 网格）` : `${f} 帧 ≈ ${sec}s`;
}

async function loadAiStatus(force){
  if (_aiStatusInfo && !force) return _aiStatusInfo;
  try {
    const res = await fetch("/api/ai/status");
    _aiStatusInfo = await res.json();
  } catch(e) {
    _aiStatusInfo = { configured: false, model: "" };
  }
  return _aiStatusInfo;
}

const AI_REF_LIB_PREF_KEY = "tela_ai_use_ref_lib";

function loadAiUseRefPref(){
  try {
    const v = localStorage.getItem(AI_REF_LIB_PREF_KEY);
    if (v === "0") return false;
    if (v === "1") return true;
  } catch(e) {}
  return true;
}

function saveAiUseRefPref(val){
  try { localStorage.setItem(AI_REF_LIB_PREF_KEY, val ? "1" : "0"); } catch(e) {}
}

const AI_MERGE_PREF_KEY = "tela_ai_merge_segments";

function loadAiMergePref(){
  try {
    const v = localStorage.getItem(AI_MERGE_PREF_KEY);
    if (v === "0") return false;
    if (v === "1") return true;
  } catch(e) {}
  return true;
}

function saveAiMergePref(val){
  try { localStorage.setItem(AI_MERGE_PREF_KEY, val ? "1" : "0"); } catch(e) {}
}

function aiSeamlessMergeOn(){
  const cb = $("#aiMergeSegments");
  return cb ? !!cb.checked : loadAiMergePref();
}

function updateAiMergeHint(){
  const hint = $("#aiMergeHint");
  if (!hint) return;
  const on = aiSeamlessMergeOn();
  hint.textContent = on ? "开启：段间续写 + 自动拼接（零重叠）" : "关闭：多段独立生成";
  hint.classList.toggle("ok", on);
}

// 分段视频合并开启时，把主界面的渲染参数同步为「段间衔接 + 自动拼接成片」
function applyAiSeamlessRenderSettings(segCount){
  if (!aiSeamlessMergeOn() || !segCount || segCount <= 1) return false;
  state.chainContinue = true;
  state.merge = true;
  // 多段无缝合并与「续写源」互斥，自动清空续写源避免提交时被拦截
  if (state.extendSource) {
    state.extendSource = "";
    const sel = $("#extendSource");
    if (sel) sel.value = "";
    if (typeof updateExtSrcHint === "function") updateExtSrcHint();
  }
  document.querySelectorAll("#continueChips .chip").forEach(x => x.classList.toggle("on", x.dataset.continue === "1"));
  document.querySelectorAll("#mergeChips .chip").forEach(x => x.classList.toggle("on", x.dataset.merge === "1"));
  if (typeof updateChainUI === "function") updateChainUI();
  return true;
}

function renderAiModelSwitch(st){
  const sel = $("#aiModelSwitch");
  if (!sel) return;
  const models = Array.isArray(st.models) ? st.models : [];
  sel.innerHTML = "";
  models.forEach(m => {
    const o = document.createElement("option");
    o.value = m.id || "";
    const base = (m.model || "").trim();
    const name = (m.name || "").trim();
    const label = (name && base) ? (name === base ? base : `${name} · ${base}`) : (name || base || "未命名模型");
    o.textContent = label + (m.configured === false ? "（未配 Key）" : "");
    if (m.id === st.active_model_id) o.selected = true;
    sel.appendChild(o);
  });
  if (!models.length) {
    const o = document.createElement("option");
    o.value = "";
    o.textContent = st.configured ? (st.model || "未配置") : "未配置 API Key";
    sel.appendChild(o);
  }
  sel.disabled = models.length <= 1;
  const active = models.find(m => m.id === st.active_model_id);
  const curLabel = active ? (active.model || active.name) : (st.model || "");
  sel.title = (st.configured ? `当前模型：${curLabel}` : "未配置 API Key，请在「模型配置」中填写")
    + (models.length > 1 ? "（点击切换模型）" : "");
}

async function switchAiModel(id){
  if (!id) return;
  const sel = $("#aiModelSwitch");
  if (sel) sel.disabled = true;
  try {
    const res = await fetch("/api/ai/switch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const data = await res.json();
    if (!res.ok || data.error) {
      uiToast(data.error || "切换模型失败", "error");
      if (_aiStatusInfo) renderAiModelSwitch(_aiStatusInfo);
      return;
    }
    _aiStatusInfo = data;
    renderAiModelSwitch(data);
    await refreshAiHints();
    const st = $("#aiStatus");
    if (st) st.textContent = `已切换模型：${data.model || ""}`;
    uiToast(`已切换模型：${data.model || ""}`, "ok");
  } catch(e) {
    uiToast("切换模型失败：" + e, "error");
    if (_aiStatusInfo) renderAiModelSwitch(_aiStatusInfo);
  } finally {
    if (sel) sel.disabled = !(_aiStatusInfo && Array.isArray(_aiStatusInfo.models) && _aiStatusInfo.models.length > 1);
  }
}

async function refreshAiHints(opts){
  const notifyMissing = !!(opts && opts.notifyMissing);
  const st = await loadAiStatus(true);
  renderAiModelSwitch(st);
  const dur = $("#aiDurHint");
  if (dur) dur.textContent = aiDurationText(currentFrames());
  const modeHint = $("#aiModeHint");
  if (modeHint) modeHint.textContent = MODE_NAMES[state.mode] || state.mode;
  const valid = state.photos.filter(isValidPhoto);
  let photoTxt = "无需参考图";
  if (state.mode === "ref") {
    if (!valid.length) photoTxt = "未选择（按通用结构生成）";
    else {
      const bound = valid.map((p, i) => ({ i: i + 1, v: voiceBound(p.name), pose: isPosePhotoName(p.name) })).filter(x => x.v && !x.pose);
      photoTxt = `已选 ${valid.length} 张` + (bound.length ? ` · ${bound.length} 张已绑定音色` : "");
    }
  } else if (state.mode === "i2v") {
    if (!valid.length) {
      photoTxt = "未选择首帧图";
    } else {
      const fv = voiceBound(valid[0].name);
      photoTxt = "已选首帧图（<Picture 1>）" + (fv ? " · 首帧模式不引用绑定音色" : "");
    }
  }
  const ph = $("#aiPhotoHint");
  if (ph) {
    ph.textContent = photoTxt;
    ph.classList.toggle("warn", state.mode !== "t2v" && !valid.length);
  }
  const refHint = $("#aiRefLibHint");
  const refCb = $("#aiUseRefLib");
  const rs = st.ref_status || {};
  const missing = Array.isArray(rs.missing_dirs) ? rs.missing_dirs : [];
  if (refHint) {
    refHint.classList.remove("ok", "warn");
    if (rs.ready) {
      if (missing.length) {
        refHint.textContent = `部分就绪（${rs.json_count || 0} JSON · ${rs.doc_count || 0} 文档 · ${missing.length} 个目录失效，点击重配）`;
        refHint.classList.add("warn");
      } else {
        refHint.textContent = `就绪（${rs.json_count || 0} JSON · ${rs.doc_count || 0} 文档）`;
        refHint.classList.add("ok");
      }
    } else if (missing.length) {
      refHint.textContent = `目录不存在（${missing.length} 个失效，点击重新配置）`;
      refHint.classList.add("warn");
    } else if ((rs.dirs || []).length) {
      refHint.textContent = "目录内无可用文件（点击配置）";
      refHint.classList.add("warn");
    } else {
      refHint.textContent = "未配置（不影响生成，点击配置）";
    }
  }
  if (refCb) {
    refCb.disabled = !rs.ready;
    refCb.checked = rs.ready ? loadAiUseRefPref() : false;
  }
  const poseHint = $("#aiPoseLibHint");
  const poseCb = $("#aiUsePoseLib");
  const ps = st.poselib_status || {};
  const poseUsable = !!ps.available && state.mode !== "t2v";
  if (poseHint) {
    poseHint.classList.remove("ok", "warn");
    if (state.mode === "t2v") {
      poseHint.textContent = "文生视频无需姿势图";
    } else if (ps.available) {
      poseHint.textContent = `就绪（${ps.group_count || 0} 组姿势）`;
      poseHint.classList.add("ok");
    } else {
      poseHint.textContent = "姿态库不可用";
      poseHint.classList.add("warn");
    }
  }
  if (poseCb) {
    poseCb.disabled = !poseUsable;
    poseCb.checked = poseUsable ? (typeof loadAiAutoPosePref === "function" ? loadAiAutoPosePref() : true) : false;
  }
  const matchBtn = $("#btnAiMatchPoses");
  if (matchBtn && !_aiGenerating && !_aiDescribing && !_aiMatchingPoses) {
    matchBtn.disabled = !poseUsable;
  }
  updateAiMergeHint();
  if (notifyMissing && missing.length) {
    uiToast(`检测到 ${missing.length} 个本地参考库目录不存在，可在「模型配置」中重新设置（不影响正常生成）`, "warn");
  }
  // 状态加载完成后刷新分段卡片上的姿势/音色提示（保留已填写的描述与现有提示词）
  if ($("#aiPromptModal") && $("#aiPromptModal").classList.contains("open") && $("#aiSegList") && $("#aiSegList").children.length) {
    renderAiSegCards();
  }
}

function aiExistingPromptOf(i){
  if (i === 1) return ($("#prompt").value || "").trim();
  const t = document.querySelector(`#chainPrompts textarea[data-seg="${i}"]`);
  return t ? (t.value || "").trim() : "";
}

// 该分段实际生效的参考图（与最终生成时一致），subject 即 <Picture N>/<Subject N> 编号
function aiSegPhotos(i){
  if (state.mode === "t2v") return [];
  let resolved;
  if (i === 1) resolved = state.mode === "ref" ? state.photos.slice(0, maxPhotos()) : state.photos.slice(0, 1);
  else resolved = resolveSegPhotos(i);
  const out = [];
  resolved.forEach((p, idx) => {
    if (!isValidPhoto(p)) return;
    const isPose = typeof isPosePhotoName === "function" ? isPosePhotoName(p.name) : false;
    const poseMeta = isPose && typeof getPosePhotoMeta === "function" ? getPosePhotoMeta(p.name) : null;
    const v = (state.mode === "ref" && !isPose) ? voiceBound(p.name) : null;
    out.push({
      subject: idx + 1,
      voice: v ? v.title : "",
      name: p.name || "",
      is_pose: isPose,
      pose_code: poseMeta ? (poseMeta.code || "") : "",
      pose_name: poseMeta ? (poseMeta.name || "") : "",
      pose_angle: poseMeta ? (poseMeta.angle || "") : "",
    });
  });
  return out;
}

function aiAutoPoseTagHtml(photos){
  if (state.mode === "t2v") return "";
  if ((photos || []).some(p => p.is_pose)) return "";
  if (typeof loadAiAutoPosePref !== "function" || !loadAiAutoPosePref()) return "";
  if (!_aiStatusInfo || !_aiStatusInfo.poselib_status || !_aiStatusInfo.poselib_status.available) return "";
  return `<span class="ai-seg-tag auto-pose" title="生成提示词前会先从本地姿态库为本段自动挑选姿势参考图；若未匹配成功会先询问是否继续">将自动匹配姿势</span>`;
}

function aiSegPhotoHtml(i){
  if (state.mode === "t2v") return `<span class="ai-seg-tag">无需参考图</span>`;
  const photos = aiSegPhotos(i);
  const autoPoseTag = aiAutoPoseTagHtml(photos);
  if (!photos.length) {
    return `<span class="ai-seg-tag warn">未选择${state.mode === "i2v" ? "首帧图" : "参考图"}（按通用结构生成）</span>${autoPoseTag}`;
  }
  if (state.mode === "i2v") {
    const p = photos[0];
    if (p.is_pose && typeof formatAiPoseTagText === "function") {
      const tip = formatAiPoseTagTitle(1, p.name);
      return `<span class="ai-seg-tag pose" title="${escapeHtml(tip)}">首帧：${escapeHtml(formatAiPoseTagText(1, p.name))}</span>`;
    }
    const fv = voiceBound(p.name);
    return `<span class="ai-seg-tag" title="${fv ? "已绑定音色：" + escapeHtml(fv.title) + "（首帧图模式不引用参考音色）" : "首帧图模式"}">首帧：&lt;Picture 1&gt;${fv ? " · 已绑定音色（首帧模式不引用）" : ""}</span>${autoPoseTag}`;
  }
  return photos.map(p => {
    if (p.is_pose && typeof formatAiPoseTagText === "function") {
      const tip = formatAiPoseTagTitle(p.subject, p.name);
      return `<span class="ai-seg-tag pose" title="${escapeHtml(tip)}">${escapeHtml(formatAiPoseTagText(p.subject, p.name))}</span>`;
    }
    const tip = `对应 <Subject ${p.subject}> · ${p.voice ? "已绑定音色：" + p.voice : "未绑定音色（AI 自动）"}`;
    return `<span class="ai-seg-tag ${p.voice ? "on" : ""}" title="${escapeHtml(tip)}">&lt;Picture ${p.subject}&gt;${p.voice ? " ♪" : ""}</span>`;
  }).join("") + autoPoseTag;
}

function applyAiSegExMeta(ta, len){
  const card = ta.closest(".ai-seg-card");
  if (!card) return;
  const btn = card.querySelector("[data-ai-gen-seg]");
  if (btn) btn.textContent = len ? "AI 修改本段" : "AI 生成本段";
  const optBtn = card.querySelector("[data-ai-opt-seg]");
  if (optBtn) optBtn.style.display = len ? "" : "none";
  const flag = card.querySelector(".ai-seg-ex-flag");
  if (flag) {
    flag.style.display = len ? "" : "none";
    flag.textContent = `已有提示词 ${len} 字`;
  }
  const sumLen = card.querySelector(".ai-seg-ex-len");
  if (sumLen) sumLen.textContent = len ? ` · 已有 ${len} 字` : " · 暂无";
  if (typeof updateAiOptimizeAllBtn === "function") updateAiOptimizeAllBtn();
}

function updateAiOptimizeAllBtn(){
  const btn = $("#btnAiOptimizeAll");
  if (!btn) return;
  const busy = _aiGenerating || _aiDescribing || _aiPreparing || (typeof _aiMatchingPoses !== "undefined" && _aiMatchingPoses);
  const exCount = Array.from(document.querySelectorAll("#aiSegList [data-ai-seg-existing]")).filter(ta => (ta.value || "").trim()).length;
  btn.disabled = !!busy || exCount === 0;
  btn.title = exCount
    ? `保留现有提示词的核心内容与设定，按 H3 规范优化全部 ${exCount} 个有提示词的分段（结果先暂存，不会直接覆盖原提示词）`
    : "当前没有现有提示词可优化；请先在分段中填写现有提示词或先生成提示词";
}

// 把 AI 弹框各段的「现有提示词」与当前提示词编辑器同步（保留用户手动改过的内容，除非 force）
function refreshAiSegExistingFromEditor(force){
  document.querySelectorAll("#aiSegList [data-ai-seg-existing]").forEach(ta => {
    if (!force && ta.dataset.dirty === "1") return;
    const i = parseInt(ta.dataset.aiSegExisting, 10);
    const text = aiExistingPromptOf(i);
    ta.value = text;
    delete ta.dataset.dirty;
    applyAiSegExMeta(ta, text.trim().length);
  });
}

const _aiSegDescCache = {};
const _aiSegExistingCache = {};
const _aiSegExistingDirty = {};

function renderAiSegCards(){
  const box = $("#aiSegList");
  if (!box) return;
  box.querySelectorAll("[data-ai-seg-desc]").forEach(t => { _aiSegDescCache[t.dataset.aiSegDesc] = t.value; });
  box.querySelectorAll("[data-ai-seg-existing]").forEach(t => {
    _aiSegExistingCache[t.dataset.aiSegExisting] = t.value;
    _aiSegExistingDirty[t.dataset.aiSegExisting] = t.dataset.dirty === "1";
  });
  const oldDesc = _aiSegDescCache, oldExisting = _aiSegExistingCache, oldExistingDirty = _aiSegExistingDirty;
  const rawVal = ($("#aiSegCount").value || "").trim();
  if (!rawVal) return;
  let n = parseInt(rawVal, 10);
  if (!Number.isFinite(n)) n = 1;
  n = Math.max(1, Math.min(20, n));
  const seamless = aiSeamlessMergeOn();
  const cont = !!state.chainContinue || seamless;
  let html = "";
  if (n > 1 && seamless) {
    html += `<div class="ai-merge-banner">分段视频合并已开启：将按一条连续长镜头规划全部 ${n} 段（第 2 段起精确承接上一段最后一帧，跨段不重复动作与台词）；应用结果时自动开启「取前段视频（段间衔接）」+「自动拼接成片」，渲染时一次性连续生成并精确切分为各段，段间零差异、零重叠，合并后像一次连续生成。</div>`;
  }
  for (let i = 1; i <= n; i++) {
    // 只有用户在当前弹框里手动改过的「现有提示词」才沿用缓存，否则始终从提示词编辑器读取最新值
    const existing = (i in oldExisting && oldExistingDirty[i]) ? oldExisting[i] : aiExistingPromptOf(i);
    const exLen = (existing || "").trim().length;
    const contTag = i === 1 ? "" : (cont ? `<span class="ai-seg-tag">${seamless ? "无缝接续上一段" : "接续上一段"}</span>` : `<span class="ai-seg-tag">独立生成</span>`);
    const ph = i === 1
      ? "描述第 1 段的画面：人物、动作、台词、镜头、光线、氛围…"
      : (cont ? `描述第 ${i} 段如何承接上一段（动作、镜头、台词）…` : `描述第 ${i} 段的内容（留空则默认自然承接上一段）…`);
    html += `<div class="ai-seg-card" data-ai-seg="${i}">
      <div class="ai-seg-head">
        <span class="ai-seg-title">第 ${i} 段</span>
        ${aiSegPhotoHtml(i)}
        ${contTag}
        <span class="ai-seg-tag">${escapeHtml(aiDurationText(currentFrames()))}</span>
        <span class="ai-seg-tag ai-seg-ex-flag" ${exLen ? "" : 'style="display:none"'}>已有提示词 ${exLen} 字</span>
      </div>
      <textarea data-ai-seg-desc="${i}" spellcheck="false" placeholder="${escapeHtml(ph)}">${escapeHtml(oldDesc[i] || "")}</textarea>
      <details class="ai-seg-existing">
        <summary>现有提示词<span class="ai-seg-ex-len">${exLen ? ` · 已有 ${exLen} 字` : " · 暂无"}</span></summary>
        <textarea data-ai-seg-existing="${i}" spellcheck="false" placeholder="暂无现有提示词；也可粘贴旧提示词作为修改基础…">${escapeHtml(existing)}</textarea>
      </details>
      <div class="ai-seg-acts">
        <button type="button" class="ai-ghost-btn" data-ai-desc-seg="${i}" title="根据整体描述与当前配置，让 AI 生成本段描述">✦ AI 生成描述</button>
        ${state.mode !== "t2v" ? `<button type="button" class="ai-ghost-btn" data-ai-pose-seg="${i}" title="${seamless ? "分段视频合并开启：从本地姿态库为全部分段匹配同一个姿势参考图，保持身体位置与机位连续" : `从本地姿态库为第 ${i} 段自动挑选并配置姿势参考图`}">✦ 匹配姿势</button>` : ""}
        <button type="button" class="ai-ghost-btn" data-ai-opt-seg="${i}" title="保留本段现有提示词的核心内容与设定，按 H3 规范优化表达、结构与台词（结果需点击应用）" ${exLen ? "" : 'style="display:none"'}>✦ AI 优化本段提示词</button>
        <span class="ai-seg-result" data-ai-seg-result="${i}"></span>
        <span class="ai-seg-status" data-ai-seg-status="${i}"></span>
        <button type="button" class="ai-mini-primary" data-ai-gen-seg="${i}">${exLen ? "AI 修改本段" : "AI 生成本段"}</button>
      </div>
    </div>`;
  }
  box.innerHTML = html;
  box.querySelectorAll("[data-ai-seg-desc]").forEach(ta => {
    enhancePromptEditor(ta, { title: `第 ${ta.dataset.aiSegDesc} 段描述` });
  });
  box.querySelectorAll("[data-ai-seg-existing]").forEach(ta => {
    enhancePromptEditor(ta, { title: `第 ${ta.dataset.aiSegExisting} 段现有提示词` });
  });
  box.querySelectorAll("[data-ai-gen-seg]").forEach(btn => {
    btn.onclick = () => runAiGenerate(parseInt(btn.dataset.aiGenSeg, 10));
  });
  box.querySelectorAll("[data-ai-desc-seg]").forEach(btn => {
    btn.onclick = () => runAiDescribe(parseInt(btn.dataset.aiDescSeg, 10));
  });
  box.querySelectorAll("[data-ai-pose-seg]").forEach(btn => {
    btn.onclick = () => {
      if (typeof runAiMatchPoses === "function") runAiMatchPoses(parseInt(btn.dataset.aiPoseSeg, 10));
    };
  });
  box.querySelectorAll("[data-ai-opt-seg]").forEach(btn => {
    btn.onclick = () => runAiOptimize(parseInt(btn.dataset.aiOptSeg, 10));
  });
  box.querySelectorAll("[data-ai-seg-existing]").forEach(ta => {
    ta.oninput = () => {
      ta.dataset.dirty = "1";
      applyAiSegExMeta(ta, ta.value.trim().length);
    };
  });
  const genBtn = $("#btnAiGenerate");
  if (genBtn) genBtn.textContent = n > 1 ? `按配置生成全部 ${n} 段` : "按配置生成提示词";
  _aiFailedSegs = _aiFailedSegs.filter(idx => idx >= 1 && idx <= n);
  updateAiResultIndicators();
  updateAiOptimizeAllBtn();
}

function aiResultKey(target){
  return String(target === undefined ? "all" : target);
}

function syncAiResultEdit(){
  if (_aiResultTarget === null || _aiResultTarget === undefined) return;
  const key = aiResultKey(_aiResultTarget);
  const r = _aiResultCache[key];
  const ta = $("#aiResult");
  if (r && ta) r.text = ta.value || "";
}

function aiVoiceNoteHtml(r){
  const vrefs = Array.isArray(r && r.voice_refs) ? r.voice_refs : [];
  if (!vrefs.length) return "";
  const bySeg = {};
  vrefs.forEach(v => {
    const seg = parseInt(v.segment, 10) || 1;
    (bySeg[seg] = bySeg[seg] || []).push(v);
  });
  const segKeys = Object.keys(bySeg).map(Number).sort((a, b) => a - b);
  const multi = segKeys.length > 1;
  const parts = segKeys.map(seg => {
    const items = bySeg[seg].map(v => `&lt;Subject ${escapeHtml(v.subject)}&gt;「${escapeHtml(v.voice)}」`).join("、");
    return multi ? `第 ${seg} 段 ${items}` : items;
  });
  return `<div class="ai-voice-note"><span class="ai-voice-main">♪ 参考音色：${parts.join("；")}</span>`
    + `<span class="ai-voice-sub">渲染时由程序按每段实际参考图自动注入 &lt;Audio N&gt; 音色定义块，生成文本中不显示属正常现象。</span></div>`;
}

function renderAiValidationBox(r){
  const box = $("#aiValidationBox");
  if (!box) return;
  if (!r) { box.hidden = true; box.innerHTML = ""; return; }
  const warns = Array.isArray(r.warnings) ? r.warnings.slice() : [];
  if (r.frames && parseInt(r.frames, 10) !== currentFrames()) {
    const rf = parseInt(r.frames, 10), cf = currentFrames();
    warns.push(`提示词按 ${rf} 帧（${(rf/24).toFixed(1)} 秒）生成，当前渲染时长为 ${cf} 帧（${(cf/24).toFixed(1)} 秒）；时长不一致可能导致台词重复或语速异常，建议按当前时长重新生成/优化提示词`);
  }
  const refUsed = r.ref_used || {};
  const sources = Array.isArray(refUsed.sources) ? refUsed.sources : [];
  const refHtml = sources.length
    ? `<span class="ai-ref-badge" title="${escapeHtml(sources.join("、"))}">已参考：${escapeHtml(sources.slice(0, 3).join("、"))}${sources.length > 3 ? ` 等 ${sources.length} 项` : ""}</span>`
    : "";
  const poseWarn = warns.some(w => /姿势参考图|姿势\/机位/.test(w));
  const poseActHtml = poseWarn
    ? `<button type="button" class="ai-val-act" id="btnAiRetryPose" title="重新生成一次，让 AI 在提示词中明确引用姿势参考图">重新生成一次</button>`
    : "";
  box.className = "ai-val-box " + (warns.length ? "warn" : "ok");
  const badge = warns.length ? `⚠ H3 规范提醒（${warns.length} 项）` : "✓ H3 规范校验通过";
  const listHtml = warns.length
    ? `<ul class="ai-val-list">${warns.map(w => `<li>${escapeHtml(w)}</li>`).join("")}</ul>`
    : "";
  box.innerHTML = `<div class="ai-val-head"><span class="ai-val-badge">${badge}</span><span class="ai-val-head-right">${poseActHtml}${refHtml}</span></div>${listHtml}${aiVoiceNoteHtml(r)}`;
  const retryPose = box.querySelector("#btnAiRetryPose");
  if (retryPose) retryPose.onclick = () => { if (!_aiGenerating && !_aiDescribing) runAiGenerate(_aiResultTarget || "all"); };
  box.hidden = false;
}

// 打开某个目标（"all" 或分段号）已缓存的生成结果
function openAiResultFor(target){
  const key = aiResultKey(target);
  const r = _aiResultCache[key];
  if (!r) return false;
  if (aiResultKey(_aiResultTarget) !== key) syncAiResultEdit();
  _aiResultTarget = key === "all" ? "all" : parseInt(key, 10);
  _aiLastResultKey = key;
  const ta = $("#aiResult");
  if (ta) ta.value = r.text || "";
  const label = $("#aiResultLabel");
  if (label) label.textContent = r.label || "生成结果";
  renderAiValidationBox(r);
  showAiResultView(true);
  updateAiResultIndicators();
  return true;
}

function setAiSegStatus(segIdx, text, cls, title){
  const el = document.querySelector(`[data-ai-seg-status="${segIdx}"]`);
  if (!el) return;
  el.textContent = text || "";
  el.classList.remove("run", "ok", "err");
  if (cls) el.classList.add(cls);
  if (title) el.title = title;
  else el.removeAttribute("title");
}

function updateAiRetryFailedBtn(){
  const btn = $("#btnAiRetryFailed");
  if (!btn) return;
  const cnt = _aiFailedSegs.length;
  btn.hidden = cnt === 0;
  if (cnt > 0) btn.textContent = `重试失败段 (${cnt})`;
}

function buildCombinedAiResult(segs, modelName){
  if (!Array.isArray(segs) || !segs.length) return null;
  const parts = [];
  const warnings = [];
  const warnSeen = new Set();
  const sources = [];
  const srcSeen = new Set();
  const voiceRefs = [];
  const voiceSeen = new Set();
  let refChars = 0;
  for (const s of segs) {
    const r = _aiResultCache[String(s.index)];
    if (!r || !String(r.text || "").trim()) return null;
    parts.push(`--- 第${s.index}段 ---\n${String(r.text || "").trim()}`);
    for (const w of (Array.isArray(r.warnings) ? r.warnings : [])) {
      if (!warnSeen.has(w)) { warnSeen.add(w); warnings.push(w); }
    }
    const ru = r.ref_used || {};
    for (const src of (Array.isArray(ru.sources) ? ru.sources : [])) {
      if (!srcSeen.has(src)) { srcSeen.add(src); sources.push(src); }
    }
    for (const v of (Array.isArray(r.voice_refs) ? r.voice_refs : [])) {
      const vk = `${v.segment}|${v.subject}|${v.voice}`;
      if (!voiceSeen.has(vk)) { voiceSeen.add(vk); voiceRefs.push(v); }
    }
    if (Number.isFinite(ru.chars)) refChars = Math.max(refChars, ru.chars);
  }
  const combined = {
    text: parts.join("\n\n"),
    label: `全部 ${segs.length} 段提示词`,
    model: modelName || "",
    warnings,
    ref_used: { sources, chars: refChars },
    voice_refs: voiceRefs,
    frames: (segs[0] && _aiResultCache[String(segs[0].index)] && _aiResultCache[String(segs[0].index)].frames) || currentFrames(),
    applied: false,
  };
  _aiResultCache["all"] = combined;
  return combined;
}

// 刷新分段卡片上的结果状态（已生成 · 查看 / 已应用）与底部「查看生成结果」按钮
function updateAiDirectApplyBtn(){
  const btn = $("#btnAiApplyAllDirect");
  if (!btn) return;
  const keys = Object.keys(_aiResultCache).filter(k => _aiResultCache[k] && String(_aiResultCache[k].text || "").trim());
  const has = keys.length > 0;
  btn.hidden = !has;
  const busy = _aiGenerating || _aiDescribing || _aiPreparing || (typeof _aiMatchingPoses !== "undefined" && _aiMatchingPoses);
  btn.disabled = !!busy;
  if (!has) return;
  const allOpt = keys.every(k => _aiResultCache[k].optimize);
  btn.textContent = allOpt ? "应用全部优化结果" : "应用全部结果";
  btn.title = `跳过结果预览，直接把 ${keys.length} 个已${allOpt ? "优化" : "生成"}结果写回主界面提示词（会先弹窗确认）`;
}

function updateAiResultIndicators(){
  const keys = Object.keys(_aiResultCache);
  const viewBtn = $("#btnAiViewResult");
  if (viewBtn) {
    const has = keys.length > 0;
    viewBtn.hidden = !has;
  }
  updateAiDirectApplyBtn();
  updateAiRetryFailedBtn();
  document.querySelectorAll("#aiSegList [data-ai-seg-result]").forEach(el => {
    const i = el.dataset.aiSegResult;
    const r = _aiResultCache[i];
    if (!r) { el.innerHTML = ""; return; }
    if (r.applied) {
      el.innerHTML = `<span class="ai-result-link done" title="第 ${i} 段结果已应用到提示词">已应用</span>`;
    } else {
      const doneLabel = r.optimize ? "已优化 · 查看" : "已生成 · 查看";
      el.innerHTML = `<button type="button" class="ai-result-link" data-ai-view-seg="${i}" title="查看第 ${i} 段${r.optimize ? "优化" : "生成"}的结果">${doneLabel}</button>`;
      const btn = el.querySelector("[data-ai-view-seg]");
      if (btn) btn.onclick = () => openAiResultFor(i);
    }
  });
}

// 切换配置视图 / 结果视图
function showAiResultView(show){
  const on = !!show;
  const cfg = $("#aiConfigView"), res = $("#aiResultView");
  if (cfg) cfg.hidden = on;
  if (res) res.hidden = !on;
  const ca = $("#aiConfigActs"), ra = $("#aiResultActs");
  if (ca) ca.hidden = on;
  if (ra) ra.hidden = !on;
}

function setAiFullscreen(on){
  const mask = $("#aiPromptModal");
  if (!mask) return;
  const active = !!on;
  mask.classList.toggle("ai-fullscreen", active);
  const btn = $("#btnAiFullscreen");
  if (btn) {
    btn.textContent = active ? "⤡ 退出全屏" : "⤢ 全屏";
    btn.title = active ? "退出全屏" : "全屏显示";
    btn.setAttribute("aria-pressed", active ? "true" : "false");
    btn.setAttribute("aria-label", active ? "退出全屏" : "全屏显示");
  }
}

function toggleAiFullscreen(){
  const mask = $("#aiPromptModal");
  if (!mask) return;
  setAiFullscreen(!mask.classList.contains("ai-fullscreen"));
}

function openAiPromptModal(){
  setAiFullscreen(false);
  if (_aiCacheMode && _aiCacheMode !== state.mode) {
    _aiResultCache = {};
    _aiLastResultKey = "";
    _aiResultTarget = "all";
    _aiFailedSegs = [];
  }
  _aiCacheMode = state.mode;
  const seg = $("#aiSegCount");
  if (seg) seg.value = currentChainSegs();
  const mergeCb = $("#aiMergeSegments");
  if (mergeCb) mergeCb.checked = loadAiMergePref();
  updateAiMergeHint();
  const status = $("#aiStatus");
  if (status) status.textContent = "";
  showAiResultView(false);
  renderAiSegCards();
  refreshAiSegExistingFromEditor(false);
  refreshAiHints({ notifyMissing: true });
  if (typeof refreshAiGlobalHistoryCount === "function") refreshAiGlobalHistoryCount();
  updateAiResultIndicators();
  $("#aiPromptModal").classList.add("open");
  setTimeout(() => { const inp = $("#aiInstruction"); if (inp) inp.focus(); }, 60);
}

function closeAiPromptModal(){
  if (_aiAbortCtrl) {
    try { _aiAbortCtrl.abort(); } catch(e) {}
    _aiAbortCtrl = null;
  }
  const m = $("#aiPromptModal");
  if (m) m.classList.remove("open");
  setAiFullscreen(false);
}

async function resetAiPromptModal(){
  if (_aiGenerating || _aiDescribing || _aiPreparing || (typeof _aiMatchingPoses !== "undefined" && _aiMatchingPoses)) {
    uiToast("AI 正在处理中，请稍候或先取消后再重置", "warn");
    return;
  }
  const ok = await uiConfirm({
    title: "重置 AI 生成提示词",
    desc: "将清空整体描述、各分段描述与已生成结果，风格规范与选项恢复默认，段数恢复为当前设置。",
    note: "只影响当前 AI 生成提示词弹窗，不会修改主界面的提示词编辑器内容；各段「现有提示词」会重新读取主界面当前提示词。",
    tone: "warn",
    danger: false,
    okText: "确认重置",
    cancelText: "取消",
  });
  if (!ok) return;

  const instr = $("#aiInstruction");
  if (instr) instr.value = "";
  const segCount = $("#aiSegCount");
  if (segCount) segCount.value = currentChainSegs();
  const preset = $("#aiStylePreset");
  if (preset) preset.value = "standard";

  // 清空弹窗内的分段描述与现有提示词编辑，使「现有提示词」重新从主界面编辑器读取
  document.querySelectorAll("#aiSegList [data-ai-seg-desc]").forEach(ta => { ta.value = ""; });
  document.querySelectorAll("#aiSegList [data-ai-seg-existing]").forEach(ta => {
    ta.value = "";
    delete ta.dataset.dirty;
  });
  Object.keys(_aiSegDescCache).forEach(k => delete _aiSegDescCache[k]);
  Object.keys(_aiSegExistingCache).forEach(k => delete _aiSegExistingCache[k]);
  Object.keys(_aiSegExistingDirty).forEach(k => delete _aiSegExistingDirty[k]);

  // 清空生成结果缓存并回到配置视图
  _aiResultCache = {};
  _aiResultTarget = "all";
  _aiLastResultKey = "";
  _aiFailedSegs = [];
  _aiCacheMode = state.mode;
  const resTa = $("#aiResult");
  if (resTa) resTa.value = "";
  renderAiValidationBox(null);
  showAiResultView(false);
  renderAiSegCards();
  refreshAiSegExistingFromEditor(true);

  // 选项恢复默认
  const refCb = $("#aiUseRefLib");
  if (refCb && !refCb.disabled) { refCb.checked = true; saveAiUseRefPref(true); }
  const poseCb = $("#aiUsePoseLib");
  if (poseCb && !poseCb.disabled) {
    poseCb.checked = true;
    if (typeof saveAiAutoPosePref === "function") saveAiAutoPosePref(true);
  }
  const mergeCb = $("#aiMergeSegments");
  if (mergeCb) { mergeCb.checked = true; saveAiMergePref(true); }
  updateAiMergeHint();
  refreshAiHints();
  updateAiResultIndicators();
  const st = $("#aiStatus");
  if (st) st.textContent = "已重置当前 AI 生成提示词配置";
  uiToast("已重置 AI 生成提示词界面", "ok");
}

function readAiSegments(){
  const box = $("#aiSegList");
  let n = parseInt($("#aiSegCount").value, 10);
  if (!Number.isFinite(n)) n = 1;
  n = Math.max(1, Math.min(20, n));
  const segs = [];
  for (let i = 1; i <= n; i++) {
    const d = box ? box.querySelector(`[data-ai-seg-desc="${i}"]`) : null;
    const e = box ? box.querySelector(`[data-ai-seg-existing="${i}"]`) : null;
    segs.push({
      index: i,
      instruction: d ? d.value.trim() : "",
      existing: e ? e.value.trim() : "",
      photos: aiSegPhotos(i),
      continue_from_prev: i > 1 && (!!state.chainContinue || aiSeamlessMergeOn()),
    });
  }
  return segs;
}

function collectAiPayload(target){
  const presetEl = $("#aiStylePreset");
  const refCb = $("#aiUseRefLib");
  const seamless = aiSeamlessMergeOn();
  return {
    global_instruction: $("#aiInstruction").value.trim(),
    mode: state.mode,
    frames: currentFrames(),
    chain_continue: !!state.chainContinue || seamless,
    merge: !!state.merge || seamless,
    merge_segments: seamless,
    style_preset: presetEl ? presetEl.value : "standard",
    use_ref_lib: refCb ? (refCb.checked && !refCb.disabled) : false,
    target: target === undefined ? "all" : target,
    segments: readAiSegments(),
  };
}

function setAiBusyUI(busy){
  const dis = !!busy;
  ["#btnAiGenerate", "#btnAiRetryFailed", "#btnAiMatchPoses", "#btnAiGenDescs", "#btnAiOptimizeAll", "#btnAiGenGlobal", "#btnAiRegenerate", "#btnAiApply", "#btnAiApplyAllDirect", "#btnAiReset"].forEach(sel => {
    const el = $(sel);
    if (el) el.disabled = dis;
  });
  document.querySelectorAll("#aiSegList [data-ai-gen-seg], #aiSegList [data-ai-desc-seg], #aiSegList [data-ai-pose-seg], #aiSegList [data-ai-opt-seg]").forEach(b => { b.disabled = dis; });
  if (!dis && typeof updateAiOptimizeAllBtn === "function") updateAiOptimizeAllBtn();
  if (!dis && typeof updateAiDirectApplyBtn === "function") updateAiDirectApplyBtn();
}

function setAiGeneratingBusy(busy, target, optimize){
  _aiGenerating = !!busy;
  setAiBusyUI(busy);
  if (!busy) return;
  const verb = optimize ? "优化" : "生成";
  if (target === "all") {
    const st = $("#aiStatus");
    if (st) st.textContent = `AI ${verb}中（全部段），请稍候…`;
  } else if (Array.isArray(target)) {
    const st = $("#aiStatus");
    if (st) st.textContent = `AI 逐段${verb}中（0/${target.length} 段）…`;
  } else {
    setAiSegStatus(target, `AI ${verb}中…`, "run");
    const st = $("#aiStatus");
    if (st) st.textContent = `正在${verb}第 ${target} 段…`;
  }
}

async function runAiDescribe(target){
  if (_aiDescribing || _aiGenerating || _aiPreparing || (typeof _aiMatchingPoses !== "undefined" && _aiMatchingPoses)) return;
  const payload = collectAiPayload(target);
  const hasCtx = payload.global_instruction || payload.segments.some(s => s.instruction || s.existing);
  if (!hasCtx) {
    uiToast(target === "global"
      ? "请先填写任一分段描述或现有提示词，再生成整体描述"
      : "请先填写整体描述，或至少填写某一段的描述/现有提示词", "warn");
    return;
  }
  let confirmOpts = null;
  if (target === "global") {
    if (payload.global_instruction) {
      confirmOpts = {
        title: "重新生成整体描述",
        desc: "将用 AI 生成的全局要求覆盖当前整体描述，是否继续？",
        danger: false,
        tone: "warn",
        okText: "继续生成",
      };
    }
  } else {
    const targets = target === "all" ? payload.segments : payload.segments.filter(s => s.index === target);
    if (targets.some(s => s.instruction)) {
      confirmOpts = {
        title: target === "all" ? "重新生成全部分段描述" : `重新生成第 ${target} 段描述`,
        desc: target === "all"
          ? "将用 AI 生成的描述覆盖已填写的分段描述（空段会按配置补全），是否继续？"
          : `将用 AI 生成的描述覆盖第 ${target} 段当前已填写的描述，是否继续？`,
        danger: false,
        tone: "warn",
        okText: "继续生成",
      };
    }
  }
  if (confirmOpts) {
    const ok = await uiConfirm(confirmOpts);
    if (!ok) return;
  }
  _aiDescribing = true;
  setAiBusyUI(true);
  if (target !== "global" && payload.global_instruction && typeof recordAiGlobalHistory === "function") {
    recordAiGlobalHistory(payload.global_instruction, "used");
  }
  const st = $("#aiStatus");
  if (st) st.textContent = target === "global"
    ? "AI 正在生成整体描述，请稍候…"
    : (target === "all" ? "AI 正在生成全部分段描述，请稍候…" : `AI 正在生成第 ${target} 段描述，请稍候…`);
  try {
    _aiAbortCtrl = new AbortController();
    const res = await fetch("/api/ai/describe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: _aiAbortCtrl.signal,
    });
    const data = await res.json();
    if (data.error) {
      uiToast(data.error, "error");
      if (st) st.textContent = "生成描述失败";
      return;
    }
    if (target === "global") {
      const d = (data.descriptions || [])[0];
      const text = d ? String(d.text || "").trim() : "";
      if (!text) { uiToast("未获取到有效的整体描述", "warn"); return; }
      $("#aiInstruction").value = text;
      if (typeof recordAiGlobalHistory === "function") recordAiGlobalHistory(text, "ai");
      if (st) st.textContent = `整体描述已生成 · ${data.model || ""}`;
      uiToast("整体描述已生成，可继续编辑", "ok");
      return;
    }
    let cnt = 0;
    (data.descriptions || []).forEach(d => {
      const ta = document.querySelector(`[data-ai-seg-desc="${d.index}"]`);
      if (ta) { ta.value = d.text || ""; cnt++; }
    });
    if (!cnt) { uiToast("未获取到有效的分段描述", "warn"); return; }
    if (st) st.textContent = target === "all" ? `已生成 ${cnt} 段描述 · ${data.model || ""}` : `第 ${target} 段描述已生成 · ${data.model || ""}`;
    uiToast(target === "all" ? `已生成 ${cnt} 段描述，可编辑后再生成提示词` : `第 ${target} 段描述已生成`, "ok");
  } catch(e) {
    if (e && e.name === "AbortError") {
      if (st) st.textContent = "已取消生成";
      return;
    }
    uiToast("AI 生成描述失败：" + e, "error");
    if (st) st.textContent = "生成描述失败";
  } finally {
    _aiAbortCtrl = null;
    _aiDescribing = false;
    setAiBusyUI(false);
  }
}

async function runAiGenerateBatch(payload, targetIndices, opts){
  const total = targetIndices.length;
  if (!total) return;
  const optimize = !!(opts && opts.optimize);
  const verb = optimize ? "优化" : "生成";
  _aiLastOptimize = optimize;
  delete _aiResultCache["all"];
  const st = $("#aiStatus");
  showAiResultView(false);
  setAiGeneratingBusy(true, targetIndices, optimize);
  targetIndices.forEach(idx => setAiSegStatus(idx, "排队中…", "run"));

  const ctrl = new AbortController();
  _aiAbortCtrl = ctrl;
  const active = new Set();
  const failedList = [];
  let doneCount = 0;
  let okCount = 0;
  let lastModel = "";
  let aborted = false;
  let nextPos = 0;

  const updateBatchStatus = () => {
    if (!st) return;
    const act = Array.from(active).sort((a, b) => a - b);
    const actText = act.length ? `（进行中：第 ${act.join("、")} 段）` : "";
    const failText = failedList.length ? ` · 失败 ${failedList.length}` : "";
    st.textContent = `AI 逐段${verb}中：已完成 ${doneCount}/${total} 段${failText}${actText}…`;
  };
  updateBatchStatus();

  const worker = async () => {
    while (true) {
      if (ctrl.signal.aborted) { aborted = true; return; }
      const pos = nextPos++;
      if (pos >= total) return;
      const segIdx = targetIndices[pos];
      active.add(segIdx);
      setAiSegStatus(segIdx, `AI ${verb}中…`, "run");
      updateBatchStatus();
      try {
        const res = await fetch("/api/ai/prompt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(Object.assign({}, payload, { target: segIdx })),
          signal: ctrl.signal,
        });
        let data = {};
        try { data = await res.json(); } catch (_) {}
        if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
        const key = String(segIdx);
        _aiCacheMode = state.mode;
        _aiResultCache[key] = {
          text: data.prompt || "",
          label: optimize ? `第 ${segIdx} 段优化提示词` : `第 ${segIdx} 段提示词`,
          model: data.model || "",
          warnings: Array.isArray(data.warnings) ? data.warnings : [],
          ref_used: data.ref_used || { sources: [], chars: 0 },
          voice_refs: (Array.isArray(data.voice_refs) ? data.voice_refs : []).filter(v => parseInt(v.segment, 10) === segIdx),
          frames: payload.frames,
          optimize: optimize,
          applied: false,
        };
        if (data.model) lastModel = data.model;
        okCount++;
        _aiFailedSegs = _aiFailedSegs.filter(x => x !== segIdx);
        setAiSegStatus(segIdx, `${verb}完成`, "ok");
        updateAiResultIndicators();
      } catch (e) {
        if (ctrl.signal.aborted || (e && e.name === "AbortError")) {
          aborted = true;
          setAiSegStatus(segIdx, "已取消");
          return;
        }
        const errMsg = (e && e.message) ? e.message : String(e);
        failedList.push({ index: segIdx, error: errMsg });
        setAiSegStatus(segIdx, `${verb}失败`, "err", errMsg);
      } finally {
        active.delete(segIdx);
        if (!aborted) {
          doneCount++;
          updateBatchStatus();
        }
      }
    }
  };

  try {
    const workerCount = Math.min(AI_BATCH_CONCURRENCY, total);
    await Promise.all(Array.from({ length: workerCount }, () => worker()));
  } finally {
    _aiAbortCtrl = null;
    setAiGeneratingBusy(false, targetIndices);
  }

  // 把未执行的排队状态清理掉
  targetIndices.forEach(idx => {
    const el = document.querySelector(`[data-ai-seg-status="${idx}"]`);
    if (el && (el.textContent === "排队中…" || el.textContent === "AI 生成中…" || el.textContent === "AI 优化中…")) {
      setAiSegStatus(idx, aborted ? "已取消" : "");
    }
  });

  const failedSet = new Set(_aiFailedSegs);
  failedList.forEach(f => failedSet.add(f.index));
  _aiFailedSegs = Array.from(failedSet).sort((a, b) => a - b);
  updateAiResultIndicators();

  if (aborted) {
    if (st) st.textContent = okCount > 0 ? `已取消${verb}（已完成 ${okCount} 段并已暂存）` : `已取消${verb}`;
    if (okCount > 0) uiToast(`已取消，已完成的 ${okCount} 段结果已暂存`, "info");
    return;
  }

  if (!failedList.length) {
    const combined = buildCombinedAiResult(payload.segments, lastModel);
    if (combined) {
      if (optimize) {
        combined.label = `全部 ${payload.segments.length} 段优化提示词`;
        combined.optimize = true;
      }
      openAiResultFor("all");
      if (st) st.textContent = `${verb}完成（共 ${payload.segments.length} 段）· ${lastModel}`;
      uiToast(optimize ? `AI 提示词已全部优化（共 ${payload.segments.length} 段）` : `AI 提示词已全部生成（共 ${payload.segments.length} 段）`, "ok");
    } else {
      if (st) st.textContent = `已完成 ${okCount} 段${verb} · ${lastModel}`;
      uiToast(optimize ? `已完成 ${okCount} 段提示词优化` : `已完成 ${okCount} 段提示词生成`, "ok");
    }
    return;
  }

  failedList.sort((a, b) => a.index - b.index);
  if (st) st.textContent = `完成 ${okCount}/${total} 段，${failedList.length} 段失败（可点击「重试失败段」）`;
  const lines = failedList.slice(0, 8).map(f => `第 ${f.index} 段：${f.error}`);
  if (failedList.length > 8) lines.push(`… 另有 ${failedList.length - 8} 段失败`);
  const resultLinkText = optimize ? "已优化 · 查看" : "已生成 · 查看";
  const head = okCount > 0
    ? `本次已成功保留 ${okCount} 段结果（可在各分段卡片点「${resultLinkText}」），以下 ${failedList.length} 段${verb}失败：`
    : `以下 ${failedList.length} 段${verb}失败：`;
  uiAlert({
    title: okCount > 0 ? `部分分段${verb}失败` : `AI ${optimize ? "优化" : "生成"}提示词失败`,
    desc: head + "\n" + lines.join("\n"),
    note: "可直接点击底部「重试失败段」只重试失败的分段，无需全部重来。",
    type: "error",
  });
}

async function runAiGenerate(target, opts){
  if (_aiGenerating || _aiDescribing || _aiPreparing || (typeof _aiMatchingPoses !== "undefined" && _aiMatchingPoses)) return;
  const optimize = !!(opts && opts.optimize);
  const verb = optimize ? "优化" : "生成";
  _aiLastOptimize = optimize;
  let payload = collectAiPayload(target);
  if (optimize) payload.optimize = true;
  if (optimize) {
    if (target === "all") {
      const missing = payload.segments.filter(s => !s.existing).map(s => s.index);
      if (missing.length) {
        uiToast(`第 ${missing.join("、")} 段暂无现有提示词，无法优化全部`, "warn");
        return;
      }
    } else {
      const s = payload.segments.find(x => x.index === target);
      if (!s || !s.existing) {
        uiToast(`第 ${target} 段暂无现有提示词，无法优化`, "warn");
        return;
      }
    }
  } else if (!payload.global_instruction) {
    if (target === "all") {
      if (!payload.segments.some(s => s.instruction || s.existing)) {
        uiToast("请填写整体描述，或至少配置一个分段的描述/现有提示词", "warn");
        return;
      }
    } else {
      const s = payload.segments.find(x => x.index === target);
      if (s && !s.instruction && !s.existing) {
        uiToast(`请填写第 ${target} 段的描述，或展开填写现有提示词`, "warn");
        return;
      }
    }
  }
  if (!optimize && payload.global_instruction && typeof recordAiGlobalHistory === "function") {
    recordAiGlobalHistory(payload.global_instruction, "used");
  }
  // 若勾选「自动匹配姿势库参考图」，先为尚未配置姿势图的目标分段自动挑选对应姿势参考图（优化现有提示词时不改动参考图配置）
  const autoPoseCb = $("#aiUsePoseLib");
  if (!optimize && autoPoseCb && autoPoseCb.checked && !autoPoseCb.disabled && state.mode !== "t2v" && typeof runAiMatchPoses === "function") {
    const wantSegs = target === "all" ? payload.segments.map(s => s.index) : [parseInt(target, 10)];
    const missingPoseSegs = wantSegs.filter(idx => Number.isFinite(idx) && typeof segHasPosePhoto === "function" && !segHasPosePhoto(idx));
    if (missingPoseSegs.length) {
      _aiPreparing = true;
      let abortPrepare = false;
      try {
        const mRes = await runAiMatchPoses(missingPoseSegs, { silent: true });
        if (mRes === "aborted" || !$("#aiPromptModal").classList.contains("open")) return;
        const requested = missingPoseSegs.length;
        const matched = (mRes && typeof mRes === "object") ? (parseInt(mRes.matched, 10) || 0) : (mRes ? requested : 0);
        const err = (mRes && typeof mRes === "object" && mRes.error) ? mRes.error : "";
        const stillMissing = missingPoseSegs.filter(idx => typeof segHasPosePhoto !== "function" || !segHasPosePhoto(idx));
        if (stillMissing.length) {
          const ok = await uiConfirm({
            title: "姿势参考图未完全匹配",
            desc: `已开启「自动匹配姿势库参考图」，但第 ${stillMissing.join("、")} 段未能匹配到姿势参考图`
              + (err ? `（${err}）` : "") + "。\n继续生成时这些分段将按普通参考图生成，不包含姿势参考内容。",
            note: "可先取消并点击「✦ 匹配姿势」重试，或取消勾选「自动匹配姿势库参考图」后再生成。",
            tone: "warn",
            danger: false,
            okText: "仍然继续生成",
            cancelText: "取消",
          });
          if (!ok) {
            abortPrepare = true;
            const st = $("#aiStatus");
            if (st) st.textContent = "已取消生成（姿势参考图未匹配）";
          }
        } else if (matched > 0) {
          uiToast(`已自动为 ${matched} 个分段匹配姿势参考图`, "ok");
        }
        if (!$("#aiPromptModal").classList.contains("open")) abortPrepare = true;
      } finally {
        _aiPreparing = false;
      }
      if (abortPrepare) return;
      // 重新采集已更新的分段参考图配置
      payload = collectAiPayload(target);
    }
  }
  if (target === "all" && payload.segments.length > AI_BATCH_THRESHOLD && !aiSeamlessMergeOn()) {
    _aiFailedSegs = [];
    updateAiRetryFailedBtn();
    return runAiGenerateBatch(payload, payload.segments.map(s => s.index), { optimize });
  }
  setAiGeneratingBusy(true, target, optimize);
  try {
    _aiAbortCtrl = new AbortController();
    const res = await fetch("/api/ai/prompt", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: _aiAbortCtrl.signal,
    });
    const data = await res.json();
    if (data.error) {
      uiToast(data.error, "error");
      const st = $("#aiStatus");
      if (st) st.textContent = `${verb}失败`;
      if (target !== "all") {
        setAiSegStatus(target, `${verb}失败`, "err", data.error);
      }
      return;
    }
    const key = aiResultKey(target);
    const labelText = target === "all"
      ? (optimize ? `全部 ${data.segments || payload.segments.length} 段优化提示词` : `全部 ${data.segments || payload.segments.length} 段提示词`)
      : (optimize ? `第 ${target} 段优化提示词` : `第 ${target} 段提示词`);
    _aiCacheMode = state.mode;
    _aiResultCache[key] = {
      text: data.prompt || "",
      label: labelText,
      model: data.model || "",
      warnings: Array.isArray(data.warnings) ? data.warnings : [],
      ref_used: data.ref_used || { sources: [], chars: 0 },
      voice_refs: Array.isArray(data.voice_refs) ? data.voice_refs : [],
      frames: payload.frames,
      optimize: optimize,
      applied: false,
    };
    if (target !== "all") {
      _aiFailedSegs = _aiFailedSegs.filter(x => x !== target);
    } else {
      _aiFailedSegs = [];
    }
    _aiLastResultKey = key;
    _aiResultTarget = target;
    $("#aiResult").value = data.prompt || "";
    const label = $("#aiResultLabel");
    if (label) label.textContent = labelText;
    renderAiValidationBox(_aiResultCache[key]);
    showAiResultView(true);
    updateAiResultIndicators();
    const st = $("#aiStatus");
    if (target === "all") {
      if (st) st.textContent = `${verb}完成 · ${data.model || ""}`;
      uiToast(optimize ? "AI 提示词优化完成" : "AI 提示词已生成", "ok");
    } else {
      setAiSegStatus(target, `${verb}完成`, "ok");
      if (st) st.textContent = `第 ${target} 段${verb}完成 · ${data.model || ""}`;
      uiToast(optimize ? `第 ${target} 段提示词已优化` : `第 ${target} 段提示词已生成`, "ok");
    }
  } catch(e) {
    if (e && e.name === "AbortError") {
      const st = $("#aiStatus");
      if (st) st.textContent = `已取消${verb}`;
      if (target !== "all") {
        setAiSegStatus(target, "已取消");
      }
      return;
    }
    uiToast((optimize ? "AI 优化失败：" : "AI 生成失败：") + e, "error");
    const st = $("#aiStatus");
    if (st) st.textContent = `${verb}失败`;
  } finally {
    _aiAbortCtrl = null;
    setAiGeneratingBusy(false, target);
    if (target !== "all") {
      const cs = document.querySelector(`[data-ai-seg-status="${target}"]`);
      if (cs && (cs.textContent === "AI 生成中…" || cs.textContent === "AI 优化中…")) setAiSegStatus(target, `${verb}失败`, "err");
    }
  }
}

function retryFailedAiSegments(){
  if (_aiGenerating || _aiDescribing || !_aiFailedSegs.length) return;
  const optimize = !!_aiLastOptimize;
  const payload = collectAiPayload("all");
  if (optimize) payload.optimize = true;
  const validSet = new Set(payload.segments.map(s => s.index));
  const targets = _aiFailedSegs.filter(idx => {
    if (!validSet.has(idx)) return false;
    if (!optimize) return true;
    const s = payload.segments.find(x => x.index === idx);
    return !!(s && s.existing);
  });
  if (!targets.length) {
    _aiFailedSegs = [];
    updateAiRetryFailedBtn();
    return;
  }
  return runAiGenerateBatch(payload, targets, { optimize });
}

async function runAiOptimize(target){
  if (_aiGenerating || _aiDescribing || _aiPreparing || (typeof _aiMatchingPoses !== "undefined" && _aiMatchingPoses)) return;
  const payload = collectAiPayload(target);
  if (target !== "all") {
    const s = payload.segments.find(x => x.index === target);
    if (!s || !s.existing) {
      uiToast(`第 ${target} 段暂无现有提示词，无法优化；请先展开填写现有提示词或使用 AI 生成本段`, "warn");
      return;
    }
    return runAiGenerate(target, { optimize: true });
  }
  const withEx = payload.segments.filter(s => s.existing);
  if (!withEx.length) {
    uiToast("当前没有可优化的现有提示词，请先填写或生成各段提示词", "warn");
    return;
  }
  const missing = payload.segments.filter(s => !s.existing).map(s => s.index);
  if (missing.length) {
    const ok = await uiConfirm({
      title: "部分分段暂无现有提示词",
      desc: `第 ${missing.join("、")} 段暂无现有提示词，将跳过这些分段，仅优化其余 ${withEx.length} 段。\n优化结果会先暂存，不会直接覆盖原提示词，可逐段查看并应用。`,
      note: "如需优化所有分段，请先为缺失分段填写或生成现有提示词。",
      tone: "warn",
      danger: false,
      okText: `仅优化其余 ${withEx.length} 段`,
      cancelText: "取消",
    });
    if (!ok) return;
    if (withEx.length === 1) return runAiGenerate(withEx[0].index, { optimize: true });
    _aiFailedSegs = [];
    updateAiRetryFailedBtn();
    return runAiGenerateBatch(Object.assign({}, payload, { optimize: true }), withEx.map(s => s.index), { optimize: true });
  }
  const ok = await uiConfirm({
    title: "AI 优化所有分段提示词",
    desc: `将保留各段现有提示词的核心剧情、人物、动作、场景、台词含义与参考图/音色设定，按 H3 规范优化全部 ${payload.segments.length} 段提示词。\n生成结果会先暂存，不会直接覆盖原提示词，可查看后再点击「应用到提示词」。`,
    note: "若某段现有提示词已经符合规范，只会做轻度润色；优化期间可点击取消。",
    tone: "warn",
    danger: false,
    okText: "开始优化",
    cancelText: "取消",
  });
  if (!ok) return;
  return runAiGenerate("all", { optimize: true });
}

function generateAiPrompt(){
  return runAiGenerate("all");
}

function generateAiPromptFor(k){
  return runAiGenerate(k);
}

function applyAiPromptResult(){
  const text = ($("#aiResult").value || "").trim();
  if (!text) { uiToast("生成结果为空，请先生成", "warn"); return; }
  const target = _aiResultTarget || "all";
  if (target === "all") {
    const parsed = parseImportedPrompt(text, "AI生成提示词.txt");
    let segs = (parsed.segments || []).map(s => String(s || "").trim()).filter(Boolean);
    if (!segs.length) { uiToast("未识别到提示词内容", "warn"); return; }
    segs = segs.slice(0, 20);
    $("#prompt").value = segs[0];
    $("#prompt").dataset.auto = "0";
    state.selectedPromptId = "";
    if (typeof renderPromptSelect === "function") renderPromptSelect();
    if (!$("#promptName").value.trim()) $("#promptName").value = "AI 生成提示词";
    setChainSegs(segs.length);
    if (segs.length > 1) {
      for (let i = 2; i <= segs.length; i++) {
        const t = document.querySelector(`#chainPrompts textarea[data-seg="${i}"]`);
        if (t) t.value = segs[i - 1] || "";
      }
    }
    const allRes = _aiResultCache["all"];
    if (allRes) { allRes.text = text; allRes.applied = true; }
    const seamlessApplied = applyAiSeamlessRenderSettings(segs.length);
    renderChainPrompts();
    refreshAiSegExistingFromEditor(true);
    updateAiResultIndicators();
    closeAiPromptModal();
    const vc = (Array.isArray((_aiResultCache["all"] || {}).voice_refs) ? _aiResultCache["all"].voice_refs.length : 0);
    uiToast(
      `已应用到提示词（${segs.length} 段）`
      + (seamlessApplied ? "，已自动开启段间衔接 + 自动拼接成片（无缝合并）" : "")
      + (vc ? "，参考音色将在渲染时自动注入" : ""),
      "ok"
    );
    return;
  }
  const k = parseInt(target, 10);
  if (!Number.isFinite(k) || k < 1) { uiToast("目标分段不正确", "warn"); return; }
  if (k === 1) {
    $("#prompt").value = text;
    $("#prompt").dataset.auto = "0";
    state.selectedPromptId = "";
    if (typeof renderPromptSelect === "function") renderPromptSelect();
  } else {
    if (currentChainSegs() < k) setChainSegs(k);
    const t = document.querySelector(`#chainPrompts textarea[data-seg="${k}"]`);
    if (!t) { uiToast(`未找到第 ${k} 段提示词输入框，请检查分段数设置`, "warn"); return; }
    t.value = text;
  }
  const key = String(k);
  if (_aiResultCache[key]) { _aiResultCache[key].text = text; _aiResultCache[key].applied = true; }
  const seamlessApplied = applyAiSeamlessRenderSettings(Math.max(currentChainSegs(), k));
  refreshAiSegExistingFromEditor(true);
  updateAiResultIndicators();
  const cs = document.querySelector(`[data-ai-seg-status="${k}"]`);
  if (cs) cs.textContent = `已应用到第 ${k} 段`;
  // 单段应用后不关闭弹框，回到配置视图继续编辑其他段
  showAiResultView(false);
  const vcSeg = (Array.isArray((_aiResultCache[key] || {}).voice_refs) ? _aiResultCache[key].voice_refs.length : 0);
  uiToast(
    `已应用到第 ${k} 段提示词，可继续编辑其他段`
    + (seamlessApplied ? "（已自动开启段间衔接 + 自动拼接成片）" : "")
    + (vcSeg ? "（参考音色渲染时自动注入）" : ""),
    "ok"
  );
}

async function applyAllAiResultsDirect(){
  const busy = _aiGenerating || _aiDescribing || _aiPreparing || (typeof _aiMatchingPoses !== "undefined" && _aiMatchingPoses);
  if (busy) return;
  const keys = Object.keys(_aiResultCache).filter(k => _aiResultCache[k] && String(_aiResultCache[k].text || "").trim());
  if (!keys.length) { uiToast("暂无可应用的生成结果", "warn"); return; }
  const allRes = (_aiResultCache["all"] && String(_aiResultCache["all"].text || "").trim()) ? _aiResultCache["all"] : null;
  let segTexts = [];
  if (allRes) {
    const parsed = parseImportedPrompt(allRes.text, "AI生成提示词.txt");
    const segs = (parsed.segments || []).map(s => String(s || "").trim()).filter(Boolean).slice(0, 20);
    if (!segs.length) { uiToast("未识别到提示词内容", "warn"); return; }
    segTexts = segs.map((t, i) => ({ index: i + 1, text: t }));
  } else {
    segTexts = keys.filter(k => k !== "all" && /^\d+$/.test(k))
      .map(k => ({ index: parseInt(k, 10), text: String(_aiResultCache[k].text || "").trim() }))
      .filter(x => x.index >= 1 && x.index <= 20 && x.text)
      .sort((a, b) => a.index - b.index);
    if (!segTexts.length) { uiToast("暂无可应用的生成结果", "warn"); return; }
  }
  const allOpt = keys.every(k => _aiResultCache[k].optimize);
  const cfgCount = parseInt(($("#aiSegCount") || {}).value, 10) || segTexts.length;
  const partial = !allRes && segTexts.length < cfgCount;
  const ok = await uiConfirm({
    title: allOpt ? "应用全部优化结果" : "应用全部结果",
    desc: `将跳过结果预览，直接把 ${segTexts.length} 段${allOpt ? "优化" : "生成"}结果写回主界面提示词。`
      + (partial ? `\n其余未生成结果的分段保持原样。` : "")
      + `\n当前提示词编辑器中对应分段的内容会被覆盖。`,
    note: "如需先检查或编辑结果，请取消并点击「查看生成结果」。",
    tone: "warn",
    danger: false,
    okText: "直接应用",
    cancelText: "取消",
  });
  if (!ok) return;
  if (allRes) {
    $("#prompt").value = segTexts[0].text;
    $("#prompt").dataset.auto = "0";
    state.selectedPromptId = "";
    if (typeof renderPromptSelect === "function") renderPromptSelect();
    if (!$("#promptName").value.trim()) $("#promptName").value = "AI 生成提示词";
    setChainSegs(segTexts.length);
    if (segTexts.length > 1) {
      for (let i = 2; i <= segTexts.length; i++) {
        const t = document.querySelector(`#chainPrompts textarea[data-seg="${i}"]`);
        if (t) t.value = segTexts[i - 1] || "";
      }
    }
    allRes.applied = true;
    segTexts.forEach(x => { const r = _aiResultCache[String(x.index)]; if (r) r.applied = true; });
  } else {
    segTexts.forEach(({ index, text }) => {
      if (index === 1) {
        $("#prompt").value = text;
        $("#prompt").dataset.auto = "0";
        state.selectedPromptId = "";
        if (typeof renderPromptSelect === "function") renderPromptSelect();
      } else {
        if (currentChainSegs() < index) setChainSegs(index);
        const t = document.querySelector(`#chainPrompts textarea[data-seg="${index}"]`);
        if (t) t.value = text;
      }
      const r = _aiResultCache[String(index)];
      if (r) r.applied = true;
    });
  }
  const seamlessApplied = applyAiSeamlessRenderSettings(segTexts.length);
  renderChainPrompts();
  refreshAiSegExistingFromEditor(true);
  updateAiResultIndicators();
  closeAiPromptModal();
  const vc = segTexts.reduce((n, x) => {
    const r = _aiResultCache[String(x.index)];
    return n + (r && Array.isArray(r.voice_refs) ? r.voice_refs.length : 0);
  }, 0);
  uiToast(
    `已应用 ${segTexts.length} 段提示词`
    + (allOpt ? "（优化结果）" : "")
    + (seamlessApplied ? "，已自动开启段间衔接 + 自动拼接成片（无缝合并）" : "")
    + (vc ? "，参考音色将在渲染时自动注入" : ""),
    "ok"
  );
}

async function copyAiPromptResult(){
  const txt = ($("#aiResult").value || "").trim();
  if (!txt) { uiToast("暂无可复制的内容", "warn"); return; }
  try {
    await navigator.clipboard.writeText(txt);
    uiToast("已复制生成结果", "ok");
  } catch(e) {
    const ta = $("#aiResult");
    ta.focus();
    ta.select();
    try { document.execCommand("copy"); uiToast("已复制生成结果", "ok"); }
    catch(err) { uiToast("复制失败，请手动复制", "warn"); }
  }
}

function exportAiPromptJson(){
  const text = ($("#aiResult").value || "").trim();
  if (!text) { uiToast("暂无可导出的内容", "warn"); return; }
  const target = _aiResultTarget || "all";
  let segTexts = [];
  if (target === "all") {
    const parsed = parseImportedPrompt(text, "AI生成提示词.txt");
    segTexts = (parsed.segments || []).map(s => String(s || "").trim()).filter(Boolean);
    if (!segTexts.length) segTexts = [text];
  } else {
    segTexts = [text];
  }
  const validMain = state.mode === "t2v" ? [] : state.photos.filter(isValidPhoto).map(p => p.name);
  const segObjs = segTexts.map((pText, idx) => {
    const segIdx = target === "all" ? (idx + 1) : parseInt(target, 10);
    let photos = validMain;
    if (state.mode !== "t2v" && segIdx > 1 && typeof resolveSegPhotos === "function") {
      photos = resolveSegPhotos(segIdx).filter(isValidPhoto).map(p => p.name);
    }
    return { prompt: pText, photos };
  });
  const baseName = ($("#promptName") && $("#promptName").value.trim()) || "AI生成提示词";
  const seamless = aiSeamlessMergeOn() && segObjs.length > 1;
  const payload = {
    name: baseName,
    title: baseName.slice(0, 18),
    mode: state.mode,
    frames: currentFrames(),
    merge: !!state.merge || seamless,
    chain_continue: !!state.chainContinue || seamless,
    photos: validMain,
    segments: segObjs,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2) + "\n"], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const safeName = baseName.replace(/[\\/:*?"<>|]+/g, "_").slice(0, 40) || "tela_prompt";
  a.href = url;
  a.download = `${safeName}.json`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  uiToast(`已导出 7860 JSON（${segObjs.length} 段）`, "ok");
}

/* ---------- 模型配置（支持多模型方案切换） ---------- */
let _aiCfgState = null;

function aiCfgModelLabel(m){
  const base = ((m && m.model) || "").trim();
  const name = ((m && m.name) || "").trim();
  if (name && base) return name === base ? base : `${name} · ${base}`;
  return name || base || "未命名方案";
}

function renderAiCfgModelSelect(){
  const sel = $("#aiCfgModelSelect");
  if (!sel || !_aiCfgState) return;
  sel.innerHTML = "";
  _aiCfgState.models.forEach((m, idx) => {
    const o = document.createElement("option");
    o.value = String(idx);
    const hasKey = !!(m.has_key || m.api_key);
    o.textContent = aiCfgModelLabel(m) + (hasKey ? "" : "（未配 Key）");
    sel.appendChild(o);
  });
  sel.value = String(_aiCfgState.active);
}

function syncAiCfgFormToState(){
  if (!_aiCfgState) return;
  const cur = _aiCfgState.models[_aiCfgState.active];
  if (!cur) return;
  const nameEl = $("#aiCfgName"), baseEl = $("#aiCfgBaseUrl"), modelEl = $("#aiCfgModel");
  const reasonEl = $("#aiCfgReasoning"), keyEl = $("#aiCfgKey");
  if (nameEl) cur.name = nameEl.value.trim();
  if (baseEl) cur.base_url = baseEl.value.trim();
  if (modelEl) cur.model = modelEl.value.trim();
  if (reasonEl) cur.reasoning_effort = reasonEl.value;
  if (keyEl && keyEl.value.trim()) cur.api_key = keyEl.value.trim();
  renderAiCfgModelSelect();
}

function loadAiCfgProfile(idx){
  if (!_aiCfgState) return;
  const models = _aiCfgState.models;
  if (!models.length) return;
  const i = Math.max(0, Math.min(models.length - 1, idx));
  _aiCfgState.active = i;
  const m = models[i];
  const sel = $("#aiCfgModelSelect");
  if (sel) sel.value = String(i);
  const nameEl = $("#aiCfgName"), baseEl = $("#aiCfgBaseUrl"), modelEl = $("#aiCfgModel");
  if (nameEl) nameEl.value = m.name || "";
  if (baseEl) baseEl.value = m.base_url || "";
  if (modelEl) modelEl.value = m.model || "";
  const reasonSel = $("#aiCfgReasoning");
  if (reasonSel) {
    const rv = m.reasoning_effort || "auto";
    reasonSel.value = Array.from(reasonSel.options).some(o => o.value === rv) ? rv : "auto";
  }
  const keyInp = $("#aiCfgKey");
  if (keyInp) {
    keyInp.value = "";
    keyInp.placeholder = m.has_key ? "留空表示不修改已保存的 Key" : "请输入 API Key";
  }
  const keyHint = $("#aiCfgKeyHint");
  if (keyHint) {
    if (m.has_key) keyHint.textContent = `当前已保存：${m.api_key_hint || "已配置"}`;
    else if (m.api_key) keyHint.textContent = "已填写新的 API Key（保存后生效）";
    else keyHint.textContent = "当前未配置 API Key";
  }
  const delBtn = $("#btnAiCfgDelete");
  if (delBtn) delBtn.disabled = models.length <= 1;
}

async function openAiConfigModal(focusField){
  const status = $("#aiCfgStatus");
  if (status) status.textContent = "";
  const st = await loadAiStatus(true);
  const models = (Array.isArray(st.models) ? st.models : []).map(m => ({
    id: m.id || "",
    name: m.name || "",
    base_url: m.base_url || "",
    model: m.model || "",
    reasoning_effort: m.reasoning_effort || "auto",
    api_key: "",
    has_key: !!m.configured,
    api_key_hint: m.api_key_hint || "",
  }));
  if (!models.length) {
    models.push({
      id: "",
      name: "",
      base_url: st.base_url || "",
      model: st.model || "",
      reasoning_effort: st.reasoning_effort || "auto",
      api_key: "",
      has_key: !!st.configured,
      api_key_hint: st.api_key_hint || "",
    });
  }
  let activeIdx = models.findIndex(m => m.id === st.active_model_id);
  if (activeIdx < 0) activeIdx = 0;
  _aiCfgState = { models, active: activeIdx };
  renderAiCfgModelSelect();
  loadAiCfgProfile(activeIdx);
  const refTa = $("#aiCfgRefDirs");
  if (refTa) refTa.value = (st.ref_dirs || []).join("\n");
  const refHint = $("#aiCfgRefHint");
  if (refHint) {
    const rs = st.ref_status || {};
    const miss = Array.isArray(rs.missing_dirs) ? rs.missing_dirs : [];
    if (rs.ready) {
      refHint.textContent = `已扫描到 ${rs.json_count || 0} 个 JSON 范例、${rs.doc_count || 0} 个文档`
        + (miss.length ? `（另有 ${miss.length} 个目录不存在：${miss.join("；")}）` : "");
    } else if (miss.length) {
      refHint.textContent = `以下目录不存在，请重新设置路径（留空也不影响生成）：${miss.join("；")}`;
    } else if ((rs.dirs || []).length) {
      refHint.textContent = "已配置目录但未扫描到可用 .json / .md / .txt 文件，请检查路径";
    } else {
      refHint.textContent = "未配置本地参考库目录（不配置也能正常生成）；配置后可在生成弹窗开关是否读取";
    }
  }
  $("#aiConfigModal").classList.add("open");
  setTimeout(() => {
    const el = focusField === "ref" ? $("#aiCfgRefDirs") : $("#aiCfgBaseUrl");
    if (el) el.focus();
  }, 60);
}

function closeAiConfigModal(){
  const m = $("#aiConfigModal");
  if (m) m.classList.remove("open");
}

function aiCfgNewProfile(){
  if (!_aiCfgState) return;
  syncAiCfgFormToState();
  const cur = _aiCfgState.models[_aiCfgState.active] || {};
  _aiCfgState.models.push({
    id: "",
    name: "",
    base_url: cur.base_url || "https://api.initapi.ai/v1",
    model: "",
    reasoning_effort: cur.reasoning_effort || "auto",
    api_key: "",
    has_key: false,
    api_key_hint: "",
  });
  _aiCfgState.active = _aiCfgState.models.length - 1;
  renderAiCfgModelSelect();
  loadAiCfgProfile(_aiCfgState.active);
  const nameEl = $("#aiCfgName");
  if (nameEl) nameEl.focus();
}

async function aiCfgDeleteProfile(){
  if (!_aiCfgState) return;
  if (_aiCfgState.models.length <= 1) {
    uiToast("至少保留一个模型方案", "warn");
    return;
  }
  syncAiCfgFormToState();
  const i = _aiCfgState.active;
  const label = aiCfgModelLabel(_aiCfgState.models[i]);
  const ok = await uiConfirm({
    title: "删除模型方案",
    desc: `确定删除模型方案「${label}」吗？`,
    danger: true,
    okText: "删除",
  });
  if (!ok) return;
  _aiCfgState.models.splice(i, 1);
  _aiCfgState.active = Math.max(0, Math.min(i, _aiCfgState.models.length - 1));
  renderAiCfgModelSelect();
  loadAiCfgProfile(_aiCfgState.active);
}

async function saveAiConfig(){
  if (_aiCfgSaving) return;
  if (!_aiCfgState || !_aiCfgState.models.length) { uiToast("请先配置模型方案", "warn"); return; }
  syncAiCfgFormToState();
  const models = _aiCfgState.models;
  for (let i = 0; i < models.length; i++) {
    const m = models[i];
    const label = aiCfgModelLabel(m);
    if (!m.base_url) {
      loadAiCfgProfile(i);
      uiToast(`请为「${label}」填写接口地址`, "warn");
      return;
    }
    if (!/^https?:\/\//i.test(m.base_url)) {
      loadAiCfgProfile(i);
      uiToast(`「${label}」的接口地址需以 http:// 或 https:// 开头`, "warn");
      return;
    }
    if (!m.model) {
      loadAiCfgProfile(i);
      uiToast(`请为「${label}」填写模型名称`, "warn");
      return;
    }
    if (!m.has_key && !m.api_key) {
      loadAiCfgProfile(i);
      const keyInp = $("#aiCfgKey");
      if (keyInp) keyInp.focus();
      uiToast(`请为「${label}」填写 API Key`, "warn");
      return;
    }
  }
  const refTa = $("#aiCfgRefDirs");
  const ref_dirs = refTa ? refTa.value.split(/\r?\n/).map(s => s.trim()).filter(Boolean) : [];
  _aiCfgSaving = true;
  const btn = $("#btnAiCfgSave"), status = $("#aiCfgStatus");
  if (btn) btn.disabled = true;
  if (status) status.textContent = "保存中…";
  try {
    const res = await fetch("/api/ai/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        models: models.map(m => ({
          id: m.id || "",
          name: (m.name || "").trim() || (m.model || "").trim(),
          base_url: (m.base_url || "").trim(),
          model: (m.model || "").trim(),
          reasoning_effort: m.reasoning_effort || "auto",
          api_key: m.api_key || "",
        })),
        active_index: _aiCfgState.active,
        active_model: (models[_aiCfgState.active] && models[_aiCfgState.active].id) || "",
        ref_dirs,
      }),
    });
    const data = await res.json();
    if (data.error) {
      uiToast(data.error, "error");
      if (status) status.textContent = "保存失败";
      return;
    }
    _aiStatusInfo = data;
    closeAiConfigModal();
    uiToast("模型配置已保存", "ok");
    refreshAiHints();
  } catch(e) {
    uiToast("保存失败：" + e, "error");
    if (status) status.textContent = "保存失败";
  } finally {
    _aiCfgSaving = false;
    if (btn) btn.disabled = false;
  }
}

function initAiPrompt(){
  const btn = $("#btnPromptAi");
  if (btn) btn.onclick = openAiPromptModal;
  const modal = $("#aiPromptModal");
  if (!modal) return;
  $("#btnAiClose").onclick = closeAiPromptModal;
  const fsBtn = $("#btnAiFullscreen");
  if (fsBtn) fsBtn.onclick = toggleAiFullscreen;
  const resetBtn = $("#btnAiReset");
  if (resetBtn) resetBtn.onclick = resetAiPromptModal;
  const cancelBtn = $("#btnAiCancel");
  if (cancelBtn) cancelBtn.onclick = closeAiPromptModal;
  const backBtn = $("#btnAiBack");
  if (backBtn) backBtn.onclick = () => {
    syncAiResultEdit();
    showAiResultView(false);
    updateAiResultIndicators();
  };
  const viewResultBtn = $("#btnAiViewResult");
  if (viewResultBtn) viewResultBtn.onclick = () => {
    const keys = Object.keys(_aiResultCache);
    const key = _aiResultCache[_aiLastResultKey] ? _aiLastResultKey : (keys[keys.length - 1] || "");
    if (key) openAiResultFor(key);
  };
  const applyAllDirectBtn = $("#btnAiApplyAllDirect");
  if (applyAllDirectBtn) applyAllDirectBtn.onclick = applyAllAiResultsDirect;
  const resultTa = $("#aiResult");
  if (resultTa) resultTa.oninput = syncAiResultEdit;
  if (typeof enhancePromptEditor === "function") {
    const instrTa = $("#aiInstruction");
    if (instrTa) enhancePromptEditor(instrTa, { title: "整体描述" });
    if (resultTa) enhancePromptEditor(resultTa, { title: "AI 生成结果" });
  }
  $("#btnAiGenerate").onclick = generateAiPrompt;
  const retryFailedBtn = $("#btnAiRetryFailed");
  if (retryFailedBtn) retryFailedBtn.onclick = retryFailedAiSegments;
  $("#btnAiRegenerate").onclick = () => {
    const target = _aiResultTarget || "all";
    const r = _aiResultCache[aiResultKey(target)];
    return runAiGenerate(target, { optimize: !!(r && r.optimize) });
  };
  $("#btnAiApply").onclick = applyAiPromptResult;
  $("#btnAiCopy").onclick = copyAiPromptResult;
  const exportBtn = $("#btnAiExportJson");
  if (exportBtn) exportBtn.onclick = exportAiPromptJson;
  const refCb = $("#aiUseRefLib");
  if (refCb) refCb.onchange = () => saveAiUseRefPref(refCb.checked);
  const mergeCb = $("#aiMergeSegments");
  if (mergeCb) {
    mergeCb.checked = loadAiMergePref();
    mergeCb.onchange = () => {
      saveAiMergePref(mergeCb.checked);
      updateAiMergeHint();
      renderAiSegCards();
      if (mergeCb.checked) {
        const aiSegN = parseInt(($("#aiSegCount") || {}).value, 10) || 1;
        applyAiSeamlessRenderSettings(Math.max(currentChainSegs(), aiSegN));
      }
    };
    updateAiMergeHint();
  }
  const refHintBtn = $("#aiRefLibHint");
  if (refHintBtn) refHintBtn.onclick = () => openAiConfigModal("ref");
  const segCount = $("#aiSegCount");
  if (segCount) segCount.oninput = renderAiSegCards;
  const genDescsBtn = $("#btnAiGenDescs");
  if (genDescsBtn) genDescsBtn.onclick = () => runAiDescribe("all");
  const optAllBtn = $("#btnAiOptimizeAll");
  if (optAllBtn) optAllBtn.onclick = () => runAiOptimize("all");
  const genGlobalBtn = $("#btnAiGenGlobal");
  if (genGlobalBtn) genGlobalBtn.onclick = () => runAiDescribe("global");
  const cfgBtn = $("#btnAiConfig");
  if (cfgBtn) cfgBtn.onclick = openAiConfigModal;
  const modelSwitch = $("#aiModelSwitch");
  if (modelSwitch) modelSwitch.onchange = () => switchAiModel(modelSwitch.value);
  const cfgModal = $("#aiConfigModal");
  if (cfgModal) {
    $("#btnAiCfgClose").onclick = closeAiConfigModal;
    $("#btnAiCfgCancel").onclick = closeAiConfigModal;
    $("#btnAiCfgSave").onclick = saveAiConfig;
    const cfgModelSel = $("#aiCfgModelSelect");
    if (cfgModelSel) cfgModelSel.onchange = () => {
      if (!_aiCfgState) return;
      const next = parseInt(cfgModelSel.value, 10);
      syncAiCfgFormToState();
      loadAiCfgProfile(Number.isFinite(next) ? next : 0);
    };
    const newProfileBtn = $("#btnAiCfgNew");
    if (newProfileBtn) newProfileBtn.onclick = aiCfgNewProfile;
    const delProfileBtn = $("#btnAiCfgDelete");
    if (delProfileBtn) delProfileBtn.onclick = aiCfgDeleteProfile;
  }
  loadAiStatus();
}
