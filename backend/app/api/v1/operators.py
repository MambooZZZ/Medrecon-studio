"""Operator catalog endpoint returning port specs and Pydantic JSON Schemas."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from medrecon_engine.core.registry import get_default_registry

from app.core.security import get_current_user
from app.models.user import User
from app.schemas.pipeline import OperatorSpecRead

router = APIRouter(prefix="/operators", tags=["operators"])


@router.get("", response_model=list[OperatorSpecRead])
def list_operators_endpoint(
    _current_user: User = Depends(get_current_user),
) -> list[OperatorSpecRead]:
    return [OperatorSpecRead(**spec) for spec in get_default_registry().list_specs()]
