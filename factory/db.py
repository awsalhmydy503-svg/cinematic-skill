"""SQLite database layer for Cinema Skill Arabic Factory."""
from __future__ import annotations

import json
import pathlib
import sqlite3
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "factory" / "cinema_factory.db"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'series',          -- film | series | documentary | short
    language TEXT NOT NULL DEFAULT 'ar',
    aspect_ratio TEXT NOT NULL DEFAULT '16:9',
    look TEXT NOT NULL DEFAULT 'wall',
    production_mode TEXT NOT NULL DEFAULT '2',    -- 1 | 2 | 2.5 | 3 | 4
    style_bible_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seasons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    season_number INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL DEFAULT '',
    UNIQUE(project_id, season_number)
);

CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    season_id INTEGER REFERENCES seasons(id) ON DELETE SET NULL,
    episode_number INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    synopsis TEXT NOT NULL DEFAULT '',
    target_duration_sec INTEGER NOT NULL DEFAULT 60,
    status TEXT NOT NULL DEFAULT 'draft',         -- draft | scripted | in_production | qa | approved
    workspace_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS characters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT '',
    appearance_desc TEXT NOT NULL DEFAULT '',
    voice_id TEXT NOT NULL DEFAULT '',
    ref_image_path TEXT NOT NULL DEFAULT '',
    wardrobe_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    ref_image_path TEXT NOT NULL DEFAULT '',
    lighting_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scenes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    scene_number INTEGER NOT NULL,
    location_id INTEGER REFERENCES locations(id) ON DELETE SET NULL,
    time_of_day TEXT NOT NULL DEFAULT 'نهار',
    summary TEXT NOT NULL DEFAULT '',
    script_text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft'
);

CREATE TABLE IF NOT EXISTS shots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scene_id INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
    episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    shot_number INTEGER NOT NULL,
    hero_type TEXT NOT NULL DEFAULT 'photo',
    camera_move TEXT NOT NULL DEFAULT 'zoom_in',
    narration_line TEXT NOT NULL DEFAULT '',
    prompt_text TEXT NOT NULL DEFAULT '',
    seed TEXT NOT NULL DEFAULT '',
    asset_path TEXT NOT NULL DEFAULT '',
    duration_sec REAL NOT NULL DEFAULT 4.0,
    status TEXT NOT NULL DEFAULT 'pending'        -- pending | queued | running | done | failed | approved
);

CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    episode_id INTEGER REFERENCES episodes(id) ON DELETE CASCADE,
    shot_id INTEGER REFERENCES shots(id) ON DELETE SET NULL,
    kind TEXT NOT NULL DEFAULT 'image',           -- image | audio | video | font | music | sfx
    title TEXT NOT NULL DEFAULT '',
    file_path TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    license_name TEXT NOT NULL DEFAULT '',
    license_status TEXT NOT NULL DEFAULT 'unknown', -- commercial_ok | attribution_required | non_commercial | unknown
    attribution_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id INTEGER REFERENCES episodes(id) ON DELETE CASCADE,
    shot_id INTEGER REFERENCES shots(id) ON DELETE SET NULL,
    job_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',       -- pending | running | done | failed | cancelled
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    payload_json TEXT NOT NULL DEFAULT '{}',
    log_text TEXT NOT NULL DEFAULT '',
    error_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def connect(db_path: pathlib.Path | str = DEFAULT_DB) -> sqlite3.Connection:
    p = pathlib.Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: pathlib.Path | str = DEFAULT_DB) -> pathlib.Path:
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
    return pathlib.Path(db_path)


def _slugify(title: str) -> str:
    import re
    s = re.sub(r"[^\w\u0600-\u06FF-]+", "-", title.strip().lower()).strip("-")
    return s[:48] or f"proj-{int(datetime.now().timestamp())}"


def get_stats(db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    with connect(db_path) as conn:
        tables = ["projects", "episodes", "characters", "scenes", "shots", "assets", "jobs"]
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
        counts["pending_jobs"] = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='pending'").fetchone()[0]
        counts["failed_jobs"] = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='failed'").fetchone()[0]
        counts["blocked_assets"] = conn.execute(
            "SELECT COUNT(*) FROM assets WHERE license_status IN ('non_commercial','unknown')"
        ).fetchone()[0]
    return counts


def create_project(title: str, kind: str = "series", language: str = "ar", aspect_ratio: str = "16:9",
                   look: str = "wall", production_mode: str = "2", style_bible: dict | None = None,
                   slug: str | None = None, db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    ts = now_iso()
    base_slug = slug or _slugify(title)
    with connect(db_path) as conn:
        final_slug = base_slug
        i = 2
        while conn.execute("SELECT 1 FROM projects WHERE slug=?", (final_slug,)).fetchone():
            final_slug = f"{base_slug}-{i}"
            i += 1
        cur = conn.execute(
            """INSERT INTO projects (slug, title, kind, language, aspect_ratio, look, production_mode, style_bible_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (final_slug, title.strip(), kind, language, aspect_ratio, look, str(production_mode),
             json.dumps(style_bible or {}, ensure_ascii=False), ts),
        )
        pid = cur.lastrowid
        conn.execute("INSERT OR IGNORE INTO seasons (project_id, season_number, title) VALUES (?, 1, ?)", (pid, "الموسم 1"))
        row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    return dict(row)


def list_projects(db_path: pathlib.Path | str = DEFAULT_DB) -> list[dict]:
    with connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def create_episode(project_id: int, title: str, episode_number: int = 1, synopsis: str = "",
                   target_duration_sec: int = 60, db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    ts = now_iso()
    with connect(db_path) as conn:
        proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if not proj:
            raise ValueError(f"Project {project_id} not found")
        season = conn.execute("SELECT id FROM seasons WHERE project_id=? ORDER BY season_number LIMIT 1", (project_id,)).fetchone()
        sid = season["id"] if season else None
        ws = str(ROOT / "projects" / proj["slug"] / f"ep_{episode_number:02d}")
        pathlib.Path(ws).mkdir(parents=True, exist_ok=True)
        cur = conn.execute(
            """INSERT INTO episodes (project_id, season_id, episode_number, title, synopsis, target_duration_sec, workspace_path, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (project_id, sid, episode_number, title.strip(), synopsis.strip(), target_duration_sec, ws, ts),
        )
        row = conn.execute("SELECT * FROM episodes WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_episodes(project_id: int | None = None, db_path: pathlib.Path | str = DEFAULT_DB) -> list[dict]:
    with connect(db_path) as conn:
        if project_id:
            rows = conn.execute("SELECT * FROM episodes WHERE project_id=? ORDER BY episode_number, id", (project_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM episodes ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def create_character(project_id: int, name: str, role: str = "", appearance_desc: str = "",
                     voice_id: str = "", ref_image_path: str = "", wardrobe_notes: str = "",
                     db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    with connect(db_path) as conn:
        cur = conn.execute(
            """INSERT INTO characters (project_id, name, role, appearance_desc, voice_id, ref_image_path, wardrobe_notes, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (project_id, name.strip(), role, appearance_desc, voice_id, ref_image_path, wardrobe_notes, now_iso()),
        )
        row = conn.execute("SELECT * FROM characters WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_characters(project_id: int | None = None, db_path: pathlib.Path | str = DEFAULT_DB) -> list[dict]:
    with connect(db_path) as conn:
        if project_id:
            rows = conn.execute("SELECT * FROM characters WHERE project_id=? ORDER BY id", (project_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM characters ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def create_scene(episode_id: int, scene_number: int, summary: str = "", script_text: str = "",
                 time_of_day: str = "نهار", db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    with connect(db_path) as conn:
        cur = conn.execute(
            """INSERT INTO scenes (episode_id, scene_number, time_of_day, summary, script_text)
               VALUES (?, ?, ?, ?, ?)""",
            (episode_id, scene_number, time_of_day, summary, script_text),
        )
        row = conn.execute("SELECT * FROM scenes WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def create_shot(scene_id: int, episode_id: int, shot_number: int, narration_line: str = "",
                prompt_text: str = "", camera_move: str = "zoom_in", hero_type: str = "photo",
                duration_sec: float = 4.0, db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    with connect(db_path) as conn:
        cur = conn.execute(
            """INSERT INTO shots (scene_id, episode_id, shot_number, hero_type, camera_move, narration_line, prompt_text, duration_sec)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (scene_id, episode_id, shot_number, hero_type, camera_move, narration_line, prompt_text, duration_sec),
        )
        row = conn.execute("SELECT * FROM shots WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_scenes_with_shots(episode_id: int, db_path: pathlib.Path | str = DEFAULT_DB) -> list[dict]:
    with connect(db_path) as conn:
        scenes = [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE episode_id=? ORDER BY scene_number", (episode_id,)).fetchall()]
        for sc in scenes:
            sc["shots"] = [
                dict(sh) for sh in conn.execute(
                    "SELECT * FROM shots WHERE scene_id=? ORDER BY shot_number", (sc["id"],)
                ).fetchall()
            ]
    return scenes


def create_asset(kind: str, title: str, file_path: str = "", source_url: str = "",
                 license_name: str = "", license_status: str = "unknown", attribution_text: str = "",
                 project_id: int | None = None, episode_id: int | None = None, shot_id: int | None = None,
                 db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    with connect(db_path) as conn:
        cur = conn.execute(
            """INSERT INTO assets (project_id, episode_id, shot_id, kind, title, file_path, source_url, license_name, license_status, attribution_text, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (project_id, episode_id, shot_id, kind, title, file_path, source_url, license_name, license_status, attribution_text, now_iso()),
        )
        row = conn.execute("SELECT * FROM assets WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_assets(episode_id: int | None = None, db_path: pathlib.Path | str = DEFAULT_DB) -> list[dict]:
    with connect(db_path) as conn:
        if episode_id:
            rows = conn.execute("SELECT * FROM assets WHERE episode_id=? ORDER BY id DESC", (episode_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM assets ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]
