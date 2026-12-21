# -*- coding: utf-8 -*-
"""执行单个渲染任务（含逐段续写）。"""
import os
import subprocess
import time
import urllib.parse
from pathlib import Path

from .config import BASE, EXTEND_SPAN, JOB_DIR, MAX_FRAMES, NO_WINDOW, OUT_DIR, SEG_DIR
from .utils import as_text, build_env, is_within_dir
from .titles import set_single_title
from .command import build_cmd
from .media import locked_span, merge_segments, trim_video_frames, valid_span_ceil, video_frame_count
from .history import save_job_meta, seg_url, write_manifest


def _kill_proc(proc):
    if proc is None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, timeout=15, creationflags=NO_WINDOW)
        else:
            proc.kill()
    except Exception:
        pass


def _run_tela(job, cmd):
    if job.cancelled:
        return -1
    job.add_log("$ " + " ".join(cmd))
    creationflags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(
        cmd, cwd=str(BASE), env=build_env(),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )
    if not job.set_proc(proc):
        _kill_proc(proc)
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        return -1
    try:
        for raw in iter(proc.stdout.readline, b""):
            job.add_log(raw.decode("utf-8", errors="replace"))
        return proc.wait()
    finally:
        job.clear_proc()


def execute_job(job):
    req = job.req
    total = job.seg_total
    ext_path = None
    raw_src = as_text(req.get("extend_source") or "").strip()
    if raw_src:
        p = Path(raw_src).resolve()
        if p.suffix.lower() == ".mp4" and p.is_file() and is_within_dir(p, OUT_DIR):
            ext_path = p
        else:
            job.status = "error"
            job.error = "续写源无效：需选择输出目录中已存在的 .mp4 文件"
            job.phase = "参数错误"
            job.ended = time.time()
            return
    if ext_path and total > 1:
        job.status = "error"
        job.error = "已选择续写源时请使用单段（段数选 1）；多段逐段续写请先清空续写源"
        job.phase = "参数错误"
        job.ended = time.time()
        return
    if ((total > 1 and job.chain_continue) or ext_path) and job.frames <= EXTEND_SPAN:
        job.status = "error"
        prefix = "段间续写要求" if total > 1 else "以已有成片续写要求"
        job.error = f"{prefix}每段帧数大于 {EXTEND_SPAN}（推荐至少 56 帧，约 2.4 秒）"
        job.phase = "参数错误"
        job.ended = time.time()
        return
    if total > 1 and job.chain_continue:
        gen_frames = ((job.frames + 16) // 17) * 17
        if EXTEND_SPAN + gen_frames > MAX_FRAMES:
            job.status = "error"
            job.error = f"段间续写每段最多 {MAX_FRAMES - EXTEND_SPAN} 帧（需预留 {EXTEND_SPAN} 帧衔接画面，总长不超过 {MAX_FRAMES} 帧）"
            job.phase = "参数错误"
            job.ended = time.time()
            return
    out_name = f"render_{job.id}.mp4"
    out_file = OUT_DIR / out_name
    job.out = str(out_file)
    job.out_name = out_name
    save_job_meta(job)
    job.mark_running()
    seg_dir = None
    seg_files = []
    try:
        if total == 1:
            lock, target = 0, None
            if ext_path:
                lock = locked_span(video_frame_count(ext_path))
                if lock <= 0:
                    job.status = "error"
                    job.error = f"续写源视频不足 {EXTEND_SPAN} 帧，无法续写"
                    job.phase = "参数错误"
                    job.ended = time.time()
                    return
                target = valid_span_ceil(lock + job.frames)
                if target > MAX_FRAMES:
                    job.status = "error"
                    job.error = f"续写源需锁定 {lock} 帧 + 新生成 {job.frames} 帧，超出总长上限 {MAX_FRAMES} 帧（约 {MAX_FRAMES/24:.1f} 秒），请减少新增帧数"
                    job.phase = "参数错误"
                    job.ended = time.time()
                    return
                job.add_log(
                    f"===== 续写源：{ext_path}（锁定原片前 {lock} 帧 ≈ {lock/24:.2f} 秒，"
                    f"新生成 {target-lock} 帧 ≈ {(target-lock)/24:.2f} 秒，总长 {target} 帧 ≈ {target/24:.2f} 秒） ====="
                )
                job.frames = target
            cmd, out_file, out_name = build_cmd(
                req, job.id, extend_src=ext_path,
                extend_span=lock if lock else None, frames_override=target,
            )
            code = _run_tela(job, cmd)
            job.ended = time.time()
            if job.cancelled or job.status == "cancelled":
                job.status = "cancelled"
                job.phase = "已取消"
            elif code == 0 and out_file.exists():
                job.status = "done"
                job.percent = 100.0
                job.phase = "完成"
                if job.title:
                    set_single_title(out_file.name, job.title)
                job.outputs = [{
                    "label": "成片",
                    "name": out_file.name,
                    "url": "/files/" + urllib.parse.quote(out_file.name),
                }]
            else:
                job.status = "error"
                job.phase = "失败"
                if not job.error:
                    job.error = f"tela 退出码 {code}"
            return

        seg_dir = SEG_DIR / job.id
        seg_dir.mkdir(parents=True, exist_ok=True)
        main_prompt = as_text(req.get("prompt", ""))
        seg_prompts = req.get("segment_prompts") or []
        if not isinstance(seg_prompts, list):
            seg_prompts = []
        seg_photos_raw = req.get("segment_photos") or []
        if not isinstance(seg_photos_raw, list):
            seg_photos_raw = []
        seg_files, prev = [], None
        start_i = 1
        if job.resume_from > 1:
            for k in range(1, total + 1):
                fp = seg_dir / f"seg_{k:02d}.mp4"
                if fp.is_file() and fp.stat().st_size > 0:
                    seg_files.append(fp)
                    job.outputs.append({
                        "label": f"第 {k} 段",
                        "index": k,
                        "name": fp.name,
                        "url": seg_url(job.id, fp.name),
                    })
                else:
                    break
            start_i = len(seg_files) + 1
            for stale_k in range(start_i, total + 1):
                stale_fp = seg_dir / f"seg_{stale_k:02d}.mp4"
                if stale_fp.is_file():
                    try:
                        stale_fp.unlink()
                    except OSError:
                        pass
            if seg_files and job.chain_continue:
                prev = seg_files[-1]
            if seg_files:
                job.percent = len(seg_files) / total * 100.0
                job.add_log(
                    f"===== 继续生成任务 {job.id}：保留已有前 {len(seg_files)} 段，"
                    + (f"从第 {start_i}/{total} 段继续 =====" if start_i <= total else "所有分段均已就绪，直接进入拼接 =====")
                )
        write_manifest(job, seg_dir, "running", seg_files)
        work_dir = JOB_DIR / job.id
        try:
          for i in range(start_i, total + 1):
            if job.cancelled or job.status == "cancelled":
                break
            job.seg_index = i
            job.local_percent = 0.0
            job.units_done = 0
            job.units_total = 0
            job.windows = 1
            job.steps = 0
            job.stats = ""
            job.error = ""
            job.percent = (i - 1) / total * 100.0
            job.phase = f"第 {i}/{total} 段 · 准备中"
            text = as_text(seg_prompts[i - 1]).strip() if i - 1 < len(seg_prompts) else ""
            if not text:
                text = main_prompt
            seg_photo_paths = []
            if i - 1 < len(seg_photos_raw) and isinstance(seg_photos_raw[i - 1], list):
                seg_photo_paths = [as_text(p).strip() for p in seg_photos_raw[i - 1] if as_text(p).strip()]
            seg_out = seg_dir / f"seg_{i:02d}.mp4"
            seg_tmp = seg_dir / f"seg_{i:02d}.tmp.mp4"
            try:
                seg_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            span, tail_clip, run_out = 0, None, seg_tmp
            if prev:
                work_dir.mkdir(parents=True, exist_ok=True)
                span = EXTEND_SPAN
                prev_frames = video_frame_count(prev)
                if prev_frames < span:
                    job.status = "error"
                    job.phase = f"第 {i}/{total} 段失败"
                    job.error = f"上一段不足 {span} 帧，无法继续续写"
                    break
                tail_clip = work_dir / f"tail_{i:02d}.mp4"
                ok, msg = trim_video_frames(prev, tail_clip, prev_frames - span, job=job)
                if job.cancelled or job.status == "cancelled":
                    break
                if not ok:
                    job.status = "error"
                    job.phase = f"第 {i}/{total} 段失败"
                    job.error = "截取上一段末尾画面失败：" + (msg or "ffmpeg 出错")
                    break
                run_out = work_dir / f"seg_{i:02d}_raw.mp4"
                # tela 使用 --extend 时新生成帧数按 17 帧对齐，向上取整后再裁掉多余尾部以保持每段长度一致
                gen_frames = ((job.frames + 16) // 17) * 17
                cmd, run_out, _ = build_cmd(
                    req, job.id, prompt_text=text, out_file=run_out,
                    extend_src=tail_clip, prompt_tag=f"_seg{i:02d}",
                    extend_span=span, frames_override=span + gen_frames,
                    photos_override=seg_photo_paths or None,
                )
                job.add_log(
                    f"===== 第 {i}/{total} 段 · 续写自上一段末尾 {span} 帧（"
                    f"tela 输出 {span + gen_frames} 帧，随后裁掉前 {span} 帧锁定画面与多余尾部，保留新生成 {job.frames} 帧） ====="
                )
            else:
                cmd, run_out, _ = build_cmd(
                    req, job.id, prompt_text=text, out_file=run_out,
                    prompt_tag=f"_seg{i:02d}",
                    photos_override=seg_photo_paths or None,
                )
                label = "首段" if i == 1 else ("独立生成（不接续前段）" if not job.chain_continue else "首段")
                job.add_log(f"===== 第 {i}/{total} 段 · {label} =====")
            if seg_photo_paths:
                job.add_log("    本段单独指定参考图：" + "、".join(os.path.basename(p) for p in seg_photo_paths))
            code = _run_tela(job, cmd)
            if tail_clip is not None:
                try:
                    tail_clip.unlink()
                except OSError:
                    pass
            if job.cancelled or job.status == "cancelled":
                try:
                    run_out.unlink(missing_ok=True)
                    seg_tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                break
            if code != 0 or not run_out.exists() or run_out.stat().st_size == 0:
                try:
                    run_out.unlink(missing_ok=True)
                    seg_tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                job.status = "error"
                job.phase = f"第 {i}/{total} 段失败"
                job.error = job.error or f"tela 退出码 {code}"
                break
            if span:
                ok, msg = trim_video_frames(run_out, seg_tmp, span, span + job.frames, job=job)
                try:
                    run_out.unlink(missing_ok=True)
                except OSError:
                    pass
                if job.cancelled or job.status == "cancelled":
                    try:
                        seg_tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    break
                if not ok or not seg_tmp.exists() or seg_tmp.stat().st_size == 0:
                    try:
                        seg_tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    job.status = "error"
                    job.phase = f"第 {i}/{total} 段失败"
                    job.error = "裁掉重复前缀失败：" + (msg or "ffmpeg 出错")
                    break
            os.replace(seg_tmp, seg_out)
            seg_files.append(seg_out)
            prev = seg_out if job.chain_continue else None
            job.outputs.append({
                "label": f"第 {i} 段",
                "index": i,
                "name": seg_out.name,
                "url": seg_url(job.id, seg_out.name),
            })
            write_manifest(job, seg_dir, "running", seg_files)
        finally:
            try:
                if work_dir.is_dir() and not any(work_dir.iterdir()):
                    work_dir.rmdir()
            except OSError:
                pass
        if job.cancelled or job.status == "cancelled":
            job.status = "cancelled"
            write_manifest(job, seg_dir, "cancelled", seg_files)
            job.phase = "已取消"
            job.ended = time.time()
            return
        if job.status == "error":
            write_manifest(job, seg_dir, "error", seg_files)
            job.ended = time.time()
            return

        seg_outputs = [{
            "label": f"第 {i} 段",
            "index": i,
            "name": f.name,
            "url": seg_url(job.id, f.name),
        } for i, f in enumerate(seg_files, 1)]

        if not job.merge:
            job.out = ""
            job.out_name = ""
            job.outputs = seg_outputs
            job.status = "done"
            job.percent = 100.0
            job.phase = f"完成（{len(seg_files)} 段分段输出，未拼接）"
            job.ended = time.time()
            job.add_log(f"===== 全部 {len(seg_files)} 段已单独输出到 {seg_dir}（未拼接） =====")
            write_manifest(job, seg_dir, "done", seg_files)
            return

        job.phase = f"顺序拼接 {total} 段视频…"
        job.percent = 99.0
        job.clear_proc()
        job.add_log(f"===== 直接顺序拼接 {total} 段（无重叠、无转场） =====")
        merge_tmp = out_file.with_name(out_file.stem + ".tmp.mp4")
        try:
            merge_tmp.unlink(missing_ok=True)
        except OSError:
            pass
        ok, msg = merge_segments(seg_files, merge_tmp, job=job)
        job.ended = time.time()
        if job.cancelled or job.status == "cancelled":
            try:
                merge_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            job.status = "cancelled"
            write_manifest(job, seg_dir, "cancelled", seg_files)
            job.phase = "已取消"
        elif ok and merge_tmp.exists() and merge_tmp.stat().st_size > 0:
            os.replace(merge_tmp, out_file)
            job.status = "done"
            job.percent = 100.0
            job.phase = "完成"
            job.outputs = [{
                "label": "成片",
                "name": out_name,
                "url": "/files/" + urllib.parse.quote(out_name),
            }] + seg_outputs
            write_manifest(job, seg_dir, "done", seg_files)
        else:
            try:
                merge_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            write_manifest(job, seg_dir, "error", seg_files)
            job.status = "error"
            job.phase = "拼接失败"
            job.error = msg or "ffmpeg 拼接失败"
    except Exception as e:
        job.status = "error"
        job.error = str(e)
        job.ended = time.time()
        job.phase = "失败"
        if total > 1 and seg_dir is not None and seg_dir.is_dir():
            try:
                write_manifest(job, seg_dir, "error", seg_files)
            except Exception:
                pass
