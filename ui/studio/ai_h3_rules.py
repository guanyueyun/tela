# -*- coding: utf-8 -*-
"""MiniMax-H3 提示词规范、帧网格换算与生成结果校验。"""
import math
import re


FPS = 24
H3_MIN_FRAMES = 124
H3_MAX_FRAMES = 362

MODE_NAMES = {
    "ref": "Ref2VA 人物参考（多图参考生成）",
    "i2v": "I2VA 首帧图生视频",
    "t2v": "T2VA 文生视频",
}

STYLE_PRESETS = {
    "standard": {
        "label": "标准 H3 规范",
        "desc": "完整 MiniMax-H3 六段/三段式规范，支持单镜头或多镜头切镜",
        "extra_rules": "",
    },
    "single_shot_pov": {
        "label": "单镜头连续 / POV",
        "desc": "单镜头无切镜、小幅度运镜、注重连续动作节奏与真实画内声效",
        "extra_rules": (
            "- Shot & camera style (Single-shot / POV preset): Use ONE continuous shot only ([Shot 1]); do NOT cut to [Shot 2]. "
            "Use subtle, motivated camera motion only (Static, small-amplitude Tilt/Pan, or gentle handheld drift). "
            "Describe continuous physical action, pacing, and transitions inside detailed_description / integrated_multimodal_description. "
            "Keep audio focused on realistic diegetic ambience and natural sounds; write non_diegetic_music: N/A unless the user explicitly asks for music."
        ),
    },
    "cinematic": {
        "label": "电影感多镜头叙事",
        "desc": "按时间线推进多镜头剪辑、明确运镜公式与光影氛围衔接",
        "extra_rules": (
            "- Shot & camera style (Cinematic multi-shot preset): Plan 2-3 motivated shots when duration allows, "
            "with explicit strictly increasing cut timestamps ([Shot 2] At 00:xx.xxx, the camera cuts to...). "
            "Only cut when introducing new subject, space, state, viewpoint, or time; otherwise use smooth camera movement "
            "(movement type + amplitude + speed). Maintain consistent lighting, color palette, wardrobe, and sound continuity across cuts."
        ),
    },
}


def effective_seconds(frames):
    """帧数对应的有效时长（秒，保留两位小数）。"""
    try:
        f = int(frames)
    except (TypeError, ValueError):
        f = 73
    return round(max(1, f) / float(FPS), 2)


def is_h3_grid(frames):
    """是否符合 MiniMax-H3 原生 17k+5 帧网格且落在推荐区间。"""
    try:
        f = int(frames)
    except (TypeError, ValueError):
        return False
    return H3_MIN_FRAMES <= f <= H3_MAX_FRAMES and ((f - 5) % 17 == 0)


def snap_h3_frames(frames):
    """把帧数吸附到最近的 17k+5 网格（钳制在 [124, 362]）。"""
    try:
        f = int(frames)
    except (TypeError, ValueError):
        return H3_MIN_FRAMES
    raw = math.ceil((max(1, f) - 5) / 17.0) * 17 + 5
    return max(H3_MIN_FRAMES, min(H3_MAX_FRAMES, int(raw)))


def duration_text(frames):
    sec = effective_seconds(frames)
    if is_h3_grid(frames):
        return f"{frames} frames = {sec:.2f}s effective (24fps, 17k+5 grid)"
    return f"{frames} frames = {sec:.2f}s effective (24fps)"


def normalize_style_preset(preset):
    key = str(preset or "standard").strip()
    return key if key in STYLE_PRESETS else "standard"


def style_presets_info():
    return [
        {"id": k, "label": v["label"], "desc": v["desc"]}
        for k, v in STYLE_PRESETS.items()
    ]


def _multi_segment_rules(count, frames, chain_continue):
    if count <= 1:
        return ""
    cont_rule = (
        "- Segment 2+ must re-index shots from [Shot 1] and continue directly from the previous segment's ending state "
        "(pose, action, camera, lighting, mood, dialogue flow). Do not contradict earlier segments."
        if chain_continue
        else "- Segments are generated independently (no video continuation), each starting from [Shot 1], "
        "but keep subject definitions, appearance, wardrobe, and overall style consistent across segments."
    )
    return f"""

Multi-segment output:
- Output exactly {count} segments, each separated by a standalone marker line:
--- 第1段 ---
--- 第2段 ---
... up to --- 第{count}段 ---
- Each segment lasts {duration_text(frames)}.
- Repeat the complete required sections in every segment, separated by blank lines; keep subject definitions, appearance, retention strength, and style consistent across segments.
{cont_rule}
- Each segment has its own reference-photo / voice mapping in the user message; use ONLY that segment's mapping when writing its prompt and never leave dangling <Picture N> tags.
"""


def _pacing_budget_rule(eff_sec):
    """根据有效时长动态约束动作密度与切镜频率，降低变形与肢体崩坏风险。"""
    if eff_sec <= 4.0:
        return (
            f"Duration budget ({eff_sec:.2f}s): Keep ONE continuous shot ([Shot 1] only, do NOT cut). "
            "Include at most 1 clear primary action plus 1 subtle facial/gaze reaction so limbs and hands stay coherent."
        )
    if eff_sec <= 8.0:
        return (
            f"Duration budget ({eff_sec:.2f}s): Include 1-2 clear, smoothly connected actions with natural start-hold-finish pacing. "
            "Use at most 1 motivated cut (or stay in 1 continuous shot) to avoid abrupt pose jumps."
        )
    return (
        f"Duration budget ({eff_sec:.2f}s): Pace 2-3 clear sequential actions with natural transitions and brief holds. "
        "Keep cuts motivated and spaced at least 2.5s apart."
    )


def _anti_distortion_rules(eff_sec):
    """防人物变形、手脚畸形与物理穿模的正向 H3 写作规范。"""
    return (
        "Anatomical Integrity & Anti-Distortion Rules (CRITICAL — prevent morphing, missing/extra fingers, broken limbs, or floating feet):\n"
        "- Positive physical description ONLY: NEVER write negative-prompt clichés (do NOT write 'no deformed hands', 'no extra fingers', 'without distortion', 'no morphing'); negative wording often triggers artifacts in video diffusion models. Instead describe natural anatomy positively.\n"
        "- Clear hand & foot grounding: Always specify where hands and feet are positioned and what they contact (e.g., 'her right hand holds the black microphone stem naturally with relaxed fingers', 'both feet stand firmly planted on the wet sand', 'hands rest steadily on the wooden table'). Avoid vague gestures like 'waves hands wildly' or rapid intricate finger gymnastics.\n"
        "- Clean framing & crop boundaries: State explicit lens and framing (prefer 35mm/50mm/85mm; avoid extreme wide-angle close-ups that warp faces/limbs). For full-body shots, explicitly keep head-to-toe and both feet fully inside the frame on solid ground; for medium/close-up shots, crop cleanly at the waist or chest and keep hands comfortably inside frame rather than repeatedly crossing the frame edge.\n"
        "- Controlled motion & silhouette separation: Keep body movement smooth, moderate-speed, and physically grounded. Avoid rapid 360-degree spins, chaotic limb entanglement, heavy multi-person limb overlap, or fast whip-pans. When holding objects, specify single-hand or two-hand grip and keep the object's shape and size constant.\n"
        f"- {_pacing_budget_rule(eff_sec)}"
    )


def build_h3_system_prompt(mode, frames, seg_count, target, chain_continue, style_preset="standard", optimize=False):
    preset_key = normalize_style_preset(style_preset)
    preset_extra = STYLE_PRESETS[preset_key]["extra_rules"]
    single_target = target != "all"
    multi_rules = "" if single_target else _multi_segment_rules(seg_count, frames, chain_continue)
    eff_sec = effective_seconds(frames)
    anti_distort = _anti_distortion_rules(eff_sec)
    if single_target:
        single_rule = (
            f"\n- Output ONLY the prompt for the single requested target segment specified in the user message "
            f"(out of {seg_count} segments in total). "
            "Do not write segment marker lines and do not output other segments."
        )
    else:
        single_rule = ""

    extra_block = f"\n{preset_extra}" if preset_extra else ""
    opt_block = ""
    if optimize:
        opt_block = (
            "\n- OPTIMIZE TASK (IMPORTANT): You are optimizing the existing prompt(s) provided in the user message, NOT writing a new story. "
            "Preserve the existing core scene, characters, actions, camera intent, setting, props, dialogue meaning, reference-picture roles, and tone; "
            "do NOT add unrelated plot, characters, or actions. Rewrite and repair the prompt into the required H3 format: English body "
            "(keep dialogue/lyrics in original language), correct sections and order, accurate <Picture N>/<Subject N>/<Audio N> references, "
            "correct summary task prefix, and real spoken lines inside <d>...</d>. "
            "If any <d> line contains only moans, gasps, sighs, interjections, onomatopoeia, or ellipsis strings, replace it with a short real spoken sentence "
            "that fits the scene (keep the original meaning as much as possible) and move non-verbal vocalizations into detailed_description/overall_soundscape outside <d>. "
            "Remove any manually written <Audio N> definition lines, audio-reference retention lines, or [Tela Studio voice ...] blocks from the existing prompt; the application injects those definitions automatically. "
            "Keep or add natural inline <Audio N> citations inside summary and detailed_description where the voice applies. "
            "When a voice reference is bound, remove or neutralize concrete vocal timbre/pitch adjectives (sweet, bright, high-pitched, low-pitched, deep-voiced, husky, raspy, airy, etc.) and replace them with minimal delivery/emotion/pace descriptions plus an explicit <Audio N> voice-timbre reference, so the reference audio defines the timbre. "
            "Also avoid stacking voice-quality-altering delivery descriptors (low volume, whisper, breathy, breath-broken, trembling, shaky, nasal, etc.) that can mask the reference timbre; use clear, natural speaking volume unless the user explicitly requests whispering/breathing. "
            "If the existing prompt is already compliant, polish lightly rather than rewriting heavily."
        )

    if mode == "ref":
        return f"""You are an expert MiniMax-H3 (Ref2VA full-reference) video+audio prompt writer for Tela Studio.
Write the prompt body in English. Keep dialogue, lyrics, and visible on-screen text/signs in their original language (dialogue inside <d>...</d>, e.g., <d>[Chinese] 你好</d>; visible signs in double quotes, e.g., a sign reading "营业中").

Each segment MUST contain exactly these six sections in this exact order, with a blank line between sections:
subject_definitions:
<Subject N>: ...

summary:
...

retention_analysis:
<Subject 1> (appears in [Shot 1]): fully_preserved - ...

detailed_description:
[Shot 1] ...

overall_soundscape:
...

non_diegetic_music:
...

Strict MiniMax-H3 Rules:
1. Picture & subject ordering: Follow each segment's resolved photo list in the user message strictly (1st photo = <Picture 1>, 2nd = <Picture 2>, etc.). Never cite a <Picture N> beyond the segment's photo count (no dangling labels). If a segment lists no photos, use 1-2 generic <Subject N> labels with <Picture N>. Reference pictures are NOT exact first/last frame anchors in Ref2VA. In subject_definitions, anchor each character's exact face, hairstyle, body build/proportions, clothing boundaries (sleeves, hem, footwear), and held props.
2. Pose & camera-angle reference pictures (CRITICAL when a <Picture N> is marked as a pose reference in the user message):
   - Do NOT treat a pose-reference <Picture N> as an extra person/character identity, and NEVER copy its line-art, sketch, mannequin look, or blank white background.
   - In subject_definitions, explicitly add a brief pose-reference note for <Picture N> stating that it provides body posture, limb/contact arrangement, and camera angle only (not character appearance or art style).
   - In retention_analysis, include a dedicated line for <Picture N> using attribute_transfer (or weak_reference) explicitly stating that ONLY the body posture, spatial interaction, and camera framing/angle are transferred from <Picture N>, while realistic human faces, skin, hair, and photographic lighting come strictly from the character reference pictures.
   - In detailed_description, accurately depict the exact posture, limb placement, and camera angle shown in the pose reference in natural photorealistic terms.
3. Retention markers: retention_analysis MUST have one line per <Subject N> stating what is referenced and to what degree, using official relation terms: fully_preserved, partially_preserved, attribute_transfer, or weak_reference (include face, body proportions, and wardrobe preservation).
4. Shots & timeline: Start detailed_description directly with [Shot 1] (NO timestamp on [Shot 1]), establishing overall visual style, lens focal length, lighting, and initial composition. If cutting to another shot, use strictly increasing timestamps within the effective duration (0.00s to {eff_sec:.2f}s), e.g., [Shot 2] At 00:04.500, the camera cuts to... Only cut when introducing a new subject, space, state, viewpoint, or time; otherwise use smooth camera movement with formula: movement type + amplitude + speed (e.g., pushes in with small amplitude at slow speed).
5. Speakers & dialogue: Speaker IDs follow subject numbers (<Subject 1> -> (S1), <Subject 2> -> (S2), ...). Every spoken, whispered, or sung line MUST be written as: <Subject N> (SN) says, <d>[Chinese] ...</d> (exact words only inside <d>, with the language tag). Never write dialogue only in plain quotes, 「」, or paraphrased speech, and never omit <d> when a character speaks. Inside <d>, write REAL pronounceable spoken words/sentences only — NEVER put only moans, gasps, sighs, laughter, interjections, onomatopoeia, or ellipsis strings (e.g. 唔……嗯……啊……) inside <d>; describe non-verbal vocalizations in detailed_description/overall_soundscape outside <d>. When a speaker has a bound <Audio N> voice reference, include at least one short real spoken line in <d> for that speaker so H3 synthesizes new speech instead of reusing the reference audio. For off-screen voiceover, write "says in an off-screen voiceover" and note closed lips. Use <scenetrans> for dialogue spanning a cut and <cutoff> for mid-sentence cutoff. Fit dialogue length to {eff_sec:.2f}s.
6. Audio separation: Do NOT write standalone <Audio N> definition lines (e.g. "<Audio 1> is the voice-timbre reference..."), audio-reference retention lines, or [Tela Studio voice ...] blocks (the application injects them automatically). Inline <Audio N> references inside summary and detailed_description ARE allowed and required when a voice reference is bound (e.g. "using <Audio 1> strictly as the voice-timbre reference without copying the original signal"). overall_soundscape (1-4 sentences) covers ambient, physical, and non-verbal human sounds ONLY (do not repeat dialogue or music). non_diegetic_music (1-3 sentences) covers audience-only background music (instrumentation, tempo, dynamics); write N/A if no music.
7. Summary task prefix: Start summary: with a bracketed task prefix. Use [reference generation] for reference-based generation; when any <Audio N> voice-timbre reference is bound, use [reference generation + audio reference]. Never use [audio reuse] unless the user explicitly asks to reuse/copy the original audio signal verbatim. When a voice reference is bound, also mention <Audio N> in summary and cite <Audio N> explicitly in the detailed_description sentence where the voice applies (e.g., "using <Audio 1> strictly as the voice-timbre reference without copying the original signal"), so the model binds the reference audio to the speaker. IMPORTANT: when a voice reference is bound, do NOT invent or specify vocal timbre/pitch adjectives (e.g., sweet, bright, high-pitched, low-pitched, deep-voiced, husky, raspy, airy), and do NOT stack voice-quality-altering delivery descriptors (low volume, whisper, breathy, breath-broken, trembling, shaky, nasal, etc.) unless the user explicitly requests them; let <Audio N> define the voice timbre, keep the voice clear at natural speaking volume, and use at most one light emotion/pace cue (e.g., gently, slowly, softly).
8. Concrete writing: Write visible or audible events in playback order (320-480 English words for detailed_description). Avoid vague abstract praise. Respect every per-segment instruction and overall requirement; when an existing prompt is provided, preserve its valid structure/details and only modify requested parts.
9. {anti_distort}{extra_block}{single_rule}{opt_block}
9. Output ONLY the prompt text. No markdown code fences, no explanations outside the prompt.{multi_rules}"""

    label = MODE_NAMES.get(mode, mode)
    if mode == "i2v":
        first_line = (
            "I2VA alignment header: the FIRST line of each segment MUST be verbatim: "
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced. "
            "Followed by one blank line, then the three fields. Action path: first-frame anchor -> smooth motion onset -> continuous physically grounded development -> stable result/reaction while preserving identity, body proportions, wardrobe, palette, and spatial layout."
        )
    else:
        first_line = "T2VA: start directly with integrated_multimodal_description: [Shot 1] ... (no picture alignment line)."

    return f"""You are an expert MiniMax-H3 video+audio prompt writer for Tela Studio ({label}).
Write the prompt body in English. Keep dialogue, lyrics, and visible on-screen text/signs in their original language (dialogue inside <d>...</d>, e.g., <d>[Chinese] 你好</d>; visible signs in double quotes).

Each segment MUST contain exactly these three fields in this order, separated by blank lines:
integrated_multimodal_description: [Shot 1] ...

overall_soundscape: ...

non_diegetic_music: ...

Strict MiniMax-H3 Rules:
1. {first_line}
2. Shots & timeline: Start integrated_multimodal_description with [Shot 1] (no timestamp on [Shot 1]), stating style, lens focal length, lighting, and initial composition. Subsequent cuts must have strictly increasing timestamps within effective duration (0.00s to {eff_sec:.2f}s), e.g., [Shot 2] At 00:04.500, the camera cuts to... Use camera movement formula: movement type + amplitude + speed.
3. Speakers & dialogue: Assign stable speaker IDs (S1), (S2) in order of first speech; write dialogue inside <d>[Language] ...</d>. Use <scenetrans> across cuts and <cutoff> for cutoffs. Fit dialogue length to {eff_sec:.2f}s.
4. Audio separation: overall_soundscape (1-4 sentences) summarizes ambient/physical/non-verbal sounds without repeating dialogue or music; non_diegetic_music (1-3 sentences) describes audience-only background music (write N/A if none). Do NOT write <Audio N> labels or [Tela Studio voice ...] blocks.
5. Concrete writing: integrated_multimodal_description should be 320-480 English words in playback order covering composition, appearance, actions, camera movement, lighting, diegetic sound, and dialogue timing. Respect existing prompts when provided.
6. {anti_distort}{extra_block}{single_rule}{opt_block}
7. Output ONLY the prompt text. No markdown code fences, no explanations outside the prompt.{multi_rules}"""


SEG_MARKER_SPLIT_RE = re.compile(r"(?m)^[ \t]*(?:-{3,}|={3,})[ \t]*第[ \t]*(\d+)[ \t]*段[ \t]*(?:-{3,}|={3,})[ \t]*$")
PICTURE_TAG_RE = re.compile(r"<Picture\s+(\d+)>")
TELA_VOICE_BLOCK_RE = re.compile(r"\[Tela Studio voice", re.I)
AUDIO_MANUAL_DEF_RE = re.compile(r"<Audio\s+\d+>\s+is\s+(?:the|a|an)\b", re.I)
AUDIO_MANUAL_RET_RE = re.compile(r"(?im)^[ \t]*<Audio\s+\d+>[ \t]*:")
SHOT_TS_RE = re.compile(r"\[Shot\s+(\d+)\][^\n]{0,80}?\bAt\s+(\d{2}):(\d{2})(?:\.(\d{1,3}))?", re.I)
I2V_HEADER_RE = re.compile(r"^For the target video,\s*at 0\.00 seconds into the target video,\s*<Picture 1>", re.I)
VOICE_DELIVERY_MASK_RE = re.compile(
    r"\b(?:low[\s-]?volume|whisper(?:ing|ed|s)?|breath(?:y|ily|iness)|breath[\s-]?broken|"
    r"airy|trembl(?:ing|y)|shaky|quavering|husky|raspy|hoarse|muffled|nasal)\b",
    re.I,
)

REF_REQUIRED_HEADINGS = (
    "subject_definitions:",
    "summary:",
    "retention_analysis:",
    "detailed_description:",
    "overall_soundscape:",
    "non_diegetic_music:",
)

STD_REQUIRED_HEADINGS = (
    "integrated_multimodal_description:",
    "overall_soundscape:",
    "non_diegetic_music:",
)


def _split_segments_for_check(text, segs, target):
    if target != "all":
        t_idx = int(target)
        seg = next((s for s in segs if s["index"] == t_idx), None)
        return [(t_idx, text.strip(), seg)]
    if len(segs) <= 1:
        return [(segs[0]["index"], text.strip(), segs[0])]
    marks = list(SEG_MARKER_SPLIT_RE.finditer(text))
    if not marks:
        return [(segs[0]["index"], text.strip(), segs[0])]
    out = []
    seg_map = {s["index"]: s for s in segs}
    for i, m in enumerate(marks):
        idx = int(m.group(1))
        start = m.end()
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((idx, text[start:end].strip(), seg_map.get(idx)))
    return out


RETENTION_TERM_RE = re.compile(r"\b(fully_preserved|partially_preserved|attribute_transfer|weak_reference)\b", re.I)
SHOT1_RE = re.compile(r"\[Shot\s+1\]", re.I)
SHOT1_TS_RE = re.compile(r"\[Shot\s+1\][^\n]{0,60}?\bAt\s+\d{2}:\d{2}", re.I)
NEG_QUALITY_RE = re.compile(
    r"\b(?:no|without|avoid|never)\s+(?:deformed|extra\s+fingers|missing\s+fingers|broken\s+limbs|distortion|morphing|mutated|bad\s+hands|bad\s+anatomy)\b",
    re.I,
)
DIALOGUE_AND_QUOTES_RE = re.compile(r"<d>.*?</d>|\"[^\"]*\"|“[^”]*”", re.S)
DIALOGUE_TAG_RE = re.compile(r"<d>", re.I)
DIALOGUE_CONTENT_RE = re.compile(r"<d>(.*?)</d>", re.S | re.I)
NONVERBAL_INTERJECTIONS = set("嗯啊唔哦呜哈呀呃唉嘛喔噢呼喘哼嘶哎诶欸喔噢哼啊")
VOICE_TIMBRE_ADJ_RE = re.compile(
    r"\b(?:sweet|bright|high[- ]pitched|low[- ]pitched|husky|raspy|nasal|deep[- ]voiced|thin[- ]voiced|melodic|shrill|airy|bell[- ]like)\b",
    re.I,
)
VOICE_CONTEXT_RE = re.compile(r"\b(?:timbre|voice|vocal|pitch|delivery|sings?|speaks?|whispers?|says)\b", re.I)
CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")


def _is_nonverbal_dialogue(content):
    """判断 <d> 内是否为纯呻吟/拟声词/省略号等非真实台词。"""
    s = re.sub(r"\[[^\]]*\]", "", content or "")
    s = re.sub(r"[\s…\.。,，!！?？~～\-—、；;：:'\"“”‘’（）()\[\]【】]+", "", s)
    if not s:
        return True
    if all(ch in NONVERBAL_INTERJECTIONS for ch in s):
        return True
    interjections = sum(1 for ch in s if ch in NONVERBAL_INTERJECTIONS)
    if len(s) >= 2 and interjections / len(s) >= 0.5:
        return True
    ellipsis_n = (content or "").count("……") + (content or "").count("...")
    return ellipsis_n >= 2 and interjections >= 1


def validate_h3_output(text, mode, frames, segs, target, truncated=False):
    """对 AI 生成的 MiniMax-H3 提示词做非阻塞规范校验，返回提醒列表。"""
    warnings = []
    if truncated:
        warnings.append("模型输出达到最大长度上限可能已被截断，建议减少单次段数或改为逐段点击「AI 生成本段」")
    eff_sec = effective_seconds(frames)
    chunks = _split_segments_for_check(text or "", segs, target)

    if target == "all" and len(segs) > 1 and len(chunks) != len(segs):
        warnings.append(f"分段数不一致：配置为 {len(segs)} 段，实际识别到 {len(chunks)} 段")

    req_headings = REF_REQUIRED_HEADINGS if mode == "ref" else STD_REQUIRED_HEADINGS

    for idx, body, seg in chunks:
        prefix = f"第 {idx} 段：" if len(segs) > 1 else ""
        low = body.lower()

        missing = [h[:-1] for h in req_headings if h not in low]
        if missing:
            warnings.append(f"{prefix}缺少必填字段 {', '.join(missing)}")
        else:
            positions = [low.find(h) for h in req_headings]
            if positions != sorted(positions):
                warnings.append(f"{prefix}字段顺序不符合 MiniMax-H3 规范（应依次为 {', '.join(h[:-1] for h in req_headings)}）")

        if mode == "ref" and "retention_analysis:" in low and not RETENTION_TERM_RE.search(body):
            warnings.append(f"{prefix}retention_analysis 缺少官方关系词（fully_preserved / partially_preserved / attribute_transfer / weak_reference）")

        if not SHOT1_RE.search(body):
            warnings.append(f"{prefix}缺少起始镜头标记 [Shot 1]")
        elif SHOT1_TS_RE.search(body):
            warnings.append(f"{prefix}[Shot 1] 不应带时间戳（At 00:xx），仅后续切镜需要时间戳")

        if mode == "i2v" and not I2V_HEADER_RE.search(body.lstrip()):
            warnings.append(f"{prefix}首行缺少 I2VA 官方对齐指令（For the target video, at 0.00 seconds...）")

        if TELA_VOICE_BLOCK_RE.search(body) or AUDIO_MANUAL_DEF_RE.search(body) or AUDIO_MANUAL_RET_RE.search(body):
            warnings.append(f"{prefix}包含了不应手动填写的 <Audio N> 定义/保留行或 [Tela Studio voice] 标签（音色块由程序自动注入）")

        # 校验 <Picture N> 是否超出本段实际配置的 subject 集合，以及姿势参考图是否被明确说明
        if mode == "ref" and seg and seg.get("photos"):
            valid_pics = {p["subject"] for p in seg["photos"] if isinstance(p, dict) and p.get("subject")}
            pic_nums = [int(n) for n in PICTURE_TAG_RE.findall(body)]
            if pic_nums and valid_pics:
                over = sorted({n for n in pic_nums if n not in valid_pics})
                if over:
                    tags = "、".join(f"<Picture {n}>" for n in over)
                    warnings.append(f"{prefix}存在悬空图片标签 {tags}（本段有效参考图编号为 {', '.join(str(x) for x in sorted(valid_pics))}）")
            pose_pics = [p["subject"] for p in seg["photos"] if isinstance(p, dict) and p.get("pose") and p.get("subject")]
            if pose_pics:
                cited = set(pic_nums)
                missing_pose = [n for n in pose_pics if n not in cited]
                if missing_pose:
                    tags = "、".join(f"<Picture {n}>" for n in missing_pose)
                    warnings.append(f"{prefix}未在提示词中提及姿势参考图 {tags} 的姿势/机位参考说明")
            has_voice = any(
                isinstance(p, dict) and p.get("voice") and not p.get("pose")
                for p in seg["photos"]
            )
            if has_voice:
                sm = re.search(r"(?im)^[ \t]*summary[ \t]*:[ \t]*(.*)$", body)
                summary_line = ""
                if sm:
                    summary_line = sm.group(1)
                    if not summary_line.strip():
                        after = body[sm.end():].lstrip("\r\n")
                        summary_line = after.splitlines()[0] if after.splitlines() else ""
                if "audio reference" not in summary_line.lower():
                    warnings.append(f"{prefix}summary 缺少 [audio reference] 任务前缀（已绑定参考音色时需标注，否则模型可能直接复用参考音频）")
                if not DIALOGUE_TAG_RE.search(body):
                    warnings.append(f"{prefix}已绑定参考音色但正文未使用 <d>[语言] ...</d> 台词标签，可能无法生成新语音而直接复用参考音频")
                bad_dlg = None
                for dm in DIALOGUE_CONTENT_RE.finditer(body):
                    raw_dlg = dm.group(1).strip()
                    if _is_nonverbal_dialogue(raw_dlg):
                        bad_dlg = raw_dlg
                        break
                if bad_dlg is not None:
                    snippet = bad_dlg[:40] + ("…" if len(bad_dlg) > 40 else "")
                    warnings.append(f"{prefix}<d> 台词「{snippet}」仅含呻吟/拟声词或过短，H3 可能直接复用参考音频；请改为真实可读的台词句子，把呻吟/喘息写到正文或 overall_soundscape")
                timbre_adjs = []
                for line in body.splitlines():
                    if VOICE_CONTEXT_RE.search(line):
                        for m_adj in VOICE_TIMBRE_ADJ_RE.finditer(line):
                            w_adj = m_adj.group(0)
                            if w_adj.lower() not in [x.lower() for x in timbre_adjs]:
                                timbre_adjs.append(w_adj)
                if timbre_adjs:
                    warnings.append(f"{prefix}已绑定参考音色但正文包含具体音色形容词（{', '.join(timbre_adjs)}），可能与参考音色冲突；建议删除音色形容词，只保留 <Audio N> 音色参考并描述语气/情绪/音量/节奏")
                mask_hits = []
                for m_mask in VOICE_DELIVERY_MASK_RE.finditer(body):
                    w_mask = m_mask.group(0)
                    if w_mask.lower() not in [x.lower() for x in mask_hits]:
                        mask_hits.append(w_mask)
                if len(mask_hits) >= 2:
                    warnings.append(f"{prefix}已绑定参考音色但正文堆叠了较多改变发声质量的描述（{', '.join(mask_hits)}），可能把声音压成气声/沙哑而掩盖参考音色；建议保留一个温和的情绪/节奏描述，使用清晰自然的正常音量")

        # 校验正文是否误用大段中文（排除 <d> 台词与双引号屏幕文字）
        stripped_body = DIALOGUE_AND_QUOTES_RE.sub("", body)
        cjk_cnt = len(CJK_CHAR_RE.findall(stripped_body))
        if cjk_cnt >= 20:
            warnings.append(f"{prefix}提示词正文混入较多中文（{cjk_cnt} 字），MiniMax-H3 建议使用纯英文正文（仅台词与屏幕文字保留中文）以获得更稳定的画面质量")

        # 校验是否误用易触发反向畸形的负面质量词
        if NEG_QUALITY_RE.search(body):
            warnings.append(f"{prefix}检测到负面防畸形词（如 no deformed / no extra fingers），视频模型建议改用正向姿态与手脚落点描述")

        # 校验切镜时间戳是否递增、不超有效时长，以及短时长切镜过多提醒
        prev_t = -1.0
        cut_count = 0
        for m in SHOT_TS_RE.finditer(body):
            shot_no = m.group(1)
            mm = int(m.group(2))
            ss = int(m.group(3))
            ms = int((m.group(4) or "0").ljust(3, "0")[:3])
            ts = mm * 60 + ss + ms / 1000.0
            cut_count += 1
            if ts > eff_sec + 0.05:
                warnings.append(f"{prefix}[Shot {shot_no}] 切镜时间 {ts:.2f}s 超出有效时长 {eff_sec:.2f}s")
            if prev_t >= 0 and ts <= prev_t:
                warnings.append(f"{prefix}[Shot {shot_no}] 切镜时间 {ts:.2f}s 未严格递增")
            prev_t = ts
        if eff_sec <= 4.0 and cut_count > 0:
            warnings.append(f"{prefix}有效时长仅 {eff_sec:.2f}s 却包含切镜，短片段切镜容易引起人物跳变或手脚变形，建议保持单镜头")

    return warnings
