"""FastAPI server providing the Arabic RTL Cinema Factory dashboard & REST API."""
from __future__ import annotations

import pathlib
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from factory.db import (
    DEFAULT_DB,
    create_asset,
    create_character,
    create_episode,
    create_project,
    create_scene,
    create_shot,
    get_stats,
    init_db,
    list_assets,
    list_characters,
    list_episodes,
    list_projects,
    list_scenes_with_shots,
)
from factory.hardware_profiler import profile as profile_hardware
from factory.job_queue import enqueue, list_jobs, retry_job, run_next_job
from factory.license_guard import audit_episode, load_registry

STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"

app = FastAPI(title="Cinema Skill Arabic Factory", version="2.2.0")


@app.on_event("startup")
def _startup():
    init_db(DEFAULT_DB)


class ProjectIn(BaseModel):
    title: str
    kind: str = "series"
    aspect_ratio: str = "16:9"
    look: str = "wall"
    production_mode: str = "2"


class EpisodeIn(BaseModel):
    project_id: int
    title: str
    episode_number: int = 1
    synopsis: str = ""
    target_duration_sec: int = 60


class CharacterIn(BaseModel):
    project_id: int
    name: str
    role: str = ""
    appearance_desc: str = ""
    voice_id: str = ""
    wardrobe_notes: str = ""


class SceneIn(BaseModel):
    episode_id: int
    scene_number: int
    summary: str = ""
    time_of_day: str = "نهار"


class ShotIn(BaseModel):
    scene_id: int
    episode_id: int
    shot_number: int
    narration_line: str = ""
    prompt_text: str = ""
    camera_move: str = "zoom_in"
    hero_type: str = "photo"
    duration_sec: float = 4.0


class AssetIn(BaseModel):
    project_id: Optional[int] = None
    episode_id: Optional[int] = None
    kind: str = "image"
    title: str
    file_path: str = ""
    source_url: str = ""
    license_name: str = ""
    license_status: str = "unknown"
    attribution_text: str = ""


@app.get("/", response_class=HTMLResponse)
def index():
    html = STATIC_DIR / "index.html"
    return html.read_text(encoding="utf-8")


@app.get("/api/stats")
def api_stats():
    return get_stats(DEFAULT_DB)


@app.get("/api/hardware")
def api_hardware():
    return profile_hardware()


@app.get("/api/projects")
def api_list_projects():
    return list_projects(DEFAULT_DB)


@app.post("/api/projects")
def api_create_project(data: ProjectIn):
    return create_project(
        title=data.title, kind=data.kind, aspect_ratio=data.aspect_ratio,
        look=data.look, production_mode=data.production_mode, db_path=DEFAULT_DB
    )


@app.get("/api/episodes")
def api_list_episodes(project_id: Optional[int] = None):
    return list_episodes(project_id=project_id, db_path=DEFAULT_DB)


@app.post("/api/episodes")
def api_create_episode(data: EpisodeIn):
    try:
        return create_episode(
            project_id=data.project_id, title=data.title, episode_number=data.episode_number,
            synopsis=data.synopsis, target_duration_sec=data.target_duration_sec, db_path=DEFAULT_DB
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/characters")
def api_list_characters(project_id: Optional[int] = None):
    return list_characters(project_id=project_id, db_path=DEFAULT_DB)


@app.post("/api/characters")
def api_create_character(data: CharacterIn):
    return create_character(
        project_id=data.project_id, name=data.name, role=data.role,
        appearance_desc=data.appearance_desc, voice_id=data.voice_id,
        wardrobe_notes=data.wardrobe_notes, db_path=DEFAULT_DB
    )


@app.get("/api/episodes/{episode_id}/scenes")
def api_list_scenes(episode_id: int):
    return list_scenes_with_shots(episode_id, db_path=DEFAULT_DB)


@app.post("/api/scenes")
def api_create_scene(data: SceneIn):
    return create_scene(
        episode_id=data.episode_id, scene_number=data.scene_number,
        summary=data.summary, time_of_day=data.time_of_day, db_path=DEFAULT_DB
    )


@app.post("/api/shots")
def api_create_shot(data: ShotIn):
    return create_shot(
        scene_id=data.scene_id, episode_id=data.episode_id, shot_number=data.shot_number,
        narration_line=data.narration_line, prompt_text=data.prompt_text,
        camera_move=data.camera_move, hero_type=data.hero_type,
        duration_sec=data.duration_sec, db_path=DEFAULT_DB
    )


@app.post("/api/shots/{shot_id}/regenerate")
def api_regenerate_shot(shot_id: int, episode_id: int):
    return enqueue("regenerate_shot", episode_id=episode_id, shot_id=shot_id, db_path=DEFAULT_DB)


@app.get("/api/assets")
def api_list_assets(episode_id: Optional[int] = None):
    return list_assets(episode_id=episode_id, db_path=DEFAULT_DB)


@app.post("/api/assets")
def api_create_asset(data: AssetIn):
    return create_asset(
        project_id=data.project_id, episode_id=data.episode_id, kind=data.kind,
        title=data.title, file_path=data.file_path, source_url=data.source_url,
        license_name=data.license_name, license_status=data.license_status,
        attribution_text=data.attribution_text, db_path=DEFAULT_DB
    )


@app.get("/api/licenses/registry")
def api_registry():
    return load_registry()


@app.get("/api/licenses/audit")
def api_audit(episode_id: Optional[int] = None):
    return audit_episode(episode_id=episode_id, db_path=DEFAULT_DB)


@app.get("/api/jobs")
def api_list_jobs():
    return list_jobs(db_path=DEFAULT_DB)


@app.post("/api/jobs/export-script/{episode_id}")
def api_enqueue_export(episode_id: int):
    return enqueue("export_script", episode_id=episode_id, db_path=DEFAULT_DB)


@app.post("/api/jobs/audit-licenses/{episode_id}")
def api_enqueue_audit(episode_id: int):
    return enqueue("license_audit", episode_id=episode_id, db_path=DEFAULT_DB)


@app.post("/api/jobs/fetch-fonts/{episode_id}")
def api_enqueue_fonts(episode_id: int):
    return enqueue("fetch_arabic_fonts", episode_id=episode_id, db_path=DEFAULT_DB)


@app.post("/api/jobs/run-next")
def api_run_next():
    res = run_next_job(db_path=DEFAULT_DB)
    return res or {"message": "لا توجد مهام معلقة"}


@app.post("/api/jobs/{job_id}/retry")
def api_retry(job_id: int):
    try:
        return retry_job(job_id, db_path=DEFAULT_DB)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/jobs/generate-scene/{episode_id}")
def api_enqueue_scene(episode_id: int):
    return enqueue("generate_scene", episode_id=episode_id, db_path=DEFAULT_DB)


@app.post("/api/jobs/build-video/{episode_id}")
def api_enqueue_build_video(episode_id: int, quality: str = "draft", edge_voice: str = "ar-SA-HamedNeural", caption_style: str = "clean"):
    return enqueue(
        "build_video",
        episode_id=episode_id,
        payload={"quality": quality, "edge_voice": edge_voice, "caption_style": caption_style},
        db_path=DEFAULT_DB,
    )
