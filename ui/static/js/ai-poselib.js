/* Tela Studio · AI 姿态库自动匹配与分段姿势参考图配置 */
const AI_AUTO_POSE_PREF_KEY = "tela_ai_auto_pose_lib";
const _aiPoseMetaCache = {};
let _aiMatchingPoses = false;

const AI_POSE_ANGLE_MAP = {
  front: "正面",
  high: "俯视",
  low: "仰视",
  side: "侧面",
  diag: "斜侧",
};

function isAutoPosePhotoName(name){
  const n = String(name || "").trim();
  if (!n) return false;
  if (/^pose_/i.test(n)) return true;
  if (typeof state !== "undefined" && Array.isArray(state.uploads)) {
    const u = state.uploads.find(x => x && x.name === n);
    if (u && Array.isArray(u.cats) && u.cats.includes("姿势")) return true;
  }
  return false;
}

function isPosePhotoName(name){
  const n = String(name || "").trim();
  if (!n) return false;
  if (isAutoPosePhotoName(n)) return true;
  if (typeof state !== "undefined" && Array.isArray(state.uploads)) {
    const u = state.uploads.find(x => x && x.name === n);
    if (u && u.pose === true) return true;
  }
  return false;
}

function getPosePhotoMeta(name){
  const n = String(name || "").trim();
  if (!n) return null;
  if (_aiPoseMetaCache[n]) return _aiPoseMetaCache[n];
  if (!isPosePhotoName(n)) return null;
  const stem = n.replace(/\.[^.]+$/, "");
  const m = stem.match(/^pose_.*?(P\d+)(?:_(front|high|low|side|diag))?$/i);
  if (m) {
    const code = m[1].toUpperCase();
    const ang = m[2] ? (AI_POSE_ANGLE_MAP[m[2].toLowerCase()] || m[2]) : "";
    return { code, name: "", category: "", angle: ang, reason: "" };
  }
  return { code: "", name: "", category: "", angle: "", reason: "" };
}

function formatAiPoseTagText(subj, name){
  const meta = getPosePhotoMeta(name);
  if (!meta) return `<Picture ${subj}> 姿势`;
  const parts = [];
  if (meta.code) parts.push(meta.code);
  if (meta.angle) parts.push(meta.angle);
  const label = parts.length ? parts.join("·") : "姿势";
  return `<Picture ${subj}> 姿势:${label}`;
}

function formatAiPoseTagTitle(subj, name){
  const meta = getPosePhotoMeta(name);
  if (!meta) return `<Picture ${subj}> 姿势参考图（${name}）`;
  const detail = [meta.code, meta.category, meta.name, meta.angle ? `${meta.angle}视角` : ""].filter(Boolean).join(" · ");
  const reason = meta.reason ? `\n匹配理由：${meta.reason}` : "";
  return `<Picture ${subj}> 姿势与机位参考图${detail ? "：" + detail : ""}${reason}\n（仅参考姿势与机位，不沿用线条/人偶外观）`;
}

function loadAiAutoPosePref(){
  try {
    const v = localStorage.getItem(AI_AUTO_POSE_PREF_KEY);
    if (v === "0") return false;
    if (v === "1") return true;
  } catch (e) {}
  return true;
}

function saveAiAutoPosePref(val){
  try { localStorage.setItem(AI_AUTO_POSE_PREF_KEY, val ? "1" : "0"); } catch (e) {}
}

function segHasPosePhoto(i){
  const photos = aiSegPhotos(i);
  return photos.some(p => p.is_pose);
}

function applyMatchedPosesToConfig(matches){
  if (!Array.isArray(matches) || !matches.length) return 0;
  const isPoseObj = p => isValidPhoto(p) && isPosePhotoName(p.name);
  const maxSegIdx = matches.reduce((mx, m) => Math.max(mx, parseInt(m.index, 10) || 1), 1);
  const segCountInput = parseInt(($("#aiSegCount") && $("#aiSegCount").value) || "1", 10) || 1;
  const totalSegs = Math.max(currentChainSegs(), segCountInput, maxSegIdx);
  if (totalSegs > 1 && currentChainSegs() < totalSegs) {
    setChainSegs(totalSegs);
  }

  // 注册导入的图片并缓存姿势元数据
  matches.forEach(m => {
    const u = m && m.item;
    if (!u || !u.path) return;
    if (!state.uploads.some(x => x.path === u.path)) state.uploads.unshift(u);
    _aiPoseMetaCache[u.name] = {
      id: m.id || "",
      code: m.code || "",
      name: m.name || "",
      category: m.category || "",
      angle: m.angle || "",
      reason: m.reason || "",
    };
  });

  const origNonPoseMain = state.photos.filter(p => isValidPhoto(p) && !isPosePhotoName(p.name));
  const seg1Match = matches.find(m => parseInt(m.index, 10) === 1 && m.item && m.item.path);

  // 若要给第 1 段设置姿势图，先把第 2..N 段依赖主图的配置物化，避免第 1 段的姿势图串到后续段
  if (seg1Match && state.mode === "ref") {
    for (let s = 2; s <= totalSegs; s++) {
      if (segUsesMain(s)) {
        const ownValid = (state.segmentPhotos[s] || []).filter(isValidPhoto);
        const merged = [];
        const seen = new Set();
        origNonPoseMain.concat(ownValid).forEach(p => {
          if (!seen.has(p.path)) {
            seen.add(p.path);
            merged.push({ path: p.path, url: p.url, name: p.name });
          }
        });
        state.segmentPhotos[s] = merged.slice(0, maxPhotos());
        state.segUseMain[s] = false;
      }
    }
  }

  let applied = 0;
  matches.forEach(m => {
    const k = parseInt(m.index, 10);
    const u = m && m.item;
    if (!Number.isFinite(k) || k < 1 || !u || !u.path) return;
    const posePhoto = { path: u.path, url: u.url, name: u.name };

    if (k === 1) {
      if (state.mode !== "ref") {
        state.photos = [posePhoto];
      } else {
        const pIdx = state.photos.findIndex(isPoseObj);
        if (pIdx >= 0) {
          state.photos[pIdx] = posePhoto;
        } else {
          const missIdx = state.photos.findIndex(isMissingPhoto);
          if (missIdx >= 0) state.photos[missIdx] = posePhoto;
          else if (state.photos.length < maxPhotos()) state.photos.push(posePhoto);
          else if (state.photos.length) state.photos[state.photos.length - 1] = posePhoto;
          else state.photos.push(posePhoto);
        }
      }
      applied++;
      return;
    }

    if (state.mode !== "ref") {
      state.segmentPhotos[k] = [posePhoto];
      state.segUseMain[k] = false;
      applied++;
      return;
    }

    const mainHasPose = state.photos.some(isPoseObj);
    if (mainHasPose || !segUsesMain(k)) {
      const base = resolveSegPhotos(k)
        .filter(p => isValidPhoto(p) && !isPosePhotoName(p.name))
        .map(p => ({ path: p.path, url: p.url, name: p.name }));
      state.segUseMain[k] = false;
      state.segmentPhotos[k] = base.slice(0, Math.max(0, maxPhotos() - 1)).concat([posePhoto]);
    } else {
      const own = state.segmentPhotos[k] || (state.segmentPhotos[k] = []);
      const pIdx = own.findIndex(isPoseObj);
      if (pIdx >= 0) {
        own[pIdx] = posePhoto;
      } else {
        const nonPoseMainCnt = state.photos.filter(isValidPhoto).length;
        const limitOwn = Math.max(1, maxPhotos() - nonPoseMainCnt);
        if (own.length >= limitOwn) own[own.length - 1] = posePhoto;
        else own.push(posePhoto);
      }
    }
    applied++;
  });

  if (applied > 0) {
    afterPhotosChanged();
    renderChainPrompts();
    refreshAiHints();
    renderAiSegCards();
  }
  return applied;
}

async function runAiMatchPoses(targetOrIndices, opts){
  opts = opts || {};
  const silent = !!opts.silent;
  const fail = (error) => ({ ok: false, matched: 0, requested: 0, error: error || "" });
  if (_aiMatchingPoses) return fail("正在匹配姿势参考图，请稍候");
  if (!opts.allowDuringGen && (_aiGenerating || _aiDescribing)) return fail("当前正在生成，请稍候");
  if (state.mode === "t2v") {
    if (!silent) uiToast("文生视频模式无需姿势参考图", "warn");
    return fail("文生视频模式无需姿势参考图");
  }
  const stInfo = await loadAiStatus();
  if (!stInfo || !stInfo.poselib_status || !stInfo.poselib_status.available) {
    if (!silent) uiToast("本地姿态库不可用，请确认 D:\\AI\\姿态库\\data\\pose-zh.json 是否存在", "warn");
    return fail("本地姿态库不可用");
  }
  const payload = collectAiPayload(Array.isArray(targetOrIndices) ? "all" : (targetOrIndices || "all"));
  const hasCtx = payload.global_instruction || payload.segments.some(s => s.instruction || s.existing);
  if (!hasCtx) {
    if (!silent) uiToast("请先填写整体描述或分段描述，再让 AI 匹配姿势参考图", "warn");
    return fail("请先填写整体描述或分段描述");
  }

  let targetIndices;
  if (Array.isArray(targetOrIndices)) {
    targetIndices = targetOrIndices.slice();
  } else if (targetOrIndices === "all" || targetOrIndices === undefined) {
    targetIndices = payload.segments.map(s => s.index);
  } else {
    targetIndices = [parseInt(targetOrIndices, 10)].filter(n => Number.isFinite(n) && n >= 1);
  }
  // 分段视频合并开启时，全部分段共用同一个姿势参考，保持身体位置与机位连续
  const seamlessOn = typeof aiSeamlessMergeOn === "function" && aiSeamlessMergeOn();
  if (seamlessOn && payload.segments.length > 1) {
    targetIndices = payload.segments.map(s => s.index);
  }
  if (!targetIndices.length) return { ok: true, matched: 0, requested: 0, error: "" };

  if (!silent && (targetOrIndices === "all" || seamlessOn)) {
    const already = targetIndices.filter(idx => segHasPosePhoto(idx));
    if (already.length) {
      const ok = await uiConfirm({
        title: "重新匹配姿势参考图",
        desc: `当前已有 ${already.length} 个分段配置了姿势参考图，继续将用 AI 重新挑选的姿势替换对应分段的姿势图（保留人物主参考图），是否继续？`,
        danger: false,
        tone: "warn",
        okText: "继续匹配",
      });
      if (!ok) return { ok: false, matched: 0, requested: targetIndices.length, error: "", cancelled: true };
    }
  }

  _aiMatchingPoses = true;
  if (!opts.allowDuringGen) setAiBusyUI(true);
  const st = $("#aiStatus");
  const isSingle = targetIndices.length === 1;
  if (st) {
    st.textContent = isSingle
      ? `AI 正在为第 ${targetIndices[0]} 段匹配姿势参考图…`
      : `AI 正在从姿态库为 ${targetIndices.length} 个分段匹配姿势参考图…`;
  }
  targetIndices.forEach(idx => setAiSegStatus(idx, "匹配姿势中…", "run"));

  try {
    const ctrl = new AbortController();
    _aiAbortCtrl = ctrl;
    const reqBody = Object.assign({}, payload, {
      target: isSingle ? targetIndices[0] : "all",
      target_indices: targetIndices,
    });
    const res = await fetch("/api/ai/match-poses", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(reqBody),
      signal: ctrl.signal,
    });
    let data = {};
    try { data = await res.json(); } catch (_) {}
    if (!res.ok || data.error) {
      const errMsg = data.error || `HTTP ${res.status}`;
      if (!silent) uiToast(errMsg, "error");
      if (st) st.textContent = "姿势匹配失败";
      targetIndices.forEach(idx => setAiSegStatus(idx, "匹配失败", "err", errMsg));
      return { ok: false, matched: 0, requested: targetIndices.length, error: errMsg };
    }
    const matches = Array.isArray(data.matches) ? data.matches : [];
    const cnt = applyMatchedPosesToConfig(matches);
    matches.forEach(m => {
      const tag = [m.code, m.angle].filter(Boolean).join("·");
      setAiSegStatus(m.index, `已匹配姿势 ${tag}`, "ok", m.reason || m.name || "");
    });
    const partial = cnt < targetIndices.length;
    if (st) {
      st.textContent = isSingle
        ? `第 ${targetIndices[0]} 段已匹配姿势参考图 · ${data.model || ""}`
        : `已为 ${cnt}/${targetIndices.length} 段匹配姿势参考图 · ${data.model || ""}`;
    }
    if (!silent) {
      uiToast(
        isSingle
          ? `第 ${targetIndices[0]} 段已配置姿势参考图`
          : (partial ? `已为 ${cnt}/${targetIndices.length} 段配置姿势参考图，其余分段未匹配到合适姿势` : `已从姿态库为 ${cnt} 个分段配置姿势参考图`),
        partial ? "warn" : "ok"
      );
    }
    return { ok: true, matched: cnt, requested: targetIndices.length, error: "" };
  } catch (e) {
    if (e && e.name === "AbortError") {
      if (st) st.textContent = "已取消姿势匹配";
      targetIndices.forEach(idx => setAiSegStatus(idx, "已取消"));
      return "aborted";
    }
    const errMsg = (e && e.message) ? e.message : String(e);
    if (!silent) uiToast("匹配姿势参考图失败：" + errMsg, "error");
    if (st) st.textContent = "姿势匹配失败";
    targetIndices.forEach(idx => setAiSegStatus(idx, "匹配失败", "err", errMsg));
    return { ok: false, matched: 0, requested: targetIndices.length, error: errMsg };
  } finally {
    _aiAbortCtrl = null;
    _aiMatchingPoses = false;
    if (!opts.allowDuringGen) setAiBusyUI(false);
  }
}

function initAiPoseMatch(){
  const btn = $("#btnAiMatchPoses");
  if (btn) btn.onclick = () => runAiMatchPoses("all");
  const cb = $("#aiUsePoseLib");
  if (cb) cb.onchange = () => {
    saveAiAutoPosePref(cb.checked);
    if ($("#aiPromptModal") && $("#aiPromptModal").classList.contains("open") && typeof renderAiSegCards === "function") renderAiSegCards();
  };
}
