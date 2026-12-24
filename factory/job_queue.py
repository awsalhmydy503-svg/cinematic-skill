"""Sequential checkpointed job queue connecting SQLite to cinematic-skill scripts."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

from factory.db import DEFAULT_DB, ROOT, connect, list_scenes_with_shots, now_iso
from factory.license_guard import audit_episode, write_credits_markdown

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


def _export_script_json(episode_id: int, db_path: pathlib.Path | str) -> dict:
    with connect(db_path) as conn:
        ep = conn.execute("SELECT * FROM episodes WHERE id=?", (episode_id,)).fetchone()
        if not ep:
            raise ValueError(f"Episode {episode_id} not found")
        proj = conn.execute("SELECT * FROM projects WHERE id=?", (ep["project_id"],)).fetchone()
    scenes = list_scenes_with_shots(episode_id, db_path=db_path)
    takes = []
    for sc in scenes:
        lines = []
        for sh in sc["shots"]:
            txt = (sh["narration_line"] or "").strip()
            if not txt:
                continue
            lines.append({
                "id": f"s{sc['scene_number']:02d}_sh{sh['shot_number']:02d}",
                "text": txt,
                "spoken": txt,
                "hero": sh["hero_type"],
                "typed": "",
            })
        takes.append({
            "take": f"scene_{sc['scene_number']:02d}",
            "lines": lines,
        })
    ws = pathlib.Path(ep["workspace_path"])
    ws.mkdir(parents=True, exist_ok=True)
    out = ws / "script.json"
    data = {
        "title": f"{proj['title']} - {ep['title']}",
        "look": proj["look"],
        "language": proj["language"],
        "takes": takes,
    }
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"script_path": str(out), "takes": len(takes)}


def run_next_job(db_path: pathlib.Path | str = DEFAULT_DB) -> dict | None:
    """Claim and run the oldest pending job sequentially (safe for low-RAM PCs)."""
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

    try:
        if jtype == "export_script":
            res = _export_script_json(ep_id, db_path)
            save_checkpoint(jid, {"step": "exported", **res}, f"Exported script.json -> {res['script_path']}", db_path)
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
            ws = ep["workspace_path"]
            r = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "get_fonts.py"), "--project", ws, "--arabic"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120
            )
            if r.returncode != 0:
                raise RuntimeError(r.stderr[-1000:] or r.stdout[-1000:])
            save_checkpoint(jid, {"step": "fonts_downloaded"}, r.stdout.strip(), db_path)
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
