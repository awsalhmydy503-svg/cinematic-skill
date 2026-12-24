"""Sequential checkpointed job queue connecting SQLite to cinematic-skill scripts.
Tuned for Windows 10 / 7.9 GB RAM / 4 cores: sequential execution & --workers 1.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

from factory.db import DEFAULT_DB, ROOT, connect, list_scenes_with_shots, now_iso
from factory.license_guard import audit_episode, write_credits_markdown
from factory.scene_generator import generate_scene_py

SCRIPTS_DIR = ROOT / "skills" / "cinematic-film" / "scripts"


def enqueue(job_type: str, episode_id: int | None = None, shot_id: int | None = None,
            payload: dict | None = None, max_attempts: int = 3,
            db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    ts = now_iso()
    with connect(db_path) as conn:
        cur = conn.execute(
            """INSERT INTO jobs (episode_id, shot_id, job_type, status, max_attempts, payload_json, created_at, updated_at)
               VALUES (?, ?, ?, 'pending', ?, ?, ?, ?)""",
            (episode_id, shot_id, job_type, max_attempts, json.dumps(payload or {}, ensure_ascii=False), ts, ts),
        )
        if shot_id:
            conn.execute("UPDATE shots SET status='queued' WHERE id=?", (shot_id,))
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_jobs(limit: int = 50, db_path: pathlib.Path | str = DEFAULT_DB) -> list[dict]:
    with connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def retry_job(job_id: int, db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE jobs SET status='pending', error_text='', updated_at=? WHERE id=?",
            (now_iso(), job_id),
        )
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        raise ValueError(f"Job {job_id} not found")
    return dict(row)


def save_checkpoint(job_id: int, checkpoint: dict, log_line: str = "", db_path: pathlib.Path | str = DEFAULT_DB) -> None:
    with connect(db_path) as conn:
        prev = conn.execute("SELECT log_text FROM jobs WHERE id=?", (job_id,)).fetchone()
        log = ((prev["log_text"] + "\n") if prev and prev["log_text"] else "") + log_line if log_line else (prev["log_text"] if prev else "")
        conn.execute(
            "UPDATE jobs SET checkpoint_json=?, log_text=?, updated_at=? WHERE id=?",
            (json.dumps(checkpoint, ensure_ascii=False), log.strip(), now_iso(), job_id),
        )


def _run_py(script_name: str, args: list[str], timeout: int = 1800) -> str:
    cmd = [sys.executable, str(SCRIPTS_DIR / script_name)] + args
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"{script_name} failed:\n{(r.stderr or r.stdout)[-1200:]}")
    return (r.stdout or "").strip()


def _export_script_json(episode_id: int, db_path: pathlib.Path | str) -> dict:
    """Export script.json using integer line IDs (1, 2, 3...) required by engine.py & split_takes.py."""
    with connect(db_path) as conn:
        ep = conn.execute("SELECT * FROM episodes WHERE id=?", (episode_id,)).fetchone()
        if not ep:
            raise ValueError(f"Episode {episode_id} not found")
        proj = conn.execute("SELECT * FROM projects WHERE id=?", (ep["project_id"],)).fetchone()
    scenes = list_scenes_with_shots(episode_id, db_path=db_path)
    takes = []
    line_id = 1
    for sc in scenes:
        lines = []
        for sh in sc["shots"]:
            txt = (sh["narration_line"] or "").strip()
            if not txt:
                continue
            lines.append({
                "id": line_id,
                "text": txt,
                "spoken": txt,
                "hero": sh["hero_type"],
                "typed": "",
                "gap_after": 0.55,
            })
            line_id += 1
        if lines:
            takes.append({
                "take": f"T{sc['scene_number']:02d}_scene",
                "lines": lines,
            })
    if not takes:
        raise ValueError("لا توجد لقطات تحتوي على نص منطوق لتصدير script.json.")
    ws = pathlib.Path(ep["workspace_path"])
    ws.mkdir(parents=True, exist_ok=True)
    out = ws / "script.json"
    data = {
        "title": f"{proj['title']} — {ep['title']}",
        "look": proj["look"],
        "language": proj["language"],
        "takes": takes,
    }
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"script_path": str(out), "takes": len(takes), "lines": line_id - 1}


def _build_video_pipeline(job_id: int, episode_id: int, payload: dict, db_path: pathlib.Path | str) -> dict:
    """One-click end-to-end build pipeline (safe for 7.9 GB RAM: workers=1)."""
    quality = payload.get("quality", "draft")
    size = "1920x1080" if quality == "final" else "1280x720"
    style = payload.get("caption_style", "clean")
    edge_voice = payload.get("edge_voice", "ar-SA-HamedNeural")

    with connect(db_path) as conn:
        ep = conn.execute("SELECT * FROM episodes WHERE id=?", (episode_id,)).fetchone()
        if not ep:
            raise ValueError(f"Episode {episode_id} not found")
    ws = str(ep["workspace_path"])
    ws_path = pathlib.Path(ws)
    (ws_path / "out").mkdir(parents=True, exist_ok=True)

    exp = _export_script_json(episode_id, db_path)
    save_checkpoint(job_id, {"step": "1_script", **exp}, f"[1/7] Exported script.json ({exp['lines']} lines)", db_path)

    audit = audit_episode(episode_id, db_path=db_path)
    write_credits_markdown(episode_id, ws_path / "credits.md", db_path)
    if not audit["ok"]:
        raise RuntimeError(f"License Guard blocked export: {audit['blocked_count']} non-commercial/unknown asset(s).")
    save_checkpoint(job_id, {"step": "2_license_ok"}, f"[2/7] License Guard passed ({audit['approved_count']} approved)", db_path)

    sc_res = generate_scene_py(episode_id, db_path=db_path)
    save_checkpoint(job_id, {"step": "3_scene", **sc_res}, f"[3/7] Generated scene.py ({sc_res['shot_count']} shots)", db_path)

    try:
        _run_py("get_fonts.py", ["--project", ws, "--arabic"], timeout=120)
        save_checkpoint(job_id, {"step": "4_fonts"}, "[4/7] Arabic fonts ready", db_path)
    except Exception as e:
        save_checkpoint(job_id, {"step": "4_fonts_warn"}, f"[4/7] Font fetch skipped (offline?): {str(e)[:120]}", db_path)

    tts_args = ["--project", ws]
    if edge_voice:
        tts_args += ["--edge-voice", edge_voice]
    _run_py("tts_say.py", tts_args, timeout=600)
    _run_py("split_takes.py", ["--project", ws], timeout=300)
    _run_py("build_narration.py", ["--project", ws], timeout=300)
    save_checkpoint(job_id, {"step": "5_audio"}, "[5/7] Arabic narration & timing.json built", db_path)

    raw_mp4 = ws_path / "out" / f"raw_{quality}.mp4"
    _run_py("render.py", [
        "--project", ws,
        "--size", size,
        "--workers", "1",
        "--out", str(raw_mp4),
        "--audio", "audio/narration.m4a",
    ], timeout=3600)
    save_checkpoint(job_id, {"step": "6_render", "raw_mp4": str(raw_mp4)}, f"[6/7] Rendered {size} (workers=1)", db_path)

    final_mp4 = ws_path / "out" / ("final.mp4" if quality == "final" else "draft_final.mp4")
    audio_for_mux = "audio/narration.m4a"
    try:
        _run_py("render.py", ["--project", ws, "--cues"], timeout=180)
        _run_py("build_sfx.py", ["--project", ws], timeout=300)
        _run_py("mix_soundtrack.py", ["--project", ws], timeout=300)
        audio_for_mux = "audio/mix.m4a"
    except Exception:
        pass
    _run_py("burn_captions.py", [
        "--project", ws,
        "--video", str(raw_mp4),
        "--audio", audio_for_mux,
        "--style", style,
        "--workers", "1",
        "--out", str(final_mp4),
    ], timeout=1800)
    save_checkpoint(job_id, {"step": "7_done", "output": str(final_mp4)}, f"[7/7] Done -> {final_mp4}", db_path)

    with connect(db_path) as conn:
        conn.execute("UPDATE episodes SET status='qa' WHERE id=?", (episode_id,))
    return {"output": str(final_mp4), "size": size, "workers": 1}


def run_next_job(db_path: pathlib.Path | str = DEFAULT_DB) -> dict | None:
    """Claim and run the oldest pending job sequentially (safe for 7.9 GB RAM PCs)."""
    with connect(db_path) as conn:
        job = conn.execute(
            "SELECT * FROM jobs WHERE status='pending' ORDER BY id ASC LIMIT 1"
        ).fetchone()
        if not job:
            return None
        job = dict(job)
        conn.execute(
            "UPDATE jobs SET status='running', attempts=attempts+1, updated_at=? WHERE id=?",
            (now_iso(), job["id"]),
        )
        if job["shot_id"]:
            conn.execute("UPDATE shots SET status='running' WHERE id=?", (job["shot_id"],))

    jid = job["id"]
    jtype = job["job_type"]
    ep_id = job["episode_id"]
    shot_id = job["shot_id"]
    payload = json.loads(job.get("payload_json") or "{}")

    try:
        if jtype == "export_script":
            res = _export_script_json(ep_id, db_path)
            save_checkpoint(jid, {"step": "exported", **res}, f"Exported script.json -> {res['script_path']}", db_path)
        elif jtype == "generate_scene":
            res = generate_scene_py(ep_id, db_path=db_path)
            save_checkpoint(jid, {"step": "scene_generated", **res}, f"Generated scene.py -> {res['scene_path']}", db_path)
        elif jtype == "build_video":
            _build_video_pipeline(jid, ep_id, payload, db_path)
        elif jtype == "license_audit":
            res = audit_episode(ep_id, db_path=db_path)
            if ep_id:
                with connect(db_path) as conn:
                    ep = conn.execute("SELECT workspace_path FROM episodes WHERE id=?", (ep_id,)).fetchone()
                if ep and ep["workspace_path"]:
                    write_credits_markdown(ep_id, pathlib.Path(ep["workspace_path"]) / "credits.md", db_path)
            if not res["ok"]:
                raise RuntimeError(f"License Guard blocked export: {res['blocked_count']} non-commercial/unknown asset(s).")
            save_checkpoint(jid, {"step": "audited", **res}, f"License audit passed ({res['approved_count']} approved)", db_path)
        elif jtype == "fetch_arabic_fonts":
            with connect(db_path) as conn:
                ep = conn.execute("SELECT workspace_path FROM episodes WHERE id=?", (ep_id,)).fetchone()
            out = _run_py("get_fonts.py", ["--project", ep["workspace_path"], "--arabic"], timeout=120)
            save_checkpoint(jid, {"step": "fonts_downloaded"}, out, db_path)
        elif jtype == "regenerate_shot":
            save_checkpoint(jid, {"step": "queued_for_render", "shot_id": shot_id}, f"Shot #{shot_id} reset and ready for local/Colab render.", db_path)
        else:
            save_checkpoint(jid, {"step": "noop"}, f"Unknown job type '{jtype}' skipped.", db_path)

        with connect(db_path) as conn:
            conn.execute("UPDATE jobs SET status='done', error_text='', updated_at=? WHERE id=?", (now_iso(), jid))
            if shot_id:
                conn.execute("UPDATE shots SET status='done' WHERE id=?", (shot_id,))
            return dict(conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())
    except Exception as e:
        with connect(db_path) as conn:
            conn.execute("UPDATE jobs SET status='failed', error_text=?, updated_at=? WHERE id=?", (str(e), now_iso(), jid))
            if shot_id:
                conn.execute("UPDATE shots SET status='failed' WHERE id=?", (shot_id,))
            return dict(conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())
