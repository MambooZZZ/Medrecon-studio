"""Idempotently seed the 2 built-in CT reconstruction preset DAG templates."""

from __future__ import annotations

import sys
import uuid

from medrecon_engine.core.dag import compile_dag
from medrecon_engine.core.registry import get_default_registry
from medrecon_engine.presets import PRESET_TEMPLATES
from sqlalchemy import select

from app.core.db import get_session_factory
from app.models.pipeline import PipelineTemplate


def seed_presets() -> int:
    registry = get_default_registry()
    session_factory = get_session_factory()
    created = 0
    skipped = 0

    with session_factory() as db:
        for preset in PRESET_TEMPLATES:
            key = str(preset["template_key"])
            version = int(preset["version"])
            existing = db.execute(
                select(PipelineTemplate).where(
                    PipelineTemplate.template_key == key,
                    PipelineTemplate.version == version,
                )
            ).scalar_one_or_none()
            if existing is not None:
                print(f"[SKIP] Preset '{key}' v{version} already exists (id={existing.id})")
                skipped += 1
                continue

            compiled = compile_dag(preset["dag_definition"], registry)
            tmpl = PipelineTemplate(
                id=uuid.uuid4(),
                template_key=key,
                version=version,
                name=str(preset["name"]),
                is_preset=True,
                dag_definition=compiled.snapshot,
                created_by=None,
            )
            db.add(tmpl)
            db.commit()
            print(f"[OK] Seeded preset '{key}' v{version} (id={tmpl.id})")
            created += 1

    print(f"Seed presets complete: created={created}, skipped={skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(seed_presets())
