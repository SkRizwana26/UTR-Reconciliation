"""Health check and system capability endpoints."""

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.parsers.ocr_engine import check_tesseract_availability
from app.schemas.common import ApiResponse, CapabilitiesData, HealthData, ModuleReadiness
from app.services.system_service import inspect_python_dependencies

router = APIRouter(tags=["System & Health"])


@router.get("/health", response_model=ApiResponse[HealthData], summary="Service health check")
async def health_check(settings: Settings = Depends(get_settings)) -> ApiResponse[HealthData]:
    """Return live service health, runtime configuration summary, and dependency status."""
    ocr_status = check_tesseract_availability(settings)
    deps = inspect_python_dependencies()
    all_core_available = all(dep.available for dep in deps if dep.name in {"fastapi", "pydantic"})
    overall = "healthy" if all_core_available else "degraded"

    return ApiResponse(
        success=True,
        message="Service is operational." if overall == "healthy" else "Service running with missing dependencies.",
        data=HealthData(
            status=overall,
            service=settings.app_name,
            version=settings.app_version,
            environment=settings.app_env,
            persistent_storage_enabled=settings.enable_persistent_storage,
            max_upload_size_mb=settings.max_upload_size_mb,
            tesseract_ocr=ocr_status,
            dependencies=deps,
        ),
    )


@router.get(
    "/system/capabilities",
    response_model=ApiResponse[CapabilitiesData],
    summary="List upload constraints and module readiness",
)
async def system_capabilities(
    settings: Settings = Depends(get_settings),
) -> ApiResponse[CapabilitiesData]:
    """Expose supported file types, limits, and honest implementation status per module."""
    modules = [
        ModuleReadiness(
            module="Foundation, Security & Health Monitoring",
            phase="Phase 1",
            status="active",
            description="FastAPI shell, CORS, logging, exception handling, upload security checks, and health probe.",
        ),
        ModuleReadiness(
            module="Excel, CSV & PDF Parsing Engine",
            phase="Phase 2",
            status="active",
            description="Isolated ephemeral session storage, openpyxl/pandas/xlrd extraction, PyMuPDF/pdfplumber tables, and Tesseract OCR fallback.",
        ),
        ModuleReadiness(
            module="Column Mapping & UTR Reconciliation Engine",
            phase="Phase 2",
            status="active",
            description="Decimal-safe normalization, exact UTR matching, duplicate detection, partial payment aggregation, and paginated results.",
        ),
        ModuleReadiness(
            module="Reconciliation Reports & Export",
            phase="Phase 3",
            status="planned",
            description="Structured Excel, CSV, and PDF audit report generation and streaming downloads.",
        ),
    ]

    return ApiResponse(
        success=True,
        message="System capabilities retrieved.",
        data=CapabilitiesData(
            allowed_excel_extensions=sorted(settings.excel_extension_set),
            allowed_pdf_extensions=sorted(settings.pdf_extension_set),
            max_upload_size_mb=settings.max_upload_size_mb,
            retention_minutes=settings.retention_minutes,
            persistent_storage_enabled=settings.enable_persistent_storage,
            blob_uploads_enabled=settings.blob_uploads_enabled,
            modules=modules,
        ),
    )
