/* Tela Studio · 生成队列 / 删除列表 */
/* ---------- 生成队列 / 删除列表 ---------- */
function qMetaText(item){
  const modeNames = { ref:"人物参考", i2v:"首帧图生视频", t2v:"文生视频" };
  let s = (modeNames[item.mode] || item.mode || "") + " · " + item.frames + " 帧";
  if (item.chain > 1) s += ` · 逐段续写 ${item.chain} 段`;
  if (item.resume_from && item.resume_from > 1) s += ` · 从第 ${item.resume_from} 段继续`;
  if (item.extend_source) s += " · 续写源 " + String(item.extend_source).split(/[\\\\/]/).pop();
  return s;
}
async function postQueue(url, body){
  try {
    const res = await fetch(url, { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body) });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return null; }
    renderQueueList(data);
    return data;
  } catch(e) { uiToast("操作失败：" + e, "error"); return null; }
}
function updateQueueStartBtn(){
  const btn = $("#btnQueueStart");
  if (!btn) return;
  const show = !state.running && (state.queue || []).length > 0;
  const display = show ? "inline-flex" : "none";
  if (btn.style.display !== display) btn.style.display = display;
}
let _queueBusy = false;
async function startQueueNow(){
  if (_queueBusy) return;
  _queueBusy = true;
  const btn = $("#btnQueueStart");
  if (btn) btn.disabled = true;
  try {
    const data = await postQueue("/api/queue/start", {});
    if (!data) return;
    if (data.job) {
      state.lastJobStatus = "";
      state.logClearOffset = 0;
      state.running = true;
      updateButtons();
      renderJob(data.job);
      switchOutTab("log");
    }
    pollJob();
  } finally {
    _queueBusy = false;
    if (btn) btn.disabled = false;
  }
}
function renderQueueList(data){
  if (data && Array.isArray(data.queue)) state.queue = data.queue;
  if (data && Array.isArray(data.trash)) state.trash = data.trash;
  const q = state.queue || [], tr = state.trash || [];
  const qbox = $("#queueList"), tbox = $("#trashList");
  if (!qbox || !tbox) return;
  const qc = $("#queueCount"), tc = $("#trashCount");
  setElText(qc, q.length ? `（${q.length} 个等待中${state.running ? "" : " · 点击右侧按钮开始执行"}）` : "");
  setElText(tc, tr.length ? `（${tr.length} 个已删除）` : "");
  updateQueueStartBtn();
  const qb = $("#queueTabBadge"), tb = $("#trashTabBadge");
  setElText(qb, q.length ? String(q.length) : "");
  setElText(tb, tr.length ? String(tr.length) : "");
  const qSig = JSON.stringify(q), tSig = JSON.stringify(tr);
  if (state._queueSig === qSig && state._trashSig === tSig) return;
  state._queueSig = qSig;
  state._trashSig = tSig;
  if (!q.length) {
    qbox.innerHTML = '<div class="hintline">队列为空，任务运行中时点击「开始生成」会自动加入队列，或点击「加入队列」暂存后统一执行</div>';
  } else {
    qbox.innerHTML = q.map((it, i) => `<div class="q-item" data-id="${escapeHtml(it.id)}">
        <div class="q-top"><span class="q-idx">${i + 1}</span><div style="min-width:0;flex:1"><div class="q-name">${escapeHtml(it.title || "未命名任务")}</div><div class="q-meta">${escapeHtml(qMetaText(it))}</div></div></div>
        <div class="q-prompt">${escapeHtml((it.prompt || "").slice(0, 300))}</div>
        <div class="q-actions">
          <button data-act="up" ${i === 0 ? "disabled" : ""}>↑ 上移</button>
          <button data-act="down" ${i === q.length - 1 ? "disabled" : ""}>↓ 下移</button>
          <button data-act="edit">查看/编辑提示词</button>
          <button data-act="remove" class="danger">删除（移入删除列表）</button>
        </div>
      </div>`).join("");
    qbox.querySelectorAll(".q-item").forEach(el => {
      const id = el.dataset.id;
      el.querySelectorAll(".q-actions button").forEach(btn => btn.onclick = async () => {
        const act = btn.dataset.act;
        if (act === "edit") return openQueuePromptModal("queue", id);
        if (act === "remove") return postQueue("/api/queue/remove", { id });
        if (act === "up" || act === "down") {
          const ids = state.queue.map(x => x.id);
          const idx = ids.indexOf(id);
          const j = act === "up" ? idx - 1 : idx + 1;
          if (j < 0 || j >= ids.length) return;
          [ids[idx], ids[j]] = [ids[j], ids[idx]];
          return postQueue("/api/queue/reorder", { ids });
        }
      });
    });
  }
  if (!tr.length) {
    tbox.innerHTML = '<div class="hintline">暂无已删除的队列任务</div>';
  } else {
    tbox.innerHTML = tr.map((it, i) => `<div class="q-item" data-id="${escapeHtml(it.id)}">
        <div class="q-top"><span class="q-idx">${i + 1}</span><div style="min-width:0;flex:1"><div class="q-name">${escapeHtml(it.title || "未命名任务")}</div><div class="q-meta">已从队列删除 · ${escapeHtml(qMetaText(it))}</div></div></div>
        <div class="q-prompt">${escapeHtml((it.prompt || "").slice(0, 300))}</div>
        <div class="q-actions">
          <button data-act="restore">重新加入队列</button>
          <button data-act="edit">查看/编辑提示词</button>
          <button data-act="del" class="danger">永久删除</button>
        </div>
      </div>`).join("");
    tbox.querySelectorAll(".q-item").forEach(el => {
      const id = el.dataset.id;
      el.querySelectorAll(".q-actions button").forEach(btn => btn.onclick = async () => {
        const act = btn.dataset.act;
        if (act === "edit") return openQueuePromptModal("trash", id);
        if (act === "restore") {
          const r = await postQueue("/api/trash/restore", { id });
          if (r && !state.running) switchOutTab("queue");
          return r;
        }
        if (act === "del") {
          const item = findQItem("trash", id);
          if (!(await uiConfirm({
            title: "永久删除队列任务",
            desc: `确定永久删除「${(item && item.title) || "未命名任务"}」吗？`,
            note: "永久删除后无法恢复该任务的提示词与参数配置。",
            danger: true,
            okText: "永久删除",
          }))) return;
          return postQueue("/api/trash/delete", { id });
        }
      });
    });
  }
}
function switchOutTab(name){
  document.querySelectorAll("#outTabs .out-tab").forEach(b => b.classList.toggle("on", b.dataset.panel === name));
  document.querySelectorAll(".tabs-card .tab-panel").forEach(p => p.classList.toggle("on", p.dataset.panel === name));
  if (name === "log") { const log = $("#log"); if (log) log.scrollTop = log.scrollHeight; }
}
function findQItem(kind, id){
  const list = kind === "trash" ? (state.trash || []) : (state.queue || []);
  return list.find(x => x.id === id) || null;
}
async function openQueuePromptModal(kind, id){
  const it = findQItem(kind, id);
  if (!it) { uiToast("找不到该任务，可能已被处理，请刷新队列", "warn"); return; }
  let uploads = [];
  try {
    const udata = await (await fetch("/api/uploads")).json();
    applyUploadsPayload(udata);
    uploads = state.uploads || [];
  } catch(e) { uploads = state.uploads || []; }
  const byPath = {};
  uploads.forEach(u => { byPath[u.path] = u; });
  const mode = it.mode || "ref";
  state.editingTarget = { kind, id, mode };
  state.editingPhotos = (it.photos || []).map(p => {
    const u = byPath[p];
    const name = u ? u.name : String(p).split(/[\\\\/]/).pop();
    return { path: p, name, url: u ? u.url : "/uploads/" + encodeURIComponent(name) };
  });
  state.editingSegPhotos = (it.segment_photos || []).map(arr => Array.isArray(arr) ? arr.slice() : []);
  $("#qPromptTitle").textContent = (kind === "trash" ? "删除列表 · " : "生成队列 · ") + "查看/编辑提示词与参考图片";
  const segs = it.segment_prompts || [];
  let html = `<div class="pm-row pm-import-row" style="margin-bottom:6px">` +
    `<button class="pm-btn" id="btnQPromptImport" type="button">导入提示词</button>` +
    `<a class="pm-btn" href="/prompt_import_template.txt" download="提示词导入模板.txt" style="display:inline-flex;align-items:center;text-decoration:none">下载模板</a>` +
    `<span class="hintline" id="qPromptImportStatus">支持 .txt / .json，导入后点「保存」生效</span>` +
    `<input type="file" id="qPromptImportFile" accept=".txt,.json,text/plain,application/json" style="display:none"></div>` +
    `<div class="import-warn" id="qImportWarnBox" style="display:none"></div>` +
    `<div><div class="label"><span>作品标题</span></div><input type="text" id="qEditTitle" maxlength="80" value="${escapeHtml(it.title || "")}"></div>` +
    `<div><div class="label"><span>参考图片</span><span class="hintline" id="qEditPhotoHint"></span></div>` +
    `<div id="qEditPhotoSelected" class="q-photos" style="margin-bottom:6px"></div>` +
    `<div class="hintline" style="margin-bottom:6px">点击下方已上传图片可加入/移除参考图；已选图片点右上角 ✕ 可移除</div>` +
    `<div id="qEditPhotoPool" class="q-photos"></div></div>` +
    `<div><div class="label"><span>主提示词（第 1 段）</span></div><textarea id="qEditPrompt" class="big-textarea" style="height:32vh;min-height:180px" spellcheck="false">${escapeHtml(it.prompt || "")}</textarea></div>` +
    `<div id="qSegPrompts" class="stack"></div>`;
  $("#qPromptFields").innerHTML = html;
  renderQSegPromptFields(segs);
  mountHighlight($("#qEditPrompt"));
  enhancePromptEditor($("#qEditPrompt"), { title: "主提示词（第 1 段）" });
  const qImport = $("#btnQPromptImport"), qImportFile = $("#qPromptImportFile");
  if (qImport && qImportFile) {
    qImport.onclick = () => qImportFile.click();
    qImportFile.onchange = async () => {
      const file = qImportFile.files && qImportFile.files[0];
      if (!file) return;
      try {
        const raw = await file.text();
        await importQPromptText(raw, file.name);
      } catch(e) { uiToast("读取文件失败：" + e, "error"); }
      qImportFile.value = "";
    };
  }
  renderQEditPhotos();
  $("#qPromptModal").classList.add("open");
}
function renderQSegPromptFields(values){
  const box = $("#qSegPrompts");
  if (!box) return;
  const vals = Array.isArray(values) ? values : [];
  if (vals.length <= 1) { box.innerHTML = ""; return; }
  let html = "";
  for (let i = 1; i < vals.length; i++) {
    html += `<div><div class="label"><span>第 ${i + 1} 段提示词</span></div>` +
      `<textarea class="qSegPrompt big-textarea" data-seg="${i + 1}" style="height:24vh;min-height:130px" spellcheck="false">${escapeHtml(vals[i] || "")}</textarea></div>`;
  }
  box.innerHTML = html;
  box.querySelectorAll("textarea").forEach(t => {
    mountHighlight(t);
    enhancePromptEditor(t, { title: `第 ${t.dataset.seg} 段提示词` });
  });
}
async function importQPromptText(raw, filename){
  const wb = $("#qImportWarnBox");
  if (wb) { wb.style.display = "none"; wb.innerHTML = ""; }
  const parsed = parseImportedPrompt(raw, filename);
  const status = $("#qPromptImportStatus");
  if (parsed.jsonError) {
    uiAlert({ title: "JSON 格式解析失败", desc: parsed.jsonError, type: "error" });
    if (status) status.textContent = "JSON 解析失败";
    return;
  }
  let segs = (parsed.segments || []).map(s => String(s || "").trim());
  let warnings = [], missing = [];
  if (parsed.json && parsed.hasRefs) {
    if (status) status.textContent = "正在解析参考图…";
    try {
      const res = await fetch("/api/import/json", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({ json: parsed.json }) });
      const data = await res.json();
      if (data.error) { uiToast(data.error, "error"); if (status) status.textContent = ""; return; }
      const plan = data.plan || {};
      segs = (plan.segments || []).map(s => String(s || "").trim());
      warnings = plan.warnings || [];
      missing = plan.missing || [];
      const globalPhotos = plan.photos || [];
      const segPhotos = plan.segment_photos || [];
      const allRefs = globalPhotos.concat(...segPhotos).filter(it => it && it.path);
      allRefs.forEach(it => { if (!state.uploads.some(u => u.path === it.path)) state.uploads.unshift(it); });
      const { globalSlots, segSlots } = extractPlanPhotoSlots(plan, segs.length);
      const seg1 = (segSlots[0] && segSlots[0].length) ? segSlots[0] : [];
      const mainList = seg1.length ? seg1 : globalSlots;
      if (mainList.length) {
        state.editingPhotos = mainList.map(clonePhotoSlot).filter(Boolean);
      }
      if (segs.length > 1) {
        state.editingSegPhotos = segs.map((_, idx) => {
          const own = (segSlots[idx] && segSlots[idx].length) ? segSlots[idx] : [];
          const arr = own.length ? own : (idx === 0 ? mainList : globalSlots);
          return arr.map(it => isValidPhoto(it) ? it.path : clonePhotoSlot(it)).filter(Boolean);
        });
      } else if (mainList.length) {
        if (!Array.isArray(state.editingSegPhotos)) state.editingSegPhotos = [];
        state.editingSegPhotos[0] = mainList.map(it => isValidPhoto(it) ? it.path : clonePhotoSlot(it)).filter(Boolean);
      }
      renderQEditPhotos();
      if (warnings.length || missing.length) showImportWarnings(warnings, missing, "#qImportWarnBox");
    } catch(e) { uiToast("解析参考图失败：" + e, "error"); if (status) status.textContent = ""; return; }
  }
  if (!segs.some(Boolean)) { uiToast("未识别到提示词内容，请参考「导入模板」的格式", "warn"); return; }
  segs = segs.slice(0, 20);
  $("#qEditPrompt").value = segs[0] || "";
  const missCount = warnings.length || missing.length;
  const missTip = missCount ? ` · ⚠️ ${missCount} 张参考图未找到` : "";
  if (segs.length > 1) {
    renderQSegPromptFields(segs);
    if (status) status.textContent = `已导入 ${segs.length} 段提示词${missTip}，点「保存」生效`;
  } else {
    if (status) status.textContent = `已导入单段提示词（仅替换主提示词）${missTip}，点「保存」生效`;
  }
}
function renderQEditPhotos(){
  const sel = $("#qEditPhotoSelected"), pool = $("#qEditPhotoPool"), hint = $("#qEditPhotoHint");
  if (!sel || !pool) return;
  const mode = state.editingTarget ? state.editingTarget.mode : "ref";
  const maxN = mode === "ref" ? 8 : 1;
  const chosen = state.editingPhotos || [];
  const validCnt = chosen.filter(isValidPhoto).length;
  const missCnt = chosen.length - validCnt;
  if (hint) hint.textContent = mode === "ref"
    ? `已选 ${validCnt}/${maxN} 张（人物参考${missCnt ? ` · ${missCnt} 缺失占位` : ""}）`
    : (mode === "i2v" ? "首帧图（1 张）" : "文生视频，可不选");
  if (!chosen.length) sel.innerHTML = '<div class="hintline">未选择图片</div>';
  else sel.innerHTML = chosen.map((p, i) => isMissingPhoto(p)
    ? `<div class="q-photo missing" title="缺失参考图：${escapeHtml(p.ref || p.name)}（位置 ${i + 1}，点下方图片自动补入）"><span class="num">${i + 1}</span><div class="miss-ico">缺失</div><div class="miss-nm">${escapeHtml(shortName(p.ref || p.name))}</div><button class="rm" data-rm="${i}" title="移除">✕</button></div>`
    : `<div class="q-photo on" title="${escapeHtml(p.name)}"><img src="${imgSrc(p)}"><span class="num">${i + 1}</span>${voiceBadgeHtml(p.name, true)}<button type="button" class="pv-btn" data-pv-kind="queue-sel" data-pv-path="${escapeHtml(p.path)}" title="预览大图">⤢</button><button class="rm" data-rm="${i}" title="移除">✕</button></div>`).join("");
  sel.querySelectorAll("[data-rm]").forEach(b => b.onclick = (e) => {
    e.stopPropagation();
    state.editingPhotos.splice(parseInt(b.dataset.rm, 10), 1);
    renderQEditPhotos();
  });
  const ups = state.uploads || [];
  if (!ups.length) pool.innerHTML = '<div class="hintline">没有已上传的图片，请先在主界面上传参考图</div>';
  else pool.innerHTML = ups.slice(0, 120).map(u => {
    const idx = chosen.findIndex(p => isValidPhoto(p) && p.path === u.path);
    return `<div class="q-photo ${idx >= 0 ? "on" : ""}" data-path="${escapeHtml(u.path)}" title="${escapeHtml(u.name)} · ${escapeHtml(u.mtime || "")}"><img src="${imgSrc(u)}" loading="lazy">${idx >= 0 ? `<span class="num">${idx + 1}</span>` : ""}${voiceBadgeHtml(u.name, true)}<button type="button" class="pv-btn" data-pv-kind="queue-pool" data-pv-path="${escapeHtml(u.path)}" title="预览大图">⤢</button></div>`;
  }).join("");
  pool.querySelectorAll(".q-photo").forEach(el => el.onclick = () => {
    const path = el.dataset.path;
    const u = ups.find(x => x.path === path);
    if (!u) return;
    const idx = state.editingPhotos.findIndex(p => isValidPhoto(p) && p.path === path);
    if (idx >= 0) {
      state.editingPhotos.splice(idx, 1);
    } else if (mode !== "ref") {
      state.editingPhotos = [{ path: u.path, name: u.name, url: u.url }];
    } else {
      const firstMiss = state.editingPhotos.findIndex(isMissingPhoto);
      if (firstMiss >= 0) state.editingPhotos[firstMiss] = { path: u.path, name: u.name, url: u.url };
      else if (state.editingPhotos.length >= maxN) { uiToast(`人物参考最多选择 ${maxN} 张`, "warn"); return; }
      else state.editingPhotos.push({ path: u.path, name: u.name, url: u.url });
    }
    renderQEditPhotos();
  });
}
function closeQueuePromptModal(){
  $("#qPromptModal").classList.remove("open");
  state.editingTarget = null;
}
async function saveQueuePromptModal(){
  const t = state.editingTarget;
  if (!t) return;
  const it = findQItem(t.kind, t.id);
  const prompt = $("#qEditPrompt").value;
  if ((t.mode || "ref") !== "t2v" && (state.editingPhotos || []).some(isMissingPhoto)) {
    uiToast("参考图中仍有未补选的缺失占位，请点击下方图库补选或先移除占位后再保存", "warn");
    return;
  }
  const photos = (state.editingPhotos || []).filter(isValidPhoto).map(p => p.path);
  if ((t.mode || "ref") !== "t2v" && !photos.length) { uiToast("请至少保留一张参考图片", "warn"); return; }
  const payload = { id: t.id, prompt, title: $("#qEditTitle").value.trim(), photos, photo: photos[0] || "" };
  const segTas = Array.from($("#qPromptFields").querySelectorAll(".qSegPrompt"));
  if (segTas.length) {
    const arr = [prompt];
    segTas.forEach(ta => { arr[parseInt(ta.dataset.seg, 10) - 1] = ta.value; });
    if (it && it.extend_source) { uiToast("该任务选择了续写源，只能使用单段提示词；请只导入单段或先清空续写源", "warn"); return; }
    payload.segment_prompts = arr;
    payload.chain = arr.length;
  }
  const n = (payload.segment_prompts || [prompt]).length;
  const segPhotos = Array.from({ length: n }, (_, idx) => {
    const raw = (state.editingSegPhotos && state.editingSegPhotos[idx]) ? state.editingSegPhotos[idx] : [];
    return raw.map((item, slotIdx) => {
      if (typeof item === "string") return item;
      if (item && item.missing) return photos[slotIdx] || "";
      return (item && item.path) || "";
    }).filter(Boolean);
  });
  // 同步更新第 1 段的参考图，避免旧的 segment_photos[0] 覆盖新编辑的 photos
  segPhotos[0] = photos.slice();
  payload.segment_photos = segPhotos;
  const url = t.kind === "trash" ? "/api/trash/update" : "/api/queue/update";
  const data = await postQueue(url, payload);
  if (data) closeQueuePromptModal();
}
