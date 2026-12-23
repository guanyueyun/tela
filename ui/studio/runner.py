# -*- coding: utf-8 -*-
"""执行单个渲染任务（含逐段续写）。"""
import os
import subprocess
import time
import urllib.parse
from pathlib import Path

from .config import BASE, EXTEND_SPAN, JOB_DIR, JOB_LOG_DIR, MAX_FRAMES, NO_WINDOW, OUT_DIR, SEG_DIR
from .logging_setup import get_logger
from .utils import as_text, build_env, is_within_dir
from .titles import set_single_title
from .command import build_cmd, build_shots_cmd
from .media import locked_span, merge_segments, normalize_audio_loudness, trim_video_frames, valid_span_ceil, video_frame_count
from .history import save_job_meta, seg_url, write_manifest


log = get_logger("runner")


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
        log.exception("结束 tela 进程失败: pid=%s", getattr(proc, "pid", "?"))


def _open_job_raw_log(job, header):
    """把 tela 原始输出逐行追加到 cache/logs/jobs/<job_id>.log，便于事后排查。"""
    try:
        JOB_LOG_DIR.mkdir(parents=True, exist_ok=True)
        f = open(JOB_LOG_DIR / f"{job.id}.log", "a", encoding="utf-8", errors="replace")
        f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {header} =====\n")
        f.flush()
        return f
    except OSError:
        log.exception("打开任务原始日志文件失败: job=%s", job.id)
        return None


def _ensure_exact_frames(path, expected, job, label):
    """校验分段帧数是否精确等于预期；多出的帧精确裁掉，不足则返回错误（保证合并零重叠、零缺帧）。"""
    actual = video_frame_count(path)
    if actual == expected:
        return True, ""
    if actual > expected:
        tmp = path.with_name(path.stem + ".exact.mp4")
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        ok, msg = trim_video_frames(path, tmp, 0, expected, job=job)
        if ok and tmp.exists() and tmp.stat().st_size > 0:
            os.replace(tmp, path)
            log.info("分段帧数精确对齐: job=%s %s %d → %d 帧", job.id, label, actual, expected)
            job.add_log(f"    [帧数对齐] {label}：{actual} → {expected} 帧（精确裁剪多余尾部）")
            return True, ""
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False, f"{label} 帧数对齐失败：实际 {actual} 帧，预期 {expected} 帧（{msg or 'ffmpeg 出错'}）"
    return False, f"{label} 帧数不足：实际 {actual} 帧，预期 {expected} 帧，无法保证无缝合并"


def _resolve_segment_photos(req, total, main_photos):
    """解析每个分段最终生效的参考图列表（与逐段 build_cmd 的回退规则一致）。"""
    raw = req.get("segment_photos") or []
    if not isinstance(raw, list):
        raw = []
    resolved = []
    for i in range(1, total + 1):
        paths = []
        if i - 1 < len(raw) and isinstance(raw[i - 1], list):
            paths = [as_text(p).strip() for p in raw[i - 1] if as_text(p).strip()]
        resolved.append(paths or list(main_photos))
    return resolved


def _shots_mode_plan(job, total, req):
    """判断是否可用 tela --shots 一次性连续生成（段间零差异）。

    返回 (enabled, photos, reason)。仅在所有分段共用同一组参考图、帧数落在 tela 网格、
    且为全新任务时启用；续写源/逐段不同参考图/断点续跑/首帧模式回退原有逐段 --extend 流程。
    """
    if not (job.chain_continue and total > 1 and job.resume_from <= 1):
        return False, [], "未开启段间续写或为断点续跑"
    mode = as_text(req.get("mode") or "ref").strip()
    if mode not in ("ref", "t2v"):
        return False, [], f"{mode} 模式暂不支持故事板连续生成"
    if job.frames < 5 or (job.frames - 5) % 17 != 0:
        return False, [], f"每段 {job.frames} 帧不在 tela 5+17k 网格"
    if as_text(req.get("extend_source") or "").strip():
        return False, [], "已选择续写源"
    if mode == "t2v":
        return True, [], ""
    main_photos = [p for p in (req.get("photos") or []) if p]
    if not main_photos and req.get("photo"):
        main_photos = [req["photo"]]
    resolved = _resolve_segment_photos(req, total, main_photos)
    if not resolved or not resolved[0]:
        return False, [], "未选择参考图"
    if any(x != resolved[0] for x in resolved[1:]):
        return False, [], "各分段参考图不一致"
    return True, resolved[0], ""


def _run_shots_job(job, req, seg_dir, seg_prompts, main_prompt, photos):
    """用 tela --shots 一次性连续生成全部 N 段，再精确切出各分段并输出成片。

    返回 (ok, error)。分段与成片均来自同一次连续生成，段间没有模型边界跳变与帧重叠。
    """
    total = job.seg_total
    prompts = []
    for i in range(1, total + 1):
        text = as_text(seg_prompts[i - 1]).strip() if i - 1 < len(seg_prompts) else ""
        if not text:
            text = main_prompt
        prompts.append(text)
    work_dir = JOB_DIR / job.id
    work_dir.mkdir(parents=True, exist_ok=True)
    full_out = work_dir / f"{job.id}_shots_full.mp4"
    try:
        full_out.unlink(missing_ok=True)
    except OSError:
        pass

    job.seamless = True
    job.seg_index = 1
    job.seg_total = total
    job.local_percent = 0.0
    job.units_done = 0
    job.units_total = 0
    job.windows = 1
    job.steps = 0
    job.stats = ""
    job.error = ""
    job.percent = 0.0
    job.phase = f"无缝合并生成（{total} 段一次连续生成）· 准备中"
    try:
        cmd, full_out, _ = build_shots_cmd(
            req, job.id, prompts, full_out, job.frames,
            photos_override=photos if as_text(req.get("mode") or "ref").strip() == "ref" else None,
            seamless_merge=True,
        )
    except Exception as e:
        return False, str(e)

    code = _run_tela(job, cmd)
    if job.cancelled or job.status == "cancelled":
        try:
            full_out.unlink(missing_ok=True)
        except OSError:
            pass
        return False, "已取消"
    if code != 0 or not full_out.exists() or full_out.stat().st_size == 0:
        try:
            full_out.unlink(missing_ok=True)
        except OSError:
            pass
        return False, job.error or f"tela 退出码 {code}"

    ok_norm, msg_norm = normalize_audio_loudness(full_out, job=job)
    if not ok_norm:
        log.warning("无缝连续生成音频响度归一化失败（保留原始音频）: job=%s error=%s", job.id, msg_norm)
        job.add_log(f"    音频响度归一化失败（保留原始音频）：{msg_norm}")

    expected_total = total * job.frames
    full_frames = video_frame_count(full_out)
    if full_frames > expected_total:
        trim_tmp = full_out.with_name(full_out.stem + ".trim.mp4")
        ok_trim, msg_trim = trim_video_frames(full_out, trim_tmp, 0, expected_total, job=job)
        if ok_trim and trim_tmp.exists() and trim_tmp.stat().st_size > 0:
            os.replace(trim_tmp, full_out)
            full_frames = video_frame_count(full_out)
            job.add_log(f"    [帧数对齐] 连续成片 {full_frames} 帧（已裁剪到 {expected_total} 帧）")
        else:
            try:
                trim_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False, f"连续成片帧数对齐失败：{msg_trim or 'ffmpeg 出错'}"
    if full_frames != expected_total:
        return False, f"连续生成帧数异常：实际 {full_frames} 帧，预期 {expected_total} 帧（{total} 段 × {job.frames} 帧）"

    seg_files = []
    for i in range(1, total + 1):
        if job.cancelled or job.status == "cancelled":
            try:
                full_out.unlink(missing_ok=True)
            except OSError:
                pass
            return False, "已取消"
        job.seg_index = i
        job.percent = 99.0
        job.phase = f"第 {i}/{total} 段 · 从连续成片精确切分…"
        seg_out = seg_dir / f"seg_{i:02d}.mp4"
        seg_tmp = seg_dir / f"seg_{i:02d}.tmp.mp4"
        try:
            seg_tmp.unlink(missing_ok=True)
        except OSError:
            pass
        start_frame = (i - 1) * job.frames
        end_frame = i * job.frames
        ok_trim, msg_trim = trim_video_frames(full_out, seg_tmp, start_frame, end_frame, job=job)
        if job.cancelled or job.status == "cancelled":
            try:
                seg_tmp.unlink(missing_ok=True)
                full_out.unlink(missing_ok=True)
            except OSError:
                pass
            return False, "已取消"
        if not ok_trim or not seg_tmp.exists() or seg_tmp.stat().st_size == 0:
            try:
                seg_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False, f"切分第 {i}/{total} 段失败：{msg_trim or 'ffmpeg 出错'}"
        ok_exact, msg_exact = _ensure_exact_frames(seg_tmp, job.frames, job, f"第 {i}/{total} 段")
        if not ok_exact:
            try:
                seg_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False, msg_exact
        os.replace(seg_tmp, seg_out)
        seg_files.append(seg_out)
        job.outputs.append({
            "label": f"第 {i} 段",
            "index": i,
            "name": seg_out.name,
            "url": seg_url(job.id, seg_out.name),
        })
        write_manifest(job, seg_dir, "running", seg_files)
        job.add_log(
            f"    第 {i}/{total} 段：从连续成片精确切出第 {start_frame + 1}–{end_frame} 帧"
            f"（{job.frames} 帧，零重叠、无重复帧）"
        )

    seg_outputs = [{
        "label": f"第 {i} 段",
        "index": i,
        "name": f.name,
        "url": seg_url(job.id, f.name),
    } for i, f in enumerate(seg_files, 1)]

    if job.merge:
        out_name = f"render_{job.id}.mp4"
        out_file = OUT_DIR / out_name
        os.replace(full_out, out_file)
        job.out = str(out_file)
        job.out_name = out_name
        job.outputs = [{
            "label": "成片",
            "name": out_name,
            "url": "/files/" + urllib.parse.quote(out_name),
        }] + seg_outputs
        job.status = "done"
        job.percent = 100.0
        job.phase = "完成"
        job.ended = time.time()
        write_manifest(job, seg_dir, "done", seg_files)
        job.add_log(
            f"===== 无缝合并校验通过：{total} 段 × {job.frames} 帧 = {expected_total} 帧，"
            f"一次连续生成（段间零差异、零重叠、零缺帧） ====="
        )
        log.info("任务完成（无缝连续生成）: job=%s 成片=%s 分段=%d 总耗时=%.1fs",
                 job.id, out_file, len(seg_files), job.ended - job.started)
    else:
        try:
            full_out.unlink(missing_ok=True)
        except OSError:
            pass
        job.out = ""
        job.out_name = ""
        job.outputs = seg_outputs
        job.status = "done"
        job.percent = 100.0
        job.phase = f"完成（{len(seg_files)} 段分段输出，未拼接）"
        job.ended = time.time()
        write_manifest(job, seg_dir, "done", seg_files)
        job.add_log(
            f"===== 全部 {len(seg_files)} 段已从同一次连续生成精确切出并保存到 {seg_dir}"
            f"（段间零差异、零重叠，未拼接） ====="
        )
        log.info("任务完成（无缝连续生成，仅分段未拼接）: job=%s 分段=%d 目录=%s 总耗时=%.1fs",
                 job.id, len(seg_files), seg_dir, job.ended - job.started)
    try:
        if work_dir.is_dir() and not any(work_dir.iterdir()):
            work_dir.rmdir()
    except OSError:
        pass
    return True, ""


def _run_tela(job, cmd):
    if job.cancelled:
        log.warning("任务已取消，跳过启动 tela: job=%s", job.id)
        return -1
    job.add_log("$ " + " ".join(cmd))
    log.info("启动 tela 进程: job=%s cmd=%s", job.id, " ".join(cmd))
    creationflags = 0x08000000 if os.name == "nt" else 0
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(BASE), env=build_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
    except Exception:
        log.exception("启动 tela 进程失败: job=%s cmd=%s", job.id, " ".join(cmd))
        raise
    if not job.set_proc(proc):
        _kill_proc(proc)
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        log.warning("tela 进程已启动但任务处于取消状态，已结束该进程: job=%s pid=%s", job.id, proc.pid)
        return -1
    raw_log = _open_job_raw_log(job, f"job={job.id} pid={proc.pid}\n$ {' '.join(cmd)}")
    t0 = time.time()
    try:
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", errors="replace")
            job.add_log(line)
            if raw_log is not None:
                try:
                    raw_log.write(line if line.endswith("\n") else line + "\n")
                except OSError:
                    pass
        code = proc.wait()
        elapsed = time.time() - t0
        if job.cancelled or job.status == "cancelled":
            log.warning("tela 进程结束（任务已取消）: job=%s pid=%s 退出码=%s 耗时=%.1fs", job.id, proc.pid, code, elapsed)
        elif code != 0:
            log.error("tela 进程异常退出: job=%s pid=%s 退出码=%s 耗时=%.1fs", job.id, proc.pid, code, elapsed)
        else:
            log.info("tela 进程正常结束: job=%s pid=%s 耗时=%.1fs", job.id, proc.pid, elapsed)
        if raw_log is not None:
            try:
                raw_log.write(f"===== {time.strftime('%Y-%m-%d %H:%M:%S')} 退出码 {code} 耗时 {elapsed:.1f}s =====\n")
                raw_log.flush()
            except OSError:
                pass
        return code
    finally:
        job.clear_proc()
        if raw_log is not None:
            try:
                raw_log.close()
            except OSError:
                pass


def execute_job(job):
    req = job.req
    total = job.seg_total
    log.info(
        "任务开始: job=%s mode=%s frames=%d segs=%d merge=%s chain_continue=%s resume_from=%d "
        "extend_source=%s title=%s prompt_chars=%d segment_prompts=%d photos=%d segment_photos=%d",
        job.id, req.get("mode"), job.frames, total, job.merge, job.chain_continue, job.resume_from,
        req.get("extend_source") or "-", job.title or "-",
        len(as_text(req.get("prompt", ""))), len(req.get("segment_prompts") or []),
        len(req.get("photos") or []), len(req.get("segment_photos") or []),
    )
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
            log.error("任务参数错误: job=%s error=%s extend_source=%s", job.id, job.error, raw_src)
            return
    if ext_path and total > 1:
        job.status = "error"
        job.error = "已选择续写源时请使用单段（段数选 1）；多段逐段续写请先清空续写源"
        job.phase = "参数错误"
        job.ended = time.time()
        log.error("任务参数错误: job=%s error=%s extend_source=%s total=%d", job.id, job.error, ext_path, total)
        return
    if ((total > 1 and job.chain_continue) or ext_path) and job.frames <= EXTEND_SPAN:
        job.status = "error"
        prefix = "段间续写要求" if total > 1 else "以已有成片续写要求"
        job.error = f"{prefix}每段帧数大于 {EXTEND_SPAN}（推荐至少 56 帧，约 2.4 秒）"
        job.phase = "参数错误"
        job.ended = time.time()
        log.error("任务参数错误: job=%s error=%s frames=%d", job.id, job.error, job.frames)
        return
    if total > 1 and job.chain_continue:
        gen_frames = ((job.frames + 16) // 17) * 17
        if EXTEND_SPAN + gen_frames > MAX_FRAMES:
            job.status = "error"
            job.error = f"段间续写每段最多 {MAX_FRAMES - EXTEND_SPAN} 帧（需预留 {EXTEND_SPAN} 帧衔接画面，总长不超过 {MAX_FRAMES} 帧）"
            job.phase = "参数错误"
            job.ended = time.time()
            log.error("任务参数错误: job=%s error=%s frames=%d gen_frames=%d", job.id, job.error, job.frames, gen_frames)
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
                    log.error("任务参数错误: job=%s error=%s extend_source=%s", job.id, job.error, ext_path)
                    return
                target = valid_span_ceil(lock + job.frames)
                if target > MAX_FRAMES:
                    job.status = "error"
                    job.error = f"续写源需锁定 {lock} 帧 + 新生成 {job.frames} 帧，超出总长上限 {MAX_FRAMES} 帧（约 {MAX_FRAMES/24:.1f} 秒），请减少新增帧数"
                    job.phase = "参数错误"
                    job.ended = time.time()
                    log.error("任务参数错误: job=%s error=%s lock=%d target=%d", job.id, job.error, lock, target)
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
                log.warning("任务已取消: job=%s 耗时=%.1fs error=%s", job.id, job.ended - job.started, job.error)
            elif code == 0 and out_file.exists():
                ok_norm, msg_norm = normalize_audio_loudness(out_file, job=job)
                if not ok_norm:
                    log.warning("音频响度归一化失败（保留原始音频）: job=%s error=%s", job.id, msg_norm)
                    job.add_log(f"    音频响度归一化失败（保留原始音频）：{msg_norm}")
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
                log.info("任务完成: job=%s 输出=%s 总耗时=%.1fs", job.id, out_file, job.ended - job.started)
            else:
                job.status = "error"
                job.phase = "失败"
                if not job.error:
                    job.error = f"tela 退出码 {code}"
                log.error("任务失败: job=%s 退出码=%s 输出存在=%s 大小=%s error=%s 耗时=%.1fs",
                          job.id, code, out_file.exists(),
                          out_file.stat().st_size if out_file.exists() else 0, job.error, job.ended - job.started)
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
        if not seg_files:
            shots_ok, shots_photos, shots_reason = _shots_mode_plan(job, total, req)
            if shots_ok:
                log.info(
                    "无缝合并模式: job=%s 使用 tela --shots 一次性连续生成 %d 段 × %d 帧（段间零差异）",
                    job.id, total, job.frames,
                )
                job.add_log(
                    f"===== 无缝合并模式：{total} 段 × {job.frames} 帧 = {total * job.frames} 帧，"
                    "使用 tela --shots 一次性连续生成（段间零差异、零重叠） ====="
                )
                ok_shots, err_shots = _run_shots_job(job, req, seg_dir, seg_prompts, main_prompt, shots_photos)
                if ok_shots:
                    return
                if job.cancelled or job.status == "cancelled":
                    job.status = "cancelled"
                    job.phase = "已取消"
                    job.ended = time.time()
                    write_manifest(job, seg_dir, "cancelled", [])
                    log.warning("任务已取消: job=%s 耗时=%.1fs", job.id, job.ended - job.started)
                    return
                job.status = "error"
                job.phase = "无缝合并生成失败"
                job.error = err_shots or "tela 故事板连续生成失败"
                job.ended = time.time()
                write_manifest(job, seg_dir, "error", [])
                log.error("无缝合并生成失败: job=%s error=%s 耗时=%.1fs", job.id, job.error, job.ended - job.started)
                return
            elif job.chain_continue and total > 1:
                log.info("无缝合并模式未启用（%s），回退逐段 --extend 流程: job=%s", shots_reason, job.id)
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
            log.info("分段开始: job=%s 第 %d/%d 段 frames=%d prompt_chars=%d 单独参考图=%d prev=%s",
                     job.id, i, total, job.frames, len(text), len(seg_photo_paths),
                     prev.name if prev else "-")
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
                    log.error("分段失败: job=%s 第 %d/%d 段 error=%s prev_frames=%d",
                              job.id, i, total, job.error, prev_frames)
                    break
                tail_clip = work_dir / f"tail_{i:02d}.mp4"
                ok, msg = trim_video_frames(prev, tail_clip, prev_frames - span, job=job)
                if job.cancelled or job.status == "cancelled":
                    break
                if not ok:
                    job.status = "error"
                    job.phase = f"第 {i}/{total} 段失败"
                    job.error = "截取上一段末尾画面失败：" + (msg or "ffmpeg 出错")
                    log.error("分段失败: job=%s 第 %d/%d 段 error=%s", job.id, i, total, job.error)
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
                log.error("分段失败: job=%s 第 %d/%d 段 退出码=%s 输出存在=%s 大小=%s error=%s",
                          job.id, i, total, code, run_out.exists(),
                          run_out.stat().st_size if run_out.exists() else 0, job.error)
                break
            ok_norm, msg_norm = normalize_audio_loudness(run_out, job=job)
            if not ok_norm:
                log.warning("分段音频响度归一化失败（保留原始音频）: job=%s 第 %d/%d 段 error=%s",
                            job.id, i, total, msg_norm)
                job.add_log(f"    音频响度归一化失败（保留原始音频）：{msg_norm}")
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
                    log.error("分段失败: job=%s 第 %d/%d 段 error=%s", job.id, i, total, job.error)
                    break
            if job.chain_continue and total > 1:
                ok_exact, msg_exact = _ensure_exact_frames(seg_tmp, job.frames, job, f"第 {i}/{total} 段")
                if job.cancelled or job.status == "cancelled":
                    try:
                        seg_tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    break
                if not ok_exact:
                    try:
                        seg_tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    job.status = "error"
                    job.phase = f"第 {i}/{total} 段失败"
                    job.error = msg_exact
                    log.error("分段帧数校验失败: job=%s 第 %d/%d 段 error=%s", job.id, i, total, msg_exact)
                    break
                log.info("分段帧数校验通过: job=%s 第 %d/%d 段 = %d 帧", job.id, i, total, job.frames)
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
            log.info("分段完成: job=%s 第 %d/%d 段 文件=%s 大小=%s",
                     job.id, i, total, seg_out, seg_out.stat().st_size if seg_out.exists() else 0)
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
            log.warning("任务已取消: job=%s 已完成分段=%d/%d 耗时=%.1fs",
                        job.id, len(seg_files), total, job.ended - job.started)
            return
        if job.status == "error":
            write_manifest(job, seg_dir, "error", seg_files)
            job.ended = time.time()
            log.error("任务失败: job=%s 已完成分段=%d/%d error=%s 耗时=%.1fs",
                      job.id, len(seg_files), total, job.error, job.ended - job.started)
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
            log.info("任务完成（仅分段未拼接）: job=%s 分段=%d 目录=%s 总耗时=%.1fs",
                     job.id, len(seg_files), seg_dir, job.ended - job.started)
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
            log.warning("任务已取消: job=%s 正在拼接时被停止 耗时=%.1fs", job.id, job.ended - job.started)
        elif ok and merge_tmp.exists() and merge_tmp.stat().st_size > 0:
            verify_err = ""
            if job.chain_continue and total > 1:
                seg_counts = [video_frame_count(f) for f in seg_files]
                expected_frames = sum(seg_counts)
                merged_frames = video_frame_count(merge_tmp)
                if any(c != job.frames for c in seg_counts) or merged_frames != expected_frames:
                    verify_err = (
                        f"合并帧数校验失败：各段帧数 {seg_counts}，成片 {merged_frames} 帧"
                        f"（预期 {expected_frames} 帧），可能存在重叠或缺帧"
                    )
                else:
                    job.add_log(
                        f"===== 无缝合并校验通过：{len(seg_files)} 段 × {job.frames} 帧 = {expected_frames} 帧，"
                        f"成片 {merged_frames} 帧（零重叠、零缺帧） ====="
                    )
                    log.info("无缝合并校验通过: job=%s 分段=%d 每段=%d 成片=%d 帧",
                             job.id, len(seg_files), job.frames, merged_frames)
            if verify_err:
                try:
                    merge_tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                write_manifest(job, seg_dir, "error", seg_files)
                job.status = "error"
                job.phase = "无缝合并校验失败"
                job.error = verify_err
                log.error("无缝合并校验失败: job=%s error=%s", job.id, verify_err)
            else:
                ok_norm, msg_norm = normalize_audio_loudness(merge_tmp, job=job)
                if not ok_norm:
                    log.warning("成片音频响度归一化失败（保留原始音频）: job=%s error=%s", job.id, msg_norm)
                    job.add_log(f"    成片音频响度归一化失败（保留原始音频）：{msg_norm}")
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
                log.info("任务完成: job=%s 成片=%s 分段=%d 总耗时=%.1fs",
                         job.id, out_file, len(seg_files), job.ended - job.started)
        else:
            try:
                merge_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            write_manifest(job, seg_dir, "error", seg_files)
            job.status = "error"
            job.phase = "拼接失败"
            job.error = msg or "ffmpeg 拼接失败"
            log.error("分段拼接失败: job=%s error=%s 分段=%d 耗时=%.1fs",
                      job.id, job.error, len(seg_files), job.ended - job.started)
    except Exception as e:
        job.status = "error"
        job.error = str(e)
        job.ended = time.time()
        job.phase = "失败"
        log.exception("任务执行异常: job=%s error=%s", job.id, e)
        if total > 1 and seg_dir is not None and seg_dir.is_dir():
            try:
                write_manifest(job, seg_dir, "error", seg_files)
            except Exception:
                log.exception("写入失败清单异常: job=%s", job.id)
