/* Tela Studio · AI 生成提示词（支持分段参数配置、单段生成/修改） */
let _aiGenerating = false;
let _aiDescribing = false;
let _aiStatusInfo = null;
let _aiResultTarget = "all";
let _aiResultCache = {};
let _aiLastResultKey = "";
let _aiCfgSaving = false;

function aiDurationText(frames){
  const sec = frames / 24;
  return `${frames} 帧 ≈ ${sec.toFixed(1)} 秒`;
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

async function refreshAiHints(){
  const st = await loadAiStatus(true);
  const hint = $("#aiModelHint");
  if (hint) hint.textContent = st.configured ? `模型：${st.model}` : "未配置 API Key（ui/ai_config.json）";
  const dur = $("#aiDurHint");
  if (dur) dur.textContent = aiDurationText(currentFrames());
  const modeHint = $("#aiModeHint");
  if (modeHint) modeHint.textContent = MODE_NAMES[state.mode] || state.mode;
  const valid = state.photos.filter(isValidPhoto);
  let photoTxt = "无需参考图";
  if (state.mode === "ref") {
    if (!valid.length) photoTxt = "未选择（按通用结构生成）";
    else {
      const bound = valid.map((p, i) => ({ i: i + 1, v: voiceBound(p.name) })).filter(x => x.v);
      photoTxt = `已选 ${valid.length} 张` + (bound.length ? ` · ${bound.length} 张已绑定音色` : "");
    }
  } else if (state.mode === "i2v") {
    photoTxt = valid.length ? "已选首帧图（<Picture 1>）" : "未选择首帧图";
  }
  const ph = $("#aiPhotoHint");
  if (ph) {
    ph.textContent = photoTxt;
    ph.classList.toggle("warn", state.mode !== "t2v" && !valid.length);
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
    const v = state.mode === "ref" ? voiceBound(p.name) : null;
    out.push({ subject: idx + 1, voice: v ? v.title : "" });
  });
  return out;
}

function aiSegPhotoHtml(i){
  if (state.mode === "t2v") return `<span class="ai-seg-tag">无需参考图</span>`;
  const photos = aiSegPhotos(i);
  if (!photos.length) {
    return `<span class="ai-seg-tag warn">未选择${state.mode === "i2v" ? "首帧图" : "参考图"}（按通用结构生成）</span>`;
  }
  if (state.mode === "i2v") {
    const p = photos[0];
    return `<span class="ai-seg-tag ${p.voice ? "on" : ""}">首帧：&lt;Picture 1&gt;${p.voice ? " ♪ " + escapeHtml(p.voice) : ""}</span>`;
  }
  return photos.map(p => {
    const tip = `对应 <Subject ${p.subject}> · ${p.voice ? "已绑定音色：" + p.voice : "未绑定音色（AI 自动）"}`;
    return `<span class="ai-seg-tag ${p.voice ? "on" : ""}" title="${escapeHtml(tip)}">&lt;Picture ${p.subject}&gt;${p.voice ? " ♪" : ""}</span>`;
  }).join("");
}

function applyAiSegExMeta(ta, len){
  const card = ta.closest(".ai-seg-card");
  if (!card) return;
  const btn = card.querySelector("[data-ai-gen-seg]");
  if (btn) btn.textContent = len ? "AI 修改本段" : "AI 生成本段";
  const flag = card.querySelector(".ai-seg-ex-flag");
  if (flag) {
    flag.style.display = len ? "" : "none";
    flag.textContent = `已有提示词 ${len} 字`;
  }
  const sumLen = card.querySelector(".ai-seg-ex-len");
  if (sumLen) sumLen.textContent = len ? ` · 已有 ${len} 字` : " · 暂无";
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

function renderAiSegCards(){
  const box = $("#aiSegList");
  if (!box) return;
  const oldDesc = {}, oldExisting = {}, oldExistingDirty = {};
  box.querySelectorAll("[data-ai-seg-desc]").forEach(t => { oldDesc[t.dataset.aiSegDesc] = t.value; });
  box.querySelectorAll("[data-ai-seg-existing]").forEach(t => {
    oldExisting[t.dataset.aiSegExisting] = t.value;
    oldExistingDirty[t.dataset.aiSegExisting] = t.dataset.dirty === "1";
  });
  let n = parseInt($("#aiSegCount").value, 10);
  if (!Number.isFinite(n)) n = 1;
  n = Math.max(1, Math.min(20, n));
  const cont = !!state.chainContinue;
  let html = "";
  for (let i = 1; i <= n; i++) {
    // 只有用户在当前弹框里手动改过的「现有提示词」才沿用缓存，否则始终从提示词编辑器读取最新值
    const existing = (i in oldExisting && oldExistingDirty[i]) ? oldExisting[i] : aiExistingPromptOf(i);
    const exLen = (existing || "").trim().length;
    const contTag = i === 1 ? "" : (cont ? `<span class="ai-seg-tag">接续上一段</span>` : `<span class="ai-seg-tag">独立生成</span>`);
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
        <span class="ai-seg-result" data-ai-seg-result="${i}"></span>
        <span class="ai-seg-status" data-ai-seg-status="${i}"></span>
        <button type="button" class="ai-mini-primary" data-ai-gen-seg="${i}">${exLen ? "AI 修改本段" : "AI 生成本段"}</button>
      </div>
    </div>`;
  }
  box.innerHTML = html;
  box.querySelectorAll("[data-ai-gen-seg]").forEach(btn => {
    btn.onclick = () => runAiGenerate(parseInt(btn.dataset.aiGenSeg, 10));
  });
  box.querySelectorAll("[data-ai-desc-seg]").forEach(btn => {
    btn.onclick = () => runAiDescribe(parseInt(btn.dataset.aiDescSeg, 10));
  });
  box.querySelectorAll("[data-ai-seg-existing]").forEach(ta => {
    ta.oninput = () => {
      ta.dataset.dirty = "1";
      applyAiSegExMeta(ta, ta.value.trim().length);
    };
  });
  const genBtn = $("#btnAiGenerate");
  if (genBtn) genBtn.textContent = n > 1 ? `按配置生成全部 ${n} 段` : "按配置生成提示词";
  updateAiResultIndicators();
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
  showAiResultView(true);
  updateAiResultIndicators();
  return true;
}

// 刷新分段卡片上的结果状态（已生成 · 查看 / 已应用）与底部「查看生成结果」按钮
function updateAiResultIndicators(){
  const keys = Object.keys(_aiResultCache);
  const viewBtn = $("#btnAiViewResult");
  if (viewBtn) {
    const has = keys.length > 0;
    viewBtn.hidden = !has;
  }
  document.querySelectorAll("#aiSegList [data-ai-seg-result]").forEach(el => {
    const i = el.dataset.aiSegResult;
    const r = _aiResultCache[i];
    if (!r) { el.innerHTML = ""; return; }
    if (r.applied) {
      el.innerHTML = `<span class="ai-result-link done" title="第 ${i} 段结果已应用到提示词">已应用</span>`;
    } else {
      el.innerHTML = `<button type="button" class="ai-result-link" data-ai-view-seg="${i}" title="查看第 ${i} 段已生成的结果">已生成 · 查看</button>`;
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

function openAiPromptModal(){
  const seg = $("#aiSegCount");
  if (seg) seg.value = currentChainSegs();
  const status = $("#aiStatus");
  if (status) status.textContent = "";
  showAiResultView(false);
  renderAiSegCards();
  refreshAiSegExistingFromEditor(false);
  refreshAiHints();
  updateAiResultIndicators();
  $("#aiPromptModal").classList.add("open");
  setTimeout(() => { const inp = $("#aiInstruction"); if (inp) inp.focus(); }, 60);
}

function closeAiPromptModal(){
  const m = $("#aiPromptModal");
  if (m) m.classList.remove("open");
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
      continue_from_prev: i > 1 && !!state.chainContinue,
    });
  }
  return segs;
}

function collectAiPayload(target){
  return {
    global_instruction: $("#aiInstruction").value.trim(),
    mode: state.mode,
    frames: currentFrames(),
    chain_continue: !!state.chainContinue,
    merge: !!state.merge,
    target: target === undefined ? "all" : target,
    segments: readAiSegments(),
  };
}

function setAiBusyUI(busy){
  const dis = !!busy;
  ["#btnAiGenerate", "#btnAiGenDescs", "#btnAiGenGlobal", "#btnAiRegenerate", "#btnAiApply"].forEach(sel => {
    const el = $(sel);
    if (el) el.disabled = dis;
  });
  document.querySelectorAll("#aiSegList [data-ai-gen-seg], #aiSegList [data-ai-desc-seg]").forEach(b => { b.disabled = dis; });
}

function setAiGeneratingBusy(busy, target){
  _aiGenerating = !!busy;
  setAiBusyUI(busy);
  if (!busy) return;
  if (target === "all") {
    const st = $("#aiStatus");
    if (st) st.textContent = "AI 生成中（全部段），请稍候…";
  } else {
    const cardStatus = document.querySelector(`[data-ai-seg-status="${target}"]`);
    if (cardStatus) cardStatus.textContent = "AI 生成中…";
    const st = $("#aiStatus");
    if (st) st.textContent = `正在生成第 ${target} 段…`;
  }
}

async function runAiDescribe(target){
  if (_aiDescribing || _aiGenerating) return;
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
        type: "warn",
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
        type: "warn",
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
  const st = $("#aiStatus");
  if (st) st.textContent = target === "global"
    ? "AI 正在生成整体描述，请稍候…"
    : (target === "all" ? "AI 正在生成全部分段描述，请稍候…" : `AI 正在生成第 ${target} 段描述，请稍候…`);
  try {
    const res = await fetch("/api/ai/describe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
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
    uiToast("AI 生成描述失败：" + e, "error");
    if (st) st.textContent = "生成描述失败";
  } finally {
    _aiDescribing = false;
    setAiBusyUI(false);
  }
}

async function runAiGenerate(target){
  if (_aiGenerating || _aiDescribing) return;
  const payload = collectAiPayload(target);
  if (!payload.global_instruction) {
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
  setAiGeneratingBusy(true, target);
  try {
    const res = await fetch("/api/ai/prompt", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.error) {
      uiToast(data.error, "error");
      const st = $("#aiStatus");
      if (st) st.textContent = "生成失败";
      if (target !== "all") {
        const cs = document.querySelector(`[data-ai-seg-status="${target}"]`);
        if (cs) cs.textContent = "生成失败";
      }
      return;
    }
    const key = aiResultKey(target);
    const labelText = target === "all"
      ? `全部 ${data.segments || payload.segments.length} 段提示词`
      : `第 ${target} 段提示词`;
    _aiResultCache[key] = { text: data.prompt || "", label: labelText, model: data.model || "", applied: false };
    _aiLastResultKey = key;
    _aiResultTarget = target;
    $("#aiResult").value = data.prompt || "";
    const label = $("#aiResultLabel");
    if (label) label.textContent = labelText;
    showAiResultView(true);
    updateAiResultIndicators();
    const st = $("#aiStatus");
    if (target === "all") {
      if (st) st.textContent = `生成完成 · ${data.model || ""}`;
      uiToast("AI 提示词已生成", "ok");
    } else {
      const cs = document.querySelector(`[data-ai-seg-status="${target}"]`);
      if (cs) cs.textContent = "生成完成";
      if (st) st.textContent = `第 ${target} 段生成完成 · ${data.model || ""}`;
      uiToast(`第 ${target} 段提示词已生成`, "ok");
    }
  } catch(e) {
    uiToast("AI 生成失败：" + e, "error");
    const st = $("#aiStatus");
    if (st) st.textContent = "生成失败";
  } finally {
    setAiGeneratingBusy(false, target);
    if (target !== "all") {
      const cs = document.querySelector(`[data-ai-seg-status="${target}"]`);
      if (cs && cs.textContent === "AI 生成中…") cs.textContent = "生成失败";
    }
  }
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
    renderChainPrompts();
    refreshAiSegExistingFromEditor(true);
    updateAiResultIndicators();
    closeAiPromptModal();
    uiToast(`已应用到提示词（${segs.length} 段）`, "ok");
    return;
  }
  const k = parseInt(target, 10);
  if (!Number.isFinite(k) || k < 1) { uiToast("目标分段不正确", "warn"); return; }
  if (k === 1) {
    $("#prompt").value = text;
    $("#prompt").dataset.auto = "0";
  } else {
    if (currentChainSegs() < k) setChainSegs(k);
    const t = document.querySelector(`#chainPrompts textarea[data-seg="${k}"]`);
    if (!t) { uiToast(`未找到第 ${k} 段提示词输入框，请检查分段数设置`, "warn"); return; }
    t.value = text;
  }
  const key = String(k);
  if (_aiResultCache[key]) { _aiResultCache[key].text = text; _aiResultCache[key].applied = true; }
  refreshAiSegExistingFromEditor(true);
  updateAiResultIndicators();
  const cs = document.querySelector(`[data-ai-seg-status="${k}"]`);
  if (cs) cs.textContent = `已应用到第 ${k} 段`;
  // 单段应用后不关闭弹框，回到配置视图继续编辑其他段
  showAiResultView(false);
  uiToast(`已应用到第 ${k} 段提示词，可继续编辑其他段`, "ok");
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

/* ---------- 模型配置 ---------- */
async function openAiConfigModal(){
  const status = $("#aiCfgStatus");
  if (status) status.textContent = "";
  const keyInp = $("#aiCfgKey");
  keyInp.value = "";
  const st = await loadAiStatus(true);
  $("#aiCfgBaseUrl").value = st.base_url || "";
  $("#aiCfgModel").value = st.model || "";
  $("#aiCfgKeyHint").textContent = st.configured ? `当前已保存：${st.api_key_hint || "已配置"}` : "当前未配置 API Key";
  keyInp.placeholder = st.configured ? "留空表示不修改已保存的 Key" : "请输入 API Key";
  $("#aiConfigModal").classList.add("open");
  setTimeout(() => $("#aiCfgBaseUrl").focus(), 60);
}

function closeAiConfigModal(){
  const m = $("#aiConfigModal");
  if (m) m.classList.remove("open");
}

async function saveAiConfig(){
  if (_aiCfgSaving) return;
  const base_url = $("#aiCfgBaseUrl").value.trim();
  const model = $("#aiCfgModel").value.trim();
  const api_key = $("#aiCfgKey").value.trim();
  if (!base_url) { uiToast("请填写接口地址", "warn"); return; }
  if (!/^https?:\/\//i.test(base_url)) { uiToast("接口地址需以 http:// 或 https:// 开头", "warn"); return; }
  if (!model) { uiToast("请填写模型名称", "warn"); return; }
  _aiCfgSaving = true;
  const btn = $("#btnAiCfgSave"), status = $("#aiCfgStatus");
  if (btn) btn.disabled = true;
  if (status) status.textContent = "保存中…";
  try {
    const res = await fetch("/api/ai/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ base_url, model, api_key }),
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
  modal.onclick = e => { if (e.target.id === "aiPromptModal") closeAiPromptModal(); };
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
  const resultTa = $("#aiResult");
  if (resultTa) resultTa.oninput = syncAiResultEdit;
  $("#btnAiGenerate").onclick = generateAiPrompt;
  $("#btnAiRegenerate").onclick = () => runAiGenerate(_aiResultTarget || "all");
  $("#btnAiApply").onclick = applyAiPromptResult;
  $("#btnAiCopy").onclick = copyAiPromptResult;
  const segCount = $("#aiSegCount");
  if (segCount) segCount.oninput = renderAiSegCards;
  const genDescsBtn = $("#btnAiGenDescs");
  if (genDescsBtn) genDescsBtn.onclick = () => runAiDescribe("all");
  const genGlobalBtn = $("#btnAiGenGlobal");
  if (genGlobalBtn) genGlobalBtn.onclick = () => runAiDescribe("global");
  const cfgBtn = $("#btnAiConfig");
  if (cfgBtn) cfgBtn.onclick = openAiConfigModal;
  const cfgModal = $("#aiConfigModal");
  if (cfgModal) {
    $("#btnAiCfgClose").onclick = closeAiConfigModal;
    $("#btnAiCfgCancel").onclick = closeAiConfigModal;
    cfgModal.onclick = e => { if (e.target.id === "aiConfigModal") closeAiConfigModal(); };
    $("#btnAiCfgSave").onclick = saveAiConfig;
  }
  loadAiStatus();
}
