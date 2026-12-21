/* Tela Studio · 预览与工作室播放器 */
/* ---------- 预览与工作室播放器 ---------- */
const PLAYER_RATES = [1, 0.5, 0.75, 1.5, 2];
const playerState = {
  loop: (function(){ try { const v = localStorage.getItem("tela_player_loop_v1"); return v === null ? true : v === "1"; } catch(e){ return true; } })(),
  muted: (function(){ try { return localStorage.getItem("tela_player_muted_v1") === "1"; } catch(e){ return false; } })(),
  volume: (function(){ try { const v = parseFloat(localStorage.getItem("tela_player_vol_v1")); return Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 1; } catch(e){ return 1; } })(),
  rate: 1,
  autoNext: false,
  theater: false,
  collapsed: (function(){ try { return localStorage.getItem("tela_player_collapsed_v1") === "1"; } catch(e){ return false; } })(),
  current: null,
  playlist: [],
  playlistIdx: -1,
  hudTimer: null,
  toastTimer: null,
};

function fmtClock(sec){
  if (!Number.isFinite(sec) || sec < 0) sec = 0;
  const m = Math.floor(sec / 60);
  const s = (sec % 60).toFixed(1).padStart(4, "0");
  return String(m).padStart(2, "0") + ":" + s;
}
function showPlayerHud(text){
  const hud = $("#playerHud");
  if (!hud) return;
  hud.textContent = text;
  hud.classList.add("show");
  clearTimeout(playerState.hudTimer);
  playerState.hudTimer = setTimeout(() => hud.classList.remove("show"), 900);
}
function showPlayerToast(text){
  const el = $("#playerToast");
  if (!el) return;
  el.textContent = text || "";
  clearTimeout(playerState.toastTimer);
  if (text) playerState.toastTimer = setTimeout(() => { el.textContent = ""; }, 2800);
}
function syncPlayerSettings(){
  const p = $("#player");
  if (!p) return;
  p.loop = !!(playerState.loop && !playerState.autoNext);
  p.muted = !!playerState.muted;
  p.volume = playerState.volume;
  p.playbackRate = playerState.rate;
  const lb = $("#pBtnLoop");
  if (lb) {
    lb.classList.toggle("on", !!playerState.loop);
    lb.textContent = playerState.loop ? "↻ 循环" : "↻ 单次";
  }
  const rb = $("#pBtnRate");
  if (rb) {
    rb.textContent = playerState.rate + "×";
    rb.classList.toggle("on", playerState.rate !== 1);
  }
  const mb = $("#pBtnMute");
  if (mb) mb.textContent = (playerState.muted || playerState.volume === 0) ? "🔇" : (playerState.volume < 0.5 ? "🔉" : "🔊");
  const vr = $("#pVolRange");
  if (vr) vr.value = playerState.muted ? 0 : playerState.volume;
}
function syncPlayerProgress(){
  const p = $("#player");
  if (!p) return;
  const dur = Number.isFinite(p.duration) && p.duration > 0 ? p.duration : 0;
  const cur = Number.isFinite(p.currentTime) ? p.currentTime : 0;
  const pct = dur ? Math.max(0, Math.min(100, cur / dur * 100)) : 0;
  $("#pSeekFill").style.width = pct + "%";
  $("#pSeekThumb").style.left = pct + "%";
  try {
    if (dur && p.buffered && p.buffered.length) {
      const bEnd = p.buffered.end(p.buffered.length - 1);
      $("#pSeekBuf").style.width = Math.min(100, bEnd / dur * 100) + "%";
    }
  } catch(e){}
  const curF = Math.round(cur * 24), totF = Math.round(dur * 24);
  $("#pTime").innerHTML = `${fmtClock(cur)} <span class="dim">/ ${fmtClock(dur)} · ${curF}/${totF} 帧</span>`;
}
function syncPlayerPlayState(){
  const p = $("#player"), st = $("#playerStage"), btn = $("#pBtnPlay");
  if (!p) return;
  const paused = p.paused || p.ended;
  if (st) st.classList.toggle("paused", paused);
  if (btn) btn.textContent = paused ? "▶" : "⏸";
}
function togglePlayerPlay(){
  const p = $("#player");
  if (!p || p.style.display === "none") return;
  if (p.paused || p.ended) {
    p.play().catch(() => {});
    showPlayerHud("▶ 播放");
  } else {
    p.pause();
    showPlayerHud("⏸ 暂停");
  }
}
function stepPlayerFrame(deltaFrames){
  const p = $("#player");
  if (!p || p.style.display === "none" || !Number.isFinite(p.duration) || !p.duration) return;
  if (!p.paused) p.pause();
  const next = Math.max(0, Math.min(p.duration, p.currentTime + deltaFrames / 24));
  p.currentTime = next;
  syncPlayerProgress();
  showPlayerHud(`${deltaFrames > 0 ? "+" : ""}${deltaFrames} 帧 · 第 ${Math.round(next * 24)} 帧`);
}
function syncPlayerCollapseUI(){
  const card = $("#playerCard");
  if (card) card.classList.toggle("collapsed", !!playerState.collapsed);
  const btn = $("#btnPlayerCollapse");
  if (btn) {
    btn.textContent = playerState.collapsed ? "▾ 展开播放" : "▴ 收起";
    btn.title = playerState.collapsed ? "展开视频播放区域" : "收起隐藏视频播放区域";
    btn.setAttribute("aria-expanded", playerState.collapsed ? "false" : "true");
  }
  const info = $("#playerCollapsedInfo");
  if (info) {
    const c = playerState.current;
    if (c && c.name) {
      const label = (c.title ? c.title + " · " : "") + (c.label ? c.label + " · " : "") + c.name;
      info.textContent = "已收起 · " + label;
      info.title = "点击展开视频播放区域（" + label + "）";
    } else {
      info.textContent = "已收起 · 点击展开";
      info.title = "点击展开视频播放区域";
    }
  }
}
function togglePlayerCollapse(force){
  const next = typeof force === "boolean" ? force : !playerState.collapsed;
  if (next && playerState.theater) toggleTheater(false);
  playerState.collapsed = next;
  try { localStorage.setItem("tela_player_collapsed_v1", next ? "1" : "0"); } catch(e){}
  if (next) {
    const p = $("#player");
    if (p && !p.paused) { try { p.pause(); } catch(e){} }
  }
  syncPlayerCollapseUI();
}
function toggleTheater(force){
  const next = typeof force === "boolean" ? force : !playerState.theater;
  if (next && !playerState.current) return;
  if (next && $("#player").style.display === "none" && playerState.current) {
    const c = playerState.current;
    const idx = playerState.playlist.findIndex(x => x.url === c.url && x.name === c.name);
    if (idx >= 0) { playerState.playlistIdx = idx; showResult(c.name, c.stats || "", c.url, c.label, c.title || "", { keepPlaylist: true, keepCollapsed: true }); renderPlaylistBar(); }
    else showResult(c.name, c.stats || "", c.url, c.label, c.title || "", { keepCollapsed: true });
  }
  playerState.theater = next;
  $("#playerCard").classList.toggle("theater", next);
  $("#theaterMask").classList.toggle("open", next);
  const btn = $("#btnPlayerTheater");
  if (btn) btn.textContent = next ? "✕ 退出大屏" : "⤢ 大屏观看";
  if (!next && playerState.collapsed) {
    const p = $("#player");
    if (p && !p.paused) { try { p.pause(); } catch(e){} }
  }
}
async function grabCurrentFrame(asRef){
  const p = $("#player");
  if (!p || !p.videoWidth || !p.videoHeight) { showPlayerToast("请先播放视频后再截帧"); return; }
  const curF = Math.round((p.currentTime || 0) * 24);
  const baseName = ((playerState.current && playerState.current.name) || "video").replace(/\.[^.]+$/, "");
  const fname = `${baseName}_f${String(curF).padStart(4, "0")}.png`;
  const cv = document.createElement("canvas");
  cv.width = p.videoWidth;
  cv.height = p.videoHeight;
  cv.getContext("2d").drawImage(p, 0, 0, cv.width, cv.height);
  const blob = await new Promise(r => cv.toBlob(r, "image/png"));
  if (!blob) { showPlayerToast("截帧失败"); return; }
  if (!asRef) {
    const a = document.createElement("a");
    const u = URL.createObjectURL(blob);
    a.href = u; a.download = fname; a.click();
    setTimeout(() => URL.revokeObjectURL(u), 2000);
    showPlayerToast(`已保存当前帧：${fname}`);
    return;
  }
  showPlayerToast("正在截帧上传到参考图库…");
  try {
    const res = await fetch("/api/upload?name=" + encodeURIComponent(fname), { method:"POST", body: blob });
    const data = await res.json();
    if (!data.path) { showPlayerToast("截帧上传失败"); return; }
    applyUploadsPayload(await (await fetch("/api/uploads")).json());
    refreshPhotoUI();
    showPlayerToast(`✓ 已截第 ${curF} 帧并存入参考图库`);
    showPlayerHud(`📷 已存入图库 · 第 ${curF} 帧`);
  } catch(e) {
    showPlayerToast("截帧上传失败：" + e);
  }
}
function updateExtendActionBtn(name){
  const btn = $("#btnUseAsExtend");
  if (!btn) return;
  const src = name ? (state.sources || []).find(s => s.name === name) : null;
  if (src) {
    btn.style.display = "inline-block";
    btn.dataset.path = src.path;
  } else {
    btn.style.display = "none";
    btn.dataset.path = "";
  }
}
function updatePlaylistNav(){
  const hasMulti = playerState.playlist.length > 1;
  const prev = $("#pBtnPrevItem"), next = $("#pBtnNextItem");
  if (prev) { prev.style.display = hasMulti ? "inline-flex" : "none"; prev.disabled = playerState.playlistIdx <= 0; }
  if (next) { next.style.display = hasMulti ? "inline-flex" : "none"; next.disabled = playerState.playlistIdx < 0 || playerState.playlistIdx >= playerState.playlist.length - 1; }
}
function renderPlaylistBar(){
  const box = $("#resultSegs");
  const list = playerState.playlist || [];
  if (list.length <= 1) { box.innerHTML = ""; updatePlaylistNav(); return; }
  const segOnlyCnt = list.filter(x => x.label && x.label.startsWith("第 ")).length;
  box.innerHTML = list.map((o, i) => `<button type="button" class="chip ${i === playerState.playlistIdx ? "on" : ""}" data-pi="${i}">${escapeHtml(o.label)}</button>`).join("")
    + (segOnlyCnt > 1 ? `<button type="button" class="p-btn ${playerState.autoNext ? "on" : ""}" id="btnAutoNextSeg" style="margin-left:auto" title="播完当前段自动播放下一段">${playerState.autoNext ? "✓ 连续播分段" : "连续播分段"}</button>` : "");
  box.querySelectorAll("[data-pi]").forEach(b => b.onclick = () => playPlaylistIndex(parseInt(b.dataset.pi, 10)));
  const an = box.querySelector("#btnAutoNextSeg");
  if (an) an.onclick = () => {
    playerState.autoNext = !playerState.autoNext;
    syncPlayerSettings();
    renderPlaylistBar();
    showPlayerToast(playerState.autoNext ? "已开启：播完自动切下一段" : "已关闭连续播放");
  };
  updatePlaylistNav();
}
function playPlaylistIndex(idx){
  const list = playerState.playlist || [];
  if (idx < 0 || idx >= list.length) return;
  playerState.playlistIdx = idx;
  const o = list[idx];
  showResult(o.name, o.stats || "", o.url, o.label, o.title || "", { keepPlaylist: true });
  renderPlaylistBar();
}

function setResultMeta(name, stats, url, label, title){
  const base = url || ("/files/" + encodeURIComponent(name));
  $("#metaFile").style.display = "inline-block";
  const titleTxt = title ? "标题：<b>" + escapeHtml(title) + "</b> · " : "";
  $("#metaFile").innerHTML = titleTxt + "文件：<b>" + escapeHtml((label ? label + " · " : "") + name) + "</b>";
  $("#metaFile").title = (title ? title + " · " : "") + name;
  if (stats) {
    const m = stats.match(/render · render · ([\d.]+ s at [\d.]+ MP) · ([\d.]+ s)/);
    $("#metaStats").style.display = "inline-block";
    $("#metaStats").innerHTML = m ? `<b>${m[1]}</b> · 耗时 <b>${m[2]} 秒</b>` : escapeHtml(stats.slice(0, 80));
  } else { $("#metaStats").style.display = "none"; }
  const dl = $("#btnDownload");
  dl.href = base;
  dl.download = name;
  dl.style.display = "inline-block";
  const tb = $("#btnPlayerTheater");
  if (tb) tb.style.display = "inline-block";
  const topTag = $("#playerTopTag");
  if (topTag) {
    $("#playerTopBadge").textContent = label || "预览";
    $("#playerTopName").textContent = title ? `${title} · ${name}` : name;
  }
  updateExtendActionBtn(name);
  syncPlayerCollapseUI();
}

function showResult(name, stats, url, label, title, opts){
  opts = opts || {};
  if (playerState.collapsed && !opts.keepCollapsed) togglePlayerCollapse(false);
  if (!opts.keepPlaylist) {
    playerState.playlist = [];
    playerState.playlistIdx = -1;
    renderPlaylistBar();
  }
  playerState.current = { name, stats, url, label, title };
  const base = url || ("/files/" + encodeURIComponent(name));
  const player = $("#player");
  player.src = base + (base.includes("?") ? "&" : "?") + "t=" + Date.now();
  player.style.display = "block";
  $("#playerEmpty").style.display = "none";
  $("#playerControls").classList.add("show");
  $("#playerTopTag").style.display = "flex";
  $("#metaVideoInfo").style.display = "none";
  setResultMeta(name, stats, url, label, title);
  syncPlayerSettings();
  syncPlayerProgress();
  if (opts.autoPlay !== false) player.play().catch(() => {});
  syncPlayerPlayState();
}

function showResultPending(name, stats, url, label, title){
  const player = $("#player");
  try { player.pause(); } catch(e){}
  player.removeAttribute("src");
  try { player.load(); } catch(e){}
  player.style.display = "none";
  $("#playerControls").classList.remove("show");
  $("#playerTopTag").style.display = "none";
  $("#metaVideoInfo").style.display = "none";
  playerState.current = { name, stats, url, label, title };
  const empty = $("#playerEmpty");
  empty.style.display = "flex";
  empty.classList.add("clickable");
  const mainHead = title ? `${title}${label ? " · " + label : ""}` : (label || "视频已就绪");
  empty.innerHTML = `<div class="empty-icon">▶</div>`
    + `<div class="empty-title" title="${escapeHtml(mainHead)}">${escapeHtml(mainHead)}</div>`
    + `<div class="empty-file" title="${escapeHtml(name)}">${escapeHtml(name)}</div>`
    + `<button type="button" class="link-btn accent" id="btnPreviewPlay">▶ 点击播放预览</button>`;
  const triggerPlay = () => {
    const idx = playerState.playlist.findIndex(x => x.url === url && x.name === name);
    if (idx >= 0) { playerState.playlistIdx = idx; showResult(name, stats, url, label, title, { keepPlaylist: true }); renderPlaylistBar(); }
    else showResult(name, stats, url, label, title);
  };
  empty.onclick = triggerPlay;
  setResultMeta(name, stats, url, label, title);
}

function clearPreview(){
  if (playerState.theater) toggleTheater(false);
  const player = $("#player");
  try { player.pause(); } catch(e){}
  player.removeAttribute("src");
  try { player.load(); } catch(e){}
  player.style.display = "none";
  playerState.current = null;
  playerState.playlist = [];
  playerState.playlistIdx = -1;
  $("#playerControls").classList.remove("show");
  $("#playerTopTag").style.display = "none";
  const empty = $("#playerEmpty");
  empty.style.display = "flex";
  empty.classList.remove("clickable");
  empty.onclick = null;
  empty.innerHTML = '<div class="empty-icon">▶</div><div class="empty-title">生成的视频会显示在这里</div><div class="empty-sub">左侧选择模式与参考图，点击「开始生成」</div>';
  $("#metaFile").style.display = "none";
  $("#metaVideoInfo").style.display = "none";
  $("#metaStats").style.display = "none";
  $("#btnDownload").style.display = "none";
  $("#btnPlayerTheater").style.display = "none";
  $("#btnUseAsExtend").style.display = "none";
  $("#resultSegs").innerHTML = "";
  updatePlaylistNav();
  syncPlayerCollapseUI();
  document.querySelectorAll(".hist-item,.chain-item").forEach(x => x.classList.remove("on"));
  document.querySelectorAll(".seg-play").forEach(x => x.classList.remove("on"));
}

function renderOutputs(job){
  const outs = job.outputs || [];
  if (!outs.length || (outs.length === 1 && job.seg_total <= 1)) {
    playerState.playlist = [];
    playerState.playlistIdx = -1;
    renderPlaylistBar();
    return;
  }
  const title = (job.req && job.req.title) || "";
  playerState.playlist = outs.map(o => ({ name: o.name, url: o.url, label: o.label, title, stats: o.label === "成片" ? job.stats : "" }));
  playerState.playlistIdx = 0;
  renderPlaylistBar();
}
