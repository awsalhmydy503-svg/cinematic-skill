"""Commercial license guard blocking unverified or non-commercial assets from export."""
from __future__ import annotations

import json
import pathlib

from factory.db import DEFAULT_DB, ROOT, list_assets

REGISTRY_PATH = ROOT / "licenses" / "registry.json"


def load_registry() -> dict:
    if REGISTRY_PATH.exists():
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return {"items": []}


def audit_episode(episode_id: int | None = None, db_path: pathlib.Path | str = DEFAULT_DB) -> dict:
    assets = list_assets(episode_id=episode_id, db_path=db_path)
    blocked = []
    warnings = []
    approved = []

    for a in assets:
        st = a.get("license_status", "unknown")
        if st in ("non_commercial", "unknown"):
            blocked.append({"id": a["id"], "title": a["title"], "kind": a["kind"], "status": st, "license": a["license_name"]})
        elif st == "attribution_required":
            warnings.append({"id": a["id"], "title": a["title"], "kind": a["kind"], "attribution": a["attribution_text"]})
            approved.append(a["id"])
        else:
            approved.append(a["id"])

    return {
        "episode_id": episode_id,
        "ok": len(blocked) == 0,
        "total_assets": len(assets),
        "approved_count": len(approved),
        "warning_count": len(warnings),
        "blocked_count": len(blocked),
        "blocked": blocked,
        "warnings": warnings,
    }


def write_credits_markdown(episode_id: int, out_path: pathlib.Path | str, db_path: pathlib.Path | str = DEFAULT_DB) -> pathlib.Path:
    assets = list_assets(episode_id=episode_id, db_path=db_path)
    lines = ["# سجل التراخيص والحقوق (Credits)", ""]
    for a in assets:
        lines.append(f"- **{a['title']}** ({a['kind']}) — الترخيص: `{a['license_name'] or 'غير محدد'}` — الحالة: `{a['license_status']}`")
        if a.get("source_url"):
            lines.append(f"  - المصدر: {a['source_url']}")
        if a.get("attribution_text"):
            lines.append(f"  - الإسناد المطلوب: {a['attribution_text']}")
    p = pathlib.Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p
