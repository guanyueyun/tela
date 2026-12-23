/* Tela Studio · 历史记录：列表、重命名、拼接、继续生成、再生成与提示词编辑 */
/* ---------- 历史记录重命名 ---------- */
async function renameItem(kind, key, currentTitle){
  const input = await uiPrompt({
    title: "重命名作品标题",
    hint: "输入新的作品标题（留空则清除标题）",
    value: currentTitle || "",
    placeholder: "例如：海边唱歌 五段续写",
    maxLen: 80,
  });
  if (input === null) return;
  const title = input.trim();
  try {
    const res = await fetch("/api/rename", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({ kind, name: key, title })
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    await loadHistory();
  } catch(e) {
    uiToast("重命名失败：" + e, "error");
  }
}

/* ---------- 历史作品：收藏与删除 ---------- */
async function toggleHistoryFavorite(kind, key, btn){
  if (!key || (btn && btn.dataset.busy === "1")) return;
  if (btn) { btn.dataset.busy = "1"; btn.disabled = true; }
  try {
    const res = await fetch("/api/history/favorite", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, key })
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    uiToast(data.favorite ? "已加入收藏" : "已取消收藏", "ok");
    await loadHistory();
  } catch(e) {
    uiToast("收藏操作失败：" + e, "error");
  } finally {
    if (btn) { delete btn.dataset.busy; btn.disabled = false; }
  }
}

async function deleteHistoryItem(kind, key, title, btn){
  if (!key || (btn && btn.dataset.busy === "1")) return;
  const isChain = kind === "chain";
  const label = title || key;
  const ok = await uiConfirm({
    title: isChain ? "删除多段续写记录" : "删除历史作品",
    desc: isChain
      ? `确定永久删除多段任务「${label}」吗？\n将删除该任务的所有分段视频、拼接成片、任务记录与提示词记录。`
      : `确定永久删除视频「${label}」吗？\n将删除磁盘上的视频文件、任务记录与提示词记录。`,
    note: "此操作不可恢复；若作品已收藏，也会同时从收藏列表移除。",
    danger: true,
    icon: "🗑",
    okText: "确认删除",
  });
  if (!ok) return;
  if (btn) { btn.dataset.busy = "1"; btn.disabled = true; }
  try {
    const res = await fetch("/api/history/delete", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, key })
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    const deletedNames = Array.isArray(data.deleted) ? data.deleted : [];
    if (playerState.current && deletedNames.includes(playerState.current.name)) clearPreview();
    const deletedPaths = Array.isArray(data.deleted_paths) ? data.deleted_paths : [];
    if (state.extendSource && deletedPaths.includes(state.extendSource)) {
      state.extendSource = "";
      const sel = $("#extendSource");
      if (sel) sel.value = "";
      if (typeof updateExtSrcHint === "function") updateExtSrcHint();
      if (typeof updateChainUI === "function") updateChainUI();
    }
    uiToast("已删除", "ok");
    await loadHistory();
  } catch(e) {
    uiToast("删除失败：" + e, "error");
  } finally {
    if (btn) { delete btn.dataset.busy; btn.disabled = false; }
  }
}

/* ---------- 后续拼接分段任务 ---------- */
async function mergeChain(id, btn){
  if (state.running) { uiToast("当前有生成任务在运行，请等待完成后再拼接", "warn"); return; }
  if (!(await uiConfirm({
    title: "拼接分段视频",
    desc: "确定将该任务的所有分段按顺序直接拼接成一条成片吗？",
    note: "无重叠、无转场直接顺序拼接，原分段文件会保留。",
    danger: false,
    icon: "⛓",
    okText: "开始拼接",
  }))) return;
  const oldText = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "拼接中…"; }
  try {
    const res = await fetch("/api/chain/merge", {
      method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({ id })
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); if (btn) { btn.disabled = false; btn.textContent = oldText; } return; }
    await loadHistory();
    showResult(data.final, "", data.url, "成片");
    $("#resultSegs").innerHTML = "";
  } catch(e) {
    uiToast("拼接请求失败：" + e, "error");
    if (btn) { btn.disabled = false; btn.textContent = oldText; }
  }
}

async function loadHistory(){
  try {
    const res = await fetch("/api/history");
    const data = await res.json();
    state.historyData = { history: data.history || [], chains: data.chains || [] };
    if (Array.isArray(data.sources)) { state.sources = data.sources; renderExtendSources(); }
    renderHistory();
  } catch(e){}
}

function fmtMtime(tsSec){
  if (!tsSec) return "";
  const d = new Date(tsSec * 1000);
  const p = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
function renderHistory(){
  const box = $("#hist");
  const tab = state.histTab || "all";
  const favOnly = tab === "fav";
  const entries = [];
  if (tab !== "chain") (state.historyData.history || []).forEach(h => { if (!favOnly || h.favorite) entries.push({ type:"single", ts: h.ts || 0, h }); });
  const chains = (state.historyData.chains || []).slice();
  // 兼容：正在运行（或刚停止且旧服务尚未重启）的多段任务，实时把已完成分段合成展示到历史作品中
  const lj = state.lastJobSnapshot;
  if (lj && lj.seg_total > 1 && Array.isArray(lj.outputs) && lj.outputs.length && !chains.some(c => c.id === lj.id)) {
    const liveSegs = lj.outputs.filter(o => o.index || (o.label && o.label.startsWith("第 "))).map((o, idx) => ({
      index: o.index || (idx + 1), name: o.name, url: o.url, path: ""
    }));
    if (liveSegs.length) {
      chains.unshift({
        id: lj.id,
        title: (lj.req && lj.req.title) || "",
        status: (lj.status === "starting" || lj.status === "running") ? "running" : (lj.status || "interrupted"),
        ts: lj.started || (Date.now() / 1000),
        mtime: fmtMtime(lj.started || (Date.now() / 1000)),
        seg_total: liveSegs.length,
        seg_planned: lj.seg_total,
        frames: lj.frames,
        chain_continue: !!lj.chain_continue,
        merged: false,
        final: "",
        final_url: "",
        final_path: "",
        source: (lj.req && lj.req.extend_source) || "",
        dir: "",
        segments: liveSegs,
      });
    }
  }
  if (tab !== "single") chains.forEach(c => { if (!favOnly || c.favorite) entries.push({ type:"chain", ts: c.ts || 0, c }); });
  const favTab = document.querySelector('#histTabs .chip[data-tab="fav"]');
  if (favTab) {
    const favCnt = (state.historyData.history || []).filter(h => h.favorite).length
      + (state.historyData.chains || []).filter(c => c.favorite).length;
    favTab.textContent = favCnt ? `★ 收藏 (${favCnt})` : "★ 收藏";
  }
  const q = (state.histQuery || "").trim().toLowerCase();
  const filtered = q ? entries.filter(e => {
    if (e.type === "single") {
      return `${e.h.title || ""} ${e.h.name || ""}`.toLowerCase().includes(q);
    }
    return `${e.c.title || ""} ${e.c.id || ""} ${e.c.final || ""}`.toLowerCase().includes(q);
  }) : entries;
  filtered.sort((a, b) => (b.ts || 0) - (a.ts || 0));
  if (!filtered.length) {
    const emptyTxt = q
      ? `未找到包含「${escapeHtml(state.histQuery)}」的作品`
      : (favOnly ? "暂无收藏作品，可在历史作品卡片上点击「☆ 收藏」添加"
        : (tab === "chain" ? "暂无逐段续写记录，选择 2 段及以上生成后会归类到这里" : "暂无生成记录"));
    box.innerHTML = `<div class="hintline">${emptyTxt}</div>`;
    return;
  }
  box.innerHTML = filtered.map(e => {
    if (e.type === "single") {
      const h = e.h;
      const nm = h.title || h.name;
      const fav = !!h.favorite;
      const sub = `${h.mtime} · ${h.size_mb} MB` + (h.title ? ` · ${escapeHtml(h.name)}` : "");
      return `<div class="hist-item" data-url="${escapeHtml(h.url)}" data-name="${escapeHtml(h.name)}" data-title="${escapeHtml(h.title || "")}">
        <div class="ic">▶</div><div style="min-width:0;flex:1"><div class="nm" title="${escapeHtml(nm)}">${escapeHtml(nm)}</div>
        <div class="sub">${sub}</div></div>
        <div class="hist-btns">
          <button class="hist-rename hist-fav ${fav ? "on" : ""}" data-fav-kind="single" data-fav-key="${escapeHtml(h.name)}" title="${fav ? "取消收藏" : "收藏此作品"}">${fav ? "★ 已收藏" : "☆ 收藏"}</button>
          <button class="hist-rename hist-regen" data-regen-kind="single" data-regen-key="${escapeHtml(h.name)}" data-title="${escapeHtml(h.title || "")}" title="直接用此记录的提示词和参数再生成一份（随机新种子）">再生成一份</button>
          <button class="hist-rename hist-import" data-import-kind="single" data-import-key="${escapeHtml(h.name)}" data-title="${escapeHtml(h.title || "")}" title="导入此记录的提示词到左侧提示词编辑区">导入提示词</button>
          <button class="hist-rename hist-prompt" data-kind="single" data-key="${escapeHtml(h.name)}" data-title="${escapeHtml(h.title || "")}" title="查看、编辑、保存到提示词库或导出提示词">编辑提示词</button>
          <button class="hist-rename hist-ren" data-kind="single" data-key="${escapeHtml(h.name)}" data-title="${escapeHtml(h.title || "")}">重命名</button>
          <button class="hist-rename hist-del" data-del-kind="single" data-del-key="${escapeHtml(h.name)}" data-title="${escapeHtml(h.title || "")}" title="永久删除该视频及提示词记录">删除</button>
        </div></div>`;
    }
    const c = e.c;
    const st = c.status || "done";
    const doneN = (c.segments || []).length || c.seg_total || 0;
    const planN = Math.max(doneN, c.seg_planned || doneN);
    const partial = st !== "done" || doneN < planN;
    const canResume = typeof c.can_resume === "boolean"
      ? c.can_resume
      : (st !== "running" && st !== "queued" && doneN < planN);
    let statusBadge = "";
    if (st === "running") statusBadge = `<span class="ch-status running">生成中 · 已完成 ${doneN}/${planN} 段</span>`;
    else if (st === "queued") statusBadge = `<span class="ch-status running">排队续生中 · 已有 ${doneN}/${planN} 段</span>`;
    else if (st === "cancelled") statusBadge = `<span class="ch-status warn">已停止 · 完成 ${doneN}/${planN} 段</span>`;
    else if (st === "interrupted") statusBadge = `<span class="ch-status warn">已中断 · 完成 ${doneN}/${planN} 段</span>`;
    else if (st === "error") statusBadge = `<span class="ch-status err">中途失败 · 完成 ${doneN}/${planN} 段</span>`;
    else if (doneN < planN) statusBadge = `<span class="ch-status warn">未完 · ${doneN}/${planN} 段</span>`;
    const resumeBtn = canResume
      ? `<button class="seg-play resume-now" data-id="${escapeHtml(c.id)}" data-title="${escapeHtml(c.title || "")}" title="保留已有 ${doneN} 段，从第 ${Math.min(doneN + 1, planN)} 段继续生成剩余分段">${doneN < planN ? `▶ 继续生成 (${doneN + 1}/${planN})` : "▶ 继续完成拼接"}</button>`
      : "";
    const segBtns = (c.segments || []).map(s =>
      `<button class="seg-play" data-url="${escapeHtml(s.url)}" data-name="${escapeHtml(s.name)}" data-label="第 ${s.index} 段" data-title="${escapeHtml(c.title || "")}" title="${escapeHtml(s.path || s.name)}">第 ${s.index} 段</button>`).join("");
    const finalBtn = c.final_url
      ? `<button class="seg-play final" data-url="${escapeHtml(c.final_url)}" data-name="${escapeHtml(c.final)}" data-label="成片" data-title="${escapeHtml(c.title || "")}" title="${escapeHtml(c.final_path || c.final)}">▶ 播放成片</button>`
      : (st !== "running" && st !== "queued" && doneN >= 2 ? `<button class="seg-play merge-now" data-id="${escapeHtml(c.id)}">${partial ? `拼接已有 ${doneN} 段` : "拼接成片"}</button>` : "");
    const finalPath = c.final_path
      ? escapeHtml(c.final_path)
      : (st === "running" ? "任务生成中，已完成的分段可先点击下方按钮预览" : (st === "queued" ? "已加入队列等待继续生成…" : (doneN >= 2 ? "未生成（可点击「继续生成」完成剩余分段，或「拼接已有分段」）" : "未生成（目前仅有 1 段视频，可点击「继续生成」完成剩余分段）")));
    const countTxt = partial ? `${doneN}/${planN} 段` : `${doneN} 段`;
    return `<div class="chain-item">
      <div class="ch-top">
        <div class="ic">⛓</div>
        <div style="min-width:0;flex:1">
          <div class="nm">${c.title ? escapeHtml(c.title) + " · " : ""}逐段续写 · ${countTxt}${c.merged ? " · 已拼接" : (st === "running" || st === "queued" ? "" : " · 仅分段输出")}${statusBadge}</div>
          <div class="sub">${c.mtime} · 每段 ${c.frames || "?"} 帧${c.merged ? " · 直接拼接（无重叠无转场）" : ""} · ${c.chain_continue === false ? "每段独立" : "段间续写"} · 分段按顺序排列${c.source ? " · 接续 " + escapeHtml(String(c.source).split(/[\\\\/]/).pop()) : ""}</div>
        </div>
      </div>
      <div class="chain-paths">
        <div class="path-line"><span>成片路径：</span><code>${finalPath}</code></div>
        <div class="path-line"><span>分段目录：</span><code>${escapeHtml(c.dir || "")}</code></div>
      </div>
      <div class="ch-segs">${resumeBtn}${finalBtn}${c.merged && st !== "running" && st !== "queued" && doneN >= 2 ? `<button class="seg-play merge-now" data-id="${escapeHtml(c.id)}">重新拼接</button>` : ""}${segBtns}<button class="seg-play open-dir" data-dir="${escapeHtml(c.dir || "")}">打开分段目录</button><span class="hist-btns"><button class="hist-rename hist-fav ${c.favorite ? "on" : ""}" data-fav-kind="chain" data-fav-key="${escapeHtml(c.id)}" title="${c.favorite ? "取消收藏" : "收藏此任务"}">${c.favorite ? "★ 已收藏" : "☆ 收藏"}</button><button class="hist-rename hist-regen" data-regen-kind="chain" data-regen-key="${escapeHtml(c.id)}" data-title="${escapeHtml(c.title || "")}" title="直接用此记录的提示词和参数再生成一份全新的多段视频">再生成一份</button><button class="hist-rename hist-import" data-import-kind="chain" data-import-key="${escapeHtml(c.id)}" data-title="${escapeHtml(c.title || "")}" title="导入此记录的全部提示词到左侧提示词编辑区">导入提示词</button><button class="hist-rename hist-prompt" data-kind="chain" data-key="${escapeHtml(c.id)}" data-title="${escapeHtml(c.title || "")}" title="查看、编辑、增减分段、保存到提示词库或导出">编辑提示词</button><button class="hist-rename hist-ren rename-chain" data-kind="chain" data-key="${escapeHtml(c.id)}" data-title="${escapeHtml(c.title || "")}">重命名</button><button class="hist-rename hist-del" data-del-kind="chain" data-del-key="${escapeHtml(c.id)}" data-title="${escapeHtml(c.title || "")}" title="永久删除该任务的全部分段、成片与提示词记录">删除</button></span></div>
    </div>`;
  }).join("");
  box.querySelectorAll(".hist-item").forEach(el => el.onclick = (e) => {
    if (e.target.closest(".hist-btns")) return;
    box.querySelectorAll(".hist-item,.chain-item,.seg-play").forEach(x => x.classList.remove("on"));
    el.classList.add("on");
    showResult(el.dataset.name, "", el.dataset.url, "成片", el.dataset.title || "");
  });
  box.querySelectorAll(".hist-regen").forEach(btn => btn.onclick = async (e) => {
    e.stopPropagation();
    await regenerateHistoryItem(btn.dataset.regenKind, btn.dataset.regenKey, btn.dataset.title || "", true, btn);
  });
  box.querySelectorAll(".hist-import").forEach(btn => btn.onclick = async (e) => {
    e.stopPropagation();
    await importHistoryToEditor(btn.dataset.importKind, btn.dataset.importKey, btn.dataset.title || "", btn);
  });
  box.querySelectorAll(".hist-prompt").forEach(btn => btn.onclick = async (e) => {
    e.stopPropagation();
    await openHistoryPromptModal(btn.dataset.kind, btn.dataset.key, btn.dataset.title || "");
  });
  box.querySelectorAll(".hist-ren").forEach(btn => btn.onclick = async (e) => {
    e.stopPropagation();
    await renameItem(btn.dataset.kind, btn.dataset.key, btn.dataset.title);
  });
  box.querySelectorAll(".hist-fav").forEach(btn => btn.onclick = async (e) => {
    e.stopPropagation();
    await toggleHistoryFavorite(btn.dataset.favKind, btn.dataset.favKey, btn);
  });
  box.querySelectorAll(".hist-del").forEach(btn => btn.onclick = async (e) => {
    e.stopPropagation();
    await deleteHistoryItem(btn.dataset.delKind, btn.dataset.delKey, btn.dataset.title || "", btn);
  });
  box.querySelectorAll(".seg-play").forEach(btn => btn.onclick = () => {
    if (btn.classList.contains("open-dir")) return;
    if (btn.classList.contains("merge-now")) return;
    if (btn.classList.contains("resume-now")) return;
    box.querySelectorAll(".hist-item,.chain-item,.seg-play").forEach(x => x.classList.remove("on"));
    btn.classList.add("on");
    const card = btn.closest(".chain-item");
    if (card) card.classList.add("on");
    const peers = card ? Array.from(card.querySelectorAll(".seg-play")).filter(x => !x.classList.contains("open-dir") && !x.classList.contains("merge-now") && !x.classList.contains("resume-now")) : [];
    if (peers.length > 1) {
      playerState.playlist = peers.map(x => ({ name: x.dataset.name, url: x.dataset.url, label: x.dataset.label, title: x.dataset.title || "" }));
      playerState.playlistIdx = peers.indexOf(btn);
      showResult(btn.dataset.name, "", btn.dataset.url, btn.dataset.label, btn.dataset.title || "", { keepPlaylist: true });
      renderPlaylistBar();
    } else {
      showResult(btn.dataset.name, "", btn.dataset.url, btn.dataset.label, btn.dataset.title || "");
    }
  });
  box.querySelectorAll(".resume-now").forEach(btn => btn.onclick = async (e) => {
    e.stopPropagation();
    await resumeHistoryChain(btn.dataset.id, btn.dataset.title || "", btn);
  });
  box.querySelectorAll(".open-dir").forEach(btn => btn.onclick = async (e) => {
    e.stopPropagation();
    if (!btn.dataset.dir) return;
    try {
      const res = await fetch("/api/openpath", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({ path: btn.dataset.dir }) });
      const data = await res.json();
      if (data.error) uiToast(data.error, "error");
    } catch(err) { uiToast("打开目录失败：" + err, "error"); }
  });
  box.querySelectorAll(".merge-now").forEach(btn => btn.onclick = async (e) => {
    e.stopPropagation();
    await mergeChain(btn.dataset.id, btn);
  });
}

/* ---------- 历史记录：继续生成 / 再生成一份 / 导入 / 编辑提示词 ---------- */
let _hpData = null;
let _hpSegs = [];
let _hpFilterIdx = 0; // 0 = 全部
let _hpDirty = false;

function historyFallbackPayload(){
  return {
    fallback_mode: state.mode,
    fallback_photos: state.photos.filter(isValidPhoto).map(p => p.path),
    fallback_size: $("#size") ? $("#size").value : "0.92mp",
    fallback_audio: $("#audio") ? $("#audio").value : "generate",
    fallback_frames: currentFrames(),
  };
}
function handleHistoryJobResponse(data){
  renderQueueList(data);
  loadHistory();
  if (data.queued) {
    switchOutTab("queue");
    if (state.running) pollJob();
    return;
  }
  state.lastJobStatus = "";
  state.lastOutsKey = "";
  state.running = true;
  state.pollErrCount = 0;
  state.pollNextTries = 0;
  updateButtons();
  switchOutTab("log");
  pollJob();
}
async function notifyNeedPhotos(msg){
  const ok = await uiConfirm({
    title: "需要先选择参考图",
    desc: msg || "该历史记录未保存参考图（或原图已删除），请先在左侧选择参考图后再继续或再生成。",
    note: "提示：新生成的任务会自动记录所用的参考图，之后即可直接一键继续或再生成一份。",
    icon: "🖼",
    danger: false,
    tone: "warn",
    okText: "去左侧选图",
    cancelText: "关闭",
  });
  if (ok) {
    const side = document.querySelector(".side-scroll");
    if (side) side.scrollTo({ top: 0, behavior: "smooth" });
  }
}
async function resumeHistoryChain(id, titleHint, btn, opts){
  const oldTxt = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "启动中…"; }
  try {
    const res = await fetch("/api/history/resume", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify(Object.assign({ id }, historyFallbackPayload()))
    });
    const data = await res.json();
    if (data.error) {
      if (data.need_photos) await notifyNeedPhotos(data.error);
      else uiToast(data.error, "error");
      return false;
    }
    if (opts && opts.closeModalOnOk) closeHistoryPromptModal(true);
    handleHistoryJobResponse(data);
    return true;
  } catch(e) {
    uiToast("继续生成请求失败：" + e, "error");
    return false;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = oldTxt; }
  }
}
async function regenerateHistoryItem(kind, key, titleHint, newSeed, btn, opts){
  const oldTxt = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "启动中…"; }
  try {
    const res = await fetch("/api/history/regenerate", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify(Object.assign({ kind, key, new_seed: newSeed !== false }, historyFallbackPayload()))
    });
    const data = await res.json();
    if (data.error) {
      if (data.need_photos) await notifyNeedPhotos(data.error);
      else uiToast(data.error, "error");
      return false;
    }
    if (opts && opts.closeModalOnOk) closeHistoryPromptModal(true);
    handleHistoryJobResponse(data);
    return true;
  } catch(e) {
    uiToast("再生成请求失败：" + e, "error");
    return false;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = oldTxt; }
  }
}
async function importHistoryToEditor(kind, key, titleHint, btn){
  const oldTxt = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "导入中…"; }
  try {
    const qs = new URLSearchParams({ kind, key });
    const res = await fetch("/api/history/prompt?" + qs.toString());
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    if (!data.has_prompt) { uiToast("该历史视频未找到保存的提示词记录，可点击「编辑提示词」手动补充。", "warn"); return; }
    const jsonStr = JSON.stringify(data.export_json || {}, null, 2);
    await importPromptText(jsonStr, safeExportBase(data) + ".json");
    if (data.audio) $("#audio").value = data.audio;
    const st = $("#promptImportStatus");
    if (st) st.textContent = `✓ 已导入历史提示词「${data.title || titleHint || data.key}」` + (st.textContent ? `（${st.textContent}）` : "");
    const pEl = $("#prompt");
    if (pEl) pEl.scrollIntoView({ behavior: "smooth", block: "center" });
  } catch(e) {
    uiToast("导入提示词失败：" + e, "error");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = oldTxt; }
  }
}

async function copyTextSafe(txt){
  try {
    await navigator.clipboard.writeText(txt);
    return true;
  } catch(e) {
    const ta = document.createElement("textarea");
    ta.value = txt;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch(err){}
    ta.remove();
    return ok;
  }
}
function downloadTextFile(filename, content, mime){
  const blob = new Blob([content], { type: mime || "text/plain;charset=utf-8" });
  const u = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = u;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(u), 2000);
}
function safeExportBase(data){
  const raw = (data && (data.title || data.id || data.key)) || "tela_prompt";
  return String(raw).replace(/[\\/:*?"<>|]+/g, "_").replace(/\.mp4$/i, "").trim().slice(0, 60) || "tela_prompt";
}
function buildHpExport(){
  const d = _hpData || {};
  const segs = _hpSegs || [];
  let lastNonEmpty = 0;
  segs.forEach((s, i) => { if ((s.prompt && s.prompt.trim()) || (s.photos && s.photos.length)) lastNonEmpty = i + 1; });
  const active = lastNonEmpty ? segs.slice(0, lastNonEmpty) : [];
  const firstPrompt = active.length ? (active[0].prompt || "").trim() : "";
  const export_obj = {};
  if (d.title) { export_obj.name = d.title; export_obj.title = d.title; }
  else export_obj.name = d.id || d.key || "tela_prompt";
  const effMode = d.mode || d.inferred_mode || "";
  if (["ref", "i2v", "t2v"].includes(effMode)) export_obj.mode = effMode;
  if (d.frames) export_obj.frames = d.frames;
  let export_txt = "";
  if (active.length > 1) {
    if (typeof d.merge === "boolean") export_obj.merge = d.merge;
    if (typeof d.chain_continue === "boolean") export_obj.chain_continue = d.chain_continue;
    if (d.photos && d.photos.length) export_obj.photos = d.photos;
    export_obj.segments = active.map(s => {
      const p = (s.prompt || "").trim() || firstPrompt;
      return (s.photos && s.photos.length) ? { prompt: p, photos: s.photos } : { prompt: p };
    });
    export_txt = active.map(s => `--- 第${s.index}段 ---\n${(s.prompt || "").trim() || firstPrompt}`).join("\n\n");
  } else if (active.length === 1) {
    if (d.photos && d.photos.length) export_obj.photos = d.photos;
    export_obj.text = firstPrompt;
    export_txt = firstPrompt;
  }
  return { export_obj, export_txt, has_prompt: !!firstPrompt };
}
function updateHpActionButtons(){
  const d = _hpData;
  if (!d) return;
  const exp = buildHpExport();
  const running = d.status === "running" || d.status === "queued";
  const has = exp.has_prompt;
  ["#btnHpCopyAll", "#btnHpExportTxt", "#btnHpExportJson", "#btnHpSaveLib", "#btnHpApply", "#btnHpRegen"].forEach(s => {
    const b = $(s);
    if (b) b.disabled = !has;
  });
  const saveBtn = $("#btnHpSave");
  if (saveBtn) {
    saveBtn.disabled = running || !has;
    saveBtn.textContent = _hpDirty ? "保存修改 *" : "保存修改";
  }
  const addBtn = $("#btnHpAddSeg");
  if (addBtn) {
    const showAdd = d.kind === "chain" && !running && _hpSegs.length < 20;
    addBtn.style.display = showAdd ? "inline-flex" : "none";
  }
  const resBtn = $("#btnHpResume");
  if (resBtn) {
    const doneN = d.seg_done || 0;
    const planN = _hpSegs.length;
    const canRes = d.kind === "chain" && !running && (planN > doneN || !!d.can_resume);
    resBtn.style.display = canRes ? "inline-flex" : "none";
    resBtn.disabled = !has;
    resBtn.textContent = planN > doneN ? `▶ 继续生成 (${doneN + 1}/${planN})` : "▶ 继续完成拼接";
  }
}
async function closeHistoryPromptModal(force){
  if (!force && _hpDirty) {
    const ok = await uiConfirm({
      title: "放弃未保存的修改？",
      desc: "当前历史提示词有尚未保存的修改，确定直接关闭吗？",
      okText: "放弃并关闭",
      danger: true,
    });
    if (!ok) return;
  }
  $("#histPromptModal").classList.remove("open");
  _hpData = null;
  _hpSegs = [];
  _hpFilterIdx = 0;
  _hpDirty = false;
}
function renderHistoryPromptBody(){
  const d = _hpData;
  const metaBox = $("#hpMeta"), warnBox = $("#hpWarn"), navBox = $("#hpNav"), listBox = $("#hpList");
  if (!d) return;
  const running = d.status === "running" || d.status === "queued";
  const pills = [];
  const effMode = d.mode || d.inferred_mode || "";
  if (effMode && MODE_NAMES[effMode]) pills.push(`模式：<b>${escapeHtml(MODE_NAMES[effMode])}</b>${d.mode ? "" : "（推测）"}`);
  if (d.frames) pills.push(`每段：<b>${d.frames} 帧</b>（≈ ${(d.frames / 24).toFixed(1)}s）`);
  if (d.size) pills.push(`尺寸：<b>${escapeHtml(d.size)}</b>`);
  if (d.seed !== undefined && d.seed !== null && d.seed !== "") pills.push(`原种子：<b>${escapeHtml(d.seed)}</b>`);
  if (d.kind === "chain") {
    pills.push(`进度：<b>已完成 ${d.seg_done || 0} / 计划 ${_hpSegs.length} 段</b>`);
    if (typeof d.chain_continue === "boolean") pills.push(d.chain_continue ? "<b>段间续写</b>" : "<b>每段独立</b>");
  }
  if (d.photos && d.photos.length) pills.push(`主参考图：<b>${escapeHtml(d.photos.join("、"))}</b>`);
  metaBox.innerHTML = pills.map(p => `<span class="pill">${p}</span>`).join("");

  if (!d.has_saved_photos && effMode !== "t2v") {
    const curCnt = state.photos.filter(isValidPhoto).length;
    const missTip = (d.missing_saved_photos && d.missing_saved_photos.length)
      ? `原记录参考图（${escapeHtml(d.missing_saved_photos.join("、"))}）已从图库删除。`
      : "该历史记录未保存参考图（早期版本生成）。";
    warnBox.innerHTML = `⚠️ ${missTip}直接点击「继续生成」或「再生成一份」时，将自动使用左侧当前已选的参考图（当前已选 <b>${curCnt}</b> 张${curCnt ? "" : "，请先到左侧选图"}）。`;
  } else {
    warnBox.innerHTML = "";
  }

  const segs = _hpSegs;
  const maxGen = d.max_generated_index || 0;
  if (segs.length > 1) {
    navBox.innerHTML = `<button type="button" class="cat-chip ${_hpFilterIdx === 0 ? "on" : ""}" data-seg="0">全部 (${segs.length} 段)</button>`
      + segs.map(s => `<button type="button" class="cat-chip ${_hpFilterIdx === s.index ? "on" : ""}" data-seg="${s.index}">第 ${s.index} 段${s.generated ? "" : " · 未跑"}</button>`).join("");
    navBox.querySelectorAll("[data-seg]").forEach(b => b.onclick = () => {
      _hpFilterIdx = parseInt(b.dataset.seg, 10) || 0;
      renderHistoryPromptBody();
    });
  } else {
    navBox.innerHTML = "";
  }
  const show = _hpFilterIdx ? segs.filter(s => s.index === _hpFilterIdx) : segs;
  listBox.innerHTML = show.map(s => {
    const headLabel = d.kind === "chain" ? `第 ${s.index} 段提示词` : "生成提示词";
    const statusTag = d.kind === "chain"
      ? (s.generated ? '<span class="hp-tag ok">已生成</span>' : '<span class="hp-tag pend">未运行</span>')
      : "";
    const canDel = d.kind === "chain" && !running && !s.generated && s.index > maxGen && segs.length > Math.max(1, maxGen);
    const photosRow = (s.photos && s.photos.length)
      ? `<div class="hp-card-photos">${s.photos.map((p, i) => `<span>&lt;Picture ${i + 1}&gt; ${escapeHtml(p)}</span>`).join("")}</div>`
      : "";
    const ph = s.index === 1
      ? "输入主提示词（修改后点击「保存修改」生效）…"
      : "输入本段提示词；留空则在继续生成时自动沿用第 1 段主提示词…";
    return `<div class="hp-card" data-hpcard="${s.index}">
      <div class="hp-card-head">
        <div class="hp-card-title"><span>${headLabel}</span>${statusTag}</div>
        <div class="hp-card-acts">
          <button type="button" class="mini-btn" style="margin:0" data-cpseg="${s.index}">复制本段</button>
          ${canDel ? `<button type="button" class="mini-btn" style="margin:0;color:#ff9db0" data-delseg="${s.index}" title="移除该未运行分段">移除</button>` : ""}
        </div>
      </div>
      ${photosRow}
      <textarea class="hp-ta" data-seg="${s.index}" spellcheck="false" placeholder="${ph}" ${running ? "readonly" : ""}>${escapeHtml(s.prompt || "")}</textarea>
    </div>`;
  }).join("");

  listBox.querySelectorAll("textarea.hp-ta").forEach(ta => {
    ta.oninput = () => {
      const idx = parseInt(ta.dataset.seg, 10);
      const seg = _hpSegs.find(x => x.index === idx);
      if (seg) seg.prompt = ta.value;
      _hpDirty = true;
      $("#hpStatus").textContent = "有未保存的修改（点击「保存修改」保存，或直接点「继续生成 / 再生成一份」自动保存）";
      updateHpActionButtons();
    };
  });
  listBox.querySelectorAll("textarea.hp-ta").forEach(t => {
    mountHighlight(t);
    enhancePromptEditor(t, { title: t.dataset.seg === "1" ? "主提示词（第 1 段）" : `第 ${t.dataset.seg} 段提示词` });
  });
  listBox.querySelectorAll("[data-cpseg]").forEach(btn => btn.onclick = async () => {
    const idx = parseInt(btn.dataset.cpseg, 10);
    const seg = _hpSegs.find(x => x.index === idx);
    if (!seg) return;
    const ok = await copyTextSafe(seg.prompt || "");
    $("#hpStatus").textContent = ok ? `✓ 已复制第 ${idx} 段提示词` : "复制失败";
  });
  listBox.querySelectorAll("[data-delseg]").forEach(btn => btn.onclick = () => {
    const idx = parseInt(btn.dataset.delseg, 10);
    const pos = _hpSegs.findIndex(x => x.index === idx);
    if (pos < 0) return;
    _hpSegs.splice(pos, 1);
    _hpSegs.forEach((s, i) => { s.index = i + 1; });
    if (_hpFilterIdx > _hpSegs.length) _hpFilterIdx = 0;
    _hpDirty = true;
    $("#hpStatus").textContent = `已移除分段，当前共 ${_hpSegs.length} 段（点击「保存修改」生效）`;
    renderHistoryPromptBody();
  });
  updateHpActionButtons();
}
async function saveHistoryPromptEdits(silent){
  if (!_hpData) return false;
  const first = (_hpSegs[0] && _hpSegs[0].prompt || "").trim();
  if (!first) {
    uiToast(_hpData.kind === "chain" ? "第 1 段主提示词不能为空" : "提示词内容不能为空", "warn");
    return false;
  }
  const btn = $("#btnHpSave");
  if (btn) { btn.disabled = true; btn.textContent = "保存中…"; }
  try {
    const res = await fetch("/api/history/prompt/save", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({
        kind: _hpData.kind,
        key: _hpData.key,
        prompt: first,
        segments: _hpSegs.map(s => (s.prompt || "").trim()),
      })
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return false; }
    _hpData = data;
    _hpSegs = (data.segments || []).map(s => ({
      index: s.index,
      prompt: s.prompt || "",
      photos: Array.isArray(s.photos) ? s.photos.slice() : [],
      generated: !!s.generated,
    }));
    _hpDirty = false;
    renderHistoryPromptBody();
    loadHistory();
    if (!silent) $("#hpStatus").textContent = "✓ 提示词修改已保存到历史记录";
    return true;
  } catch(e) {
    uiToast("保存提示词失败：" + e, "error");
    return false;
  } finally {
    updateHpActionButtons();
  }
}
async function saveHistoryPromptToLibrary(){
  if (!_hpData) return;
  const exp = buildHpExport();
  if (!exp.has_prompt) { uiToast("提示词为空，无法保存", "warn"); return; }
  const defName = _hpData.title || safeExportBase(_hpData);
  const name = await uiPrompt({
    title: "保存到提示词库",
    hint: "将把当前提示词保存到左侧「提示词管理」的提示词库下拉列表中（多段提示词选中后会自动恢复各段）",
    value: defName,
    placeholder: "输入提示词名称…",
    maxLen: 60,
  });
  if (name === null) return;
  const cleanName = name.trim();
  if (!cleanName) { uiToast("请填写提示词名称", "warn"); return; }
  const mode = _hpData.mode || _hpData.inferred_mode || state.mode || "ref";
  try {
    const res = await fetch("/api/prompts/save", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({ id: "", name: cleanName, mode, text: exp.export_txt })
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    state.prompts = data.prompts || [];
    const match = state.prompts.find(p => p.name === cleanName && (p.mode || "ref") === mode && p.text === exp.export_txt);
    if (mode === state.mode && match) state.selectedPromptId = match.id;
    renderPromptSelect();
    $("#hpStatus").textContent = `✓ 已保存到提示词库「${cleanName}」（${MODE_NAMES[mode] || mode}）`;
  } catch(e) {
    uiToast("保存到提示词库失败：" + e, "error");
  }
}
let _hpReqToken = 0;
async function openHistoryPromptModal(kind, key, titleHint){
  const reqToken = ++_hpReqToken;
  _hpData = null;
  _hpSegs = [];
  _hpFilterIdx = 0;
  _hpDirty = false;
  $("#hpTitle").textContent = `编辑 / 查看提示词 · ${titleHint || key}`;
  $("#hpMeta").innerHTML = "";
  $("#hpWarn").innerHTML = "";
  $("#hpNav").innerHTML = "";
  $("#hpList").innerHTML = '<div class="mgr-empty">正在读取提示词…</div>';
  $("#hpStatus").textContent = "";
  $("#btnHpAddSeg").style.display = "none";
  $("#btnHpResume").style.display = "none";
  ["#btnHpCopyAll", "#btnHpExportTxt", "#btnHpExportJson", "#btnHpSaveLib", "#btnHpApply", "#btnHpSave", "#btnHpRegen"].forEach(s => { const b = $(s); if (b) b.disabled = true; });
  $("#histPromptModal").classList.add("open");
  try {
    const qs = new URLSearchParams({ kind, key });
    const res = await fetch("/api/history/prompt?" + qs.toString());
    const data = await res.json();
    if (reqToken !== _hpReqToken) return;
    if (data.error) { $("#hpList").innerHTML = `<div class="mgr-empty">${escapeHtml(data.error)}</div>`; return; }
    _hpData = data;
    _hpSegs = (data.segments || []).map(s => ({
      index: s.index,
      prompt: s.prompt || "",
      photos: Array.isArray(s.photos) ? s.photos.slice() : [],
      generated: !!s.generated,
    }));
    if (!_hpSegs.length) {
      _hpSegs = [{ index: 1, prompt: "", photos: Array.isArray(data.photos) ? data.photos.slice() : [], generated: true }];
      $("#hpStatus").textContent = "原历史视频未找到提示词记录，你可以直接在此补充并保存";
    }
    $("#hpTitle").textContent = `编辑 / 查看提示词 · ${data.title || titleHint || data.key || data.id}`;
    renderHistoryPromptBody();
  } catch(e) {
    if (reqToken !== _hpReqToken) return;
    $("#hpList").innerHTML = `<div class="mgr-empty">读取失败：${escapeHtml(String(e))}</div>`;
  }
}
