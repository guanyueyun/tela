# -*- coding: utf-8 -*-
"""历史记录提示词的读取、编辑与“继续生成 / 再生成”请求构造。"""
import json
import os
import random
import re
import urllib.parse
from pathlib import Path

from . import state
from .config import EXTEND_SPAN, JOB_DIR, MAX_CHAIN, MAX_FRAMES, OUT_DIR, POSELIB_DIR, SEG_DIR, UPLOAD_DIR
from .utils import as_text, atomic_write_text, is_within_dir
from .titles import load_titles, set_single_title
from .media import video_frame_count
from .history import chain_generated_indices
from .voice_refs import resolve_voice_ref, strip_voice_prompt


def _infer_mode_from_prompts(prompts):
    for t in (prompts or []):
        s = as_text(t)
        if "<Picture " in s or "<Subject " in s or "subject_definitions:" in s:
            return "ref"
    return ""


def _resolve_existing_photo_list(raw_list):
    valid, missing = [], []
    seen = set()
    up_root = UPLOAD_DIR.resolve()
    out_root = OUT_DIR.resolve()
    pose_root = POSELIB_DIR.resolve() if POSELIB_DIR.exists() else None
    for raw in (raw_list or []):
        s = as_text(raw).strip()
        if not s:
            continue
        found = None
        try:
            p = Path(s)
            if p.is_absolute() and p.is_file():
                rp = p.resolve()
                allowed = (
                    str(rp).startswith(str(up_root) + os.sep)
                    or str(rp).startswith(str(out_root) + os.sep)
                    or (pose_root is not None and str(rp).startswith(str(pose_root) + os.sep))
                )
                if allowed:
                    found = str(rp)
        except Exception:
            pass
        if not found:
            bn = os.path.basename(s)
            if bn and bn not in (".", ".."):
                cand = (UPLOAD_DIR / bn).resolve()
                if str(cand).startswith(str(up_root) + os.sep) and cand.is_file():
                    found = str(cand)
        if found:
            if found not in seen:
                seen.add(found)
                valid.append(found)
        else:
            bn = os.path.basename(s) or s
            if bn not in missing:
                missing.append(bn)
    return valid, missing


def get_history_prompt(kind, key):
    kind = "chain" if kind == "chain" else "single"
    raw_key = os.path.basename(as_text(key).strip())
    if not raw_key or raw_key in (".", ".."):
        return None
    if kind == "chain":
        job_id = raw_key
    else:
        m = re.match(r"^render_(.+)\.mp4$", raw_key, flags=re.IGNORECASE)
        job_id = m.group(1) if m else Path(raw_key).stem

    meta = {}
    meta_file = JOB_DIR / f"{job_id}.meta.json"
    if meta_file.is_file():
        try:
            d = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                meta = d
        except Exception:
            pass

    manifest = {}
    generated_indices = set()
    if kind == "chain":
        seg_dir = SEG_DIR / job_id
        mf = seg_dir / "manifest.json"
        if mf.is_file():
            try:
                d = json.loads(mf.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    manifest = d
            except Exception:
                pass
        generated_indices = chain_generated_indices(job_id, manifest)

    with state.CURRENT_LOCK:
        is_running = bool(state.CURRENT and state.CURRENT.status in ("starting", "running") and state.CURRENT.id == job_id)
        is_queued = any(q.id == job_id for q in state.QUEUE)

    titles = load_titles()
    if kind == "single":
        title = as_text(titles[raw_key] if raw_key in titles else meta.get("title") or "").strip()
    else:
        title = as_text(manifest.get("title") or meta.get("title") or "").strip()
    mode = as_text(meta.get("mode") or "").strip()
    frames = manifest.get("frames") or meta.get("frames")
    if not frames and kind == "single" and (OUT_DIR / raw_key).is_file():
        fc = video_frame_count(OUT_DIR / raw_key)
        if fc > 0:
            frames = fc
    size = as_text(meta.get("size") or "").strip()
    seed = meta.get("seed")
    audio = as_text(meta.get("audio") or "").strip()
    audio_refs = []
    for item in (meta.get("audio_refs") if isinstance(meta.get("audio_refs"), list) else []):
        if not isinstance(item, dict):
            continue
        raw_path = as_text(item.get("path") or "").strip()
        name = as_text(item.get("name") or "").strip() or os.path.basename(raw_path)
        voice = resolve_voice_ref(raw_path)
        audio_refs.append({
            "photo": as_text(item.get("photo") or "").strip(),
            "path": str(voice) if voice else "",
            "url": ("/voice-refs/" + urllib.parse.quote(voice.name)) if voice else "",
            "name": name,
        })
    merge = manifest.get("merge") if "merge" in manifest else meta.get("merge")
    chain_continue = manifest.get("chain_continue") if "chain_continue" in manifest else meta.get("chain_continue")
    global_photos = [as_text(x).strip() for x in (meta.get("photos") or []) if as_text(x).strip()]
    meta_seg_photos = meta.get("segment_photos") if isinstance(meta.get("segment_photos"), list) else []

    segments = []
    if kind == "chain":
        by_idx = {}
        # 1) 先加载已写入的分段提示词文件（兼容全部旧记录）
        for fp in sorted(JOB_DIR.glob(f"{job_id}_seg*.txt")):
            mm = re.match(re.escape(job_id) + r"_seg(\d+)\.txt$", fp.name)
            if not mm:
                continue
            idx = int(mm.group(1))
            try:
                txt = strip_voice_prompt(fp.read_text(encoding="utf-8"))
            except Exception:
                txt = ""
            by_idx[idx] = txt
        # 2) 再补全 .meta.json 中计划但尚未执行到的分段提示词
        meta_prompts = meta.get("segment_prompts") if isinstance(meta.get("segment_prompts"), list) else []
        for i, txt in enumerate(meta_prompts, 1):
            t = as_text(txt).strip()
            if i not in by_idx and t:
                by_idx[i] = t
        if not by_idx and meta.get("prompt"):
            by_idx[1] = as_text(meta.get("prompt")).strip()

        max_gen = max(generated_indices) if generated_indices else 0
        try:
            mf_planned = int(manifest.get("seg_total") or 0)
        except (TypeError, ValueError):
            mf_planned = 0
        try:
            meta_planned = int(meta.get("chain") or 0)
        except (TypeError, ValueError):
            meta_planned = 0
        max_prompt_idx = max(by_idx.keys()) if by_idx else 0
        seg_planned = max(max_gen, mf_planned, meta_planned, max_prompt_idx, 1)
        seg_planned = min(MAX_CHAIN, seg_planned)
        for idx in range(1, seg_planned + 1):
            sp = meta_seg_photos[idx - 1] if (idx - 1 < len(meta_seg_photos) and isinstance(meta_seg_photos[idx - 1], list)) else []
            segments.append({
                "index": idx,
                "prompt": by_idx.get(idx, ""),
                "photos": [as_text(x).strip() for x in sp if as_text(x).strip()],
                "generated": idx in generated_indices,
            })
        raw_status = str(manifest.get("status") or "")
        if is_running:
            status = "running"
        elif is_queued:
            status = "queued"
        elif raw_status == "running":
            status = "interrupted"
        else:
            status = raw_status or "done"
        seg_done = len(generated_indices)
        has_final = bool(manifest.get("final") and (OUT_DIR / str(manifest.get("final"))).is_file())
        can_resume = (not is_running) and (not is_queued) and (
            seg_done < seg_planned or (bool(True if merge is None else merge) and not has_final and seg_done >= 2 and status != "done")
        )
    else:
        txt = ""
        pf = JOB_DIR / f"{job_id}.txt"
        if pf.is_file():
            try:
                txt = strip_voice_prompt(pf.read_text(encoding="utf-8"))
            except Exception:
                txt = ""
        if not txt and meta.get("prompt"):
            txt = strip_voice_prompt(as_text(meta.get("prompt")))
        if not txt:
            pf1 = JOB_DIR / f"{job_id}_seg01.txt"
            if pf1.is_file():
                try:
                    txt = strip_voice_prompt(pf1.read_text(encoding="utf-8"))
                except Exception:
                    txt = ""
        if txt:
            segments.append({
                "index": 1,
                "prompt": txt,
                "photos": list(global_photos),
                "generated": True,
            })
        status = "done"
        seg_done = 1
        max_gen = 1
        seg_planned = 1
        can_resume = False

    has_prompt = any(bool(s["prompt"]) for s in segments)
    inferred_mode = mode if mode in ("ref", "i2v", "t2v") else _infer_mode_from_prompts([s["prompt"] for s in segments])

    valid_global, missing_global = _resolve_existing_photo_list(global_photos)
    valid_seg_any = False
    missing_photos = list(missing_global)
    for s in segments:
        vp, mp = _resolve_existing_photo_list(s.get("photos") or [])
        if vp:
            valid_seg_any = True
        for x in mp:
            if x not in missing_photos:
                missing_photos.append(x)
    has_saved_photos = bool(valid_global or valid_seg_any)

    # 构造与「导入提示词」完全兼容的 JSON 和 TXT 导出内容（忽略末尾未填写的空白占位段）
    export_obj = {}
    if title:
        export_obj["name"] = title
        export_obj["title"] = title
    else:
        export_obj["name"] = job_id
    eff_mode = mode if mode in ("ref", "i2v", "t2v") else inferred_mode
    if eff_mode in ("ref", "i2v", "t2v"):
        export_obj["mode"] = eff_mode
    if frames:
        export_obj["frames"] = frames

    last_non_empty = max((i for i, s in enumerate(segments, 1) if s["prompt"] or s["photos"]), default=0)
    export_segs = segments[:last_non_empty] if last_non_empty else []
    first_prompt = export_segs[0]["prompt"] if export_segs else ""
    if len(export_segs) > 1:
        if isinstance(merge, bool):
            export_obj["merge"] = merge
        if isinstance(chain_continue, bool):
            export_obj["chain_continue"] = chain_continue
        if global_photos:
            export_obj["photos"] = global_photos
        seg_arr = []
        txt_blocks = []
        for s in export_segs:
            ptxt = s["prompt"] or first_prompt
            if s["photos"]:
                seg_arr.append({"prompt": ptxt, "photos": s["photos"]})
            else:
                seg_arr.append({"prompt": ptxt})
            txt_blocks.append(f"--- 第{s['index']}段 ---\n{ptxt}")
        export_obj["segments"] = seg_arr
        export_txt = "\n\n".join(txt_blocks)
    elif len(export_segs) == 1:
        if global_photos:
            export_obj["photos"] = global_photos
        export_obj["text"] = export_segs[0]["prompt"]
        export_txt = export_segs[0]["prompt"]
    else:
        export_txt = ""

    return {
        "ok": True,
        "kind": kind,
        "key": raw_key,
        "id": job_id,
        "title": title,
        "status": status,
        "mode": mode,
        "inferred_mode": inferred_mode,
        "frames": frames,
        "size": size,
        "seed": seed,
        "audio": audio,
        "audio_refs": audio_refs,
        "merge": merge,
        "chain_continue": chain_continue,
        "photos": global_photos,
        "has_saved_photos": has_saved_photos,
        "missing_saved_photos": missing_photos,
        "seg_done": seg_done,
        "max_generated_index": max_gen,
        "seg_planned": seg_planned,
        "can_resume": can_resume,
        "segments": segments,
        "has_prompt": has_prompt,
        "export_json": export_obj,
        "export_txt": export_txt,
    }


def save_history_prompt(data):
    kind = "chain" if as_text(data.get("kind")).strip() == "chain" else "single"
    raw_key = os.path.basename(as_text(data.get("key")).strip())
    if not raw_key or raw_key in (".", ".."):
        return None, "缺少历史记录标识", 400
    if kind == "chain":
        job_id = raw_key
        seg_dir = SEG_DIR / job_id
        if not seg_dir.is_dir():
            return None, "找不到该多段历史记录", 404
    else:
        target = (OUT_DIR / raw_key).resolve()
        if not (is_within_dir(target, OUT_DIR) and target.is_file()):
            return None, "找不到该历史视频文件", 404
        m = re.match(r"^render_(.+)\.mp4$", raw_key, flags=re.IGNORECASE)
        job_id = m.group(1) if m else Path(raw_key).stem

    with state.CURRENT_LOCK:
        if state.CURRENT and state.CURRENT.status in ("starting", "running") and state.CURRENT.id == job_id:
            return None, "该任务正在生成中，请等待完成或停止后再修改提示词", 409
        if any(q.id == job_id for q in state.QUEUE):
            return None, "该任务正在队列中等待执行，请先移除或等待完成后再修改提示词", 409
        if job_id in state.MERGING_CHAINS:
            return None, "该任务正在拼接中，请稍候再修改提示词", 409

    meta = {}
    meta_file = JOB_DIR / f"{job_id}.meta.json"
    if meta_file.is_file():
        try:
            d = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                meta = d
        except Exception:
            pass

    JOB_DIR.mkdir(parents=True, exist_ok=True)
    if kind == "single":
        raw_segs = data.get("segments")
        if isinstance(raw_segs, list) and raw_segs:
            text = as_text(raw_segs[0]).strip()
        else:
            text = as_text(data.get("prompt")).strip()
        if not text:
            return None, "提示词内容不能为空", 400
        atomic_write_text(JOB_DIR / f"{job_id}.txt", text)
        meta["id"] = job_id
        meta["prompt"] = text
        meta["segment_prompts"] = [text]
        if "title" in data:
            title = as_text(data.get("title")).strip()[:80]
            meta["title"] = title
            set_single_title(raw_key, title)
        atomic_write_text(meta_file, json.dumps(meta, ensure_ascii=False, indent=2))
    else:
        raw_segs = data.get("segments")
        if not isinstance(raw_segs, list) or not raw_segs:
            return None, "请提供至少 1 段提示词", 400
        segs = [as_text(x).strip() for x in raw_segs[:MAX_CHAIN]]
        if not segs[0]:
            return None, "第 1 段主提示词不能为空", 400
        seg_dir = SEG_DIR / job_id
        mf = seg_dir / "manifest.json"
        manifest = {}
        if mf.is_file():
            try:
                d = json.loads(mf.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    manifest = d
            except Exception:
                pass
        generated = chain_generated_indices(job_id, manifest)
        max_gen = max(generated) if generated else 0
        if len(segs) < max(1, max_gen):
            return None, f"已有前 {max_gen} 段已生成视频，计划总段数不能少于 {max_gen}", 400

        for idx, txt in enumerate(segs, 1):
            pf = JOB_DIR / f"{job_id}_seg{idx:02d}.txt"
            if txt:
                atomic_write_text(pf, txt)
            elif idx > max_gen and pf.is_file():
                try:
                    pf.unlink()
                except OSError:
                    pass
        # 清理超出新总段数且尚未生成的旧提示词文件
        for fp in JOB_DIR.glob(f"{job_id}_seg*.txt"):
            mm = re.match(re.escape(job_id) + r"_seg(\d+)\.txt$", fp.name)
            if mm:
                k = int(mm.group(1))
                if k > len(segs) and k > max_gen:
                    try:
                        fp.unlink()
                    except OSError:
                        pass

        meta["id"] = job_id
        meta["prompt"] = segs[0]
        meta["segment_prompts"] = segs
        meta["chain"] = len(segs)
        if "frames" not in meta and manifest.get("frames"):
            meta["frames"] = manifest.get("frames")
        if "merge" not in meta and "merge" in manifest:
            meta["merge"] = bool(manifest.get("merge"))
        if "chain_continue" not in meta and "chain_continue" in manifest:
            meta["chain_continue"] = bool(manifest.get("chain_continue"))
        if isinstance(meta.get("segment_photos"), list):
            sp = meta["segment_photos"][:len(segs)]
            while len(sp) < len(segs):
                sp.append([])
            meta["segment_photos"] = sp
        if "title" in data:
            title = as_text(data.get("title")).strip()[:80]
            meta["title"] = title
            manifest["title"] = title
        elif "title" not in meta and manifest.get("title"):
            meta["title"] = manifest.get("title")
        atomic_write_text(meta_file, json.dumps(meta, ensure_ascii=False, indent=2))

        if manifest:
            manifest["seg_total"] = len(segs)
            atomic_write_text(mf, json.dumps(manifest, ensure_ascii=False, indent=2))

    info = get_history_prompt(kind, raw_key)
    if info is not None:
        info["saved"] = True
    return info, None, 200


def build_req_from_history(kind, key, data, is_resume=False):
    kind = "chain" if (is_resume or kind == "chain") else "single"
    raw_key = os.path.basename(as_text(key).strip())
    if not raw_key or raw_key in (".", ".."):
        return None, None, "缺少历史记录标识", 400, False
    info = get_history_prompt(kind, raw_key)
    if info is None:
        return None, None, "找不到该历史记录", 404, False
    job_id = info["id"]
    if kind == "chain":
        seg_dir = SEG_DIR / job_id
        if not seg_dir.is_dir():
            return None, None, "找不到该多段任务目录", 404, False
    else:
        target = (OUT_DIR / raw_key).resolve()
        if not (str(target).startswith(str(OUT_DIR.resolve()) + os.sep) and target.is_file()):
            return None, None, "找不到该历史视频文件", 404, False

    meta = {}
    meta_file = JOB_DIR / f"{job_id}.meta.json"
    if meta_file.is_file():
        try:
            d = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                meta = d
        except Exception:
            pass
    manifest = {}
    if kind == "chain":
        mf = SEG_DIR / job_id / "manifest.json"
        if mf.is_file():
            try:
                d = json.loads(mf.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    manifest = d
            except Exception:
                pass

    segs_info = info.get("segments") or []
    if kind == "chain":
        raw_prompts = [as_text(s.get("prompt")).strip() for s in segs_info]
        if not raw_prompts or not raw_prompts[0]:
            return None, None, "该历史记录未找到主提示词，请先点击「编辑提示词」填写后再继续/生成", 400, False
        main_prompt = raw_prompts[0]
        total_segs = max(1, min(MAX_CHAIN, len(raw_prompts)))
        seg_prompts = [t if t else main_prompt for t in raw_prompts[:total_segs]]
    else:
        main_prompt = as_text(segs_info[0].get("prompt")).strip() if segs_info else ""
        if not main_prompt:
            return None, None, "该历史记录未找到提示词，请先点击「编辑提示词」补充后再重新生成", 400, False
        total_segs = 1
        seg_prompts = [main_prompt]

    meta_mode = as_text(meta.get("mode") or "").strip()
    inf_mode = as_text(info.get("inferred_mode") or "").strip()
    fb_mode = as_text(data.get("fallback_mode") or "").strip()
    mode = (
        meta_mode if meta_mode in ("ref", "i2v", "t2v")
        else (inf_mode if inf_mode in ("ref", "i2v", "t2v")
              else (fb_mode if fb_mode in ("ref", "i2v", "t2v") else "ref"))
    )

    frames_raw = manifest.get("frames") or meta.get("frames") or info.get("frames") or data.get("fallback_frames") or 73
    try:
        frames = max(5, min(MAX_FRAMES, int(frames_raw)))
    except (TypeError, ValueError):
        frames = 73

    size = as_text(meta.get("size") or data.get("fallback_size") or ("1280x704" if mode == "t2v" else "0.92mp")).strip()
    audio = as_text(meta.get("audio") or data.get("fallback_audio") or "generate").strip()
    if "merge" in manifest:
        merge = bool(manifest.get("merge"))
    elif "merge" in meta:
        merge = bool(meta.get("merge"))
    else:
        merge = True
    if "chain_continue" in manifest:
        chain_continue = bool(manifest.get("chain_continue"))
    elif "chain_continue" in meta:
        chain_continue = bool(meta.get("chain_continue"))
    else:
        chain_continue = False
    title = as_text(info.get("title") or "").strip()[:80]

    try:
        old_seed = int(meta.get("seed")) if meta.get("seed") not in (None, "") else 1489
    except (TypeError, ValueError):
        old_seed = 1489
    if is_resume:
        seed = old_seed
    else:
        new_seed = data.get("new_seed", True)
        if isinstance(new_seed, str):
            new_seed = new_seed.strip().lower() not in ("0", "false", "off", "no", "")
        seed = random.randint(1, 999999) if new_seed else old_seed

    # 解析参考图：优先使用原记录保存的参考图，旧记录或原图缺失时回退到左侧当前已选参考图
    global_photos, _ = _resolve_existing_photo_list(meta.get("photos") or [])
    seg_photos = []
    meta_sp = meta.get("segment_photos") if isinstance(meta.get("segment_photos"), list) else []
    for i in range(total_segs):
        raw_sp = meta_sp[i] if (i < len(meta_sp) and isinstance(meta_sp[i], list)) else []
        vp, _ = _resolve_existing_photo_list(raw_sp)
        seg_photos.append(vp)

    used_fallback_photos = False
    if mode != "t2v":
        max_p = 1 if mode == "i2v" else 8
        global_photos = global_photos[:max_p]
        seg_photos = [sp[:max_p] for sp in seg_photos]
        if not global_photos:
            fb_photos, _ = _resolve_existing_photo_list(data.get("fallback_photos") or [])
            if fb_photos:
                global_photos = fb_photos[:max_p]
                used_fallback_photos = True

    resume_from = 1
    if is_resume:
        if total_segs <= 1:
            return None, None, "单段视频无需继续生成，请点击「再生成一份」", 400, False
        seg_dir = SEG_DIR / job_id
        existing_count = 0
        for k in range(1, total_segs + 1):
            fp = seg_dir / f"seg_{k:02d}.mp4"
            if fp.is_file() and fp.stat().st_size > 0:
                existing_count += 1
            else:
                break
        resume_from = existing_count + 1
        has_final = bool(manifest.get("final") and (OUT_DIR / str(manifest.get("final"))).is_file())
        if existing_count >= total_segs and (not merge or has_final):
            return None, None, "该多段任务已全部生成完成；如需继续追加新段，请先在「编辑提示词」中增加分段，或直接点击「再生成一份」", 400, False
        if resume_from <= total_segs and chain_continue:
            if frames <= EXTEND_SPAN:
                return None, None, f"段间续写要求每段帧数大于 {EXTEND_SPAN}", 400, False
            gen_frames = ((frames + 16) // 17) * 17
            if EXTEND_SPAN + gen_frames > MAX_FRAMES:
                return None, None, f"段间续写每段最多 {MAX_FRAMES - EXTEND_SPAN} 帧", 400, False

    if mode != "t2v":
        need_indices = range(resume_from, total_segs + 1) if is_resume else range(1, total_segs + 1)
        for idx in need_indices:
            sp = seg_photos[idx - 1] if idx - 1 < len(seg_photos) else []
            if not sp and not global_photos:
                return (
                    None, None,
                    "该历史记录未保存参考图（或原参考图已删除），请先在左侧「人物参考照片」中选择参考图后再试",
                    400, True,
                )

    extend_source = ""
    if not is_resume and kind == "single":
        raw_ext = as_text(meta.get("extend_source") or "").strip()
        if raw_ext:
            try:
                p = Path(raw_ext).resolve()
                if p.suffix.lower() == ".mp4" and p.is_file() and str(p).startswith(str(OUT_DIR.resolve()) + os.sep):
                    extend_source = str(p)
            except Exception:
                pass

    req = {
        "mode": mode,
        "photos": global_photos,
        "photo": global_photos[0] if global_photos else "",
        "segment_photos": seg_photos if total_segs > 1 else [global_photos],
        "prompt": main_prompt,
        "segment_prompts": seg_prompts,
        "frames": frames,
        "chain": total_segs,
        "merge": merge,
        "chain_continue": chain_continue,
        "extend_source": extend_source,
        "title": title,
        "size": size,
        "seed": seed,
        "audio": audio,
    }
    if is_resume:
        req["resume_id"] = job_id
        req["resume_from"] = resume_from
    extra = {
        "used_fallback_photos": used_fallback_photos,
        "resume_from": resume_from,
        "total_segs": total_segs,
        "seed": seed,
        "mode": mode,
        "title": title,
    }
    return req, extra, None, 200, False
