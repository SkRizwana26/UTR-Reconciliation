"""Aggregate API v1 router."""

from fastapi import APIRouter

from app.api.v1 import (
    extraction,
    files,
    health,
    mapping,
    mismatched_utrs,
    reconciliation,
    reports,
    results,
    uploads,
    validation,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(files.router)
api_v1_router.include_router(uploads.router)
api_v1_router.include_router(validation.router)
api_v1_router.include_router(extraction.router)
api_v1_router.include_router(mapping.router)
api_v1_router.include_router(reconciliation.router)
api_v1_router.include_router(results.router)
api_v1_router.include_router(reports.router)
api_v1_router.include_router(mismatched_utrs.router)
