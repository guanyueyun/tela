# -*- coding: utf-8 -*-
"""根据请求参数构造 tela render 命令行。"""
import json
from pathlib import Path

from .config import BASE, EXTEND_SPAN, JOB_DIR, MAX_FRAMES, OUT_DIR, TELA, WINDOW_FRAMES, WINDOW_OVERLAP, WINDOW_THRESHOLD
from .utils import as_text, atomic_write_text
from .voice_prep import REFMOD_COPIES
from .voice_refs import apply_voice_prompt, resolve_voice_bindings
from .window_beats import ensure_window_beats

INT8_REF_CKPT = BASE / "models" / "diffusion_models" / "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
INT8_SPILL_DIR = BASE / "cache" / "spill"


def build_cmd(req, job_id, prompt_text=None, out_file=None, extend_src=None, prompt_tag="", extend_span=None, frames_override=None, photos_override=None):
    mode = req.get("mode", "ref")
    try:
        frames = int(frames_override if frames_override is not None else req.get("frames", 73))
    except (TypeError, ValueError):
        frames = 73
    frames = max(5, min(MAX_FRAMES, frames))
    try:
        seed = int(req.get("seed", 1489))
    except (TypeError, ValueError):
        seed = 1489
    size = (req.get("size") or "0.92mp").strip()
    audio = req.get("audio", "generate")
    if photos_override:
        photos = [p for p in photos_override if p]
    else:
        photos = [p for p in (req.get("photos") or []) if p]
        if not photos and req.get("photo"):
            photos = [req["photo"]]
    photo = photos[0] if photos else ""
    prompt_file = JOB_DIR / f"{job_id}{prompt_tag}.txt"
    bindings = resolve_voice_bindings(photos, frames=frames) if audio != "none" and mode == "ref" else []
    base_prompt = as_text(req.get("prompt", "")) if prompt_text is None else as_text(prompt_text)
    if mode == "ref":
        from .ai_prompt import postprocess_render_prompt
        base_prompt = postprocess_render_prompt(base_prompt, photos)
    base_prompt = ensure_window_beats(base_prompt, frames)
    prompt_file.write_text(apply_voice_prompt(base_prompt, bindings, frames=frames), encoding="utf-8")
    if out_file is None:
        out_file = OUT_DIR / f"render_{job_id}.mp4"
    out_file = Path(out_file)
    out_name = out_file.name

    quant = ["--quant", "dit=w4a8", "--quant", "text=w4a8", "--quant", "vae-video-dec=int8"]
    common = quant + ["--cfg", "1.0", "--seed", str(seed), "--spark", "on", "--vram-budget", "8gb"]

    if mode == "ref":
        if not photos:
            raise ValueError("请先选择人物参考照片（可多选）")
        if len(photos) > 8:
            raise ValueError("最多支持 8 张人物参考照片")
        # 绑定参考音色时优先使用已下载的 INT8 Ref2VA 权重（音色克隆明显更准）；
        # 未下载 INT8 时自动回退 INT4。
        use_int8_voice = bool(bindings) and INT8_REF_CKPT.is_file()
        if use_int8_voice:
            common = (
                ["--quant", "dit=int8", "--quant", "text=w4a8", "--quant", "vae-video-dec=int8"]
                + ["--cfg", "1.0", "--seed", str(seed), "--spark", "on", "--vram-budget", "8gb",
                   "--ram-budget", "16gb", "--spill-dir", str(INT8_SPILL_DIR)]
            )
            cmd = [
                str(TELA), "render",
                "--checkpoint", INT8_REF_CKPT.name,
                "--lora", "pika_h3_flex_ref2va_v1_bf16.safetensors:1.0:fold",
                "--sampler", "lcm",
                "--knots", "1.0,0.972973,0.923077,0.8,0.571429,0.333333,0.0",
            ] + common
        else:
            cmd = [
                str(TELA), "render",
                "--checkpoint", "minimax-h3-ref2va-int4.safetensors",
                "--lora", "pika_h3_flex_ref2va_v1_bf16.safetensors:1.0:branch",
                "--sampler", "lcm",
                "--knots", "1.0,0.972973,0.923077,0.8,0.571429,0.333333,0.0",
            ] + common
        for p in photos:
            cmd += ["--ref", f"{p}:0.92mp"]
    else:
        cmd = [
            str(TELA), "render",
            "--checkpoint", "minimax-h3-fl2va-int4.safetensors",
            "--lora", "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors:1.0:branch",
            "--sampler", "euler", "--steps", "8", "--shift", "6/3",
        ] + common
        if mode == "i2v":
            if not extend_src:
                if not photo:
                    raise ValueError("请先选择首帧图片")
                cmd += ["--first-frame", photo]
        else:
            audio = req.get("audio", "generate")

    cmd += ["--audio", audio, "--size", size, "--frames", str(frames)]
    for binding in bindings:
        cmd += ["--ref", binding["path"]]
    seen_refmods = set()
    for binding in bindings:
        rm = binding.get("refmod")
        if rm and rm not in seen_refmods:
            seen_refmods.add(rm)
            cmd += ["--refmod", f"{rm}:1.0:{REFMOD_COPIES}"]
    if extend_src:
        cmd += ["--extend", f"{extend_src}:{EXTEND_SPAN if extend_span is None else extend_span}"]
    if frames > WINDOW_THRESHOLD:
        cmd += [
            "--window-frames", str(WINDOW_FRAMES),
            "--window-overlap", str(WINDOW_OVERLAP),
            "--window-blend", "warmup:4:5",
            "--window-rope", "local",
        ]
    cmd += ["--prompt", "@" + str(prompt_file), "-o", str(out_file)]
    return cmd, out_file, out_name


def build_shots_cmd(req, job_id, prompts, out_file, frames, photos_override=None, seamless_merge=True):
    """构造 tela --shots 故事板命令：多段提示词在同一个进程内按 continue 连续生成，段间零跳变。"""
    mode = req.get("mode", "ref")
    if mode not in ("ref", "t2v"):
        raise ValueError("当前模式不支持故事板连续生成")
    try:
        frames = int(frames)
    except (TypeError, ValueError):
        frames = 73
    frames = max(5, min(MAX_FRAMES, frames))
    try:
        seed = int(req.get("seed", 1489))
    except (TypeError, ValueError):
        seed = 1489
    size = (req.get("size") or "0.92mp").strip()
    audio = req.get("audio", "generate")
    if photos_override:
        photos = [p for p in photos_override if p]
    else:
        photos = [p for p in (req.get("photos") or []) if p]
        if not photos and req.get("photo"):
            photos = [req["photo"]]
    bindings = resolve_voice_bindings(photos, frames=frames) if audio != "none" and mode == "ref" else []

    shots = []
    for idx, raw_prompt in enumerate(prompts or []):
        text = as_text(raw_prompt)
        if mode == "ref":
            from .ai_prompt import postprocess_render_prompt
            text = postprocess_render_prompt(text, photos)
        text = ensure_window_beats(text, frames)
        text = apply_voice_prompt(text, bindings, frames=frames)
        item = {"prompt": text, "frames": frames}
        if idx > 0 and seamless_merge:
            item["continue"] = True
        shots.append(item)
    if not shots:
        raise ValueError("缺少可生成的分段提示词")
    story_file = JOB_DIR / f"{job_id}_shots.json"
    story_file.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(story_file, json.dumps(shots, ensure_ascii=False, indent=2) + "\n")

    out_file = Path(out_file)
    out_name = out_file.name
    quant = ["--quant", "dit=w4a8", "--quant", "text=w4a8", "--quant", "vae-video-dec=int8"]
    common = quant + ["--cfg", "1.0", "--seed", str(seed), "--spark", "on", "--vram-budget", "8gb"]

    if mode == "ref":
        if not photos:
            raise ValueError("请先选择人物参考照片（可多选）")
        if len(photos) > 8:
            raise ValueError("最多支持 8 张人物参考照片")
        use_int8_voice = bool(bindings) and INT8_REF_CKPT.is_file()
        if use_int8_voice:
            common = (
                ["--quant", "dit=int8", "--quant", "text=w4a8", "--quant", "vae-video-dec=int8"]
                + ["--cfg", "1.0", "--seed", str(seed), "--spark", "on", "--vram-budget", "8gb",
                   "--ram-budget", "16gb", "--spill-dir", str(INT8_SPILL_DIR)]
            )
            cmd = [
                str(TELA), "render",
                "--checkpoint", INT8_REF_CKPT.name,
                "--lora", "pika_h3_flex_ref2va_v1_bf16.safetensors:1.0:fold",
                "--sampler", "lcm",
                "--knots", "1.0,0.972973,0.923077,0.8,0.571429,0.333333,0.0",
            ] + common
        else:
            cmd = [
                str(TELA), "render",
                "--checkpoint", "minimax-h3-ref2va-int4.safetensors",
                "--lora", "pika_h3_flex_ref2va_v1_bf16.safetensors:1.0:branch",
                "--sampler", "lcm",
                "--knots", "1.0,0.972973,0.923077,0.8,0.571429,0.333333,0.0",
            ] + common
        for p in photos:
            cmd += ["--ref", f"{p}:0.92mp"]
    else:
        cmd = [
            str(TELA), "render",
            "--checkpoint", "minimax-h3-fl2va-int4.safetensors",
            "--lora", "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors:1.0:branch",
            "--sampler", "euler", "--steps", "8", "--shift", "6/3",
        ] + common

    cmd += ["--audio", audio, "--size", size]
    for binding in bindings:
        cmd += ["--ref", binding["path"]]
    seen_refmods = set()
    for binding in bindings:
        rm = binding.get("refmod")
        if rm and rm not in seen_refmods:
            seen_refmods.add(rm)
            cmd += ["--refmod", f"{rm}:1.0:{REFMOD_COPIES}"]
    if frames > WINDOW_THRESHOLD:
        cmd += [
            "--window-frames", str(WINDOW_FRAMES),
            "--window-overlap", str(WINDOW_OVERLAP),
            "--window-blend", "warmup:4:5",
            "--window-rope", "local",
        ]
    cmd += ["--shots", "@" + str(story_file), "-o", str(out_file)]
    return cmd, out_file, out_name
