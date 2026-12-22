/* Tela Studio · AI 整体描述历史记录（持久化于 ui/ai_global_history.json） */
let _aiGlobalHistory = [];
let _aiGlobalHistoryQuery = "";
let _aiGlobalHistoryLoaded = false;

const AI_GH_SOURCE_LABELS = {
  ai: "AI 生成",
  manual: "手动保存",
  used: "使用记录",
};

function fmtAiGhTime(ts){
  const n = Number(ts || 0);
  if (!Number.isFinite(n) || n <= 0) return "";
  const d = new Date(n * 1000);
  const pad = v => String(v).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function updateAiGlobalHistoryBadges(){
  const cnt = _aiGlobalHistory.length;
  const chip = $("#aiGlobalHistCount");
  if (chip) chip.textContent = cnt > 0 ? ` (${cnt})` : "";
  const modalCnt = $("#aiGhCount");
  if (modalCnt) modalCnt.textContent = cnt > 0 ? `共 ${cnt} 条` : "";
  const clearBtn = $("#btnAiGhClear");
  if (clearBtn) clearBtn.disabled = cnt === 0;
}

async function fetchAiGlobalHistory(){
  try {
    const res = await fetch("/api/ai/global-history");
    const data = await res.json();
    if (Array.isArray(data.items)) {
      _aiGlobalHistory = data.items;
      _aiGlobalHistoryLoaded = true;
    }
  } catch (e) {}
  updateAiGlobalHistoryBadges();
  return _aiGlobalHistory;
}

async function refreshAiGlobalHistoryCount(){
  await fetchAiGlobalHistory();
}

// 静默记录整体描述（AI 生成或触发生成时调用，不阻塞主流程）
async function recordAiGlobalHistory(text, source){
  const clean = String(text || "").trim();
  if (!clean) return null;
  try {
    const res = await fetch("/api/ai/global-history", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: clean, source: source || "used" }),
    });
    const data = await res.json();
    if (Array.isArray(data.items)) {
      _aiGlobalHistory = data.items;
      _aiGlobalHistoryLoaded = true;
      updateAiGlobalHistoryBadges();
      if ($("#aiGlobalHistoryModal") && $("#aiGlobalHistoryModal").classList.contains("open")) {
        renderAiGlobalHistoryList();
      }
    }
    return data.item || null;
  } catch (e) {
    return null;
  }
}

async function saveCurrentAiGlobalToHistory(){
  const inp = $("#aiInstruction");
  const text = inp ? inp.value.trim() : "";
  if (!text) {
    uiToast("当前整体描述为空，请先填写后再保存", "warn");
    return;
  }
  try {
    const res = await fetch("/api/ai/global-history", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, source: "manual" }),
    });
    const data = await res.json();
    if (data.error) {
      uiToast(data.error, "error");
      return;
    }
    if (Array.isArray(data.items)) _aiGlobalHistory = data.items;
    _aiGlobalHistoryLoaded = true;
    updateAiGlobalHistoryBadges();
    renderAiGlobalHistoryList();
    uiToast("已保存当前整体描述到历史记录", "ok");
  } catch (e) {
    uiToast("保存失败：" + e, "error");
  }
}

async function applyAiGlobalHistoryItem(id){
  const item = _aiGlobalHistory.find(x => x.id === id);
  if (!item) return;
  const inp = $("#aiInstruction");
  if (!inp) return;
  const cur = inp.value.trim();
  // 切换前若当前输入框有未保存的新内容，自动静默记入历史，避免误覆盖丢失
  if (cur && cur !== item.text) {
    recordAiGlobalHistory(cur, "used");
  }
  inp.value = item.text;
  closeAiGlobalHistoryModal();
  inp.focus();
  uiToast("已填入整体描述", "ok");
}

async function togglePinAiGlobalHistory(id){
  const item = _aiGlobalHistory.find(x => x.id === id);
  if (!item) return;
  try {
    const res = await fetch("/api/ai/global-history/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, pinned: !item.pinned }),
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    if (Array.isArray(data.items)) _aiGlobalHistory = data.items;
    updateAiGlobalHistoryBadges();
    renderAiGlobalHistoryList();
    uiToast(item.pinned ? "已取消置顶" : "已置顶该条历史记录", "ok");
  } catch (e) {
    uiToast("操作失败：" + e, "error");
  }
}

async function renameAiGlobalHistory(id){
  const item = _aiGlobalHistory.find(x => x.id === id);
  if (!item) return;
  const val = await uiPrompt({
    title: "为整体描述命名",
    hint: "填写便于识别的标签名称（留空则清除名称）",
    value: item.title || "",
    placeholder: "例如：暖调卧室写实风格",
    maxLen: 80,
  });
  if (val === null) return;
  try {
    const res = await fetch("/api/ai/global-history/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, title: val.trim() }),
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    if (Array.isArray(data.items)) _aiGlobalHistory = data.items;
    renderAiGlobalHistoryList();
    uiToast(val.trim() ? "已更新名称" : "已清除名称", "ok");
  } catch (e) {
    uiToast("更新失败：" + e, "error");
  }
}

async function copyAiGlobalHistoryItem(id){
  const item = _aiGlobalHistory.find(x => x.id === id);
  if (!item) return;
  try {
    await navigator.clipboard.writeText(item.text);
    uiToast("已复制整体描述", "ok");
  } catch (e) {
    uiToast("复制失败，请手动复制", "warn");
  }
}

async function deleteAiGlobalHistoryItem(id){
  const item = _aiGlobalHistory.find(x => x.id === id);
  if (!item) return;
  try {
    const res = await fetch("/api/ai/global-history/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    if (Array.isArray(data.items)) _aiGlobalHistory = data.items;
    updateAiGlobalHistoryBadges();
    renderAiGlobalHistoryList();
    uiToast("已删除该条历史记录", "ok");
  } catch (e) {
    uiToast("删除失败：" + e, "error");
  }
}

async function clearAiGlobalHistoryList(){
  if (!_aiGlobalHistory.length) return;
  const hasPinned = _aiGlobalHistory.some(x => x.pinned);
  const unpinnedCnt = _aiGlobalHistory.filter(x => !x.pinned).length;
  const keepPinned = hasPinned && unpinnedCnt > 0;
  const ok = await uiConfirm({
    title: keepPinned ? "清空未置顶历史记录" : "清空全部历史记录",
    desc: keepPinned
      ? `确定清空 ${unpinnedCnt} 条未置顶的整体描述历史记录吗？（已置顶记录将保留）`
      : `确定清空全部 ${_aiGlobalHistory.length} 条整体描述历史记录吗？此操作不可恢复。`,
    danger: true,
    okText: keepPinned ? "清空未置顶" : "全部清空",
  });
  if (!ok) return;
  try {
    const res = await fetch("/api/ai/global-history/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ keep_pinned: keepPinned }),
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    if (Array.isArray(data.items)) _aiGlobalHistory = data.items;
    updateAiGlobalHistoryBadges();
    renderAiGlobalHistoryList();
    uiToast(keepPinned ? "已清空未置顶的历史记录" : "已清空全部历史记录", "ok");
  } catch (e) {
    uiToast("清空失败：" + e, "error");
  }
}

function renderAiGlobalHistoryList(){
  const box = $("#aiGhList");
  if (!box) return;
  const q = (_aiGlobalHistoryQuery || "").trim().toLowerCase();
  const list = q
    ? _aiGlobalHistory.filter(x =>
        (x.text || "").toLowerCase().includes(q) || (x.title || "").toLowerCase().includes(q)
      )
    : _aiGlobalHistory;
  if (!list.length) {
    box.innerHTML = `<div class="ai-gh-empty">${q ? "未找到匹配的整体描述历史记录" : "暂无整体描述历史记录；使用 AI 生成整体描述、生成提示词，或点击上方「保存当前描述」后会自动记录在这里。"}</div>`;
    return;
  }
  const curText = ($("#aiInstruction") ? $("#aiInstruction").value : "").trim();
  box.innerHTML = list.map(item => {
    const srcLabel = AI_GH_SOURCE_LABELS[item.source] || "历史";
    const isCurrent = curText && curText === item.text;
    const titleHtml = item.title
      ? `<span class="ai-gh-title">${escapeHtml(item.title)}</span>`
      : "";
    const pinBadge = item.pinned ? `<span class="ai-seg-tag on">★ 置顶</span>` : "";
    const curBadge = isCurrent ? `<span class="ai-seg-tag ai-gh-cur">当前使用</span>` : "";
    const timeStr = fmtAiGhTime(item.updated_at || item.created_at);
    return `<div class="ai-gh-card${item.pinned ? " pinned" : ""}" data-gh-id="${escapeHtml(item.id)}">
      <div class="ai-gh-head">
        ${pinBadge}
        ${titleHtml}
        <span class="ai-seg-tag">${escapeHtml(srcLabel)}</span>
        <span class="ai-seg-tag">${(item.text || "").length} 字</span>
        ${curBadge}
        <span class="ai-gh-time">${escapeHtml(timeStr)}</span>
      </div>
      <div class="ai-gh-text" data-gh-fill="${escapeHtml(item.id)}" title="点击填入整体描述">${escapeHtml(item.text)}</div>
      <div class="ai-gh-acts">
        <button type="button" class="ai-ghost-btn" data-gh-pin="${escapeHtml(item.id)}">${item.pinned ? "取消置顶" : "置顶"}</button>
        <button type="button" class="ai-ghost-btn" data-gh-rename="${escapeHtml(item.id)}">命名</button>
        <button type="button" class="ai-ghost-btn" data-gh-copy="${escapeHtml(item.id)}">复制</button>
        <button type="button" class="ai-ghost-btn ai-gh-del" data-gh-del="${escapeHtml(item.id)}">删除</button>
        <button type="button" class="ai-mini-primary" data-gh-apply="${escapeHtml(item.id)}">填入</button>
      </div>
    </div>`;
  }).join("");

  box.querySelectorAll("[data-gh-fill], [data-gh-apply]").forEach(el => {
    el.onclick = () => applyAiGlobalHistoryItem(el.dataset.ghFill || el.dataset.ghApply);
  });
  box.querySelectorAll("[data-gh-pin]").forEach(el => {
    el.onclick = () => togglePinAiGlobalHistory(el.dataset.ghPin);
  });
  box.querySelectorAll("[data-gh-rename]").forEach(el => {
    el.onclick = () => renameAiGlobalHistory(el.dataset.ghRename);
  });
  box.querySelectorAll("[data-gh-copy]").forEach(el => {
    el.onclick = () => copyAiGlobalHistoryItem(el.dataset.ghCopy);
  });
  box.querySelectorAll("[data-gh-del]").forEach(el => {
    el.onclick = () => deleteAiGlobalHistoryItem(el.dataset.ghDel);
  });
}

async function openAiGlobalHistoryModal(){
  const modal = $("#aiGlobalHistoryModal");
  if (!modal) return;
  _aiGlobalHistoryQuery = "";
  const search = $("#aiGhSearch");
  if (search) search.value = "";
  modal.classList.add("open");
  await fetchAiGlobalHistory();
  renderAiGlobalHistoryList();
  setTimeout(() => { if (search) search.focus(); }, 50);
}

function closeAiGlobalHistoryModal(){
  const modal = $("#aiGlobalHistoryModal");
  if (modal) modal.classList.remove("open");
}

function initAiGlobalHistory(){
  const openBtn = $("#btnAiGlobalHistory");
  if (openBtn) openBtn.onclick = openAiGlobalHistoryModal;
  const modal = $("#aiGlobalHistoryModal");
  if (!modal) return;
  const closeBtn = $("#btnAiGhClose");
  if (closeBtn) closeBtn.onclick = closeAiGlobalHistoryModal;
  modal.onclick = e => { if (e.target.id === "aiGlobalHistoryModal") closeAiGlobalHistoryModal(); };
  const saveBtn = $("#btnAiGhSaveCur");
  if (saveBtn) saveBtn.onclick = saveCurrentAiGlobalToHistory;
  const clearBtn = $("#btnAiGhClear");
  if (clearBtn) clearBtn.onclick = clearAiGlobalHistoryList;
  const search = $("#aiGhSearch");
  if (search) {
    search.oninput = () => {
      _aiGlobalHistoryQuery = search.value;
      renderAiGlobalHistoryList();
    };
  }
}
