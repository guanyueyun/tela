# -*- coding: utf-8 -*-
"""音色提取的人声处理：轻度降噪（ffmpeg + RNNoise）与 Demucs 深度人声分离（可选组件）。"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

from .config import NO_WINDOW, VOICE_SEP_DIR
from .logging_setup import get_logger
from .utils import build_env

log = get_logger("voice_sep")

CLEAN_MODES = ("off", "light", "deep")
DEFAULT_CLEAN_MODE = "light"
RUNTIME_DIR = VOICE_SEP_DIR / "pylib"
MODEL_DIR = VOICE_SEP_DIR / "models"
CACHE_DIR = VOICE_SEP_DIR / "cache"
TEMP_DIR = VOICE_SEP_DIR / "tmp"
RNNOISE_PATH = VOICE_SEP_DIR / "rnnoise" / "sh.rnnn"
RUNTIME_READY_MARKER = VOICE_SEP_DIR / "runtime.ready"
RNNOISE_URL = (
    "https://raw.githubusercontent.com/GregorR/rnnoise-models/master/"
    "somnolent-hogwash-2018-09-01/sh.rnnn"
)
DEMUCS_MODEL = "htdemucs"

_INSTALL_LOCK = threading.Lock()
_INSTALLING = False
_RNNOISE_LOCK = threading.Lock()


class NoAudioError(ValueError):
    """媒体文件不含音频轨道。"""


def normalize_clean_mode(raw):
    """规范化降噪模式：off / light / deep（空值沿用旧行为 off）。"""
    text = "" if raw is None else str(raw).strip().lower()
    if text in ("", "off", "none", "0", "false", "no", "raw"):
        return "off"
    if text in ("light", "clean", "fast", "noise"):
        return "light"
    if text in ("deep", "demucs", "vocal", "separate", "full"):
        return "deep"
    raise ValueError("降噪模式无效，可选：off / light / deep")


def _runtime_ready():
    return (
        RUNTIME_READY_MARKER.is_file()
        and (RUNTIME_DIR / "torch").is_dir()
        and (RUNTIME_DIR / "demucs").is_dir()
    )


def _is_installing():
    with _INSTALL_LOCK:
        return _INSTALLING


def voice_sep_status():
    return {
        "default_mode": DEFAULT_CLEAN_MODE,
        "deep_available": _runtime_ready(),
        "deep_installing": _is_installing(),
        "deep_dir": str(VOICE_SEP_DIR),
    }


def _python_exe():
    exe = Path(sys.executable)
    if exe.name.lower().startswith("pythonw"):
        cand = exe.with_name("python.exe")
        if cand.is_file():
            exe = cand
    return str(exe)


def ensure_rnnoise_model():
    """确保 RNNoise 模型位于 D 盘缓存目录；下载失败返回 None（降级为纯 afftdn）。"""
    try:
        if RNNOISE_PATH.is_file() and RNNOISE_PATH.stat().st_size > 100000:
            return RNNOISE_PATH
    except OSError:
        pass
    with _RNNOISE_LOCK:
        try:
            if RNNOISE_PATH.is_file() and RNNOISE_PATH.stat().st_size > 100000:
                return RNNOISE_PATH
        except OSError:
            pass
        try:
            RNNOISE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = RNNOISE_PATH.with_name(RNNOISE_PATH.name + f".{uuid.uuid4().hex[:6]}.tmp")
            req = urllib.request.Request(RNNOISE_URL, headers={"User-Agent": "TelaStudio/1.0"})
            t0 = time.time()
            with urllib.request.urlopen(req, timeout=30) as resp, open(tmp, "wb") as f:
                shutil.copyfileobj(resp, f, length=64 * 1024)
            size = tmp.stat().st_size
            if size <= 100000:
                raise ValueError(f"模型文件过小（{size} 字节）")
            tmp.replace(RNNOISE_PATH)
            log.info("RNNoise 模型下载完成: %s (%d 字节, %.2fs)", RNNOISE_PATH, size, time.time() - t0)
            return RNNOISE_PATH
        except Exception as e:
            log.warning("RNNoise 模型下载失败，将仅使用 FFT 降噪: %s", e)
            try:
                if "tmp" in locals():
                    Path(tmp).unlink(missing_ok=True)
            except OSError:
                pass
            return None


def _filter_path(path):
    """转义为 ffmpeg 滤镜参数中的文件路径。"""
    text = str(path).replace("\\", "/")
    text = text.replace(":", "\\:").replace("'", "\\'")
    return "'" + text + "'"


def _voice_post_filter(trim_af=""):
    """人声后处理滤镜链：高通/低通 + RNNoise + 响度归一化。

    与手工验证过的“干净音色”流程保持一致：有 RNNoise 模型时不再叠加 afftdn，
    因为 afftdn 的噪声跟踪会引入可听见的频谱波动/杂音；仅在 RNNoise 不可用时用 afftdn 兜底。
    """
    parts = []
    if trim_af:
        parts.append(trim_af)
    parts += ["highpass=f=80", "lowpass=f=12000"]
    model = ensure_rnnoise_model()
    if model:
        parts += [
            "aresample=48000",
            "aformat=channel_layouts=mono",
            "arnndn=m=" + _filter_path(model),
            "aresample=44100",
        ]
    else:
        parts.append("afftdn=nr=12:nf=-45:tn=1")
    parts.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    return ",".join(parts)


def _light_filter(trim_af=""):
    return _voice_post_filter(trim_af=trim_af)


def _deep_filter():
    return _voice_post_filter()


def _short_text(text, limit=220):
    one = " ".join(str(text or "").split())
    return one if len(one) <= limit else one[: limit - 3] + "..."


def _run_ffmpeg_cmd(cmd, timeout, label):
    t0 = time.time()
    log.debug("%s 命令: %s", label, " ".join(str(x) for x in cmd))
    try:
        p = subprocess.run(
            cmd, capture_output=True, timeout=timeout, env=build_env(), creationflags=NO_WINDOW
        )
    except subprocess.TimeoutExpired:
        log.error("%s 超时（%ss）", label, timeout)
        raise ValueError("提取超时，请缩短媒体时长或时间范围")
    except OSError as e:
        raise ValueError(f"{label}失败：{e}")
    if p.returncode != 0:
        msg = (p.stderr or b"").decode("utf-8", errors="replace").strip()
        low = msg.lower()
        log.error("%s 失败 rc=%s stderr=%s", label, p.returncode, _short_text(msg, 800))
        if "matches no streams" in low or "does not contain any stream" in low:
            raise NoAudioError("该文件没有音频轨道，无法提取音色")
        last = msg.splitlines()[-1] if msg else f"ffmpeg 退出码 {p.returncode}"
        raise ValueError(f"{label}失败：{last}")
    log.info("%s 完成: 耗时=%.2fs", label, time.time() - t0)


def _demucs_env():
    env = build_env()
    prev_pp = env.get("PYTHONPATH") or ""
    env["PYTHONPATH"] = str(RUNTIME_DIR) + (os.pathsep + prev_pp if prev_pp else "")
    # 所有模型与缓存强制落在 D 盘组件目录内
    env["TORCH_HOME"] = str(MODEL_DIR)
    env["XDG_CACHE_HOME"] = str(CACHE_DIR)
    env["HF_HOME"] = str(CACHE_DIR / "hf")
    env["PIP_CACHE_DIR"] = str(VOICE_SEP_DIR / "pip_cache")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _deep_separate(ffmpeg, src_path, target_path, trim_af):
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = TEMP_DIR / ("deep_" + uuid.uuid4().hex[:10])
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        trim_wav = tmp / "input.wav"
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src_path)]
        if trim_af:
            cmd += ["-af", trim_af]
        cmd += [
            "-map", "0:a:0", "-vn", "-ac", "2", "-ar", "44100",
            "-c:a", "pcm_s16le", "-f", "wav", str(trim_wav),
        ]
        _run_ffmpeg_cmd(cmd, 300, "音轨截取")

        outdir = tmp / "out"
        outdir.mkdir(parents=True, exist_ok=True)
        demucs_cmd = [
            _python_exe(), "-m", "demucs", "--two-stems", "vocals",
            "-n", DEMUCS_MODEL, "--device", "cpu", "-o", str(outdir), str(trim_wav),
        ]
        log.info("Demucs 深度人声分离开始: 输入=%s 时长文件=%s", src_path, trim_wav.stat().st_size)
        t0 = time.time()
        try:
            p = subprocess.run(
                demucs_cmd, capture_output=True, timeout=1800,
                env=_demucs_env(), creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            log.error("Demucs 分离超时（1800s）")
            raise RuntimeError("Demucs 分离超时，请缩短提取时长")
        except OSError as e:
            raise RuntimeError(f"无法启动 Demucs：{e}")
        if p.returncode != 0:
            err = (p.stderr or b"").decode("utf-8", errors="replace").strip()
            out = (p.stdout or b"").decode("utf-8", errors="replace").strip()
            log.error("Demucs 失败 rc=%s stdout=%s stderr=%s",
                      p.returncode, _short_text(out[-1000:], 500), _short_text(err[-1500:], 800))
            lines = [ln for ln in (err or out).splitlines() if ln.strip()]
            last = lines[-1] if lines else f"退出码 {p.returncode}"
            raise RuntimeError("Demucs 分离失败：" + _short_text(last, 180))
        vocal = outdir / DEMUCS_MODEL / trim_wav.stem / "vocals.wav"
        if not vocal.is_file():
            found = list(outdir.rglob("vocals.wav"))
            if not found:
                raise RuntimeError("Demucs 未生成人声轨")
            vocal = found[0]
        log.info("Demucs 深度人声分离完成: 耗时=%.2fs 人声轨大小=%.1fKB",
                 time.time() - t0, vocal.stat().st_size / 1024)

        post_af = _deep_filter()
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(vocal),
            "-af", post_af, "-map", "0:a:0", "-vn",
            "-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le", "-f", "wav", str(target_path),
        ]
        _run_ffmpeg_cmd(cmd, 300, "人声后处理")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _trim_filter(start_s, end_s):
    if start_s is None and end_s is None:
        return ""
    parts = []
    if start_s is not None:
        parts.append(f"start={start_s:.3f}")
    if end_s is not None:
        parts.append(f"end={end_s:.3f}")
    return "atrim=" + ":".join(parts) + ",asetpts=PTS-STARTPTS"


def process_audio(ffmpeg, src_path, target_path, start_s, end_s, clean_mode):
    """按模式把音轨提取/处理为单声道 44.1kHz WAV，返回 (实际模式, 回退提示或 None)。"""
    mode = normalize_clean_mode(clean_mode)
    trim_af = _trim_filter(start_s, end_s)
    warning = None

    if mode == "deep":
        if not _runtime_ready():
            warning = "深度人声分离组件未安装，已自动回退到轻度降噪"
            log.warning("%s，源文件=%s", warning, src_path)
            mode = "light"
        else:
            log.info("音色提取使用深度人声分离: %s start=%s end=%s", src_path, start_s, end_s)
            try:
                _deep_separate(ffmpeg, src_path, target_path, trim_af)
                return "deep", None
            except NoAudioError:
                raise
            except Exception as e:
                log.exception("深度人声分离失败，回退到轻度降噪")
                warning = "深度人声分离失败，已自动回退到轻度降噪：" + _short_text(e, 160)
                mode = "light"
                try:
                    Path(target_path).unlink(missing_ok=True)
                except OSError:
                    pass

    if mode == "light":
        log.info("音色提取使用轻度降噪: %s start=%s end=%s", src_path, start_s, end_s)
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src_path),
            "-af", _light_filter(trim_af), "-map", "0:a:0", "-vn",
            "-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le", "-f", "wav", str(target_path),
        ]
        _run_ffmpeg_cmd(cmd, 300, "音频提取")
        return "light", warning

    log.info("音色提取使用原始音轨（未降噪）: %s start=%s end=%s", src_path, start_s, end_s)
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src_path)]
    if trim_af:
        cmd += ["-af", trim_af]
    cmd += [
        "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "44100",
        "-c:a", "pcm_s16le", "-f", "wav", str(target_path),
    ]
    _run_ffmpeg_cmd(cmd, 300, "音频提取")
    return "off", warning


def _run_pip(args, timeout=1500):
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    env = build_env()
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PIP_CACHE_DIR"] = str(VOICE_SEP_DIR / "pip_cache")
    cmd = [
        _python_exe(), "-m", "pip", "install", "--disable-pip-version-check",
        "--quiet", "--target", str(RUNTIME_DIR), "--upgrade",
    ] + list(args)
    log.info("深度分离组件安装步骤: %s", " ".join(str(x) for x in args))
    t0 = time.time()
    try:
        p = subprocess.run(
            cmd, capture_output=True, timeout=timeout, env=env, creationflags=NO_WINDOW
        )
    except subprocess.TimeoutExpired:
        raise ValueError("深度分离组件安装超时，请检查网络后重试")
    except OSError as e:
        raise ValueError(f"无法启动 pip 安装深度分离组件：{e}")
    if p.returncode != 0:
        err = (p.stderr or b"").decode("utf-8", errors="replace").strip()
        out = (p.stdout or b"").decode("utf-8", errors="replace").strip()
        log.error("深度分离组件安装失败 rc=%s stderr=%s", p.returncode, _short_text(err[-2000:], 1000))
        lines = [ln for ln in (err or out).splitlines() if ln.strip()]
        last = lines[-1] if lines else f"pip 退出码 {p.returncode}"
        raise ValueError("深度分离组件安装失败：" + _short_text(last, 200))
    log.info("深度分离组件安装步骤完成: 耗时=%.1fs 参数=%s", time.time() - t0, " ".join(str(x) for x in args))


def install_deep_component():
    """将 Demucs 深度分离运行时安装到 D 盘缓存目录（约 1GB）。"""
    global _INSTALLING
    if _runtime_ready():
        return voice_sep_status()
    with _INSTALL_LOCK:
        if _INSTALLING:
            raise ValueError("深度分离组件正在安装中，请稍候")
        _INSTALLING = True
    try:
        log.info("开始安装音色深度分离组件: %s", VOICE_SEP_DIR)
        for d in (VOICE_SEP_DIR, RUNTIME_DIR, MODEL_DIR, CACHE_DIR, TEMP_DIR):
            d.mkdir(parents=True, exist_ok=True)
        try:
            RUNTIME_READY_MARKER.unlink(missing_ok=True)
        except OSError:
            pass
        steps = [
            ["--index-url", "https://download.pytorch.org/whl/cpu", "torch", "torchaudio"],
            ["--no-deps", "demucs"],
            ["--no-deps", "einops", "huggingface-hub", "julius", "lameenc",
             "pyyaml", "safetensors", "sphn", "tqdm"],
            ["--no-deps", "numpy", "scipy", "requests", "urllib3",
             "charset-normalizer", "idna", "certifi", "packaging"],
        ]
        for args in steps:
            _run_pip(args)
        env = _demucs_env()
        try:
            p = subprocess.run(
                [_python_exe(), "-c", "import torch, torchaudio, demucs; print(torch.__version__)"],
                capture_output=True, timeout=180, env=env, creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            raise ValueError("深度分离组件安装后校验超时")
        if p.returncode != 0:
            err = (p.stderr or b"").decode("utf-8", errors="replace").strip()
            log.error("深度分离组件导入校验失败: %s", _short_text(err[-1500:], 800))
            raise ValueError("深度分离组件安装后校验失败：" + _short_text(err.splitlines()[-1] if err else "", 180))
        marker = {
            "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "torch": ((p.stdout or b"").decode("utf-8", errors="replace").strip()),
            "model": DEMUCS_MODEL,
        }
        RUNTIME_READY_MARKER.write_text(
            json.dumps(marker, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        log.info("深度分离组件安装完成: %s", RUNTIME_READY_MARKER)
    finally:
        with _INSTALL_LOCK:
            _INSTALLING = False
    return voice_sep_status()
