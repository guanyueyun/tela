/* Tela Studio · 任务提交、逐段续写设置、续写源与任务进度 */
/* ---------- 任务 ---------- */
function fmtTime(sec){
  sec = Math.max(0, Math.floor(sec));
  return String(Math.floor(sec/60)).padStart(2,"0") + ":" + String(sec%60).padStart(2,"0");
}
function currentFrames(){
  if (state.frames === "custom") {
    const v = parseInt($("#customFrames").value || "73", 10);
    return Math.max(5, Math.min(651, isNaN(v) ? 73 : v));
  }
  return state.frames;
}
function updateFramesLabel(){
  const f = currentFrames();
  $("#framesLabel").textContent = `${f} 帧 ≈ ${(f/24).toFixed(1)} 秒` + (f > 141 ? " · 多窗口" : "");
  updateChainUI();
}

/* ---------- 逐段续写 ---------- */
function currentChainSegs(){
  if (state.chainSegs === "custom") {
    const v = parseInt($("#customSegs").value || "5", 10);
    return Math.max(1, Math.min(20, isNaN(v) ? 5 : v));
  }
  return state.chainSegs || 1;
}

function setAllSegUseMain(val){
  const n = currentChainSegs();
  if (n <= 1) return;
  for (let i = 2; i <= n; i++) state.segUseMain[i] = !!val;
  renderChainPrompts();
  if (state.segPick) renderSegPhotoPool();
}
function updateSegBulkBar(n){
  const bar = $("#segBulkBar");
  if (!bar) return;
  if (n <= 1 || state.mode === "t2v") { bar.style.display = "none"; return; }
  bar.style.display = "flex";
  const total = n - 1;
  let onCnt = 0, ownCnt = 0;
  for (let i = 2; i <= n; i++) {
    if (segUsesMain(i)) onCnt++;
    if ((state.segmentPhotos[i] || []).length) ownCnt++;
  }
  const info = $("#segBulkInfo");
  const mainN = state.photos.filter(isValidPhoto).length;
  let missSegCnt = 0;
  for (let i = 2; i <= n; i++) {
    if ((state.segmentPhotos[i] || []).some(isMissingPhoto)) missSegCnt++;
  }
  if (info) {
    if (missSegCnt > 0) {
      info.textContent = `第 2–${n} 段中有 ${missSegCnt} 段存在缺失参考图占位（原后续图位置已保留）· 点击右侧「一键使用主参考图」可按位置补齐`;
    } else if (onCnt === total) {
      info.textContent = mainN
        ? `第 2–${n} 段当前沿用全部主图（主图 ${mainN} 张）· 可按位置替换保留各段姿势`
        : `第 2–${n} 段当前沿用主参考图（请先在上方选主图）`;
    } else if (onCnt === 0) {
      info.textContent = `第 2–${n} 段均使用本段独立图（${ownCnt}/${total} 段已选 · 主图 ${mainN} 张）`;
    } else {
      info.textContent = `第 2–${n} 段：${total - onCnt} 段独立图，${onCnt} 段沿用全部主图（主图 ${mainN} 张）`;
    }
  }
  const bOn = $("#btnAllUseMain"), bOff = $("#btnAllNoMain");
  if (bOn) {
    bOn.disabled = false;
    bOn.textContent = "一键使用主参考图";
  }
  if (bOff) bOff.disabled = onCnt === 0;
}

function renderChainPrompts(){
  const box = $("#chainPrompts");
  const old = {};
  box.querySelectorAll("textarea").forEach(t => { old[t.dataset.seg] = t.value; });
  const n = currentChainSegs();
  updateSegBulkBar(n);
  if (n <= 1) { box.innerHTML = ""; return; }
  let html = "";
  for (let i = 2; i <= n; i++) {
    const sp = state.segmentPhotos[i] || [];
    const resolved = resolveSegPhotos(i);
    const useMain = segUsesMain(i);
    let chips = "";
    if (useMain && state.mode !== "t2v") {
      const mainList = state.mode === "ref" ? state.photos.slice(0, maxPhotos()) : state.photos.slice(0, 1);
      chips += mainList.map((p, mIdx) => {
        if (isMissingPhoto(p)) {
          const ref = p.ref || p.name || "缺失图片";
          return `<div class="seg-photo-chip from-main missing" title="来自主参考图缺失占位：${escapeHtml(ref)}（位置 <Picture ${mIdx + 1}>，请在上方主参考图补选）"><span class="num miss">主${mIdx + 1}</span><div class="miss-ico">缺</div><div class="miss-nm">${escapeHtml(shortName(ref))}</div></div>`;
        }
        const realIdx = resolved.findIndex(x => isValidPhoto(x) && x.path === p.path);
        const vm = typeof voiceBound === "function" ? voiceBound(p.name) : null;
        const badge = `<span class="num main" title="来自主参考图第 ${mIdx + 1} 张（对应 &lt;Picture ${realIdx + 1}&gt;）">主${realIdx + 1}</span>`;
        const vMark = vm ? `<span class="seg-voice" title="已绑定音色：${escapeHtml(vm.title)}（按图片文件共用）">♪</span>` : "";
        return `<div class="seg-photo-chip from-main" title="来自主参考图：${escapeHtml(p.name)}（对应 <Picture ${realIdx + 1}>${vm ? " · 已绑定音色：" + escapeHtml(vm.title) : ""}）；如需按位置替换部分主图请点上方「一键使用主参考图」"><img src="${imgSrc(p)}" loading="lazy">${badge}${vMark}</div>`;
      }).join("");
    }
    chips += sp.map((p, j) => {
      if (isMissingPhoto(p)) {
        const ref = p.ref || p.name || "缺失图片";
        const realIdx = (!useMain && j < maxPhotos()) ? j : -1;
        const numLabel = realIdx >= 0 ? String(realIdx + 1) : "缺";
        return `<div class="seg-photo-chip missing" data-repseg="${i}" data-repidx="${j}" title="缺失参考图：${escapeHtml(ref)}（保留位置 <Picture ${j + 1}>，点击补选图片）"><span class="num miss">${numLabel}</span><div class="miss-ico">缺</div><div class="miss-nm">${escapeHtml(shortName(ref))}</div><button type="button" class="rm" data-rmseg="${i}" data-rmidx="${j}" title="移除该缺失占位">✕</button></div>`;
      }
      const realIdx = useMain ? resolved.findIndex(x => isValidPhoto(x) && x.path === p.path) : (j < maxPhotos() ? j : -1);
      const isDupMain = useMain && state.mode === "ref" && state.photos.some(mp => isValidPhoto(mp) && mp.path === p.path);
      const badge = isDupMain
        ? `<span class="num" style="background:var(--warn);color:#12161f" title="与主参考图重复，已合并为 &lt;Picture ${realIdx + 1}&gt;">重</span>`
        : (realIdx >= 0
          ? `<span class="num" title="对应 &lt;Picture ${realIdx + 1}&gt;">${realIdx + 1}</span>`
          : `<span class="num" style="background:var(--err)" title="${state.mode !== "ref" && useMain ? "已勾选使用主首帧图，本段图暂不生效" : "超出上限不会生效"}">${state.mode !== "ref" && useMain ? "未" : "超"}</span>`);
      const vm = typeof voiceBound === "function" ? voiceBound(p.name) : null;
      const vMark = vm ? `<span class="seg-voice" title="已绑定音色：${escapeHtml(vm.title)}（按图片文件共用）">♪</span>` : "";
      return `<div class="seg-photo-chip" data-repseg="${i}" data-repidx="${j}" title="${escapeHtml(p.name)}${realIdx >= 0 ? `（对应 <Picture ${realIdx + 1}>，点击替换该位置）` : "（暂不生效）"}${vm ? " · 已绑定音色：" + escapeHtml(vm.title) : ""}"><img src="${imgSrc(p)}" loading="lazy">${badge}${vMark}<button type="button" class="rm" data-rmseg="${i}" data-rmidx="${j}" title="移除">✕</button></div>`;
    }).join("");
    html += `<div class="chain-prompt"><div class="label"><span>第 ${i} 段提示词（留空沿用主提示词）</span></div>` +
      `<textarea data-seg="${i}" spellcheck="false" placeholder="描述第 ${i} 段要延续的画面/动作，留空则沿用上方主提示词…">${escapeHtml(old[i] || "")}</textarea>` +
      `<div class="seg-photo-bar"><label class="seg-usemain" title="勾选：全部主参考图 + 本段图一起使用；不勾选：只用本段选择的图（推荐用上方「一键使用主参考图」按位置替换）"><input type="checkbox" data-usemain="${i}" ${useMain ? "checked" : ""}>使用主参考图</label>` +
      `<span class="hintline">第 ${i} 段：${escapeHtml(segPhotoSummary(i))}</span>` +
      `<div class="seg-photo-chips">${chips}</div>` +
      `<button type="button" class="seg-photo-btn" data-pickseg="${i}">选择参考图</button></div></div>`;
  }
  box.innerHTML = html;
  box.querySelectorAll("[data-pickseg]").forEach(btn => {
    btn.onclick = () => openSegPhotoModal(parseInt(btn.dataset.pickseg, 10));
  });
  box.querySelectorAll("[data-usemain]").forEach(chk => {
    chk.onchange = () => setSegUseMain(parseInt(chk.dataset.usemain, 10), chk.checked);
  });
  box.querySelectorAll("[data-rmseg]").forEach(btn => {
    btn.onclick = (e) => {
      e.stopPropagation();
      const seg = parseInt(btn.dataset.rmseg, 10), idx = parseInt(btn.dataset.rmidx, 10);
      if (state.segmentPhotos[seg]) {
        state.segmentPhotos[seg].splice(idx, 1);
        renderChainPrompts();
      }
    };
  });
  box.querySelectorAll("[data-repseg]").forEach(el => {
    el.onclick = (e) => {
      if (e.target.closest("button")) return;
      openReplaceModal(parseInt(el.dataset.repidx, 10), parseInt(el.dataset.repseg, 10));
    };
  });
  box.querySelectorAll("textarea[data-seg]").forEach(t => {
    mountHighlight(t);
    enhancePromptEditor(t, { title: `第 ${t.dataset.seg} 段提示词` });
  });
}

function updateChainUI(){
  const n = currentChainSegs();
  const chain = n > 1;
  const hasSrc = !!state.extendSource;
  const cont = !!state.chainContinue;
  const wrap = $("#chainWrap");
  if (!wrap) return;
  wrap.style.display = chain ? "flex" : "none";
  renderChainPrompts();
  const f = currentFrames();
  const total = chain ? n * f / 24 : f / 24;
  const plan = hasSrc ? extendPlan() : null;
  updateExtSrcHint();
  $("#chainLabel").textContent = chain
    ? `${n} 段 × ${(f/24).toFixed(1)} 秒` + (state.merge ? ` → 成片约 ${total.toFixed(1)} 秒` : " · 仅分段输出") + (cont ? " · 段间续写" : " · 每段独立")
    : (hasSrc ? (plan ? `续写 → 成片约 ${(plan.total/24).toFixed(1)} 秒` : "接续续写") : "单段生成");
  const cHint = $("#chainContinueHint");
  if (cHint) cHint.textContent = cont ? "第 2 段起截取上一段末尾 39 帧续写" : "默认不需要：每段单独生成";
  const mHint = $("#chainModeHint");
  if (mHint) {
    mHint.textContent = cont
      ? "需要：第 2 段起接续上一段继续生成。满足条件时通过 tela 故事板一次性连续生成全部段落（tela --shots continue），再精确切分为 seg_01、seg_02…，段间零差异、无重叠、无重复帧，合并成片像一次生成；若分段参考图不一致、断点续跑或自定义帧数不在网格上，则自动回退逐段续写（截取上一段末尾 39 帧作为续写条件，生成后精确裁掉 39 帧锁定前缀，同样零重叠）。每段需大于 39 帧（推荐 ≥ 56 帧，即约 2.4 秒以上）。"
      : "不需要（默认）：每段独立生成，不取前段视频，各自按对应提示词从零开始，段与段之间没有画面衔接；每段单独保存为 seg_01、seg_02…，开启拼接时按顺序直接拼接成一条成片。";
  }
  const box = $("#chainTotal");
  if (box) box.value = chain
    ? (state.merge ? `约 ${total.toFixed(1)} 秒（${n} 段直接拼接 · ${cont ? "段间续写" : "每段独立"}）` : `${n} 段独立输出（不拼接 · ${cont ? "段间续写" : "每段独立"}）`)
    : (hasSrc ? (plan ? `约 ${(plan.total/24).toFixed(1)} 秒（原片 ${(plan.lock/24).toFixed(1)} 秒 + 新增 ${(plan.added/24).toFixed(1)} 秒）` : "—") : "—");
}

/* ---------- 续写源 ---------- */
function extendPlan(){
  const s = (state.sources || []).find(x => x.path === state.extendSource);
  if (!s || !s.frames || s.frames < 39) return null;
  const lock = 39 + Math.floor((s.frames - 39) / 51) * 51;
  const total = 39 + Math.ceil((lock + currentFrames() - 39) / 51) * 51;
  return { src: s, lock, total, added: total - lock };
}
function updateExtSrcHint(){
  const h = $("#extSrcHint");
  if (!h) return;
  if (!state.extendSource) { h.textContent = "不选 = 从头生成"; return; }
  const plan = extendPlan();
  h.textContent = plan
    ? `锁定原片 ${plan.lock} 帧（${(plan.lock/24).toFixed(1)}s）+ 新生成 ${plan.added} 帧（${(plan.added/24).toFixed(1)}s）≈ 成片 ${(plan.total/24).toFixed(1)}s`
    : "续写源帧数不足 39，无法续写";
}
function renderExtendSources(){
  const sel = $("#extendSource");
  if (!sel) return;
  const srcs = state.sources || [];
  if (state.extendSource && !srcs.some(s => s.path === state.extendSource)) state.extendSource = "";
  sel.innerHTML = '<option value="">— 无（从头生成）—</option>' + srcs.map(s => {
    const label = (s.title ? s.title + " · " : "") + s.name + " · " + s.mtime;
    return `<option value="${escapeHtml(s.path)}">${escapeHtml(label)}</option>`;
  }).join("");
  sel.value = state.extendSource || "";
  updateExtSrcHint();
  updateChainUI();
  if (playerState.current) updateExtendActionBtn(playerState.current.name);
}
function updateButtons(){
  const run = state.running;
  $("#btnRender").disabled = false;
  $("#btnRender").textContent = "开始生成";
  const enq = $("#btnEnqueue");
  if (enq) enq.disabled = false;
  const cancelDisplay = run ? "block" : "none";
  if ($("#btnCancel").style.display !== cancelDisplay) $("#btnCancel").style.display = cancelDisplay;
  document.body.classList.toggle("job-running", !!run);
  updateQueueStartBtn();
}

let _renderSubmitting = false;

async function startRender(forceQueue){
  if (_renderSubmitting) return;
  const frames = currentFrames();
  const segCount = currentChainSegs();
  if (state.mode !== "t2v") {
    const mainMissing = [];
    state.photos.forEach((p, idx) => { if (isMissingPhoto(p)) mainMissing.push(`位置 ${idx + 1}（${p.ref || p.name}）`); });
    if (mainMissing.length) {
      uiAlert({
        title: "主参考图存在未补选的缺失槽位",
        desc: `主参考图以下位置仍为缺失占位：${mainMissing.join("、")}。\n请先点击图库或对应缺失槽位补选图片（或删除该槽位）后再生成，以免 <Picture N> 编号错位。`,
        type: "warn",
      });
      return;
    }
    if (!state.photos.some(isValidPhoto)) { uiToast("请先选择照片（可上传多张，人物参考最多 8 张）", "warn"); return; }
    if (segCount > 1) {
      const missSegs = [];
      for (let i = 2; i <= segCount; i++) {
        const rs = resolveSegPhotos(i);
        const slots = [];
        rs.forEach((p, idx) => { if (isMissingPhoto(p)) slots.push(idx + 1); });
        if (slots.length) missSegs.push(`第 ${i} 段（位置 ${slots.join("、")}）`);
      }
      if (missSegs.length) {
        const preview = missSegs.slice(0, 5).join("、") + (missSegs.length > 5 ? ` 等共 ${missSegs.length} 段` : "");
        uiAlert({
          title: "分段参考图存在未补选的缺失槽位",
          desc: `${preview} 仍有缺失参考图占位。\n请点击「一键使用主参考图」按位置一键补齐，或点击对应缺失槽位手动补选后再开始生成。`,
          type: "warn",
        });
        return;
      }
    }
  }
  const prompt = $("#prompt").value.trim();
  if (!prompt) { uiToast("请填写提示词", "warn"); return; }
  if (state.extendSource && segCount > 1) { uiToast("已选择续写源时请将逐段续写选为「单段」（1 段）；要生成多段请先清空续写源", "warn"); return; }
  if (state.extendSource && !extendPlan()) { uiToast("所选续写源视频不足 39 帧，无法续写，请更换续写源", "warn"); return; }
  const segPrompts = [prompt];
  if ((segCount > 1 && state.chainContinue) || state.extendSource) {
    if (frames <= 39) { uiToast("续写要求每段帧数大于 39（推荐至少 56 帧，约 2.4 秒）", "warn"); return; }
  }
  if (segCount > 1 && state.chainContinue) {
    const genFrames = Math.ceil(frames / 17) * 17;
    if (39 + genFrames > 651) { uiToast("段间续写每段最多 612 帧（需预留 39 帧衔接画面，总长不超过 651 帧）", "warn"); return; }
  }
  if (segCount > 1) {
    for (let i = 2; i <= segCount; i++) {
      const t = document.querySelector(`#chainPrompts textarea[data-seg="${i}"]`);
      segPrompts.push(((t && t.value.trim()) || prompt));
    }
  }
  const validMainPhotos = state.photos.filter(isValidPhoto).slice(0, maxPhotos()).map(p => p.path);
  const segPhotos = [validMainPhotos];
  for (let i = 2; i <= segCount; i++) segPhotos.push(resolveSegPhotos(i).filter(isValidPhoto).slice(0, maxPhotos()).map(p => p.path));
  const seedRaw = parseInt($("#seed").value || "1489", 10);
  const payload = {
    mode: state.mode,
    photos: validMainPhotos,
    photo: validMainPhotos.length ? validMainPhotos[0] : "",
    segment_photos: segPhotos,
    prompt, frames,
    chain: segCount, merge: state.merge, chain_continue: !!state.chainContinue, segment_prompts: segPrompts,
    extend_source: state.extendSource || "",
    queue_only: !!forceQueue,
    title: $("#workTitle") ? $("#workTitle").value.trim() : "",
    size: $("#size").value, seed: isNaN(seedRaw) ? 1489 : seedRaw, audio: $("#audio").value,
  };
  _renderSubmitting = true;
  const bRender = $("#btnRender"), bEnq = $("#btnEnqueue");
  if (bRender) bRender.disabled = true;
  if (bEnq) bEnq.disabled = true;
  try {
    const res = await fetch("/api/render", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(payload) });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    renderQueueList(data);
    if (data.queued) {
      uiToast(forceQueue ? `已加入生成队列（第 ${data.position || state.queue.length} 位）` : `当前有任务运行，已自动加入队列（第 ${data.position || state.queue.length} 位）`, "info");
      switchOutTab("queue");
      if (state.running) pollJob();
      return;
    }
    state.lastJobStatus = "";
    state.logClearOffset = 0;
    state.running = true;
    state.pollErrCount = 0;
    state.pollNextTries = 0;
    updateButtons();
    pollJob();
  } catch(e) {
    uiToast("提交生成任务失败：" + e, "error");
  } finally {
    _renderSubmitting = false;
    if (bRender) bRender.disabled = false;
    if (bEnq) bEnq.disabled = false;
  }
}

async function stopRender(){
  if (!state.running) return;
  if (!(await uiConfirm({
    title: "停止当前生成任务",
    desc: "确定要立即停止正在运行的生成任务吗？",
    note: "当前段尚未完成的进度不会保留；若队列中有其他任务，将自动接续执行下一个。",
    danger: true,
    icon: "⏹",
    okText: "确认停止",
  }))) return;
  setElText($("#phaseText"), "正在停止…");
  try {
    const res = await fetch("/api/cancel", { method:"POST" });
    const data = await res.json().catch(() => ({}));
    if (data.error) uiToast(data.error, "error");
  } catch(e) {
    uiToast("发送停止指令失败：" + e, "error");
  }
  setTimeout(pollJob, 300);
}

function appendLogLines(frag, lines, needSep){
  lines.forEach((l, idx) => {
    if (idx > 0 || needSep) frag.appendChild(document.createTextNode("\n"));
    const span = document.createElement("span");
    if (/error|failed|out of memory/i.test(l) || l.startsWith("[已停止]")) span.className = "bad";
    else if (l.startsWith("window_step")) span.className = "hi";
    span.textContent = l;
    frag.appendChild(span);
  });
}

function findLogOverlap(shown, lines){
  // 快照只保留最近 400 行，窗口可能向前滚动；优先按“已显示内容是新快照前缀”快速匹配
  const maxK = Math.min(shown.length, lines.length);
  for (let k = maxK; k > 0; k--) {
    if (shown[shown.length - 1] !== lines[k - 1]) continue;
    let ok = true;
    for (let i = 0; i < k; i++) {
      if (shown[shown.length - k + i] !== lines[i]) { ok = false; break; }
    }
    if (ok) return k;
  }
  return 0;
}

/* 日志增量渲染：只追加新行，避免每次轮询整块重建 innerHTML */
function renderJobLog(job){
  const log = $("#log");
  if (!log) return;
  const allLines = job.log || [];
  const offset = Math.min(allLines.length, state.logClearOffset || 0);
  const lines = allLines.slice(offset);
  if (!lines.length) {
    if (offset > 0 && (state.logShown || []).length) {
      log.textContent = "日志已清空";
      state.logShown = [];
      state.logDomCount = 0;
    }
    return;
  }
  const shown = state.logShown || [];
  const overlap = shown.length ? findLogOverlap(shown, lines) : 0;
  const nearBottom = (log.scrollHeight - log.scrollTop - log.clientHeight) < 42;
  if (overlap === 0) {
    while (log.firstChild) log.removeChild(log.firstChild);
    const frag = document.createDocumentFragment();
    appendLogLines(frag, lines, false);
    log.appendChild(frag);
    state.logShown = lines.slice();
    state.logDomCount = lines.length;
  } else if (overlap < lines.length) {
    const added = lines.slice(overlap);
    const frag = document.createDocumentFragment();
    appendLogLines(frag, added, true);
    log.appendChild(frag);
    let domCount = (state.logDomCount || 0) + added.length;
    while (domCount > 500) {
      const first = log.firstChild;
      if (!first) break;
      log.removeChild(first);
      if (log.firstChild && log.firstChild.nodeType === 3) log.removeChild(log.firstChild);
      domCount--;
    }
    state.logDomCount = domCount;
    let nextShown = shown.slice(shown.length - overlap).concat(added);
    if (nextShown.length > 600) nextShown = nextShown.slice(-600);
    state.logShown = nextShown;
  } else {
    return;
  }
  if (nearBottom) log.scrollTop = log.scrollHeight;
}

function renderJob(job){
  if (!job) return;
  state.lastJobSnapshot = job;
  if (job.id && job.id !== state.lastJobId) {
    if (state.lastJobId) loadHistory();
    state.lastJobId = job.id;
    state.lastJobStatus = "";
    state.lastOutsKey = "";
    state.logClearOffset = 0;
    state.logShown = [];
    state.logDomCount = 0;
    state.lastFillPct = "";
    if (job.status === "starting" || job.status === "running") switchOutTab("log");
  }
  const wasRunning = state.running;
  state.running = job.status === "starting" || job.status === "running";
  updateButtons();
  const headEl = $("#phase").parentElement;
  if (headEl.classList.contains("running") !== state.running) headEl.classList.toggle("running", state.running);
  setElText($("#phaseText"), job.phase || "");
  setElText($("#elapsed"), fmtTime(job.elapsed || 0));
  const pct = Math.max(0, Math.min(100, job.percent || 0));
  const pctKey = pct.toFixed(1);
  if (state.lastFillPct !== pctKey) {
    state.lastFillPct = pctKey;
    $("#fill").style.width = pct + "%";
  }
  const indet = state.running && !job.units_total;
  const barEl = $("#bar");
  if (barEl.classList.contains("indet") !== indet) barEl.classList.toggle("indet", indet);
  const segTag = job.seg_total > 1
    ? `每段 ${job.frames} 帧 · 共 ${job.seg_total} 段` + (job.chain_continue ? " · 段间续写" : " · 每段独立") + (job.merge === false ? " · 仅分段输出" : " · 自动拼接") + " · "
    : `${job.frames} 帧 ≈ ${(job.frames/24).toFixed(1)} 秒`;
  if (job.units_total) {
    setElText($("#progressInfo"), `${segTag} · ${job.windows} 个窗口 × ${job.steps} 步 · ${job.units_done}/${job.units_total} 单元 · ${pct.toFixed(0)}%`);
  } else {
    setElText($("#progressInfo"), segTag + (state.running ? " · 加载模型中…" : ""));
  }
  const modeNames = { ref:"Ref2VA 人物参考 · Pika 6步", i2v:"FL2VA 首帧图生视频 · Turbo 8步", t2v:"FL2VA 文生视频 · Turbo 8步" };
  const reqMode = (job.req && job.req.mode) || "";
  setElText($("#jobModel"), (modeNames[reqMode] || "") + (job.seg_total > 1 ? " · 逐段续写" : "") + ((job.req && job.req.extend_source) ? " · 接续已有成片" : ""));
  const err = $("#errBox");
  if (job.status === "error" && job.error) {
    const errText = "错误：" + job.error;
    if (err.textContent !== errText) err.textContent = errText;
    if (err.style.display !== "block") err.style.display = "block";
  } else if (err.style.display !== "none") {
    err.style.display = "none";
  }
  renderJobLog(job);
  const outsNow = job.outputs || [];
  const outsKey = outsNow.map(o => o.url).join("|");
  if (outsNow.length && outsKey !== state.lastOutsKey && job.status !== "done" && job.status !== "cancelled" && job.status !== "error") {
    state.lastOutsKey = outsKey;
    if ($("#player").style.display === "none") {
      showResultPending(outsNow[0].name, job.stats, outsNow[0].url, outsNow[0].label, (job.req && job.req.title) || "");
    }
    renderOutputs(job);
    loadHistory();
  }
  if (job.status === "done" && job.status !== state.lastJobStatus) {
    const outs = job.outputs || [];
    state.lastOutsKey = outsKey;
    const pEl = $("#player");
    const isWatching = (typeof playerState !== "undefined" && playerState.theater) || (pEl && pEl.style.display !== "none" && !pEl.paused);
    if (isWatching) {
      if (outs.length) renderOutputs(job);
      uiToast("新视频已生成完成！可在「历史作品」或「生成结果」查看", "ok");
    } else if (outs.length) {
      showResultPending(outs[0].name, job.stats, outs[0].url, outs[0].label, (job.req && job.req.title) || "");
      renderOutputs(job);
    } else if (job.out_name) {
      showResultPending(job.out_name, job.stats, null, "", (job.req && job.req.title) || "");
      $("#resultSegs").innerHTML = "";
    }
    state.running = false;
    updateButtons();
    loadHistory();
  }
  if ((job.status === "cancelled" || job.status === "error") && state.lastJobStatus !== job.status) {
    state.running = false;
    updateButtons();
    loadHistory();
  }
  state.lastJobStatus = job.status;
}

async function pollJob(){
  clearTimeout(state.pollTimer);
  const token = (state.pollToken = (state.pollToken || 0) + 1);
  const wasRunning = state.running;
  try {
    const res = await fetch("/api/job");
    const data = await res.json();
    if (token !== state.pollToken) return;
    state.pollErrCount = 0;
    renderQueueList(data);
    if (data.job) {
      renderJob(data.job);
      if (data.job.status === "starting" || data.job.status === "running") {
        state.pollNextTries = 0;
        state.pollTimer = setTimeout(pollJob, 900);
        return;
      }
    } else if (wasRunning) {
      // 后端服务被重启后内存中的当前任务丢失，及时解除假“运行中”画面并刷新历史，避免误以为仍在执行
      $("#phase").parentElement.classList.remove("running");
      setElText($("#phaseText"), "服务已重启，原任务已中断（可在下方「历史作品」点击「▶ 继续生成」）");
      $("#bar").classList.remove("indet");
      loadHistory();
      if (typeof uiToast === "function") uiToast("检测到后端服务已重启，原任务已中断；已完成的分段已保存在历史作品中，可点「继续生成」", "warn");
    }
    // 刚结束一个任务且队列仍有任务时，短暂补轮询，防止错过 advance_queue 自动接棒下一任务
    if ((wasRunning || state.pollNextTries > 0) && (data.queue || []).length > 0 && state.pollNextTries < 4) {
      state.pollNextTries++;
      state.pollTimer = setTimeout(pollJob, 450);
      return;
    }
    state.pollNextTries = 0;
  } catch(e) {
    if (token !== state.pollToken) return;
    if (wasRunning && (state.pollErrCount || 0) < 10) {
      state.pollErrCount = (state.pollErrCount || 0) + 1;
      state.pollTimer = setTimeout(pollJob, 1500);
      return;
    }
  }
  if (token !== state.pollToken) return;
  state.running = false;
  updateButtons();
}
