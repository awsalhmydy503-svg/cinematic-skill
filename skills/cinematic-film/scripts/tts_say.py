#!/usr/bin/env python3
"""Record every take in script.json with a local or CLI voice (macOS, Linux, Windows + Arabic).

  python3 tts_say.py --project my-film                                  # auto-detect: say / edge-tts / espeak-ng / Windows SAPI
  python3 tts_say.py --project my-film --edge-voice ar-SA-HamedNeural   # free Arabic neural voice (requires: pip install edge-tts)
  python3 tts_say.py --project my-film --voice Daniel --rate 165        # macOS say / espeak-ng
  python3 tts_say.py --project my-film --cmd 'piper -m ar_JO-kareem-medium.onnx -f {out} < {txt}'

--cmd runs any command-line TTS once per take: {txt} is a UTF-8 text file with the take's lines
(one per paragraph), {out} the WAV it must write. Writes audio/takes/<take>.wav.
"""
import argparse
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import tempfile


def run(cmd, shell=False):
    r = subprocess.run(cmd, capture_output=True, text=True, shell=shell, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        sys.exit(f"FAILED: {cmd if shell else ' '.join(map(str, cmd))}\n{r.stderr[-1500:]}")
    return r.stdout


def to_wav(src, dst):
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-ar", "48000", "-ac", "1", str(dst)])


def concat_wavs(parts, dst):
    """Concatenate WAV files with ffmpeg concat demuxer (works on Windows/Linux/macOS)."""
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        for p in parts:
            safe = str(p).replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{safe}'\n")
        list_file = f.name
    try:
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", list_file, "-ar", "48000", "-ac", "1", str(dst)])
    finally:
        try:
            os.unlink(list_file)
        except OSError:
            pass


def make_silence(ms, dst):
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
         "-t", f"{ms / 1000.0:.3f}", str(dst)])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    ap.add_argument("--voice", default=None, help="say / espeak-ng / Windows SAPI voice name")
    ap.add_argument("--edge-voice", default=None, help="edge-tts voice (e.g. ar-SA-HamedNeural, ar-EG-ShakirNeural)")
    ap.add_argument("--rate", type=int, default=165, help="words per minute (documentary pace is 150-170)")
    ap.add_argument("--pause", type=int, default=650, help="pause between lines, ms (split_takes.py cuts there)")
    ap.add_argument("--cmd", default=None, help="any TTS command with {txt} and {out} placeholders")
    ap.add_argument("--only", default="", help="comma-separated take names to (re)record")
    a = ap.parse_args()

    proj = pathlib.Path(a.project)
    script = json.loads((proj / "script.json").read_text(encoding="utf-8"))
    tdir = proj / "audio" / "takes"; tdir.mkdir(parents=True, exist_ok=True)
    only = {x.strip() for x in a.only.split(",") if x.strip()}

    has_edge = bool(shutil.which("edge-tts"))
    has_ps = platform.system() == "Windows" and bool(shutil.which("powershell"))

    if a.cmd:
        engine = "cmd"
    elif a.edge_voice:
        if not has_edge:
            sys.exit("edge-tts not found. Install it with: pip install edge-tts")
        engine = "edge"
    elif shutil.which("say"):
        engine = "say"
    elif shutil.which("espeak-ng"):
        engine = "espeak-ng"
    elif has_ps:
        engine = "win_sapi"
    elif has_edge:
        engine = "edge"
    else:
        sys.exit("no local voice: install edge-tts (pip install edge-tts) or espeak-ng or pass --cmd for Piper TTS")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        sil = tmp / "silence.wav"
        if engine in ("edge", "win_sapi"):
            make_silence(a.pause, sil)

        for take in script["takes"]:
            name = take["take"]
            if only and name not in only:
                continue
            lines = [l["spoken"].strip() for l in take["lines"]]
            out = tdir / f"{name}.wav"

            if engine == "say":
                text = f" [[slnc {a.pause}]] ".join(lines)
                raw = tmp / f"{name}.aiff"
                cmd = ["say", "-r", str(a.rate), "-o", str(raw)] + (["-v", a.voice] if a.voice else []) + [text]
                run(cmd); to_wav(raw, out)
            elif engine == "espeak-ng":
                ssml = "<speak>" + f"<break time='{a.pause}ms'/>".join(lines) + "</speak>"
                raw = tmp / f"{name}.wav"
                cmd = ["espeak-ng", "-m", "-s", str(a.rate), "-w", str(raw)] + (["-v", a.voice] if a.voice else []) + [ssml]
                run(cmd); to_wav(raw, out)
            elif engine == "edge":
                import time as _time
                voice = a.edge_voice or a.voice or "ar-SA-HamedNeural"
                rate_pct = int(round((a.rate - 165) / 165.0 * 100))
                rate_arg = f"{rate_pct:+d}%"
                parts = []
                for idx, line_txt in enumerate(lines):
                    mp3 = tmp / f"{name}_{idx}.mp3"
                    wav = tmp / f"{name}_{idx}.wav"
                    ok = False
                    last_err = ""
                    for attempt in range(1, 4):
                        r = subprocess.run(
                            ["edge-tts", "--voice", voice, f"--rate={rate_arg}", "--text", line_txt, "--write-media", str(mp3)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90
                        )
                        if r.returncode == 0 and mp3.exists() and mp3.stat().st_size > 100:
                            ok = True
                            break
                        last_err = (r.stderr or r.stdout)[-300:]
                        _time.sleep(2 * attempt)
                    if ok:
                        to_wav(mp3, wav)
                    else:
                        # Offline fallback: generate timed silent scratch clip (~0.45s per word, min 3.0s)
                        # so build_video never stalls on network TimeoutError.
                        est = max(3.0, len(line_txt.split()) * 0.45)
                        print(f"[tts_say] WARN: edge-tts timed out on {name}[{idx}] ({last_err.strip()[:80]}); using {est:.1f}s silent placeholder.", file=sys.stderr)
                        make_silence(int(est * 1000), wav)
                    parts.append(wav)
                    if idx < len(lines) - 1:
                        parts.append(sil)
                concat_wavs(parts, out)
            elif engine == "win_sapi":
                parts = []
                for idx, line_txt in enumerate(lines):
                    txt_file = tmp / f"{name}_{idx}.txt"
                    txt_file.write_text(line_txt, encoding="utf-8")
                    raw = tmp / f"{name}_{idx}_raw.wav"
                    wav = tmp / f"{name}_{idx}.wav"
                    ps_voice = f"$s.SelectVoice('{a.voice}');" if a.voice else ""
                    ps_rate = max(-10, min(10, int(round((a.rate - 165) / 20.0))))
                    ps = (
                        f"Add-Type -AssemblyName System.Speech; "
                        f"$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                        f"{ps_voice} $s.Rate = {ps_rate}; "
                        f"$t = Get-Content -Raw -Encoding UTF8 '{str(txt_file)}'; "
                        f"$s.SetOutputToWaveFile('{str(raw)}'); $s.Speak($t); $s.Dispose();"
                    )
                    run(["powershell", "-NoProfile", "-Command", ps])
                    to_wav(raw, wav)
                    parts.append(wav)
                    if idx < len(lines) - 1:
                        parts.append(sil)
                concat_wavs(parts, out)
            else:
                txt = tmp / f"{name}.txt"; txt.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
                raw = tmp / f"{name}_raw.wav"
                run(a.cmd.format(txt=str(txt), out=str(raw)), shell=True)
                to_wav(raw, out)

            dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)]))
            print(f"{name:<20} {len(lines)} lines  {dur:5.1f}s  -> {out}")


if __name__ == "__main__":
    main()
