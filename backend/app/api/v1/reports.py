"""Report generation and session-authorized streaming download endpoints."""

from fastapi import APIRouter, Depends, Query, Response

from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError, SecurityError
from app.core.security import validate_file_id
from app.reporting.exporter import generate_reconciliation_report, report_store
from app.schemas.common import ApiResponse
from app.schemas.reports import ReportGenerateRequest, ReportListPage, ReportMetadata
from app.services.session_store import session_store

router = APIRouter(prefix="/reports", tags=["Reports & Exports"])


@router.get(
    "",
    response_model=ApiResponse[ReportListPage],
    summary="List generated reconciliation reports currently held ephemerally",
)
async def list_reports(
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReportListPage]:
    """Return all reports generated during the active backend lifecycle."""
    items = [
        ReportMetadata(
            report_id=r.report_id,
            job_id=r.job_id,
            format=r.format,
            scope=r.scope,
            filename=r.filename,
            content_type=r.content_type,
            generated_at=r.generated_at,
            size_bytes=len(r.content),
        )
        for r in report_store.list_all(settings=settings)
    ]
    return ApiResponse(
        success=True,
        message=(
            f"Returned {len(items)} generated report(s)."
            if items
            else "No reports generated yet. Run a reconciliation to export XLSX, CSV, or PDF reports."
        ),
        data=ReportListPage(
            items=items,
            total=len(items),
            persistence_enabled=settings.enable_persistent_storage,
        ),
    )


@router.post(
    "/{job_id}/generate",
    response_model=ApiResponse[ReportMetadata],
    summary="Generate an Excel (6-sheet), CSV, or multi-page PDF reconciliation report",
)
async def generate_report(
    job_id: str,
    request: ReportGenerateRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReportMetadata]:
    """Generate a real downloadable audit report from a completed reconciliation session."""
    sess = session_store.get_session(job_id, settings)
    if sess.result is None:
        raise NotFoundError("No completed reconciliation results found for this session.")

    report = generate_reconciliation_report(
        job_id=sess.session_id,
        result=sess.result,
        fmt=request.format,
        scope=request.scope,
        include_matched=request.include_matched,
        include_discrepancies=request.include_discrepancies,
        include_summary_sheet=request.include_summary_sheet,
        title=request.report_title or sess.job_name,
        excel_filename=sess.excel_filename,
        pdf_filename=sess.pdf_filename,
        reconciliation_date=sess.created_at.strftime("%Y-%m-%d %H:%M UTC"),
        settings=settings,
    )

    return ApiResponse(
        success=True,
        message=f"Generated {report.format.value.upper()} report '{report.filename}'.",
        data=ReportMetadata(
            report_id=report.report_id,
            job_id=report.job_id,
            format=report.format,
            scope=report.scope,
            filename=report.filename,
            content_type=report.content_type,
            generated_at=report.generated_at,
            size_bytes=len(report.content),
        ),
    )


@router.get(
    "/{report_id}/download",
    summary="Download a generated reconciliation report",
)
async def download_report(
    report_id: str,
    session_id: str | None = Query(default=None, description="Optional owning session ID check"),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Stream the generated report file with strict ID validation and attachment headers."""
    safe_report_id = validate_file_id(report_id)
    report = report_store.get(safe_report_id, settings=settings)
    if report is None:
        raise NotFoundError("Generated report not found or has expired.")

    if session_id is not None:
        safe_sid = validate_file_id(session_id)
        if report.job_id != safe_sid:
            raise SecurityError("Report does not belong to the specified reconciliation session.")

    return Response(
        content=report.content,
        media_type=report.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{report.filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
