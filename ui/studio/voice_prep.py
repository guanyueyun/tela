# -*- coding: utf-8 -*-
"""参考音色预处理。

Tela 的 H3 引擎在生成时只会读取参考音频的前 N 秒（N = 当前片段时长，
例如 73 帧 ≈ 3.04 秒）。如果音色片段的前几秒是静音、前奏或高音/副歌，
真正有代表性的说话音色就不会被模型听到。

本模块在渲染前自动从参考音频中挑选最能代表整段音色的连续片段，
裁切到目标时长并重采样为 32kHz 单声道 WAV，再交给 Tela 使用。
"""
import hashlib
import json
import math
import os
import subprocess
import sys
import threading
import time
import uuid
from array import array
from pathlib import Path

from .config import BASE, FFMPEG, NO_WINDOW, TELA
from .logging_setup import get_logger
from .utils import build_env

log = get_logger("voice_prep")

PREP_DIR = BASE / "cache" / "voice_prep"
PREP_VERSION = 2
REFMOD_VERSION = 2
REFMOD_COPIES = 2
ANALYSIS_RATE = 4000
FRAME_SEC = 0.04
HOP_SEC = 0.02
F0_MIN = 80.0
F0_MAX = 500.0
TARGET_RATE = 32000
MAX_CACHE_FILES = 240
_PREP_LOCK = threading.Lock()
_REFMOD_LOCK = threading.Lock()


def round_up_frames(frames):
    """与 Tela 引擎一致：把帧数对齐到 5 + 17k 网格。"""
    try:
        f = int(frames)
    except (TypeError, ValueError):
        f = 73
    f = max(1, f)
    rem = (5 - (f % 17) + 17) % 17
    return f + rem


def _find_tool(configured, name):
    try:
        if Path(configured).is_file():
            return str(configured)
    except Exception:
        pass
    import shutil
    return shutil.which(name) or ""


def _median(values):
    if not values:
        return 0.0
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2:
        return float(s[mid])
    return (float(s[mid - 1]) + float(s[mid])) / 2.0


def _decode_mono(path, rate=ANALYSIS_RATE):
    ff = _find_tool(FFMPEG, "ffmpeg")
    if not ff:
        return None
    cmd = [
        ff, "-v", "error", "-i", str(path), "-vn", "-ac", "1",
        "-ar", str(rate), "-f", "s16le", "-",
    ]
    try:
        p = subprocess.run(
            cmd, capture_output=True, timeout=60, env=build_env(), creationflags=NO_WINDOW
        )
    except Exception as e:
        log.warning("参考音色解码失败: %s (%s)", path, e)
        return None
    if p.returncode != 0:
        err = (p.stderr or b"").decode("utf-8", errors="replace").strip()
        log.warning("参考音色解码失败: %s rc=%s %s", path, p.returncode, err[:300])
        return None
    raw = p.stdout or b""
    if len(raw) < rate * 2 * 0.05:
        return None
    raw = raw[: len(raw) // 2 * 2]
    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def _estimate_f0(seg, rate, lo, hi):
    """轻量自相关基频估计（纯标准库）。"""
    n = len(seg)
    if n <= hi + 4:
        return 0.0
    mean = sum(seg) / float(n)
    x = [v - mean for v in seg]
    energy = sum(v * v for v in x)
    if energy <= 1e-6:
        return 0.0
    corr = []
    for lag in range(lo, hi + 1):
        m = n - lag
        s = 0.0
        for i in range(m):
            s += x[i] * x[i + lag]
        # 按重叠长度做无偏归一化
        corr.append(s * n / (energy * m))
    best_val = max(corr)
    if best_val < 0.42:
        return 0.0
    chosen = corr.index(best_val)
    # 避免把基频误判为低八度（次谐波）：优先取满足阈值的第一个局部峰
    for k in range(1, len(corr) - 1):
        v = corr[k]
        if v >= 0.86 * best_val and v >= corr[k - 1] and v >= corr[k + 1]:
            chosen = k
            break
    f0 = float(rate) / float(lo + chosen)
    if f0 < F0_MIN or f0 > F0_MAX:
        return 0.0
    return f0


def _analyze(samples, rate=ANALYSIS_RATE):
    n = len(samples)
    duration = n / float(rate)
    frame_len = max(32, int(round(rate * FRAME_SEC)))
    hop = max(16, int(round(rate * HOP_SEC)))
    lo = max(2, int(rate / F0_MAX))
    hi = min(frame_len - 4, int(rate / F0_MIN))
    frames = []
    for start in range(0, n - frame_len + 1, hop):
        seg = samples[start:start + frame_len]
        ss = 0
        for v in seg:
            ss += v * v
        rms = math.sqrt(ss / float(frame_len)) / 32768.0
        frames.append((start / float(rate), rms))
    if not frames:
        return None
    rms_sorted = sorted(f[1] for f in frames)
    p75 = rms_sorted[min(len(rms_sorted) - 1, int(len(rms_sorted) * 0.75))]
    thresh = max(0.006, p75 * 0.28)
    out = []
    voiced_f0 = []
    for t, rms in frames:
        f0 = 0.0
        if rms >= thresh:
            s0 = int(round(t * rate))
            seg = samples[s0:s0 + frame_len]
            f0 = _estimate_f0(seg, rate, lo, hi)
        out.append((t, rms, f0))
        if f0 > 0:
            voiced_f0.append(f0)
    return {
        "duration": duration,
        "frames": out,
        "global_f0": _median(voiced_f0),
    }


def _score_window(frames, start, dur, global_f0):
    total = 0
    f0s = []
    rms_sq = 0.0
    end = start + dur
    for t, rms, f0 in frames:
        if start - 1e-6 <= t < end:
            total += 1
            rms_sq += rms * rms
            if f0 > 0:
                f0s.append(f0)
    if total <= 0:
        return -1.0, {}
    voiced_ratio = len(f0s) / float(total)
    rms = math.sqrt(rms_sq / total)
    rms_db = 20.0 * math.log10(rms + 1e-9)
    med = _median(f0s) if f0s else 0.0
    if med > 0 and global_f0 > 0:
        pitch_dev = abs(math.log2(med / global_f0))
    else:
        pitch_dev = 0.35
    stability = 0.0
    if len(f0s) >= 2 and med > 0:
        good = sum(1 for f in f0s if abs(math.log2(f / med)) <= 0.25)
        stability = good / float(len(f0s))
    loud = max(0.0, min(1.0, (rms_db + 40.0) / 22.0))
    pitch_w = math.exp(-((pitch_dev / 0.20) ** 2))
    score = (
        (voiced_ratio ** 1.4)
        * (0.25 + 0.75 * pitch_w)
        * (0.45 + 0.55 * loud)
        * (0.65 + 0.35 * stability)
    )
    return score, {
        "voiced_ratio": round(voiced_ratio, 3),
        "rms_db": round(rms_db, 1),
        "f0_med": round(med, 1),
        "pitch_dev": round(pitch_dev, 3),
        "stability": round(stability, 3),
    }


def _choose_window(analysis, target_s):
    duration = analysis["duration"]
    if duration <= target_s + 0.03:
        return 0.0, {}
    max_start = duration - target_s
    frames = analysis["frames"]
    global_f0 = analysis["global_f0"]

    def scan(starts):
        best_start, best_score, best_info = 0.0, -1.0, {}
        for st in starts:
            st = max(0.0, min(max_start, st))
            score, info = _score_window(frames, st, target_s, global_f0)
            if score > best_score:
                best_start, best_score, best_info = st, score, info
        return best_start, best_info

    coarse = [i * 0.25 for i in range(int(max_start / 0.25) + 1)]
    if not coarse or coarse[-1] < max_start - 1e-6:
        coarse.append(max_start)
    best_start, best_info = scan(coarse)
    refine = [best_start + (i - 5) * 0.05 for i in range(11)]
    best_start, best_info = scan(refine)
    return best_start, best_info


def _trim_audio(src_path, dst_path, start_s, dur_s):
    ff = _find_tool(FFMPEG, "ffmpeg")
    if not ff:
        return False
    fade = min(0.02, max(0.005, dur_s / 10.0))
    fade_out = max(0.0, dur_s - fade)
    af = (
        "asetpts=PTS-STARTPTS,"
        f"afade=t=in:st=0:d={fade:.3f},"
        f"afade=t=out:st={fade_out:.3f}:d={fade:.3f}"
    )
    cmd = [
        ff, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start_s:.3f}", "-t", f"{dur_s:.4f}", "-i", str(src_path),
        "-vn", "-af", af, "-ac", "1", "-ar", str(TARGET_RATE),
        "-c:a", "pcm_s16le", "-f", "wav", str(dst_path),
    ]
    try:
        p = subprocess.run(
            cmd, capture_output=True, timeout=120, env=build_env(), creationflags=NO_WINDOW
        )
    except Exception as e:
        log.warning("参考音色裁切失败: %s (%s)", src_path, e)
        return False
    if p.returncode != 0:
        err = (p.stderr or b"").decode("utf-8", errors="replace").strip()
        log.warning("参考音色裁切失败: %s rc=%s %s", src_path, p.returncode, err[:300])
        return False
    try:
        if not (dst_path.is_file() and dst_path.stat().st_size > 512):
            return False
    except OSError:
        return False
    if not _wav_is_audible(dst_path):
        log.warning("参考音色裁切结果疑似静音，已放弃裁切并回退原文件: %s", src_path)
        return False
    return True


def _wav_is_audible(path, min_rms=0.002):
    """检查裁切后的 WAV 不是静音（防止滤镜时间轴错误导致全零音频）。"""
    try:
        import wave
        with wave.open(str(path), "rb") as w:
            n = w.getnframes()
            if n <= 0:
                return False
            raw = w.readframes(n)
        if len(raw) < 2:
            return False
        samples = array("h")
        samples.frombytes(raw[: len(raw) // 2 * 2])
        if sys.byteorder != "little":
            samples.byteswap()
        if not samples:
            return False
        step = max(1, len(samples) // 32000)
        ss = 0.0
        cnt = 0
        for i in range(0, len(samples), step):
            v = samples[i] / 32768.0
            ss += v * v
            cnt += 1
        return (ss / max(1, cnt)) ** 0.5 >= min_rms
    except Exception:
        return False


def _cache_key(path, target_s):
    try:
        st = Path(path).stat()
        sig = f"{Path(path).name}:{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        sig = str(path)
    raw = f"v{PREP_VERSION}|{sig}|{target_s:.4f}|{TARGET_RATE}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _prune_cache():
    try:
        files = [p for p in PREP_DIR.glob("*.wav") if p.is_file()]
        if len(files) <= MAX_CACHE_FILES:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        for p in files[: len(files) - MAX_CACHE_FILES]:
            try:
                key = p.stem
                p.unlink(missing_ok=True)
                p.with_suffix(".json").unlink(missing_ok=True)
                for rm in PREP_DIR.glob(f"{key}.v*.refmod.safetensors"):
                    rm.unlink(missing_ok=True)
            except OSError:
                pass
    except Exception:
        pass


def build_voice_refmod(prepared_path, cache_key):
    """把已裁切的参考音频预编码为 Tela RefMod（更强的音色隐式条件）。

    失败时返回 None，渲染仍可退回普通 --ref 音色参考。
    """
    if not prepared_path or not cache_key:
        return None
    out = PREP_DIR / f"{cache_key}.v{REFMOD_VERSION}.refmod.safetensors"
    if out.is_file():
        try:
            if out.stat().st_size > 1024:
                return out
        except OSError:
            pass
    tela = Path(TELA)
    if not tela.is_file():
        return None
    with _REFMOD_LOCK:
        if out.is_file():
            try:
                if out.stat().st_size > 1024:
                    return out
            except OSError:
                pass
        PREP_DIR.mkdir(parents=True, exist_ok=True)
        tmp = PREP_DIR / f".{cache_key}.{uuid.uuid4().hex[:8]}.rm.tmp.safetensors"
        cmd = [
            str(tela), "refmod", "--ref", str(prepared_path), "-o", str(tmp),
            "--quant", "vae-video-dec=int8",
        ]
        try:
            p = subprocess.run(
                cmd, capture_output=True, timeout=300, env=build_env(), creationflags=NO_WINDOW
            )
            if p.returncode != 0 or not tmp.is_file() or tmp.stat().st_size <= 1024:
                err = (p.stderr or b"").decode("utf-8", errors="replace").strip()
                log.warning("参考音色 RefMod 生成失败，退回普通音色参考: rc=%s %s", p.returncode, err[:300])
                return None
            os.replace(tmp, out)
            log.info("参考音色 RefMod 生成完成: %s (%.1f KB)", out.name, out.stat().st_size / 1024.0)
            return out
        except Exception as e:
            log.warning("参考音色 RefMod 生成失败，退回普通音色参考: %s", e)
            return None
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def prepare_voice_ref(path, frames):
    """把参考音频处理成适合当前片段时长的音色参考。

    返回 dict: {
      "path": Path,            # 送入 Tela 的音频（失败时回退原文件）
      "prepared": bool,        # 是否已自动挑选并裁切
      "start": float,          # 选取起点（秒）
      "duration": float,       # 送入 Tela 的参考时长（秒）
      "source_duration": float,
      "info": {...}
    }
    """
    src = Path(path)
    target_s = round_up_frames(frames) / 24.0
    result = {
        "path": src,
        "prepared": False,
        "start": 0.0,
        "duration": target_s,
        "source_duration": 0.0,
        "info": {},
    }
    if not src.is_file() or target_s <= 0:
        return result

    with _PREP_LOCK:
        key = _cache_key(src, target_s)
        out_wav = PREP_DIR / f"{key}.wav"
        meta_path = PREP_DIR / f"{key}.json"
        if out_wav.is_file():
            if not _wav_is_audible(out_wav):
                try:
                    out_wav.unlink(missing_ok=True)
                    meta_path.unlink(missing_ok=True)
                except OSError:
                    pass
            else:
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
                except Exception:
                    meta = {}
                result.update({
                    "path": out_wav,
                    "prepared": True,
                    "cache_key": key,
                    "start": float(meta.get("start", 0.0)),
                    "duration": float(meta.get("duration", target_s)),
                    "source_duration": float(meta.get("source_duration", 0.0)),
                    "info": meta,
                })
                return result

        samples = _decode_mono(src, ANALYSIS_RATE)
        if samples is None:
            return result
        analysis = _analyze(samples, ANALYSIS_RATE)
        if not analysis:
            return result
        source_duration = analysis["duration"]
        result["source_duration"] = source_duration
        start_s, info = _choose_window(analysis, target_s)
        dur_s = min(target_s, max(0.05, source_duration - start_s))
        PREP_DIR.mkdir(parents=True, exist_ok=True)
        tmp = PREP_DIR / f".{key}.{uuid.uuid4().hex[:8]}.tmp.wav"
        try:
            ok = _trim_audio(src, tmp, start_s, dur_s)
            if not ok:
                return result
            os.replace(tmp, out_wav)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        meta = {
            "version": PREP_VERSION,
            "source": src.name,
            "source_duration": round(source_duration, 3),
            "target_seconds": round(target_s, 3),
            "start": round(start_s, 3),
            "duration": round(dur_s, 3),
            "global_f0": round(analysis.get("global_f0", 0.0), 1),
            "window": info,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        try:
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
        _prune_cache()
        log.info(
            "参考音色预处理: %s 原长 %.2fs → 选取 %.2f-%.2fs（%.2fs, F0 %.0f→%.0fHz, 有声 %.0f%%）送入渲染",
            src.name,
            source_duration,
            start_s,
            start_s + dur_s,
            dur_s,
            float(meta["global_f0"]),
            float(info.get("f0_med", 0.0)),
            float(info.get("voiced_ratio", 0.0)) * 100.0,
        )
        result.update({
            "path": out_wav,
            "prepared": True,
            "cache_key": key,
            "start": round(start_s, 3),
            "duration": round(dur_s, 3),
            "info": meta,
        })
        return result
