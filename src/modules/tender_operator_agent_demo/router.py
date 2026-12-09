from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from src.modules.commercial_core.run_service import (
    evaluate_run_commercial_core,
    get_run_commercial_core,
)
from src.modules.commercial_core.schemas import CommercialCoreResponse
from src.modules.tender_operator_agent_demo.evidence_copilot import (
    EvidenceQuestion,
    answer_question,
)
from src.modules.tender_operator_agent_demo.evidence_document_search import (
    DocumentSearchQuestion,
    search_run_documents,
)
from src.modules.tender_operator_agent_demo.evidence_grounded_questions import (
    GroundedQuestion,
    answer_grounded_question,
)
from src.modules.tender_operator_agent_demo.fast_preanalysis import (
    fast_cited_preanalysis,
    preanalysis_from_public_search,
)
from src.modules.tender_operator_agent_demo.operator_cost_scenarios import (
    ExplicitCostScenarioRequest,
    calculate_explicit_cost_thresholds,
)
from src.modules.tender_operator_agent_demo.operator_price_context import (
    archived_competitive_price_context,
    archived_website_price_cohort,
    archived_website_workload_normalization,
)
from src.modules.tender_operator_agent_demo.operator_workspace_evidence import (
    get_operator_source_evidence,
)
from src.modules.tender_operator_agent_demo.operator_workspace_service import (
    import_eis_reference,
    original_document,
    parse_eis_reference,
    registry_detail,
    registry_records,
)
from src.modules.tender_operator_agent_demo.procurement_discovery import (
    build_public_search_url,
    get_procurement_details,
    get_supplier_profile,
    list_procurement_sources,
    reset_supplier_profile,
    search_procurements,
    search_public_44fz,
)
from src.modules.tender_operator_agent_demo.procurement_intake_service import (
    create_run_from_eis_docs_archive,
    create_run_from_procurement,
    create_run_from_search_result,
    get_procurement_for_run,
)
from src.modules.tender_operator_agent_demo.procurement_schemas import (
    ProcurementDetails,
    ProcurementSourceStatus,
    PublicProcurementSearchResponse,
)
from src.modules.tender_operator_agent_demo.procurement_schemas import (
    ProcurementSearchRequest as ProcurementSearchRequestV2,
)
from src.modules.tender_operator_agent_demo.procurement_schemas import (
    ProcurementSearchResult as ProcurementSearchResultV2,
)
from src.modules.tender_operator_agent_demo.report_export_service import (
    export_demo_agent_report_docx,
    export_demo_agent_report_pdf,
)
from src.modules.tender_operator_agent_demo.schemas import (
    EisDocsArchiveRunRequest,
    ProcurementRunCreateRequest,
    ProcurementRunDetailsResponse,
    ProcurementRunResponse,
    ProcurementSearchResponse,
    PublicSearchUrlResponse,
    SearchResultHandoffRequest,
    SearchResultHandoffResponse,
    TenderOperatorDemoReportResponse,
    TenderOperatorDemoRunResponse,
    TenderOperatorDemoStepsResponse,
    TenderOperatorRunEventFeedItem,
    TenderOperatorUploadedRunAnalyzeResponse,
    TenderOperatorUploadedRunCreateResponse,
    TenderOperatorUploadedRunListResponse,
    TenderOperatorUploadedRunResponse,
    TenderOperatorUploadedRunStepsResponse,
)
from src.modules.tender_operator_agent_demo.service import (
    ASSET_MAP,
    get_demo_asset_response,
    get_tender_operator_demo_report,
    get_tender_operator_demo_report_download,
    get_tender_operator_demo_run,
    get_tender_operator_demo_steps,
    render_tender_operator_demo_report_html,
)
from src.modules.tender_operator_agent_demo.ui import (
    render_tender_operator_console_html,
)
from src.modules.tender_operator_agent_demo.upload_service import (
    analyze_uploaded_demo_run,
    append_files_to_demo_run,
    create_uploaded_demo_run,
    get_uploaded_demo_archive_download,
    get_uploaded_demo_report,
    get_uploaded_demo_report_download,
    get_uploaded_demo_report_html,
    get_uploaded_demo_run,
    get_uploaded_demo_run_steps,
    get_uploaded_demo_source_file_download,
    list_uploaded_demo_runs,
    load_demo_run_events,
)
from src.modules.tender_operator_agent_demo.verified_original_quote import (
    verify_operator_run_quote,
)
from src.modules.tender_operator_agent_demo.workspace_application_review import (
    ApplicationReviewRequest,
    ApplicationReviewResponse,
    review_workspace_application,
)
from src.shared.api.middleware import _is_protected_path
from src.shared.config.settings import get_settings

router = APIRouter(tags=["tender-operator-agent-demo"])


class OperatorWorkspaceImportRequest(BaseModel):
    reference: str = Field(min_length=11, max_length=500)


class OperatorWorkspaceQuoteVerifyRequest(BaseModel):
    file_id: str = Field(pattern=r"^FILE-[0-9]{2,4}$")
    exact_quote: str = Field(min_length=20, max_length=800)


_WORKSPACE_ASSETS = Path(__file__).parent / "assets"


def require_private_workspace() -> None:
    settings = get_settings()
    protected = tuple(settings.pilot_auth_protected_prefixes.split(","))
    public = tuple(settings.pilot_auth_public_paths.split(","))
    paths = ("/pilot/tender-agent/workspace", "/api/demo/tender-agent/workspace/registry")
    if not (
        settings.pilot_auth_is_enabled()
        and settings.pilot_auth_password_safe()
        and all(_is_protected_path(path, protected, public) for path in paths)
    ):
        raise HTTPException(status_code=503, detail="Private operator authentication must be configured")



@router.get("/pilot/tender-agent/workspace", dependencies=[Depends(require_private_workspace)])
def operator_workspace_page() -> FileResponse:
    return FileResponse(
        _WORKSPACE_ASSETS / "operator_workspace.html",
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/pilot/tender-agent/workspace/assets/{asset_name}", dependencies=[Depends(require_private_workspace)])
def operator_workspace_asset(asset_name: str) -> FileResponse:
    allowed = {"workspace.css": "text/css", "workspace.js": "text/javascript"}
    if asset_name not in allowed:
        raise HTTPException(status_code=404, detail="Ресурс не найден")
    return FileResponse(
        _WORKSPACE_ASSETS / ("operator_" + asset_name),
        media_type=allowed[asset_name],
        headers={"Cache-Control": "no-store"},
    )


@router.post("/api/demo/tender-agent/workspace/import", response_model=SearchResultHandoffResponse, dependencies=[Depends(require_private_workspace)])
def operator_workspace_import(request: OperatorWorkspaceImportRequest) -> SearchResultHandoffResponse:
    try:
        parse_eis_reference(request.reference)
        return import_eis_reference(request.reference)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/demo/tender-agent/workspace/runs/{run_id}/evidence", dependencies=[Depends(require_private_workspace)])
def operator_workspace_source_evidence(run_id: str) -> dict:
    return get_operator_source_evidence(run_id)


@router.post("/api/demo/tender-agent/workspace/runs/{run_id}/evidence-question", dependencies=[Depends(require_private_workspace)])
def operator_workspace_evidence_question(run_id: str, request: EvidenceQuestion, http: Request) -> dict:
    settings = get_settings()
    if not _is_protected_path(http.url.path, tuple(settings.pilot_auth_protected_prefixes.split(",")),
                              tuple(settings.pilot_auth_public_paths.split(","))):
        raise HTTPException(status_code=503, detail="Private operator authentication must cover this endpoint")
    return answer_question(run_id, request)


@router.post("/api/demo/tender-agent/workspace/runs/{run_id}/evidence-search", dependencies=[Depends(require_private_workspace)])
def operator_workspace_evidence_search(run_id: str, request: DocumentSearchQuestion, http: Request) -> dict:
    settings = get_settings()
    if not _is_protected_path(http.url.path, tuple(settings.pilot_auth_protected_prefixes.split(",")),
                              tuple(settings.pilot_auth_public_paths.split(","))):
        raise HTTPException(status_code=503, detail="Private operator authentication must cover this endpoint")
    return search_run_documents(run_id, request)


@router.post("/api/demo/tender-agent/workspace/runs/{run_id}/evidence-answer", dependencies=[Depends(require_private_workspace)])
def operator_workspace_evidence_answer(run_id: str, request: GroundedQuestion, http: Request) -> dict:
    settings = get_settings()
    if not _is_protected_path(http.url.path, tuple(settings.pilot_auth_protected_prefixes.split(",")),
                              tuple(settings.pilot_auth_public_paths.split(","))):
        raise HTTPException(status_code=503, detail="Private operator authentication must cover this endpoint")
    return answer_grounded_question(run_id, request)


@router.post(
    "/api/demo/tender-agent/workspace/runs/{run_id}/application-review",
    response_model=ApplicationReviewResponse,
    dependencies=[Depends(require_private_workspace)],
)
def operator_workspace_application_review(run_id: str, request: ApplicationReviewRequest, http: Request) -> ApplicationReviewResponse:
    settings = get_settings()
    if not _is_protected_path(http.url.path, tuple(settings.pilot_auth_protected_prefixes.split(",")),
                              tuple(settings.pilot_auth_public_paths.split(","))):
        raise HTTPException(status_code=503, detail="Private operator authentication must cover this endpoint")
    return review_workspace_application(run_id, request)


@router.post(
    "/api/demo/tender-agent/workspace/runs/{run_id}/verify-quote",
    dependencies=[Depends(require_private_workspace)],
)
def operator_workspace_verify_quote(
    run_id: str, request: OperatorWorkspaceQuoteVerifyRequest,
) -> dict:
    """No text is stored; only a literal occurrence in a hashed original is checked."""
    return verify_operator_run_quote(
        run_id=run_id, file_id=request.file_id, exact_quote=request.exact_quote,
    )


@router.post(
    "/api/demo/tender-agent/workspace/price-scenario/calculate",
    dependencies=[Depends(require_private_workspace)],
)
def operator_workspace_explicit_price_scenario(
    request: ExplicitCostScenarioRequest, http: Request,
) -> dict:
    """Stateless what-if; no quote, company costs storage or ETP actions."""
    settings = get_settings()
    if not _is_protected_path(http.url.path, tuple(settings.pilot_auth_protected_prefixes.split(",")),
                              tuple(settings.pilot_auth_public_paths.split(","))):
        raise HTTPException(status_code=503, detail="Private operator authentication must cover this endpoint")
    return calculate_explicit_cost_thresholds(request)


@router.get(
    "/api/demo/tender-agent/workspace/website-workload-normalization",
    dependencies=[Depends(require_private_workspace)],
)
def operator_workspace_website_workload_normalization() -> dict:
    """Workload differences from original attested TЗ, not monetary quotes."""
    return archived_website_workload_normalization()


@router.get(
    "/api/demo/tender-agent/workspace/website-price-cohort",
    dependencies=[Depends(require_private_workspace)],
)
def operator_workspace_website_price_cohort() -> dict:
    """Archived distinct original websites, not a blended procurement price."""
    return archived_website_price_cohort()


@router.get(
    "/api/demo/tender-agent/workspace/competitive-prices/{registry_number}",
    dependencies=[Depends(require_private_workspace)],
)
def operator_workspace_competitive_prices(registry_number: str) -> dict:
    """Read-only independently checked archived one-procedure price evidence."""
    return archived_competitive_price_context(registry_number)


@router.get("/api/demo/tender-agent/workspace/registry", dependencies=[Depends(require_private_workspace)])
def operator_workspace_registry(
    query: str = Query(default="", max_length=128),
    limit: int = Query(default=25, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
) -> dict:
    return registry_records(query=query, limit=limit, offset=offset)


@router.get(
    "/api/demo/tender-agent/workspace/registry/verified-originals",
    dependencies=[Depends(require_private_workspace)],
    response_model=None,
)
def operator_workspace_verified_originals(
    response: Response,
    source: str = Query(max_length=64),
    law: str = Query(max_length=32),
    registry_number: str = Query(max_length=19),
    document_id: str | None = Query(default=None, max_length=256),
    edition_sha256: str | None = Query(default=None, max_length=64),
    expected_sha256: str | None = Query(default=None, max_length=64),
    download: bool = Query(default=False),
    limit: int = Query(default=25, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
) -> dict | Response:
    from src.modules.tender_operator_agent_demo.workspace_original_reuse import (
        lookup_originals,
    )

    # A private parent is insufficient if a specific child is configured public.
    settings = get_settings()
    if not _is_protected_path(
        "/api/demo/tender-agent/workspace/registry/verified-originals",
        tuple(settings.pilot_auth_protected_prefixes.split(",")),
        tuple(settings.pilot_auth_public_paths.split(",")),
    ):
        raise HTTPException(status_code=503, detail="Private operator authentication must be configured")
    response.headers["Cache-Control"] = "no-store"
    try:
        result = lookup_originals(
            source=source, law=law, registry_number=registry_number,
            document_id=document_id, edition_sha256=edition_sha256,
            expected_sha256=expected_sha256, deliver=download,
            limit=limit, offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid exact original lookup scope") from exc

    if not download:
        return result
    if result["status"] != "VERIFIED_HISTORICAL_ORIGINAL" or not result["reuse_for_requested_edition"]:
        raise HTTPException(status_code=409, detail=result["status"], headers={"Cache-Control": "no-store"})
    # Send the same immutable bytes that were checked, not a reopened pathname.
    return Response(
        content=result["_snapshot"], media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="original.bin"',
                 "X-Original-SHA256": result["sha256"], "X-Edition-SHA256": result["edition_sha256"],
                 "X-Original-Freshness": "historical", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/api/demo/tender-agent/workspace/registry/{tender_id}", dependencies=[Depends(require_private_workspace)])
def operator_workspace_registry_detail(tender_id: str) -> dict:
    return registry_detail(tender_id)


@router.get("/api/demo/tender-agent/workspace/registry/{tender_id}/documents/{document_id}/download", dependencies=[Depends(require_private_workspace)])
def operator_workspace_registry_document(tender_id: str, document_id: str) -> FileResponse:
    return original_document(tender_id, document_id)


@router.get("/demo/tender-agent", response_class=HTMLResponse)
def tender_operator_demo_page() -> str:
    return render_tender_operator_console_html()


@router.get("/pilot/tender-agent", dependencies=[Depends(require_private_workspace)])
def tender_operator_pilot_wizard_page() -> FileResponse:
    """Canonical operator entrypoint: preserve old search API, not a second wizard UI."""
    return operator_workspace_page()


@router.get(
    "/demo/tender-agent/wizard",
    response_class=RedirectResponse,
    dependencies=[Depends(require_private_workspace)],
    include_in_schema=False,
)
def tender_operator_pilot_wizard_demo_alias_page() -> RedirectResponse:
    """One product UI: retire the old wizard without breaking bookmarked URLs."""
    return RedirectResponse(url="/pilot/tender-agent/workspace", status_code=307)


@router.get("/demo/tender-agent/runs/{run_id}", response_class=HTMLResponse)
def tender_operator_uploaded_run_page(run_id: str) -> str:
    return render_tender_operator_console_html(selected_run_id=run_id)


@router.get("/demo/tender-agent/report", response_class=HTMLResponse)
def tender_operator_demo_report_page() -> str:
    return render_tender_operator_demo_report_html()


@router.get("/demo/tender-agent/runs/{run_id}/report", response_class=HTMLResponse)
def tender_operator_uploaded_run_report_page(run_id: str) -> str:
    return get_uploaded_demo_report_html(run_id)


@router.get("/demo/tender-agent/assets/{asset_name}")
def tender_operator_demo_asset(asset_name: str):
    if asset_name not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Asset was not found")
    return get_demo_asset_response(asset_name)


@router.get("/api/demo/tender-agent/run", response_model=TenderOperatorDemoRunResponse)
def tender_operator_demo_run() -> TenderOperatorDemoRunResponse:
    return get_tender_operator_demo_run()


@router.get("/api/demo/tender-agent/steps", response_model=TenderOperatorDemoStepsResponse)
def tender_operator_demo_steps() -> TenderOperatorDemoStepsResponse:
    return get_tender_operator_demo_steps()


@router.get("/api/demo/tender-agent/report", response_model=TenderOperatorDemoReportResponse)
def tender_operator_demo_report() -> TenderOperatorDemoReportResponse:
    return get_tender_operator_demo_report()


@router.get("/api/demo/tender-agent/report/download")
def tender_operator_demo_report_download() -> Response:
    file_name, payload = get_tender_operator_demo_report_download()
    return Response(
        content=payload,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
    )


@router.get("/api/demo/tender-agent/procurements/search", response_model=ProcurementSearchResponse)
def search_tender_operator_procurements(
    query: str = "",
    source: str = "demo_local",
    max_results: int = 10,
    date_from: str | None = None,
    date_to: str | None = None,
    customer_name: str | None = None,
    region: str | None = None,
    price_from: float | None = None,
    price_to: float | None = None,
) -> ProcurementSearchResponse:
    try:
        return search_procurements(
            query=query,
            source=source,
            max_results=max_results,
            date_from=date_from,
            date_to=date_to,
            customer_name=customer_name,
            region=region,
            price_from=price_from,
            price_to=price_to,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/demo/tender-agent/procurement/sources", response_model=list[ProcurementSourceStatus])
def list_tender_operator_procurement_sources() -> list[ProcurementSourceStatus]:
    return list_procurement_sources()


@router.get("/api/demo/tender-agent/supplier-profile")
def get_supplier_profile_endpoint():
    return get_supplier_profile().model_dump(mode="json")


@router.post("/api/demo/tender-agent/supplier-profile/reset")
def reset_supplier_profile_endpoint():
    return reset_supplier_profile().model_dump(mode="json")


@router.get("/api/demo/tender-agent/procurement/public-search-url", response_model=PublicSearchUrlResponse)
def get_tender_operator_public_search_url(
    query: str,
    law: str = "44fz",
    region: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> PublicSearchUrlResponse:
    return build_public_search_url(query=query, law=law, region=region, date_from=date_from, date_to=date_to)


@router.post("/api/demo/tender-agent/procurement/public-44fz-search", response_model=PublicProcurementSearchResponse)
def search_tender_operator_public_44fz(
    query: str | None = Form(None),
    law: str | None = Form(None),
    region: str | None = Form(None),
    date_from: str | None = Form(None),
    date_to: str | None = Form(None),
    price_from: float | None = Form(None),
    price_to: float | None = Form(None),
    deadline_from: str | None = Form(None),
    deadline_to: str | None = Form(None),
    status_filter: str | None = Form(None),
    procedure_type: str | None = Form(None),
    page: int | None = Form(None),
    page_size: int | None = Form(None),
    max_results: int | None = Form(None),
    cursor: str | None = Form(None),
    seen_registry_numbers: str | None = Form(None),
    query_q: str | None = Query(None, alias="query"),
    law_q: str | None = Query(None, alias="law"),
    region_q: str | None = Query(None, alias="region"),
    date_from_q: str | None = Query(None, alias="date_from"),
    date_to_q: str | None = Query(None, alias="date_to"),
    price_from_q: float | None = Query(None, alias="price_from"),
    price_to_q: float | None = Query(None, alias="price_to"),
    deadline_from_q: str | None = Query(None, alias="deadline_from"),
    deadline_to_q: str | None = Query(None, alias="deadline_to"),
    status_filter_q: str | None = Query(None, alias="status_filter"),
    procedure_type_q: str | None = Query(None, alias="procedure_type"),
    page_q: int | None = Query(None, alias="page"),
    page_size_q: int | None = Query(None, alias="page_size"),
    max_results_q: int | None = Query(None, alias="max_results"),
    cursor_q: str | None = Query(None, alias="cursor"),
    seen_registry_numbers_q: str | None = Query(None, alias="seen_registry_numbers"),
):
    query = query if query is not None else query_q or ""
    law = law if law is not None else law_q or "44fz"
    region = region if region is not None else region_q
    date_from = date_from if date_from is not None else date_from_q
    date_to = date_to if date_to is not None else date_to_q
    price_from = price_from if price_from is not None else price_from_q
    price_to = price_to if price_to is not None else price_to_q
    deadline_from = deadline_from if deadline_from is not None else deadline_from_q
    deadline_to = deadline_to if deadline_to is not None else deadline_to_q
    status_filter = status_filter if status_filter is not None else status_filter_q
    procedure_type = procedure_type if procedure_type is not None else procedure_type_q
    page = page if page is not None else page_q or 1
    page_size = page_size if page_size is not None else page_size_q or 10
    max_results = max_results if max_results is not None else max_results_q or 10
    cursor = cursor if cursor is not None else cursor_q
    seen_registry_numbers = seen_registry_numbers if seen_registry_numbers is not None else seen_registry_numbers_q
    parsed_seen: list[str] = []
    if seen_registry_numbers:
        try:
            import json
            parsed_seen = json.loads(seen_registry_numbers)
            if not isinstance(parsed_seen, list):
                parsed_seen = []
        except (json.JSONDecodeError, ValueError):
            parsed_seen = []
    try:
        return search_public_44fz(
            query=query,
            law=law,
            region=region,
            date_from=date_from,
            date_to=date_to,
            price_from=price_from,
            price_to=price_to,
            deadline_from=deadline_from,
            deadline_to=deadline_to,
            status_filter=status_filter,
            procedure_type=procedure_type,
            page=page,
            page_size=page_size,
            max_results=max_results,
            cursor=cursor,
            seen_registry_numbers=parsed_seen,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/demo/tender-agent/procurement/search", response_model=list[ProcurementSearchResultV2])
def search_tender_operator_procurements_v2(payload: ProcurementSearchRequestV2) -> list[ProcurementSearchResultV2]:
    try:
        results = search_procurements(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if not isinstance(results, list):
        raise HTTPException(status_code=500, detail="Unexpected procurement search response")
    return results


@router.get(
    "/api/demo/tender-agent/procurement/{source}/{procurement_id}",
    response_model=ProcurementDetails,
)
def get_tender_operator_procurement_details(source: str, procurement_id: str) -> ProcurementDetails:
    try:
        return get_procurement_details(source, procurement_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/demo/tender-agent/runs/from-procurement", response_model=ProcurementRunResponse)
def create_tender_operator_run_from_procurement(payload: ProcurementRunCreateRequest) -> ProcurementRunResponse:
    return create_run_from_procurement(payload)


@router.post("/api/demo/tender-agent/runs/from-eis-docs-archive", response_model=ProcurementRunResponse)
def create_tender_operator_run_from_eis_docs_archive(payload: EisDocsArchiveRunRequest) -> ProcurementRunResponse:
    return create_run_from_eis_docs_archive(payload)


@router.post("/api/demo/tender-agent/runs/from-search-result", response_model=SearchResultHandoffResponse)
def create_tender_operator_run_from_search_result(payload: SearchResultHandoffRequest) -> SearchResultHandoffResponse:
    return create_run_from_search_result(payload)


@router.post("/api/demo/tender-agent/runs", response_model=TenderOperatorUploadedRunCreateResponse)
async def create_tender_operator_uploaded_run(
    files: Annotated[list[UploadFile], File()],
    tender_title: str = Form(...),
    tender_category: str = Form(default="Электротехническое оборудование"),
    customer_name: str = Form(default="Промышленный заказчик"),
    notes: str | None = Form(default=None),
    target_margin_percent: float = Form(default=15),
    logistics_reserve_percent: float = Form(default=3),
    risk_reserve_percent: float = Form(default=5),
    payment_delay_days: int = Form(default=45),
) -> TenderOperatorUploadedRunCreateResponse:
    uploads: list[tuple[str, str, bytes]] = []
    for item in files:
        uploads.append((item.filename or "upload.bin", item.content_type or "application/octet-stream", await item.read()))
    return create_uploaded_demo_run(
        tender_title=tender_title,
        tender_category=tender_category,
        customer_name=customer_name,
        notes=notes,
        target_margin_percent=target_margin_percent,
        logistics_reserve_percent=logistics_reserve_percent,
        risk_reserve_percent=risk_reserve_percent,
        payment_delay_days=payment_delay_days,
        uploads=uploads,
    )


@router.post("/api/demo/tender-agent/runs/{run_id}/files", response_model=TenderOperatorUploadedRunCreateResponse)
async def append_tender_operator_uploaded_files(
    run_id: str,
    files: Annotated[list[UploadFile], File()],
) -> TenderOperatorUploadedRunCreateResponse:
    uploads: list[tuple[str, str, bytes]] = []
    for item in files:
        uploads.append((item.filename or "upload.bin", item.content_type or "application/octet-stream", await item.read()))
    return append_files_to_demo_run(run_id=run_id, uploads=uploads)


@router.get("/api/demo/tender-agent/runs", response_model=TenderOperatorUploadedRunListResponse)
def list_tender_operator_uploaded_runs() -> TenderOperatorUploadedRunListResponse:
    return list_uploaded_demo_runs()


@router.get("/api/demo/tender-agent/runs/{run_id}", response_model=TenderOperatorUploadedRunResponse)
def get_tender_operator_uploaded_run(run_id: str) -> TenderOperatorUploadedRunResponse:
    return get_uploaded_demo_run(run_id)


@router.get("/api/demo/tender-agent/runs/{run_id}/events", response_model=list[TenderOperatorRunEventFeedItem])
def get_tender_operator_uploaded_run_events(run_id: str) -> list[TenderOperatorRunEventFeedItem]:
    return [
        TenderOperatorRunEventFeedItem(
            timestamp=item.timestamp or item.created_at,
            event_type=item.event_type,
            message_ru=item.message_ru or item.message,
            step=item.step,
            severity=item.severity,
        )
        for item in load_demo_run_events(run_id)
    ]


@router.get("/api/demo/tender-agent/runs/{run_id}/procurement", response_model=ProcurementRunDetailsResponse)
def get_tender_operator_procurement_for_run(run_id: str) -> ProcurementRunDetailsResponse:
    return get_procurement_for_run(run_id)


@router.post("/api/demo/tender-agent/runs/{run_id}/analyze", response_model=TenderOperatorUploadedRunAnalyzeResponse)
def analyze_tender_operator_uploaded_run(run_id: str) -> TenderOperatorUploadedRunAnalyzeResponse:
    return analyze_uploaded_demo_run(run_id)


@router.post(
    "/api/demo/tender-agent/runs/{run_id}/commercial-core",
    response_model=CommercialCoreResponse,
)
async def evaluate_tender_operator_commercial_core(
    run_id: str,
    catalog_file: Annotated[UploadFile, File()],
    default_currency: str | None = Form(default=None),
    target_bid_amount: float | None = Form(default=None),
) -> CommercialCoreResponse:
    return evaluate_run_commercial_core(
        run_id,
        catalog_filename=catalog_file.filename or "catalog",
        catalog_content=await catalog_file.read(),
        default_currency=default_currency,
        target_bid_amount=target_bid_amount,
    )


@router.get(
    "/api/demo/tender-agent/runs/{run_id}/commercial-core",
    response_model=CommercialCoreResponse,
)
def get_tender_operator_commercial_core(run_id: str) -> CommercialCoreResponse:
    return get_run_commercial_core(run_id)


@router.get("/api/demo/tender-agent/runs/{run_id}/steps", response_model=TenderOperatorUploadedRunStepsResponse)
def get_tender_operator_uploaded_run_steps(run_id: str) -> TenderOperatorUploadedRunStepsResponse:
    return get_uploaded_demo_run_steps(run_id)


@router.get("/api/demo/tender-agent/pre-analysis")
def get_tender_operator_preanalysis(reference: str = Query(..., min_length=19)) -> dict:
    """Fast read-only preliminary screening by real EIS number or URL."""
    try:
        return preanalysis_from_public_search(reference)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/demo/tender-agent/runs/{run_id}/pre-analysis")
def get_tender_operator_fast_preanalysis(run_id: str) -> dict:
    """Fast bounded view of existing analyzed run, without re-running analysis."""
    report = get_uploaded_demo_report(run_id)
    return fast_cited_preanalysis(report.decision_core)


@router.get("/api/demo/tender-agent/runs/{run_id}/report", response_model=TenderOperatorDemoReportResponse)
def get_tender_operator_uploaded_run_report(run_id: str) -> TenderOperatorDemoReportResponse:
    return get_uploaded_demo_report(run_id)


@router.get("/api/demo/tender-agent/runs/{run_id}/report/download")
def download_tender_operator_uploaded_run_report(run_id: str):
    return get_uploaded_demo_report_download(run_id)


@router.get("/api/demo/tender-agent/runs/{run_id}/files/{file_id}/download")
def download_tender_operator_uploaded_run_source_file(run_id: str, file_id: str):
    return get_uploaded_demo_source_file_download(run_id, file_id)


@router.get("/api/demo/tender-agent/runs/{run_id}/archive/download")
def download_tender_operator_uploaded_run_archive(run_id: str):
    return get_uploaded_demo_archive_download(run_id)


@router.get("/api/demo/tender-agent/runs/{run_id}/export/docx")
def export_tender_operator_uploaded_run_docx(run_id: str) -> FileResponse:
    try:
        exported = export_demo_agent_report_docx(run_id)
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Failed to export DOCX report") from exc
    return FileResponse(
        exported.file_path,
        media_type=exported.content_type,
        filename=exported.file_name,
    )


@router.get("/api/demo/tender-agent/runs/{run_id}/export/pdf")
def export_tender_operator_uploaded_run_pdf(run_id: str) -> FileResponse:
    try:
        exported = export_demo_agent_report_pdf(run_id)
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Failed to export PDF report") from exc
    return FileResponse(
        exported.file_path,
        media_type=exported.content_type,
        filename=exported.file_name,
    )
