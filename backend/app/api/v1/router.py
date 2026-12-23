"""Aggregated API v1 router."""

from fastapi import APIRouter

from app.api.v1 import (
    artifacts,
    audit_logs,
    auth,
    batches,
    clinical_categories,
    clinical_records,
    consultations,
    dashboard,
    evaluations,
    health,
    notifications,
    operators,
    ops,
    patients,
    projects,
    recycle_bin,
    reviews,
    runs,
    settings,
    templates,
    users,
    volumes,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(users.router)
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(notifications.router)
api_v1_router.include_router(projects.router)
api_v1_router.include_router(patients.router)
api_v1_router.include_router(clinical_categories.router)
api_v1_router.include_router(clinical_records.router)
api_v1_router.include_router(volumes.router)
api_v1_router.include_router(artifacts.router)
api_v1_router.include_router(operators.router)
api_v1_router.include_router(templates.router)
api_v1_router.include_router(runs.router)
api_v1_router.include_router(batches.router)
api_v1_router.include_router(reviews.router)
api_v1_router.include_router(consultations.router)
api_v1_router.include_router(evaluations.router)
api_v1_router.include_router(recycle_bin.router)
api_v1_router.include_router(settings.router)
api_v1_router.include_router(ops.router)
api_v1_router.include_router(audit_logs.router)
