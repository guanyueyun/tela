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


def _multi_segment_rules(count, frames, chain_continue, seamless_merge=False):
    if count <= 1:
        return ""
    if seamless_merge:
        cont_rule = (
            "- Seamless merge is ON: all segments are parts of ONE continuous take. Segment 2+ must continue directly "
            "from the previous segment's final frame state (same pose/position, camera framing, lighting, ambience, "
            "ongoing action phase and dialogue flow) with no reset, no cut at the boundary, and no repeated action or line."
        )
    elif chain_continue:
        cont_rule = (
            "- Segment 2+ must re-index shots from [Shot 1] and continue directly from the previous segment's ending state "
            "(pose, action, camera, lighting, mood, dialogue flow). Do not contradict earlier segments."
        )
    else:
        cont_rule = (
            "- Segments are generated independently (no video continuation), each starting from [Shot 1], "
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


def _seamless_merge_rules(count, frames):
    """分段视频合并（无缝衔接）规则：全片按一条连续长镜头拆分，段间零重叠、零重复、无跳变。"""
    if count <= 1:
        return ""
    return f"""

Seamless Segment Merge Mode (CRITICAL — the {count} segments will be rendered separately and merged back-to-back with ZERO overlap and ZERO gap; the merged result MUST look like ONE single continuous generation):
- Treat the entire video as ONE continuous, uninterrupted take split into {count} equal parts of {duration_text(frames)} at exact frame boundaries. The boundary between segments must be invisible: no cut, no reset, no jump, no duplicated frames, no repeated action, and no restart of dialogue or music at any boundary.
- Segment 1 establishes the scene and MUST end in the MIDDLE of an ongoing action/shot (never at a completed ending, never with a fade-out, black frame, freeze frame, "the end", or "final shot"), in a pose/position that segment 2 can continue directly.
- Every segment after segment 1 MUST open at the EXACT final state of the previous segment: same subject positions and pose, same limb placement, same camera position/angle/lens/framing, same lighting and color palette, same wardrobe/prop state, same background, same ambient sound and music bed, and the SAME phase of the ongoing action. Do NOT re-introduce the characters or setting, do NOT reset to a new pose, do NOT cut to a new angle at the start, and do NOT repeat the setup.
- Begin each segment's detailed_description (or integrated_multimodal_description) with the standard [Shot 1] marker followed immediately by one short sentence stating that it continues seamlessly from the previous moment and restating the exact current pose, positions, and camera state; then describe only the NEW progression that happens within this segment. End each segment with the exact state (pose, gaze, hand positions, camera framing) that the next segment will pick up.
- Keep one continuous camera language across boundaries: same focal length, same camera side/axis, same movement direction and speed; only subtle continuous motion across the boundary. If a motivated cut is necessary, place it in the middle of a segment, NEVER at a segment boundary.
- Dialogue continuity: NEVER repeat, restate, or re-say any line used in any earlier segment; every <d> line in the whole video must be unique. Never split a sentence across the boundary. Leave a short natural pause around the boundary, and let the conversation continue naturally from the previous segment's last line. Keep the same speaker, voice, and delivery tone across segments.
- Audio continuity: overall_soundscape and non_diegetic_music must continue the same bed across segments — do NOT restart a music intro, change instruments/tempo/key, or drop to silence at a boundary. The first sound of segment 2+ must naturally follow the last sound of the previous segment.
- Motion continuity: keep actions slow, continuous, and physically plausible across the boundary; avoid actions that complete exactly at the end of a segment or new actions that start abruptly at the beginning of the next.
- Never write boundary-breaking transition words such as "cut to", "scene changes", "later", "next day", "meanwhile", "fade out", "fade in", "the end", or "final shot" at or near a segment boundary.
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


def dialogue_targets(eff_sec):
    """返回该时长的台词数量与总字数目标 (min_lines, max_lines, min_chars, max_chars, tail_limit)。"""
    try:
        sec = float(eff_sec)
    except (TypeError, ValueError):
        sec = 3.04
    if sec <= 4.0:
        min_chars = max(8, int(round(sec * 2.8)))
        max_chars = max(min_chars + 4, int(round(sec * 4.2)))
        return 1, 2, min_chars, max_chars, max(1.0, sec - 1.5)
    if sec <= 8.0:
        min_chars = max(12, int(round(sec * 2.8)))
        max_chars = max(min_chars + 4, int(round(sec * 3.5)))
        min_lines = 2 if sec < 5.5 else 3
        return min_lines, min_lines + 1, min_chars, max_chars, max(2.5, sec - 2.0)
    min_lines = max(3, int(round(sec / 2.6)))
    min_chars = max(20, int(round(sec * 2.8)))
    max_chars = max(min_chars + 5, int(round(sec * 3.5)))
    return min_lines, min_lines + 1, min_chars, max_chars, max(4.0, sec - 2.0)


def dialogue_budget_rule(eff_sec):
    """按片段时长给出台词数量、长度、语速与停顿预算，避免 H3 循环重复短句或语速过快。"""
    try:
        sec = float(eff_sec)
    except (TypeError, ValueError):
        sec = 3.04
    min_lines, max_lines, min_chars, max_chars, tail_limit = dialogue_targets(sec)
    if sec <= 4.0:
        return (
            f"Dialogue budget ({sec:.2f}s): Write {min_lines}-{max_lines} DISTINCT line(s) (each about 6-9 Chinese characters; total about {min_chars}-{max_chars} Chinese characters), "
            "spoken once at a slow, relaxed pace. Leave quiet ambient time around the line(s). NEVER repeat the line(s)."
        )
    return (
        f"Dialogue budget ({sec:.2f}s): Write {min_lines}-{max_lines} DISTINCT lines (each about 6-9 Chinese characters; total about {min_chars}-{max_chars} Chinese characters), "
        f"distributed across the segment with explicit approximate timing between 00:01.0 and 00:{tail_limit:04.1f} (leave at least 2 seconds of quiet ambient tail after the last line) and natural pauses between lines; "
        "speak each line once at a slow, relaxed, unhurried pace. NEVER repeat, loop, echo, or re-say any line; "
        "if a stretch has no dialogue, describe quiet breathing, soft sighs, ambient sound, and physical action instead of repeating speech."
    )


def delivery_tone_rule(has_voice_ref=False):
    """语气/音量/语速与场景匹配规则，以及参考音色只取音色的边界。"""
    rule = (
        "Delivery, pace, volume & tone (CRITICAL for natural audio):\n"
        "- Match speaking volume, emotion, and pace to the scene. In quiet, private, or intimate indoor scenes, write a soft, quiet, close speaking voice at low-to-moderate indoor volume — never loud, projected, or shouting unless the scene explicitly requires it.\n"
        "- Always specify a slow, relaxed, unhurried speaking pace with natural pauses; never write fast, rushed, or rapid delivery unless the user explicitly asks for it.\n"
        "- Describe the emotional tone concretely (e.g., tender, affectionate, shy, hesitant, warm, playful, soothing, tired) and how it shifts across the segment; avoid flat generic 'speaks normally'.\n"
        "- Keep every <d> line short enough to be spoken comfortably at that pace; never cram a long sentence into a short pause.\n"
        "- Put non-verbal sounds (breathing, sighs, gasps, moans) outside <d> in detailed_description/overall_soundscape, and use them in the pauses instead of repeating dialogue.\n"
        "- Never write meta-commentary about prompt rules inside the prompt (e.g., 'without stacking vocal-quality descriptors', 'per the dialogue budget', 'per the H3 rules').\n"
        "- Do NOT stack voice-quality-altering descriptors (whisper, breathy, breath-broken, trembling, shaky, nasal, muffled, hoarse); volume/emotion/pace words such as soft, quiet, hushed, gentle, tender, slow, and unhurried ARE encouraged when they fit the scene."
    )
    if has_voice_ref:
        rule += (
            "\n- A bound <Audio N> voice reference defines ONLY the voice timbre. Do NOT copy its speaking rate, volume, emotion, or delivery from the reference; the speaking pace, volume, and tone MUST follow the scene description above. "
            "Do not invent timbre/pitch adjectives (sweet, bright, high-pitched, low-pitched, deep-voiced, husky, raspy, airy)."
        )
    return rule


def _two_person_rules():
    """双人场景防融合、前后朝向锚定、姿态参考方向与极端姿势简化规则。"""
    return (
        "Two-Person Anatomy, Orientation & Separation Rules (CRITICAL — apply whenever two or more subjects appear together; prevents merged bodies, deformed limbs, back/front flips, and misplaced hips/buttocks):\n"
        "- Separate bodies, clear silhouettes: Every <Subject N> is a separate human body with its own head, neck, torso, pelvis, two arms, two hands (five fingers each), two legs, and two feet. State that their bodies touch ONLY at the explicitly named contact points (e.g., his hands on her hips, her back against his chest); everywhere else a clear visible edge/contour separates their skin and limbs. NEVER write 'bodies connected/joined/merged/blended/fused', 'connection remains unbroken', 'overlapping bodies' without a boundary, 'pressed tightly together/flush/intertwined/tangled/locked together', or anything implying shared flesh/limbs. Where one body overlaps another, state that the nearer body cleanly occludes the farther body; no extra or shared limbs. Buttocks are ALWAYS the rear surface of the pelvis on the side opposite the abdomen; never describe them on the front of the body.\n"
        "- Reference photo bias: Character reference photos may show the subject from the front; use them ONLY for face, hair, skin, and body identity — NOT for camera angle or body orientation. Explicitly state that the camera angle and body orientation follow the pose reference and this description (e.g., 'the reference photo is front-facing, but in this shot the camera sees her back and buttocks; her chest is not visible').\n"
        "- Orientation anchors (front/back MUST be explicit): For EVERY subject, state (a) which side faces the camera (front/chest, back, left profile, or right profile), (b) where the face/head points, and (c) where the chest/breasts and buttocks/hips are relative to the camera and to the other person. Use 'faces the camera' ONLY when the face/front/chest actually points at the camera; for side views write 'her left/right profile faces the camera' or 'the camera sees her left/right side'; for rear views write 'her back and buttocks face the camera' and 'her chest faces away from the camera and is hidden'. NEVER combine 'faces the camera' with 'her back/buttocks face the camera' for the same subject. Example: 'The camera views <Subject 2> from behind: her bare back and buttocks face the camera; her chest is on the far side of her torso facing away from the camera and is completely hidden; her face is turned away/in profile.' Example: 'She sits with her back against his chest; the camera sees her back and the outer curve of her hip, NOT her front torso or chest; his hands wrap around her front and are mostly hidden behind her body from this angle.'\n"
        "- No front/back flips: If a subject is back-facing / back to camera / back to the other person, the camera sees their back and buttocks; their chest is on the far side of their torso facing away/downward and is not directly exposed to the camera (hands may reach around to hold or cup the chest from behind, with the chest kept occluded by the torso/arms from the camera). Never place their buttocks/hips on the front side of their body. If they face the camera, their chest/face face the camera and their back is hidden. Re-check every sentence for front/back consistency.\n"
        "- Pose reference direction: Read the pose reference viewing angle (front/high/low/side/diag) and body orientation carefully. In subject_definitions and retention_analysis, explicitly state what the camera sees in the pose reference (e.g., 'rear three-quarter view: her back and buttocks face the camera, chest hidden'). If the pose reference shows a rear or side view, keep that same orientation in detailed_description; NEVER flip a rear view into a front view. Translate the pose into clear anatomical language: who is in front/behind, which way each torso faces, where knees/elbows/feet point, and which parts are occluded.\n"
        "- Safe, stable approximations for extreme poses: If the pose reference shows extreme folding or contortion (knees pulled past shoulders, torso parallel to the floor, deep backbend, legs overhead, twisted spine), describe a stable anatomically natural approximation of the same idea: knees bent at a comfortable natural angle, moderate hip hinge/forward lean, natural spine curve, joints within normal range, both feet planted or both hands braced, limbs clearly separated. Never describe impossible joint angles or limbs passing through bodies.\n"
        "- Camera angle for two-person contact: Prefer a stable side or rear three-quarter medium/three-quarter shot that clearly shows both silhouettes and the front/back relationship; avoid top-down/overhead or straight-on front angles that hide orientation and cause body fusion. Frame cleanly: either full-body with both feet planted and countable inside frame, or crop cleanly at mid-thigh/waist — never force partial feet, extra legs, or cramped limbs into frame.\n"
        "- Explicit limb map: For EACH subject, state the position of BOTH arms/hands and BOTH legs/knees/feet (left vs right) and what each contacts. Prefer simple stable positions (hands resting on waist/hips/thighs/mattress, knees apart, feet planted or braced); avoid complex limb entanglements, arms crossing over bodies, legs wrapped around the other person, or limbs hidden behind/inside the other body. Keep fingers relaxed and countable.\n"
        "- Slow, bounded motion: Keep movements small, slow, and physically plausible; describe subtle weight shifts or gentle rocking that preserve the clear boundary between bodies; avoid rapid thrusting, deep penetration motions, twisting, limb entanglement, or bodies sliding/merging into each other.\n"
        "- End detailed_description with one concise 'Camera & anatomy anchor' sentence restating each subject's camera-facing side, where chest/buttocks are, who is in front/behind, and that their bodies remain separate with clear contours.\n"
        "- Anatomical reach & who-holds-whom: Every hand contact must be physically reachable from that subject's shoulder and consistent with their orientation. When someone reaches around from behind, the person BEHIND is the one whose arms wrap around to the front person's waist/ribs/chest, with hands mostly occluded — do not swap who is holding whom. For back-to-chest seated/lap poses, explicitly state: both subjects face the same direction away from the camera; she sits directly in front of him with her back against his chest; his chest faces her back; the camera views both from behind; neither turns toward the camera.\n"
        "- Pose labels/descriptions may describe an action across the other body (e.g., 'reaching over the back to the chest'); correctly identify whose hand reaches whose body and keep left/right/front/back consistent.\n"
        "- Hands & limbs: Specify each hand's exact contact point and orientation (e.g., 'his left hand rests on her outer hip, fingers pointing forward and fully visible; his right forearm wraps around her waist and is partly occluded by her back'). Do not place hands inside/through bodies or leave them unaccounted for; keep fingers relaxed and countable."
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


def build_h3_system_prompt(mode, frames, seg_count, target, chain_continue, style_preset="standard", optimize=False, seamless_merge=False):
    preset_key = normalize_style_preset(style_preset)
    preset_extra = STYLE_PRESETS[preset_key]["extra_rules"]
    single_target = target != "all"
    multi_rules = "" if single_target else _multi_segment_rules(seg_count, frames, chain_continue, seamless_merge=seamless_merge)
    if seamless_merge and seg_count > 1:
        multi_rules += _seamless_merge_rules(seg_count, frames)
    eff_sec = effective_seconds(frames)
    anti_distort = _anti_distortion_rules(eff_sec)
    two_person = _two_person_rules()
    dialogue_budget = dialogue_budget_rule(eff_sec)
    delivery_rule = delivery_tone_rule(True)
    delivery_rule_no_voice = delivery_tone_rule(False)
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
            "When a voice reference is bound, remove or neutralize concrete vocal timbre/pitch adjectives (sweet, bright, high-pitched, low-pitched, deep-voiced, husky, raspy, airy, etc.) let <Audio N> define ONLY the timbre, and explicitly state that speaking rate, volume, emotion, and delivery follow the scene description rather than the reference audio. "
            "Fix dialogue and delivery for the actual segment duration: if the existing prompt has too few lines or total spoken words for a long segment, repeats or nearly repeats the same line, or asks a single short line to fill a long duration, keep the original meaning but ADD enough new distinct short lines (natural requests, reactions, or affectionate phrases that fit the scene) until the line count and total length MEET the dialogue budget; distribute them with approximate timing and 2-3 second pauses so each line is spoken once and never looped; if the scene should be silent, state explicitly there is no spoken dialogue and fill the time with ambient sound/breathing. "
            "Always write scene-appropriate delivery: slow, relaxed, unhurried pace, soft/quiet indoor volume for intimate scenes (never loud or rushed), and concrete emotion/tone; avoid stacking voice-quality-altering descriptors (breathy, breath-broken, trembling, shaky, nasal, muffled, hoarse). "
            "For two-person prompts, repair anatomy and orientation: state explicit front/back anchors for every subject (which side faces the camera, where face/chest/buttocks/hips are, what is occluded), remove all fusion-prone wording ('bodies connected/joined/merged', 'connection unbroken', 'overlapping bodies' without a boundary), remove front/back contradictions (e.g., back-facing while describing face/chest as facing the camera), preserve the pose reference viewing direction (never flip a rear view to front), replace extreme contorted poses with stable natural approximations, and prefer a side or rear three-quarter camera angle with both silhouettes clearly separated. "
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
1. Picture & subject ordering: Follow each segment's resolved photo list in the user message strictly (1st photo = <Picture 1>, 2nd = <Picture 2>, etc.). Subject numbering MUST match photo order: the Nth character photo is <Picture N> and <Subject N>; NEVER renumber, reorder, or swap subjects based on gender, age, or story role. Never cite a <Picture N> beyond the segment's photo count (no dangling labels). If a segment lists no photos, use 1-2 generic <Subject N> labels with <Picture N>. When a photo is marked as voice-bound in the user message, that photo's <Subject N> (SN) is the ONLY speaker for its <Audio K> voice reference; other subjects must not cite that <Audio K>. Reference pictures are NOT exact first/last frame anchors in Ref2VA. In subject_definitions, anchor each character's exact face, hairstyle, body build/proportions, clothing boundaries (sleeves, hem, footwear), and held props.
2. Pose & camera-angle reference pictures (CRITICAL when a <Picture N> is marked as a pose reference in the user message):
   - Do NOT treat a pose-reference <Picture N> as an extra person/character identity, and NEVER copy its line-art, sketch, mannequin look, or blank white background.
   - In subject_definitions, explicitly add a brief pose-reference note for <Picture N> stating that it provides body posture, limb/contact arrangement, and camera angle only (not character appearance or art style).
   - In retention_analysis, include a dedicated line for <Picture N> using attribute_transfer (or weak_reference) explicitly stating that ONLY the body posture, spatial interaction, and camera framing/angle are transferred from <Picture N>, while realistic human faces, skin, hair, and photographic lighting come strictly from the character reference pictures.
   - In detailed_description, accurately depict the posture, limb placement, and camera angle shown in the pose reference in natural photorealistic terms. Preserve the pose reference's viewing direction exactly: a rear/rear-three-quarter pose stays a rear view (camera sees the back and buttocks; chest is hidden), a side pose stays a side profile (state left/right side), and a front pose stays front-facing; never flip the orientation. For extreme folding/contortion in the pose, use a stable natural approximation (comfortable knee bend, moderate forward lean, natural spine, joints within normal range).
3. Retention markers: retention_analysis MUST have one line per <Subject N> stating what is referenced and to what degree, using official relation terms: fully_preserved, partially_preserved, attribute_transfer, or weak_reference (include face, body proportions, and wardrobe preservation).
4. Shots & timeline: Start detailed_description directly with [Shot 1] (NO timestamp on [Shot 1]), establishing overall visual style, lens focal length, lighting, and initial composition. If cutting to another shot, use strictly increasing timestamps within the effective duration (0.00s to {eff_sec:.2f}s), e.g., [Shot 2] At 00:04.500, the camera cuts to... Only cut when introducing a new subject, space, state, viewpoint, or time; otherwise use smooth camera movement with formula: movement type + amplitude + speed (e.g., pushes in with small amplitude at slow speed).
5. Speakers & dialogue: Speaker IDs follow subject numbers (<Subject 1> -> (S1), <Subject 2> -> (S2), ...). Every spoken, whispered, or sung line MUST be written as: <Subject N> (SN) says, <d>[Chinese] ...</d> (exact words only inside <d>, with the language tag). Never write dialogue only in plain quotes, 「」, or paraphrased speech, and never omit <d> when a character speaks. Inside <d>, write REAL pronounceable spoken words/sentences only — NEVER put only moans, gasps, sighs, laughter, interjections, onomatopoeia, or ellipsis strings (e.g. 唔……嗯……啊……) inside <d>; describe non-verbal vocalizations in detailed_description/overall_soundscape outside <d>. When a speaker has a bound <Audio N> voice reference, that speaker MUST be the exact <Subject N> (SN) marked as voice-bound in the user message; include real spoken lines following the dialogue budget below so H3 synthesizes new speech instead of reusing the reference audio. Never move a bound voice to another subject or have a different subject speak the voice-bound lines. For off-screen voiceover, write "says in an off-screen voiceover" and note closed lips. Use <scenetrans> for dialogue spanning a cut and <cutoff> for mid-sentence cutoff. {dialogue_budget} Each <d> line must be UNIQUE wording (no duplicate or near-duplicate sentences), placed at explicit approximate times across the segment, and spoken exactly once; NEVER rely on repeating a short line to fill a long segment.
6. Audio separation: Do NOT write standalone <Audio N> definition lines (e.g. "<Audio 1> is the voice-timbre reference..."), audio-reference retention lines, or [Tela Studio voice ...] blocks (the application injects them automatically). Inline <Audio N> references inside summary and detailed_description ARE allowed and required when a voice reference is bound (e.g. "using <Audio 1> strictly as the voice-timbre reference without copying its speaking rate, volume, or emotion"). overall_soundscape (1-4 sentences) covers ambient, physical, and non-verbal human sounds ONLY (do not repeat dialogue or music). non_diegetic_music (1-3 sentences) covers audience-only background music (instrumentation, tempo, dynamics); write N/A if no music.
7. Summary task prefix: Start summary: with a bracketed task prefix. Use [reference generation] for reference-based generation; when any <Audio N> voice-timbre reference is bound, use [reference generation + audio reference]. Never use [audio reuse] unless the user explicitly asks to reuse/copy the original audio signal verbatim. When a voice reference is bound, also mention <Audio N> in summary and cite <Audio N> explicitly in the detailed_description sentence where the voice applies (e.g., "using <Audio 1> strictly as the voice-timbre reference without copying its speaking rate, volume, or emotion"), so the model binds the reference audio to the speaker. IMPORTANT: when a voice reference is bound, let <Audio N> define ONLY the voice timbre; do NOT invent or specify vocal timbre/pitch adjectives (e.g., sweet, bright, high-pitched, low-pitched, deep-voiced, husky, raspy, airy), and the speaking rate, volume, emotion, and delivery MUST follow the scene description — never copy the reference audio's delivery.
8. {delivery_rule}
9. Concrete writing: Write visible or audible events in playback order (320-480 English words for detailed_description). Avoid vague abstract praise. Respect every per-segment instruction and overall requirement; when an existing prompt is provided, preserve its valid structure/details and only modify requested parts.
10. {anti_distort}
11. {two_person}{extra_block}{single_rule}{opt_block}
12. Output ONLY the prompt text. No markdown code fences, no explanations outside the prompt.{multi_rules}"""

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
3. Speakers & dialogue: Assign stable speaker IDs (S1), (S2) in order of first speech; write dialogue inside <d>[Language] ...</d>. Use <scenetrans> across cuts and <cutoff> for cutoffs. {dialogue_budget} Each <d> line must be UNIQUE wording (no duplicate or near-duplicate sentences), placed at explicit approximate times across the segment, and spoken exactly once; NEVER rely on repeating a short line to fill a long segment.
4. {delivery_rule_no_voice}
5. Audio separation: overall_soundscape (1-4 sentences) summarizes ambient/physical/non-verbal sounds without repeating dialogue or music; non_diegetic_music (1-3 sentences) describes audience-only background music (write N/A if none). Do NOT write <Audio N> labels or [Tela Studio voice ...] blocks.
6. Concrete writing: integrated_multimodal_description should be 320-480 English words in playback order covering composition, appearance, actions, camera movement, lighting, diegetic sound, and dialogue timing. Respect existing prompts when provided.
7. {anti_distort}
8. {two_person}{extra_block}{single_rule}{opt_block}
9. Output ONLY the prompt text. No markdown code fences, no explanations outside the prompt.{multi_rules}"""


SEG_MARKER_SPLIT_RE = re.compile(r"(?m)^[ \t]*(?:-{3,}|={3,})[ \t]*第[ \t]*(\d+)[ \t]*段[ \t]*(?:-{3,}|={3,})[ \t]*$")
PICTURE_TAG_RE = re.compile(r"<Picture\s+(\d+)>")
TELA_VOICE_BLOCK_RE = re.compile(r"\[Tela Studio voice", re.I)
AUDIO_MANUAL_DEF_RE = re.compile(r"<Audio\s+\d+>\s+is\s+(?:the|a|an)\b", re.I)
AUDIO_MANUAL_RET_RE = re.compile(r"(?im)^[ \t]*<Audio\s+\d+>[ \t]*:")
SHOT_TS_RE = re.compile(r"\[Shot\s+(\d+)\][^\n]{0,80}?\bAt\s+(\d{2}):(\d{2})(?:\.(\d{1,3}))?", re.I)
I2V_HEADER_RE = re.compile(r"^For the target video,\s*at 0\.00 seconds into the target video,\s*<Picture 1>", re.I)
VOICE_DELIVERY_MASK_RE = re.compile(
    r"\b(?:whisper(?:ing|ed|s)?|breath(?:y|ily|iness)|breath[\s-]?broken|"
    r"airy|trembl(?:ing|y)|shaky|quavering|husky|raspy|hoarse|muffled|nasal)\b",
    re.I,
)
AUDIO_TAG_RE = re.compile(r"<Audio\s+\d+>", re.I)
FUSION_PHRASE_RE = re.compile(
    r"\b(?:bodies?\s+(?:remaining\s+|are\s+|stay\s+)?connected|"
    r"connection\s+(?:remains?|stays?)\s+unbroken|"
    r"bodies?\s+(?:joined|merged|fused|blended)\s+(?:together|as\s+one|into\s+one)|"
    r"merged\s+bodies?|fused\s+bodies?|shared\s+(?:limbs?|torsos?|flesh)|"
    r"bodies?\s+blend(?:ing|ed)?\s+together|overlapping\s+bodies|bodies\s+overlapping|"
    r"(?:pressed|pressing)\s+(?:tightly|flush|closely)\s+(?:together|against\s+each\s+other)|"
    r"bodies?\s+(?:pressed|pressing)\s+(?:tightly|flush|closely)|"
    r"bodies?\s+(?:intertwined|entwined|tangled|locked\s+together|molded\s+together|melted\s+together)|"
    r"limbs?\s+(?:intertwined|entwined|tangled)|"
    r"(?:joined|connected|fused)\s+at\s+the\s+(?:hips?|pelvis|waist|groin)|"
    r"melt(?:ing|ed)?\s+into\s+(?:each\s+other|one)|"
    r"bodies?\s+(?:sliding|merging|melting)\s+into\s+(?:each\s+other|one))\b",
    re.I,
)
LEG_LIMB_RE = re.compile(r"\b(?:legs?|knees?|thighs?|feet|foot|ankles?|calves)\b", re.I)
ARM_LIMB_RE = re.compile(r"\b(?:arms?|hands?|elbows?|wrists?|fingers?|palms?)\b", re.I)
ORIENTATION_ANCHOR_RE = re.compile(
    r"\b(?:faces?\s+(?:the\s+)?camera|facing\s+(?:the\s+)?camera|faces?\s+away\s+from\s+(?:the\s+)?camera|"
    r"facing\s+away\s+from\s+(?:the\s+)?camera|back\s+(?:faces?|is\s+to|to|toward(?:s)?)\s+(?:the\s+)?(?:camera|viewer|him|her|man|woman)|"
    r"back[- ]facing|back\s+to\s+(?:the\s+)?(?:camera|viewer|him|her|man|woman)|"
    r"seen\s+from\s+(?:behind|the\s+back|the\s+rear)|from\s+behind|rear\s+(?:view|three[- ]quarter)|"
    r"chest\s+(?:faces?|toward(?:s)?|is\s+facing)\s+(?:away|the\s+camera|him|her|up|down)|"
    r"(?:left|right)\s+profile|side\s+profile|profile\s+view|three[- ]quarter\s+rear)\b",
    re.I,
)
EXTREME_POSE_RE = re.compile(
    r"\b(?:knees?\s+(?:pulled|drawn)\s+(?:up\s+)?(?:toward|to|past)\s+(?:her|his|the)\s+shoulders?|"
    r"knees?\s+(?:behind|over)\s+(?:her|his|the)\s+shoulders?|"
    r"torso\s+(?:is\s+)?(?:nearly\s+)?parallel\s+to\s+the\s+(?:floor|bed|mattress|ground)|"
    r"folded\s+(?:deeply|in\s+half)|deep\s+backbend|"
    r"legs?\s+(?:over|behind|above)\s+(?:the|her|his)\s+head|spine\s+twisted)\b",
    re.I,
)
BACK_VIEW_RE = re.compile(
    r"\b(?:back\s+(?:facing|to|toward(?:s)?)\s+(?:the\s+camera|him|her|the\s+man|the\s+woman)|"
    r"back[- ]facing|seen\s+from\s+behind|from\s+behind|rear\s+view|rear\s+three[- ]quarter)\b",
    re.I,
)
FRONT_VISIBLE_RE = re.compile(
    r"\b(?:chests?|breasts?)\s+(?:is|are|remain|stay)?\s*(?:fully\s+|clearly\s+)?"
    r"(?:visible|shown|exposed|facing\s+(?:the\s+camera|him|her)|toward(?:s)?\s+the\s+camera)\b",
    re.I,
)
HIDDEN_RE = re.compile(
    r"\b(?:hidden|occluded|not\s+visible|out\s+of\s+view|behind\s+(?:her|his|the)\s+(?:body|back|torso)|"
    r"away\s+from\s+the\s+camera|obscured)\b",
    re.I,
)
FACES_CAMERA_RE = re.compile(
    r"(?:<Subject\s+\d+>|\b(?:he|she|they|the\s+man|the\s+woman|the\s+person))\s+faces?\s+the\s+camera\b",
    re.I,
)
BACK_TO_CAMERA_RE = re.compile(
    r"\b(?:back|buttocks|rear)\b[^.;]{0,70}\b(?:face|faces|facing|toward(?:s)?|oriented\s+toward(?:s)?)\s+the\s+camera\b",
    re.I,
)
DELIVERY_CUE_RE = re.compile(
    r"\b(?:slow(?:ly)?|unhurried|gentl\w*|soft(?:ly|[- ]spoken)?|quiet(?:ly)?|tender\w*|calm\w*|"
    r"whisper\w*|pause\w*|breath\w*|warm\w*|shy|hesitat\w*|affectionate|soothing|low[- ]volume|hushed)\b",
    re.I,
)
SEAMLESS_BOUNDARY_BAD_RE = re.compile(
    r"\b(?:fade\s+out|fade\s+to\s+black|cut\s+to\s+black|the\s+end|final\s+shot|"
    r"scene\s+changes?|next\s+day|meanwhile|fade\s+in|cut\s+to\s+a\s+new\s+scene)\b",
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


def _normalize_dialogue_key(content):
    """台词去重比较用：去掉语言标签、标点与空白。"""
    s = re.sub(r"\[[^\]]*\]", "", content or "")
    s = re.sub(r"[\s…\.。,，!！?？~～\-—、；;：:'\"“”‘’（）()\[\]【】]+", "", s)
    return s.lower()


def _dialogue_units(content):
    """估算台词口播量：中文按字数，英文按约 2 单位/词。"""
    s = re.sub(r"\[[^\]]*\]", "", content or "")
    cjk = len(CJK_CHAR_RE.findall(s))
    words = len(re.findall(r"[A-Za-z][A-Za-z'\-]*", s))
    return cjk + words * 2


def validate_h3_output(text, mode, frames, segs, target, truncated=False, seamless_merge=False):
    """对 AI 生成的 MiniMax-H3 提示词做非阻塞规范校验，返回提醒列表。"""
    warnings = []
    if truncated:
        warnings.append("模型输出达到最大长度上限可能已被截断，建议减少单次段数或改为逐段点击「AI 生成本段」")
    eff_sec = effective_seconds(frames)
    chunks = _split_segments_for_check(text or "", segs, target)

    if target == "all" and len(segs) > 1 and len(chunks) != len(segs):
        warnings.append(f"分段数不一致：配置为 {len(segs)} 段，实际识别到 {len(chunks)} 段")

    if target == "all" and len(segs) > 1:
        seen_lines = {}
        cross_dups = []
        for idx, body, _seg in chunks:
            for dm in DIALOGUE_CONTENT_RE.finditer(body or ""):
                key = _normalize_dialogue_key(dm.group(1))
                if not key:
                    continue
                first_idx = seen_lines.get(key)
                if first_idx is None:
                    seen_lines[key] = idx
                elif first_idx != idx:
                    text_d = dm.group(1).strip()
                    pair = (first_idx, idx, text_d)
                    if pair not in cross_dups:
                        cross_dups.append(pair)
        if cross_dups:
            sample = "、".join(f"「{t[:20]}」（第 {a} 段与第 {b} 段）" for a, b, t in cross_dups[:3])
            warnings.append(
                f"跨段重复台词：{sample}；合并后像重复念同一句，请确保全片每句台词只出现一次"
            )

    req_headings = REF_REQUIRED_HEADINGS if mode == "ref" else STD_REQUIRED_HEADINGS

    for idx, body, seg in chunks:
        prefix = f"第 {idx} 段：" if len(segs) > 1 else ""
        low = body.lower()

        if seamless_merge and len(segs) > 1:
            bad_hits = []
            clean_body = DIALOGUE_AND_QUOTES_RE.sub(" ", body or "")
            for m_bad in SEAMLESS_BOUNDARY_BAD_RE.finditer(clean_body):
                w = " ".join(m_bad.group(0).split())
                if w.lower() not in [x.lower() for x in bad_hits]:
                    bad_hits.append(w)
            if bad_hits:
                warnings.append(
                    f"{prefix}出现可能造成分段断点的结束/转场表述（{', '.join(bad_hits[:3])}）；"
                    "分段视频合并开启时应停在动作进行中，避免淡出、黑场、切场或「the end」等收尾"
                )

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

        # 校验台词是否重复、数量/长度是否匹配时长，以及语气/语速/音量描述是否完整
        dlg_raw = [dm.group(1).strip() for dm in DIALOGUE_CONTENT_RE.finditer(body)]
        dlg_keys = []
        dup_dlg = []
        for raw_dlg in dlg_raw:
            key = _normalize_dialogue_key(raw_dlg)
            if not key:
                continue
            if key in dlg_keys:
                if raw_dlg not in dup_dlg:
                    dup_dlg.append(raw_dlg)
            else:
                dlg_keys.append(key)
        if dup_dlg:
            sample = "、".join(f"「{d[:24]}」" for d in dup_dlg[:3])
            warnings.append(f"{prefix}存在重复台词 {sample}；H3 容易循环重复同一句，请改为不同台词或只保留一句")
        dlg_units = sum(_dialogue_units(raw_dlg) for raw_dlg in dlg_raw)
        t_min_lines, t_max_lines, t_min_chars, t_max_chars, _t_tail = dialogue_targets(eff_sec)
        if eff_sec >= 4.0 and dlg_raw:
            if len(dlg_keys) < t_min_lines:
                warnings.append(
                    f"{prefix}时长约 {eff_sec:.1f}s 只有 {len(dlg_keys)} 句不同台词，H3 容易重复同一句填充时长；"
                    f"建议安排 {t_min_lines}-{t_max_lines} 句不同短句并留出停顿，或明确安静留白"
                )
            elif dlg_units < t_min_chars:
                warnings.append(
                    f"{prefix}台词内容偏少（约 {dlg_units:.0f} 字/词单位，时长 {eff_sec:.1f}s），H3 可能重复同一句填充时长；"
                    f"建议增加不同短句（总字数约 {t_min_chars}-{t_max_chars} 字）并留出停顿，或明确安静留白"
                )
        if dlg_units > t_max_chars + 2:
            warnings.append(
                f"{prefix}台词偏多（约 {dlg_units:.0f} 字/词单位，时长 {eff_sec:.1f}s），可能导致语速过快；"
                f"建议精简到约 {t_min_chars}-{t_max_chars} 字/词单位"
            )
        if eff_sec >= 4.0 and not DELIVERY_CUE_RE.search(body):
            warnings.append(f"{prefix}未明确描述语速/音量/语气（如 slow、soft、quiet、gentle、tender）；建议写明符合场景的慢速、轻柔音量与情绪，避免语速过快或音量过高")
        bad_fmt = None
        for m_d in DIALOGUE_CONTENT_RE.finditer(body):
            look = body[max(0, m_d.start() - 280):m_d.start() + 3]
            if not re.search(r"<Subject\s+\d+>\s*\(S\d+\)\s+says\b[^\n]{0,320}<d>", look, re.I):
                bad_fmt = m_d.group(1).strip()[:20]
                break
        if bad_fmt is not None:
            warnings.append(
                f"{prefix}台词「{bad_fmt}」格式不规范：每条台词必须严格写成 "
                "<Subject N> (SN) says, ... <d>[语言] 台词</d>（says 紧跟说话人编号），不要用 She says / saying 等变体"
            )
        if eff_sec >= 5.0:
            for m_d in DIALOGUE_CONTENT_RE.finditer(body):
                before = body[max(0, m_d.start() - 360):m_d.start()]
                ts_matches = list(re.finditer(r"(?:At|around|approximately)\s+(?:about\s+)?(\d{2}):(\d{2}(?:\.\d+)?)", before, re.I))
                if not ts_matches:
                    continue
                ts_m = ts_matches[-1]
                ts = int(ts_m.group(1)) * 60 + float(ts_m.group(2))
                est = _dialogue_units(m_d.group(1)) / 4.4 + 0.2
                if ts + est > eff_sec - 0.2:
                    warnings.append(
                        f"{prefix}台词「{m_d.group(1).strip()[:16]}」从 {ts:.1f}s 开始预计到 {ts + est:.1f}s，"
                        f"超出片段结束（{eff_sec:.1f}s），可能被截断或语速加快；请提前时间点或精简台词"
                    )
                    break

        subjects = sorted({int(n) for n in re.findall(r"<Subject\s+(\d+)>", body, re.I)})
        char_photo_cnt = 0
        if seg:
            char_photo_cnt = len([p for p in (seg.get("photos") or []) if isinstance(p, dict) and not p.get("pose")])
        if len(subjects) >= 2 or char_photo_cnt >= 2:
            fusion_hits = []
            for m_f in FUSION_PHRASE_RE.finditer(body):
                pre_ctx = body[max(0, m_f.start() - 24):m_f.start()]
                if re.search(r"\b(?:no|without|never|not|free\s+of|zero)\s*$", pre_ctx, re.I):
                    continue
                w = " ".join(m_f.group(0).split())
                if w.lower() not in [x.lower() for x in fusion_hits]:
                    fusion_hits.append(w)
            if fusion_hits:
                warnings.append(
                    f"{prefix}检测到易导致双人身体融合的表述（{', '.join(fusion_hits[:3])}）；"
                    "请改为明确的身体分离/接触边界描述（两具身体独立，仅在指定接触点接触，轮廓清晰，无共享肢体）"
                )
            anchor_count = len(ORIENTATION_ANCHOR_RE.findall(body))
            if anchor_count == 0:
                warnings.append(
                    f"{prefix}双人提示词缺少明确的前后朝向锚点（谁面向/背对镜头、脸部/胸部/臀部相对镜头的位置与遮挡关系）；"
                    "请为每个 Subject 写明朝向，避免后背渲染成前胸、臀部跑到前面"
                )
            elif anchor_count < 2:
                warnings.append(
                    f"{prefix}双人提示词对两个 Subject 的朝向锚点不完整（仅 {anchor_count} 处）；"
                    "请分别写明每个 Subject 面向/背对镜头的方向、脸部/胸部/臀部位置与遮挡关系"
                )
            if not LEG_LIMB_RE.search(body):
                warnings.append(
                    f"{prefix}双人提示词未明确双腿/膝盖/脚的位置与支撑点，容易肢体变形或出现多余肢体；"
                    "请为每个 Subject 写明左右腿、膝盖、脚的位置及接触面（如膝盖分开跪在床面、双脚踩稳地面）"
                )
            if not ARM_LIMB_RE.search(body):
                warnings.append(
                    f"{prefix}双人提示词未明确双臂/双手的位置与接触点，容易手臂变形或身体融合；"
                    "请为每个 Subject 写明左右手各自放在哪里、手指朝向与是否可见"
                )
            for sent in re.split(r"(?<=[.!?。！？])\s+", body):
                if FACES_CAMERA_RE.search(sent) and BACK_TO_CAMERA_RE.search(sent):
                    warnings.append(
                        f"{prefix}双人朝向表述冲突（同一句同时写 faces the camera 与 back/buttocks face the camera）；"
                        "侧面请写 left/right profile faces the camera，背面请写 back/buttocks face the camera 且 chest faces away from the camera"
                    )
                    break
            has_back_view = bool(BACK_VIEW_RE.search(body))
            if has_back_view:
                for sent in re.split(r"(?<=[.!?。！？])\s+", body):
                    if FRONT_VISIBLE_RE.search(sent) and not HIDDEN_RE.search(sent):
                        warnings.append(
                            f"{prefix}双人前后朝向描述矛盾（已写背对镜头/对方，但仍描述胸部面向镜头或可见）；"
                            "背对时镜头应看到后背/臀部，胸部位于身体另一侧并被身体遮挡，请统一朝向"
                        )
                        break
            ext_hits = []
            for m_e in EXTREME_POSE_RE.finditer(body):
                w = " ".join(m_e.group(0).split())
                if w.lower() not in [x.lower() for x in ext_hits]:
                    ext_hits.append(w)
            if ext_hits:
                warnings.append(
                    f"{prefix}姿势描述过于极端（{', '.join(ext_hits[:2])}），容易导致肢体变形/身体融合；"
                    "建议改为稳定自然的近似姿势（膝盖自然弯曲、躯干适度前倾、关节在正常范围）"
                )

        if mode == "ref" and not (seg and seg.get("photos")) and AUDIO_TAG_RE.search(body):
            warnings.append(f"{prefix}提示词引用了 <Audio N> 但本段未绑定参考音色，渲染时不会有音频参考；请绑定音色或重新生成/优化提示词")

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
            if not has_voice and AUDIO_TAG_RE.search(body):
                warnings.append(f"{prefix}提示词引用了 <Audio N> 但本段未绑定参考音色，渲染时不会有音频参考；请绑定音色或重新生成/优化提示词")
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
                voice_subjects = sorted({
                    int(p["subject"]) for p in seg["photos"]
                    if isinstance(p, dict) and p.get("voice") and not p.get("pose") and p.get("subject")
                })
                speaker_subjects = [
                    int(m_spk.group(1))
                    for m_spk in re.finditer(r"<Subject\s+(\d+)>\s*\(S\d+\)[^\n]{0,320}?<d>", body, re.I)
                ]
                if voice_subjects and speaker_subjects:
                    missing_speakers = [n for n in voice_subjects if n not in speaker_subjects]
                    if missing_speakers:
                        tags = "、".join(f"<Subject {n}> (S{n})" for n in missing_speakers)
                        warnings.append(
                            f"{prefix}已绑定音色的 {tags} 未作为台词说话人（当前说话人为 "
                            f"{', '.join(f'<Subject {n}>' for n in sorted(set(speaker_subjects)))}），音色可能绑定到错误人物；"
                            "请按参考图顺序修正编号，让绑定音色的 <Subject N> (SN) 说话并引用 <Audio K>"
                        )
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
                for sent in re.split(r"(?<=[.!?。！？])\s+", body):
                    if not VOICE_CONTEXT_RE.search(sent):
                        continue
                    if re.search(r"\b(?:mattress|sheets|linen|bed frame|pressure sounds|ambient|rustl\w*|creak\w*|fabric)\b", sent, re.I):
                        continue
                    for m_mask in VOICE_DELIVERY_MASK_RE.finditer(sent):
                        w_mask = m_mask.group(0)
                        if w_mask.lower() not in [x.lower() for x in mask_hits]:
                            mask_hits.append(w_mask)
                if len(mask_hits) >= 2:
                    warnings.append(f"{prefix}已绑定参考音色但正文堆叠了较多改变发声质量的描述（{', '.join(mask_hits)}），可能把声音压成气声/沙哑而掩盖参考音色；建议保留柔和音量/情绪/节奏描述（如 soft、quiet、gentle、slow）")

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
