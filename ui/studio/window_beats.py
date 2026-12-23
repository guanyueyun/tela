# -*- coding: utf-8 -*-
"""Tela 多窗口提示词节拍拆分。

Tela 在帧数超过 141 帧时会按多个上下文窗口生成（124 帧/窗口，重叠 22 帧，
步长 102 帧）。如果只给一段提示词，Tela 会把同一提示词重复用于每个窗口，
导致每句台词在每个窗口被重复念一遍（表现为视频一直重复同一句话）。

本模块在渲染前自动把提示词拆成与窗口数一致的多个节拍（用单独一行 `||`
分隔），每个节拍只保留该窗口时间范围内的画面描述与台词，并把时间戳换算为
相对该窗口起点的秒数，从而让每个窗口各说各的台词、不重复。
"""
import math
import re

from .config import WINDOW_FRAMES, WINDOW_OVERLAP, WINDOW_THRESHOLD


FPS = 24.0
STRIDE_FRAMES = WINDOW_FRAMES - WINDOW_OVERLAP  # 102
WINDOW_SEC = WINDOW_FRAMES / FPS  # 5.1667s
STRIDE_SEC = STRIDE_FRAMES / FPS  # 4.25s
LATENT_WINDOW = 37
LATENT_STRIDE = 30
LATENT_OVERLAP = 7

HEADINGS_REF = (
    "subject_definitions:",
    "summary:",
    "retention_analysis:",
    "detailed_description:",
    "overall_soundscape:",
    "non_diegetic_music:",
)
HEADINGS_STD = (
    "integrated_multimodal_description:",
    "overall_soundscape:",
    "non_diegetic_music:",
)
BEAT_SEP_LINE_RE = re.compile(r"(?m)^[ \t]*\|[ \t]*\|[ \t]*$")
TIMESTAMP_RE = re.compile(
    r"(?P<pre>\b(?:At|around|approximately)\s+(?:about\s+)?)(?P<mm>\d{2}):(?P<ss>\d{2}(?:\.\d+)?)",
    re.I,
)


def window_count(frames):
    """与 Tela 的显式窗口参数保持一致，计算该帧数需要的上下文窗口数。"""
    try:
        f = int(frames)
    except (TypeError, ValueError):
        f = 73
    if f <= WINDOW_THRESHOLD:
        return 1
    k = max(0, (f - 5) // 17)
    total_t = 5 * k + 2
    if total_t <= LATENT_WINDOW:
        return 1
    return max(1, int(math.ceil((total_t - LATENT_OVERLAP) / float(LATENT_STRIDE))))


def split_beats(text):
    parts = BEAT_SEP_LINE_RE.split(text or "")
    return [p.strip() for p in parts if p.strip()]


def _parse_sections(text):
    for heads in (HEADINGS_REF, HEADINGS_STD):
        found = []
        ok = True
        for h in heads:
            m = re.search(r"(?m)^[ \t]*" + re.escape(h) + r"[ \t]*(.*)$", text, re.I)
            if not m:
                ok = False
                break
            inline = m.group(1).strip()
            content_start = m.start(1) if inline else m.end()
            found.append((h, m.start(), content_start))
        if not ok:
            continue
        if [x[1] for x in found] != sorted(x[1] for x in found):
            continue
        prefix = text[:found[0][1]].strip()
        secs = {}
        for i, (h, _s, e) in enumerate(found):
            end = found[i + 1][1] if i + 1 < len(found) else len(text)
            secs[h] = text[e:end].strip()
        return heads, prefix, secs
    return None, None, None


def _split_sentences(text):
    tokens = []

    def mask(m):
        tokens.append(m.group(0))
        return f"@@D{len(tokens) - 1}@@"

    masked = re.sub(r"<d>.*?</d>", mask, text or "", flags=re.S | re.I)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Za-z<\[])", masked.strip())
    out = []
    for part in parts:
        part = re.sub(r"@@D(\d+)@@", lambda m: tokens[int(m.group(1))], part).strip()
        if part:
            out.append(part)
    return out


def _first_timestamp(sentence):
    m = TIMESTAMP_RE.search(sentence or "")
    if not m:
        return None
    return int(m.group("mm")) * 60 + float(m.group("ss"))


def _shift_timestamps(sentence, offset):
    if not offset:
        return sentence

    def rep(m):
        total = int(m.group("mm")) * 60 + float(m.group("ss")) - offset
        total = max(0.0, total)
        mm = int(total // 60)
        ss = total - mm * 60
        return f"{m.group('pre')}{mm:02d}:{ss:06.3f}"

    return TIMESTAMP_RE.sub(rep, sentence)


def _assign_window(ts, count, total_sec):
    if count <= 1:
        return 0
    if ts is None:
        return None
    if ts >= total_sec:
        return count - 1
    return max(0, min(count - 1, int(ts / STRIDE_SEC)))


def _build_beats(heads, prefix, secs, count, total_sec):
    desc_key = "detailed_description:" if "detailed_description:" in secs else "integrated_multimodal_description:"
    desc = secs.get(desc_key, "")
    sentences = _split_sentences(desc)
    if not sentences:
        return None
    dlg_idx = [i for i, s in enumerate(sentences) if re.search(r"<d>", s, re.I)]
    setup = set(range(0, min(2, len(sentences))))
    for i, s in enumerate(sentences):
        if "camera & anatomy anchor" in s.lower():
            setup.add(i)
    # 每句归属窗口：台词按时间戳（无时间戳则按顺序均分），其余按时间戳或句子顺序比例
    assignment = {}
    dlg_order = 0
    other_after = [i for i in range(len(sentences)) if i not in setup and i not in set(dlg_idx)]
    other_pos = {idx: pos for pos, idx in enumerate(other_after)}
    for i, s in enumerate(sentences):
        if i in setup:
            continue
        if i in set(dlg_idx):
            ts = _first_timestamp(s)
            w = _assign_window(ts, count, total_sec)
            if w is None:
                w = min(count - 1, int(dlg_order * count / max(1, len(dlg_idx))))
            dlg_order += 1
        else:
            ts = _first_timestamp(s)
            w = _assign_window(ts, count, total_sec)
            if w is None:
                w = min(count - 1, int(other_pos.get(i, 0) * count / max(1, len(other_after))))
        assignment[i] = w
    beats = []
    for k in range(count):
        chosen = set(setup)
        for i, w in assignment.items():
            if w == k:
                chosen.add(i)
        offset = k * STRIDE_SEC
        parts = []
        untimed_dlg = 0
        for i in sorted(chosen):
            sent = sentences[i]
            is_dlg = i in set(dlg_idx)
            has_ts = _first_timestamp(sent) is not None
            if offset:
                sent = _shift_timestamps(sent, offset)
            if is_dlg and not has_ts:
                rel_t = min(WINDOW_SEC - 1.5, 0.4 + untimed_dlg * 1.4)
                rel_t = max(0.2, rel_t)
                sent = f"At 00:{rel_t:06.3f}, " + sent
                untimed_dlg += 1
            parts.append(sent)
        secs_new = dict(secs)
        secs_new[desc_key] = " ".join(parts)
        chunks = []
        if prefix:
            chunks.append(prefix)
        for h in heads:
            chunks.append(h + "\n" + secs_new.get(h, ""))
        beats.append("\n\n".join(chunks).strip())
    return beats


def ensure_window_beats(prompt_text, frames):
    """确保多窗口渲染的提示词包含与窗口数一致的 `||` 节拍；单窗口原样返回。"""
    text = str(prompt_text or "").strip()
    if not text:
        return prompt_text
    count = window_count(frames)
    if count <= 1:
        return prompt_text
    existing = split_beats(text)
    if len(existing) > 1:
        if len(existing) == count:
            return prompt_text
        if len(existing) > count:
            return "\n||\n".join(existing[:count])
        return prompt_text
    heads, prefix, secs = _parse_sections(text)
    if not heads or not secs:
        return prompt_text
    try:
        total_sec = float(frames) / FPS
    except (TypeError, ValueError):
        total_sec = count * WINDOW_SEC
    beats = _build_beats(heads, prefix, secs, count, total_sec)
    if not beats:
        return prompt_text
    return "\n||\n".join(beats)
