"""Aggregated API v1 router."""

from fastapi import APIRouter

from app.api.v1 import artifacts, auth, health, operators, runs, templates, volumes

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(volumes.router)
api_v1_router.include_router(artifacts.router)
api_v1_router.include_router(operators.router)
api_v1_router.include_router(templates.router)
api_v1_router.include_router(runs.router)
