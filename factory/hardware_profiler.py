"""Cross-platform hardware profiler recommending the safest production mode."""
from __future__ import annotations

import importlib
import os
import pathlib
import platform
import shutil
import subprocess


def _ram_gb() -> float | None:
    try:
        if hasattr(os, "sysconf"):
            return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (1024 ** 3), 1)
    except Exception:
        pass
    if platform.system() == "Windows":
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"],
                capture_output=True, text=True, timeout=5
            ).stdout.strip()
            if out.isdigit():
                return round(int(out) / (1024 ** 3), 1)
        except Exception:
            pass
    return None


def _gpu_info() -> dict:
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5
            ).stdout.strip()
            if out:
                name, vram_mb = [x.strip() for x in out.splitlines()[0].split(",", 1)]
                return {"available": True, "name": name, "vram_gb": round(float(vram_mb) / 1024.0, 1)}
        except Exception:
            pass
    return {"available": False, "name": "مدمج / غير مكتشف", "vram_gb": 0.0}


def profile(base_dir: pathlib.Path | str = ".") -> dict:
    disk = shutil.disk_usage(str(base_dir))
    free_gb = round(disk.free / (1024 ** 3), 1)
    ram = _ram_gb()
    gpu = _gpu_info()
    deps = {}
    for mod in ("skia", "numpy", "PIL", "arabic_reshaper", "bidi", "fastapi", "uvicorn"):
        try:
            importlib.import_module(mod)
            deps[mod] = True
        except Exception:
            deps[mod] = False
    deps["ffmpeg"] = bool(shutil.which("ffmpeg"))
    deps["ffprobe"] = bool(shutil.which("ffprobe"))
    deps["edge_tts"] = bool(shutil.which("edge-tts"))

    if gpu["vram_gb"] >= 12 and (ram or 0) >= 16 and free_gb >= 40:
        rec_mode = "4"
        rec_label = "الوضع 4 — توليد فيديو محلي كامل"
        workers = 2
    elif gpu["vram_gb"] >= 6 and (ram or 0) >= 12:
        rec_mode = "3"
        rec_label = "الوضع 3 — تحريك 3D خفيف أو وضع 2.5 الهجين"
        workers = 2
    elif (ram or 0) >= 8:
        rec_mode = "2"
        rec_label = "الوضع 2 — بصري خفيف (Skia 2.5D) — الأنسب والأسرع"
        workers = 2
    else:
        rec_mode = "2"
        rec_label = "الوضع 2/1 — إنتاج سردي وصور ثابتة بوضع اقتصادي"
        workers = 1

    return {
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "cpu_cores": os.cpu_count() or 1,
        "ram_gb": ram,
        "free_disk_gb": free_gb,
        "gpu": gpu,
        "dependencies": deps,
        "recommended_mode": rec_mode,
        "recommended_label": rec_label,
        "recommended_workers": workers,
    }
