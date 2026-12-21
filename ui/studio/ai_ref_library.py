# -*- coding: utf-8 -*-
"""通用本地参考库与范例检索器（按关键词轻量化检索，避免整库塞入上下文）。"""
import json
import re
from pathlib import Path

from .config import UI_DIR
from .utils import as_text


SKIP_DIR_NAMES = {".git", "__pycache__", "node_modules", ".venv", "venv"}
DOC_EXTS = {".md", ".txt"}
MAX_SCAN_DEPTH = 3
MAX_DOC_FILE_BYTES = 2 * 1024 * 1024
MAX_JSON_FILE_BYTES = 4 * 1024 * 1024
MAX_DOC_SNIPPET_CHARS = 1800
MAX_FEW_SHOT_CHARS = 1600

STOP_WORDS = {
    "一个", "一种", "这个", "那个", "我们", "你们", "他们", "她们", "可以", "需要",
    "生成", "提示词", "视频", "画面", "镜头", "风格", "整体", "描述", "分段", "第一",
    "第二", "第三", "继续", "保持", "一致", "参考", "人物", "使用", "进行", "或者",
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "video",
    "prompt", "shot", "scene", "style", "camera", "segment", "reference",
}


def normalize_ref_dirs(raw):
    """把目录配置规范化为去重后的字符串路径列表。"""
    if isinstance(raw, str):
        items = re.split(r"[\r\n;]+", raw)
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    out = []
    seen = set()
    for item in items:
        s = as_text(item).strip().strip('"').strip("'")
        if not s:
            continue
        key = s.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s[:400])
        if len(out) >= 12:
            break
    return out


def _iter_files(root: Path, max_depth=MAX_SCAN_DEPTH):
    """有限深度遍历目录，跳过隐藏与缓存目录。"""
    if not root.is_dir():
        return
    stack = [(root, 0)]
    while stack:
        cur, depth = stack.pop()
        try:
            entries = sorted(cur.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name.startswith(".") or name in SKIP_DIR_NAMES:
                continue
            if entry.is_dir():
                if depth < max_depth:
                    stack.append((entry, depth + 1))
            elif entry.is_file():
                yield entry


def _resolve_ref_dir(raw_path):
    """解析参考库目录：支持绝对路径，以及相对于项目根目录或 ui/ 的相对路径。"""
    p = Path(raw_path)
    if p.is_absolute():
        return p
    for base in (UI_DIR.parent, UI_DIR):
        cand = (base / p).resolve()
        if cand.is_dir():
            return cand
    return (UI_DIR.parent / p).resolve()


def inspect_ref_dirs(ref_dirs):
    """快速统计已配置的本地参考库状态（供前端展示）。"""
    dirs = normalize_ref_dirs(ref_dirs)
    existing = []
    missing = []
    json_count = 0
    doc_count = 0
    for d in dirs:
        p = _resolve_ref_dir(d)
        if not p.is_dir():
            missing.append(d)
            continue
        existing.append(d)
        for f in _iter_files(p):
            suf = f.suffix.lower()
            if suf == ".json":
                json_count += 1
            elif suf in DOC_EXTS:
                doc_count += 1
    return {
        "dirs": dirs,
        "existing_count": len(existing),
        "missing_dirs": missing,
        "json_count": json_count,
        "doc_count": doc_count,
        "ready": (json_count + doc_count) > 0,
    }


def extract_keywords(text, max_keywords=16):
    """从用户输入中提取中英文检索关键词。"""
    raw = as_text(text).strip()
    if not raw:
        return []
    tokens = []
    seen = set()

    def add(tok):
        t = tok.strip().lower()
        if not t or t in STOP_WORDS or t in seen:
            return
        seen.add(t)
        tokens.append(tok.strip())

    # 英文/数字词（长度 >= 2）
    for w in re.findall(r"[A-Za-z][A-Za-z0-9_-]{1,24}", raw):
        if len(w) >= 2:
            add(w)

    # 中文连续词段：先取短词（2-6字），长句拆成 2-3 字滑窗
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", raw):
        if len(seg) <= 6:
            add(seg)
        if len(seg) >= 4:
            for n in (2, 3):
                for i in range(0, min(len(seg) - n + 1, 8)):
                    add(seg[i:i + n])
        if len(tokens) >= max_keywords * 2:
            break

    return tokens[:max_keywords]


def _search_doc_files(doc_files, keywords, max_chars=MAX_DOC_SNIPPET_CHARS):
    """按主题文件名优先 + 关键词命中行检索文档片段。"""
    if not doc_files or not keywords:
        return [], []
    kw_low = [k.lower() for k in keywords]
    scored = []
    for f in doc_files:
        try:
            if f.stat().st_size > MAX_DOC_FILE_BYTES:
                continue
            content = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        stem_low = f.stem.lower()
        name_score = sum(3 for k in kw_low if k in stem_low)
        lines = content.splitlines()
        hits = []
        for idx, line in enumerate(lines):
            ll = line.lower()
            matched = sum(1 for k in kw_low if k in ll)
            if matched > 0:
                hits.append((matched, idx))
        if not hits and name_score == 0:
            continue
        total_score = name_score + sum(m for m, _ in hits[:20])
        scored.append((total_score, f, lines, hits))

    scored.sort(key=lambda x: x[0], reverse=True)
    snippets = []
    sources = []
    used_chars = 0

    for _score, f, lines, hits in scored[:4]:
        if used_chars >= max_chars:
            break
        hits.sort(key=lambda x: (-x[0], x[1]))
        picked_ranges = []
        for _m, idx in hits[:4]:
            lo = max(0, idx - 1)
            hi = min(len(lines), idx + 2)
            if any(not (hi <= a or lo >= b) for a, b in picked_ranges):
                continue
            picked_ranges.append((lo, hi))
        if not picked_ranges:
            continue
        chunk_lines = []
        for lo, hi in sorted(picked_ranges):
            block = "\n".join(ln[:220] for ln in lines[lo:hi] if ln.strip())
            if block:
                chunk_lines.append(block)
        if not chunk_lines:
            continue
        piece = f"[{f.name}]\n" + "\n...\n".join(chunk_lines)
        remain = max_chars - used_chars
        if len(piece) > remain:
            piece = piece[:max(120, remain - 3)] + "..."
        snippets.append(piece)
        sources.append(f.name)
        used_chars += len(piece)

    return snippets, sources


def _pick_few_shot_json(json_files, mode, keywords, max_chars=MAX_FEW_SHOT_CHARS):
    """从 7860 格式 JSON 库中挑选 1 条最匹配当前模式与关键词的完整提示词范例。"""
    if not json_files:
        return None, None
    kw_low = [k.lower() for k in keywords]
    best = None  # (score, file_name, prompt_text)

    for f in json_files:
        try:
            if f.stat().st_size > MAX_JSON_FILE_BYTES:
                continue
            data = json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        file_mode = as_text(data.get("mode") or "ref").strip().lower()
        if file_mode != mode:
            continue
        raw_segs = data.get("segments")
        if not isinstance(raw_segs, list) or not raw_segs:
            continue

        file_meta = " ".join([
            f.stem,
            as_text(data.get("name")),
            as_text(data.get("title")),
        ]).lower()
        base_score = 1 + sum(2 for k in kw_low if k in file_meta)

        # 采样检查前 40 条分段，避免大文件过慢
        for item in raw_segs[:40]:
            if isinstance(item, dict):
                prompt = as_text(item.get("prompt") or item.get("text") or "").strip()
                extra_meta = as_text(item.get("title") or item.get("pose") or item.get("name") or "").lower()
            elif isinstance(item, str):
                prompt = item.strip()
                extra_meta = ""
            else:
                continue
            if len(prompt) < 120:
                continue
            low_p = prompt.lower()
            if mode == "ref" and "subject_definitions:" not in low_p:
                continue
            if mode != "ref" and "integrated_multimodal_description:" not in low_p:
                continue
            score = base_score + sum(2 for k in kw_low if k in extra_meta) + sum(1 for k in kw_low if k in low_p)
            if best is None or score > best[0]:
                best = (score, f.name, prompt)

    if not best:
        return None, None
    _score, fname, prompt = best
    if len(prompt) > max_chars:
        prompt = prompt[:max_chars - 3].rstrip() + "..."
    return prompt, fname


def retrieve_reference_context(ref_dirs, mode, query_text, use_docs=True, use_few_shot=True):
    """按关键词从配置的本地参考库中检索少量相关片段与 1 条同模式结构范例。"""
    dirs = normalize_ref_dirs(ref_dirs)
    if not dirs or (not use_docs and not use_few_shot):
        return {"text": "", "sources": [], "chars": 0}

    doc_files = []
    json_files = []
    for d in dirs:
        p = _resolve_ref_dir(d)
        if not p.is_dir():
            continue
        for f in _iter_files(p):
            suf = f.suffix.lower()
            if suf in DOC_EXTS:
                doc_files.append(f)
            elif suf == ".json":
                json_files.append(f)

    keywords = extract_keywords(query_text)
    sections = []
    sources = []

    if use_docs and doc_files and keywords:
        doc_snippets, doc_sources = _search_doc_files(doc_files, keywords)
        if doc_snippets:
            sections.append(
                "本地参考库命中片段（仅作风格、镜头与措辞参考，请严格以本次用户要求和分段参考图为准）：\n"
                + "\n\n".join(doc_snippets)
            )
            sources.extend(doc_sources)

    if use_few_shot and json_files:
        example, ex_source = _pick_few_shot_json(json_files, mode, keywords)
        if example and ex_source:
            sections.append(
                f"同模式结构范例（来源：{ex_source}，仅参考其字段结构、节奏写法与细节粒度，严禁照抄其中的人物/剧情或多余 <Picture N>）：\n"
                + example
            )
            if ex_source not in sources:
                sources.append(ex_source)

    combined = "\n\n".join(sections).strip()
    return {
        "text": combined,
        "sources": sources,
        "chars": len(combined),
    }
