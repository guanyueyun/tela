# -*- coding: utf-8 -*-
"""ffprobe / ffmpeg 媒体探测、裁剪、拼接与音频响度归一化。"""
import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from .config import BASE, EXTEND_SPAN, EXTEND_STEP, FFMPEG, FFPROBE, NO_WINDOW
from .logging_setup import get_logger
from .utils import build_env

log = get_logger("media")

TARGET_LUFS = -17.0
TARGET_TRUE_PEAK = -1.5
_PEAK_MARGIN = 0.3
_LOUDNESS_I_RE = re.compile(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS")
_LOUDNESS_PEAK_RE = re.compile(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS")


def probe_media_info(path):
    duration, has_audio, width, height = 0.0, False, 0, 0
    try:
        p = subprocess.run(
            [str(FFPROBE), "-v", "error",
             "-show_entries", "format=duration:stream=codec_type,width,height",
             "-of", "json", str(path)],
            capture_output=True, timeout=60, env=build_env(), creationflags=NO_WINDOW,
        )
        data = json.loads(p.stdout.decode("utf-8", errors="replace") or "{}")
        duration = float((data.get("format") or {}).get("duration") or 0)
        for s in (data.get("streams") or []):
            ct = s.get("codec_type")
            if ct == "audio":
                has_audio = True
            elif ct == "video" and not width:
                width = int(s.get("width") or 0)
                height = int(s.get("height") or 0)
    except Exception:
        pass
    return duration, has_audio, width, height


def probe_media(path):
    duration, has_audio, _, _ = probe_media_info(path)
    return duration, has_audio


_FRAMES_CACHE = {}
_FRAMES_LOCK = threading.Lock()


def _terminate_proc(proc):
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
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def video_frame_count(path):
    try:
        p = Path(path).resolve()
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
        with _FRAMES_LOCK:
            if key in _FRAMES_CACHE:
                return _FRAMES_CACHE[key]
        res = subprocess.run(
            [str(FFPROBE), "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=nb_frames", "-of", "csv=p=0", str(p)],
            capture_output=True, text=True, timeout=30, env=build_env(), creationflags=NO_WINDOW,
        )
        n = int((res.stdout or "").strip().splitlines()[0])
        if n <= 0:
            raise ValueError
        with _FRAMES_LOCK:
            if len(_FRAMES_CACHE) >= 2000:
                _FRAMES_CACHE.clear()
            _FRAMES_CACHE[key] = n
        return n
    except Exception:
        d, _ = probe_media(path)
        return int(round(d * 24))


def trim_video_frames(src, dst, start, end=None, job=None):
    """按帧精确裁剪视频并同步裁剪音频，保留 [start, end) 区间（24fps）"""
    if job and job.cancelled:
        return False, "已取消"
    try:
        _, has_audio = probe_media(src)
        if end is None:
            vf = f"trim=start_frame={start},setpts=PTS-STARTPTS"
        else:
            vf = f"trim=start_frame={start}:end_frame={end},setpts=PTS-STARTPTS"
        cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-vf", vf]
        if has_audio:
            af = f"atrim=start={start / 24:.6f}"
            if end is not None:
                af += f":end={end / 24:.6f}"
            af += ",asetpts=PTS-STARTPTS"
            cmd += ["-af", af]
        cmd += ["-map", "0:v:0"]
        if has_audio:
            cmd += ["-map", "0:a:0"]
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p"]
        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        cmd += ["-movflags", "+faststart", str(dst)]
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd, cwd=str(BASE), env=build_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        if job and not job.set_proc(proc):
            _terminate_proc(proc)
            return False, "已取消"
        try:
            out, _ = proc.communicate(timeout=600)
        except subprocess.TimeoutExpired:
            _terminate_proc(proc)
            return False, "ffmpeg 裁剪超时"
        finally:
            if job:
                job.clear_proc()
        if job and job.cancelled:
            return False, "已取消"
        if proc.returncode != 0 or not Path(dst).is_file():
            msg = (out or b"").decode("utf-8", errors="replace").strip()
            return False, msg.splitlines()[-1] if msg else f"ffmpeg 退出码 {proc.returncode}"
        return True, ""
    except Exception as e:
        return False, str(e)


def locked_span(frames):
    """tela --extend 可锁定的源画面长度：39 + 51k 且不超过源帧数"""
    if frames < EXTEND_SPAN:
        return 0
    return EXTEND_SPAN + ((frames - EXTEND_SPAN) // EXTEND_STEP) * EXTEND_STEP


def valid_span_ceil(raw):
    """不小于 raw 的最小合法输出帧数：39 + 51k"""
    if raw <= EXTEND_SPAN:
        return EXTEND_SPAN
    return EXTEND_SPAN + ((raw - EXTEND_SPAN + EXTEND_STEP - 1) // EXTEND_STEP) * EXTEND_STEP


def measure_loudness(path):
    """用 ffmpeg ebur128 测量音频综合响度与真峰值，返回 (lufs, peak_dbfs)；失败返回 (None, None)。"""
    try:
        p = subprocess.run(
            [str(FFMPEG), "-hide_banner", "-nostats", "-i", str(path),
             "-af", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True, timeout=120, env=build_env(), creationflags=NO_WINDOW,
        )
        err = (p.stderr or b"").decode("utf-8", errors="replace")
        i_matches = _LOUDNESS_I_RE.findall(err)
        p_matches = _LOUDNESS_PEAK_RE.findall(err)
        lufs = float(i_matches[-1]) if i_matches else None
        peak = float(p_matches[-1]) if p_matches else None
        return lufs, peak
    except Exception:
        return None, None


def normalize_audio_loudness(path, target_lufs=TARGET_LUFS, target_peak=TARGET_TRUE_PEAK, job=None):
    """将成片/分段音频响度归一到目标 LUFS 并限制峰值，避免 H3 输出音量过高或削波；仅重编码音频，视频流直接复制。"""
    path = Path(path)
    if not path.is_file():
        return False, "文件不存在"
    _, has_audio = probe_media(path)
    if not has_audio:
        return True, "无音频轨道，跳过响度归一化"
    lufs, peak = measure_loudness(path)
    if lufs is None:
        return False, "无法测量音频响度"
    gain = target_lufs - lufs
    if peak is not None:
        max_gain = (target_peak - _PEAK_MARGIN) - peak
        if gain > max_gain:
            gain = max_gain
    if abs(gain) < 0.25:
        if job:
            job.add_log(
                f"    音频响度 {lufs:.1f} LUFS / 峰值 {peak if peak is not None else 0.0:.1f} dBFS，已在目标范围，跳过归一化"
            )
        return True, ""
    tmp = path.with_name(f".{path.stem}.norm.mp4")
    try:
        cmd = [
            str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(path),
            "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
            "-af", f"volume={gain:.2f}dB", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart", str(tmp),
        ]
        p = subprocess.run(cmd, capture_output=True, timeout=300, env=build_env(), creationflags=NO_WINDOW)
        if p.returncode != 0 or not tmp.is_file() or tmp.stat().st_size <= 0:
            err = (p.stderr or b"").decode("utf-8", errors="replace").strip()
            return False, err.splitlines()[-1] if err else f"ffmpeg 退出码 {p.returncode}"
        os.replace(tmp, path)
        if job:
            job.add_log(
                f"    音频响度归一化：{lufs:.1f} LUFS → 目标 {target_lufs:.1f} LUFS"
                f"（增益 {gain:+.1f} dB，原峰值 {peak if peak is not None else 0.0:.1f} dBFS）"
            )
        log.info(
            "音频响度归一化完成: %s %.1f→%.1f LUFS gain=%+.2f dB peak=%.1f",
            path.name, lufs, target_lufs, gain, peak if peak is not None else 0.0,
        )
        return True, ""
    except Exception as e:
        return False, str(e)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def merge_segments(seg_files, out_file, fade=None, job=None):
    n = len(seg_files)
    if n == 0:
        return False, "没有可拼接的分段视频"
    if n == 1:
        shutil.copyfile(seg_files[0], out_file)
        return True, ""
    durs, audio_flags, dims = [], [], []
    for f in seg_files:
        d, a, w, h = probe_media_info(f)
        durs.append(d if d > 0 else 1.0)
        audio_flags.append(a)
        dims.append((w, h))
    use_audio = any(audio_flags)
    # 若各段分辨率不一致（例如 size=0.92mp 且每段参考图比例不同），统一等比缩放并补黑边到第 1 段尺寸
    valid_dims = [(max(2, (w // 2) * 2), max(2, (h // 2) * 2)) for w, h in dims if w > 0 and h > 0]
    target_dim = valid_dims[0] if valid_dims else None
    mixed_dims = target_dim is not None and len(set(valid_dims)) > 1
    cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error"]
    for f in seg_files:
        cmd += ["-i", str(f)]
    extra_idx = {}
    if use_audio:
        for i, has_a in enumerate(audio_flags):
            if not has_a:
                extra_idx[i] = n + len(extra_idx)
                cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    parts = []
    concat_in = []
    for i in range(n):
        if mixed_dims and target_dim:
            tw, th = target_dim
            vfilt = (
                f"[{i}:v]fps=24,scale={tw}:{th}:force_original_aspect_ratio=decrease,"
                f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p,setpts=PTS-STARTPTS[v{i}]"
            )
        else:
            vfilt = f"[{i}:v]fps=24,scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,format=yuv420p,setpts=PTS-STARTPTS[v{i}]"
        parts.append(vfilt)
        concat_in.append(f"[v{i}]")
        if use_audio:
            if audio_flags[i]:
                parts.append(
                    f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]"
                )
            else:
                ei = extra_idx[i]
                parts.append(f"[{ei}:a]atrim=duration={durs[i]:.6f},asetpts=PTS-STARTPTS[a{i}]")
            concat_in.append(f"[a{i}]")
    if use_audio:
        parts.append("".join(concat_in) + f"concat=n={n}:v=1:a=1[vout][aout]")
        maps = ["-map", "[vout]", "-map", "[aout]"]
    else:
        parts.append("".join(concat_in) + f"concat=n={n}:v=1:a=0[vout]")
        maps = ["-map", "[vout]"]
    cmd += ["-filter_complex", ";".join(parts)] + maps
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p"]
    if use_audio:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    cmd += ["-movflags", "+faststart", str(out_file)]
    if job:
        if mixed_dims and target_dim:
            job.add_log(f"    各段分辨率不同，已统一缩放适配至 {target_dim[0]}×{target_dim[1]}")
        job.add_log("$ " + " ".join(cmd))
    try:
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd, cwd=str(BASE), env=build_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        if job and not job.set_proc(proc):
            _terminate_proc(proc)
            return False, "已取消"
        try:
            out, _ = proc.communicate(timeout=3600)
        except subprocess.TimeoutExpired:
            _terminate_proc(proc)
            return False, "ffmpeg 拼接超时"
        finally:
            if job:
                job.clear_proc()
        if job and job.cancelled:
            return False, "已取消"
        if proc.returncode != 0:
            msg = out.decode("utf-8", errors="replace").strip()
            if job:
                job.add_log("[ffmpeg] " + (msg or f"退出码 {proc.returncode}"))
            return False, msg.splitlines()[-1] if msg else f"ffmpeg 退出码 {proc.returncode}"
        return True, ""
    except Exception as e:
        return False, str(e)
