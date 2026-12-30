from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.shared.config.settings import get_settings
from src.shared.db.base import Base
from src.shared.storage.gate import check_ingestion_allowed
from src.tender_research.config import load_config
from src.tender_research.document_store import download_tender_documents
from src.tender_research.eis_loader import EisTenderLoader
from src.tender_research.rag.data_platform import (
    DataPlatformDocumentProjector,
    DataPlatformError,
    DataPlatformTenderIndexer,
    build_data_platform_client,
    build_tender_collection_id,
    complete_index_counts,
    resolve_tender_collection_id,
    retrieval_backend_name,
)
from src.tender_research.rag.document_coverage import registered_document_coverage
from src.tender_research.rag.missing_attachments import recover_missing_attachments
from src.tender_research.repository import TenderRepository

logger = logging.getLogger(__name__)


def _missing_indexable_source_reason(
    *, documents_total: int, documents_downloaded: int, extracted_texts_total: int,
) -> str:
    """Classify a blocked source stage without treating missing originals as an index fault.

    Diagnostics only. Every outcome remains not-ready and requires original
    provenance; this never triggers fetches, retries, or a reduced citation gate.
    """
    if documents_total == 0:
        return (
            "source_document_metadata_unavailable: no registered source attachment links; "
            "verify notice revision and original EIS/SOAP document metadata"
        )
    if documents_downloaded == 0:
        return (
            "source_original_download_unavailable: attachment links exist but no "
            "source original is recorded as downloaded"
        )
    if extracted_texts_total == 0:
        return (
            "source_text_extraction_unavailable: downloaded source attachments "
            "have no extracted text"
        )
    return (
        "data_platform_projection_empty: extracted source text exists but "
        "no indexable document chunks were produced"
    )


class TenderPreparationStep:
    def __init__(self, name: str, status: str = "pending", message: str = "", details: str = ""):
        self.name = name
        self.status = status
        self.message = message
        self.details = details


class TenderPreparationResult:
    def __init__(
        self,
        status: str = "completed",
        registry_number: str = "",
        ready_for_analysis: bool = False,
        steps: list | None = None,
        tender_found: bool = False,
        documents_total: int = 0,
        documents_downloaded: int = 0,
        extracted_texts_total: int = 0,
        chunks_total: int = 0,
        chunks_created: int = 0,
        embeddings_total: int = 0,
        embeddings_created: int = 0,
        warnings: list | None = None,
        errors: list | None = None,
        tender_id: str | None = None,
        document_coverage: dict | None = None,
    ):
        self.status = status
        self.registry_number = registry_number
        self.ready_for_analysis = ready_for_analysis
        self.steps = steps or []
        self.tender_found = tender_found
        self.documents_total = documents_total
        self.documents_downloaded = documents_downloaded
        self.extracted_texts_total = extracted_texts_total
        self.chunks_total = chunks_total
        self.chunks_created = chunks_created
        self.embeddings_total = embeddings_total
        self.embeddings_created = embeddings_created
        self.warnings = warnings or []
        self.errors = errors or []
        self.tender_id = tender_id
        self.document_coverage = document_coverage


_DEFAULT_HASH_PROVIDER_NAMES = {"hash", "hashing", "local_hash"}


def _slugify(value: str) -> str:
    import re
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()
    return slug or "default"


def _vector_store_path(config, *, provider_name: str, model_name: str) -> str:
    if config.rag_vector_store_path:
        raw_path = config.rag_vector_store_path.format(
            provider=_slugify(provider_name),
            model=_slugify(model_name),
        )
        path = Path(raw_path)
    else:
        path = Path(config.data_dir) / "rag" / "vector_store.json"

    provider_alias = (config.rag_embeddings_provider or provider_name).strip().lower()
    if provider_alias in _DEFAULT_HASH_PROVIDER_NAMES and model_name == "local-hash-v1":
        return str(path)

    suffix = path.suffix or ".json"
    stem = path.stem if path.suffix else path.name
    named = f"{stem}__{_slugify(provider_name)}__{_slugify(model_name)}{suffix}"
    return str(path.with_name(named))


def _get_session() -> Session:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    Base.metadata.create_all(engine)
    from sqlalchemy.orm import sessionmaker
    return sessionmaker(bind=engine)()


def prepare_tender_for_analysis(
    registry_number: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    limit_documents: int | None = None,
    rebuild_chunks: bool = False,
    rebuild_embeddings: bool = False,
    session: Session | None = None,
    progress_callback=None,
    data_platform_timeout_seconds: int | None = None,
) -> TenderPreparationResult:
    check_ingestion_allowed()

    own_session = False
    if session is None:
        session = _get_session()
        own_session = True

    try:
        steps: list[TenderPreparationStep] = []
        warnings: list[str] = []
        errors: list[str] = []
        config = load_config()
        if data_platform_timeout_seconds is not None:
            if not 30 <= data_platform_timeout_seconds <= 300:
                raise ValueError("invalid Data Platform preparation timeout")
            config.rag_data_platform_timeout_seconds = max(config.rag_data_platform_timeout_seconds, data_platform_timeout_seconds)

        def emit_progress(progress_percent: int, current_step: str, message: str = "") -> None:
            if progress_callback is None:
                return
            progress_callback(
                {
                    "progress_percent": progress_percent,
                    "current_step": current_step,
                    "message": message,
                    "steps": steps,
                }
            )

        if provider:
            object.__setattr__(config, "rag_embeddings_provider", provider)
            if provider.strip().lower() not in _DEFAULT_HASH_PROVIDER_NAMES:
                object.__setattr__(config, "rag_embedding_dimension", None)
        if model:
            object.__setattr__(config, "rag_embeddings_model", model)
        if base_url:
            object.__setattr__(config, "rag_embeddings_base_url", base_url)

        retrieval_backend_name(config)
        repo = TenderRepository(session)

        tender = repo.get_tender_by_registry_number(registry_number)
        if not tender:
            step = TenderPreparationStep("check_tender_exists", "in_progress", "Tender not found in database, attempting to ingest...")
            steps.append(step)
            emit_progress(10, "check_tender_exists", step.message)
            try:
                loader = EisTenderLoader(mode="real")
                raw_tender = loader.fetch_by_registry_number(registry_number)
                if raw_tender:
                    tender = repo.upsert_tender({
                        "source": "eis",
                        "external_id": raw_tender.registry_number or raw_tender.external_id,
                        "registry_number": raw_tender.registry_number or registry_number,
                        "title": raw_tender.title,
                        "description": raw_tender.description,
                        "customer_name": raw_tender.customer_name,
                        "customer_inn": raw_tender.customer_inn,
                        "law_type": raw_tender.law_type,
                        "nmck_amount": raw_tender.nmck_amount,
                        "currency": raw_tender.currency,
                        "publication_date": raw_tender.publication_date,
                        "application_deadline": raw_tender.application_deadline,
                        "status": raw_tender.status,
                        "raw_payload": raw_tender.raw_payload,
                    })
                    if raw_tender.documents:
                        for doc in raw_tender.documents:
                            repo.upsert_document({
                                "tender_id": tender.id,
                                "source_document_id": doc.source_document_id,
                                "file_name": doc.file_name,
                                "file_url": doc.file_url,
                                "content_type": doc.content_type,
                                "size_bytes": doc.size_bytes,
                                "raw_meta": doc.raw_meta,
                            })
                    session.commit()
                    step.status = "completed"
                    step.message = f"Tender {registry_number} ingested from EIS"
                    emit_progress(25, "load_or_ingest_tender", step.message)
                else:
                    step.status = "failed"
                    step.message = f"Could not ingest tender {registry_number} from EIS"
                    emit_progress(10, "check_tender_exists", step.message)
                    errors.append(f"Tender {registry_number} not found in database and could not be ingested from EIS")
                    return TenderPreparationResult(
                        status="no_tender",
                        registry_number=registry_number,
                        ready_for_analysis=False,
                        steps=steps,
                        errors=errors,
                    )
            except Exception as e:  # noqa: BLE001 - legacy ingestion/download boundary
                logger.error("Failed to ingest tender %s: %s", registry_number, e)
                step.status = "failed"
                step.message = f"Ingestion failed: {e}"
                emit_progress(10, "check_tender_exists", step.message)
                errors.append(f"Cannot ingest tender: {e}")
                return TenderPreparationResult(
                    status="failed",
                    registry_number=registry_number,
                    ready_for_analysis=False,
                    steps=steps,
                    errors=errors,
                )
        else:
            steps.append(TenderPreparationStep("check_tender_exists", "completed", "Tender found in database"))
            emit_progress(10, "check_tender_exists", "Tender found in database")

        step = TenderPreparationStep("load_or_ingest_tender", "completed", "Tender data loaded")
        steps.append(step)
        emit_progress(25, "load_or_ingest_tender", step.message)

        # Retry a previously failed public card inventory, not an already
        # populated inventory or an ambiguous/new revision.
        try:
            recovered = recover_missing_attachments(repo, tender)
            if recovered:
                session.commit()
                steps.append(TenderPreparationStep("recover_attachments", "completed", f"Recovered {recovered} document link(s)"))
        except (ValueError, OSError) as exc:
            warnings.append(f"Missing document inventory recovery refused: {exc}")

        step = TenderPreparationStep("download_documents", "in_progress", "Starting document download...")
        steps.append(step)
        emit_progress(40, "download_documents", step.message)
        try:
            result = download_tender_documents(
                repo,
                tender,
                config,
            )
            downloaded = result.get("downloaded", 0)
            failed = result.get("failed", 0)
            # Original files exist on disk independently of Data Platform.
            # Persist verified local paths, hashes and refusal states before
            # any external processing call can fail/rollback this session.
            session.commit()
            if downloaded > 0 or failed == 0:
                step.status = "completed"
                step.message = f"Downloaded {downloaded} document(s)"
                step.details = f"failed={failed}" if failed else ""
            elif failed > 0 and downloaded == 0:
                step.status = "warning"
                step.message = f"All {failed} document(s) failed to download"
                step.details = "Check EIS availability or network"
                warnings.append(f"{failed} document(s) failed to download")
            else:
                step.status = "completed"
                step.message = "Documents already downloaded"
            emit_progress(40, "download_documents", step.message)
        except Exception as e:  # noqa: BLE001 - legacy ingestion/download boundary
            logger.error("Document download failed for %s: %s", registry_number, e)
            step.status = "failed"
            step.message = f"Download failed: {e}"
            warnings.append(f"Document download failed: {e}")
            emit_progress(40, "download_documents", step.message)

        # Treat damaged/missing originals as a blocking failure even when an
        # old chunk index happens to remain in the database. Never permit
        # those stale vectors to make a tender appear ready for analysis.
        unverified = [
            doc for doc in tender.documents
            if doc.download_status == "failed"
            and isinstance(doc.error_message, str)
            and doc.error_message.startswith("Original integrity failed:")
        ]
        if unverified:
            reason = f"Original document verification failed for {len(unverified)} file(s)"
            steps.append(TenderPreparationStep("verify_originals", "failed", reason))
            errors.append(reason)
            emit_progress(100, "verify_originals", reason)
            session.commit()  # Persist the refusal; do not re-fetch or index.
            return TenderPreparationResult(
                status="failed",
                registry_number=registry_number,
                ready_for_analysis=False,
                steps=steps,
                tender_found=True,
                documents_total=len(tender.documents),
                documents_downloaded=sum(
                    doc.download_status == "downloaded" for doc in tender.documents
                ),
                warnings=warnings,
                errors=errors,
                tender_id=tender.id,
                document_coverage=registered_document_coverage(tender.documents),
            )

        platform_projection = None
        try:
            with build_data_platform_client(config) as platform_client:
                platform_projection = DataPlatformDocumentProjector(
                    repo,
                    platform_client,
                    config,
                ).build_for_tender(
                    tender,
                    rebuild=rebuild_chunks,
                )
        except (DataPlatformError, ValueError, OSError) as e:
            logger.error(
                "Data Platform document processing failed for %s: %s",
                registry_number,
                e,
            )
            # A partial projection must never be promoted by stale chunks.
            session.rollback()
            reason = "source_document_projection_failed"
            steps.append(TenderPreparationStep("extract_text", "failed", reason))
            errors.append(reason)
            emit_progress(100, "extract_text", reason)
            return TenderPreparationResult(
                status="failed",
                registry_number=registry_number,
                ready_for_analysis=False,
                steps=steps,
                tender_found=True,
                documents_total=len(tender.documents),
                documents_downloaded=sum(
                    doc.download_status == "downloaded" for doc in tender.documents
                ),
                warnings=warnings,
                errors=errors,
                tender_id=tender.id,
                document_coverage=registered_document_coverage(tender.documents),
            )

        step = TenderPreparationStep("extract_text", "in_progress", "Checking extracted text...")
        steps.append(step)
        emit_progress(55, "extract_text", step.message)
        docs_with_text = 0
        ocr_review_documents: list = []
        for doc in tender.documents:
            if doc.text_extraction_status == "extracted" and doc.extracted_text_path:
                docs_with_text += 1
            raw_meta = doc.raw_meta if isinstance(doc.raw_meta, dict) else {}
            processing = raw_meta.get("data_platform_processing")
            review = (
                processing.get("ocr_review")
                if isinstance(processing, dict)
                else None
            )
            if isinstance(review, dict) and review.get("requires_review") is True:
                ocr_review_documents.append(doc)
        if ocr_review_documents:
            names = ", ".join(
                str(doc.file_name or doc.id) for doc in ocr_review_documents[:5]
            )
            suffix = "" if len(ocr_review_documents) <= 5 else ", ..."
            warnings.append(
                f"{len(ocr_review_documents)} OCR document(s) require human review: "
                f"{names}{suffix}"
            )
        if docs_with_text > 0:
            step.status = "completed"
            step.message = f"Text extracted for {docs_with_text} document(s)"
        else:
            step.status = "completed"
            step.message = "No text extracted (documents may have unsupported formats)"
            if not any("document download" in w for w in warnings):
                warnings.append("No documents have extracted text available")
        emit_progress(55, "extract_text", step.message)

        step = TenderPreparationStep(
            "build_chunks",
            "in_progress",
            "Using Data Platform chunk projection...",
        )
        steps.append(step)
        emit_progress(70, "build_chunks", step.message)
        chunks_existing = repo.count_chunks_by_tender(tender.id)
        if chunks_existing > 0:
            step.status = "completed"
            step.message = (
                f"Data Platform projection contains {chunks_existing} chunk(s)"
            )
            if platform_projection is not None:
                step.details = (
                    f"processed_documents={platform_projection.documents_processed}; "
                    f"projected={platform_projection.chunks_projected}; "
                    f"pruned={platform_projection.chunks_pruned}"
                )
        else:
            step.status = "completed"
            step.message = "No chunks returned by Data Platform"
            if docs_with_text == 0:
                warnings.append(
                    "No chunks created because Data Platform returned no extracted text"
                )
        emit_progress(70, "build_chunks", step.message)

        chunks_count = repo.count_chunks_by_tender(tender.id)
        embeddings_created_count = 0
        indexed_chunks_count = 0
        background_progress = None

        step = TenderPreparationStep(
            "build_embeddings",
            "in_progress",
            "Indexing chunks in Data Platform...",
        )
        steps.append(step)
        emit_progress(90, "build_embeddings", step.message)

        if chunks_count == 0:
            step.status = "skipped"
            step.message = "No chunks to index"
        else:
            try:
                with build_data_platform_client(config) as platform_client:
                    if (
                        config.rag_async_ingest_enabled
                        and chunks_count >= config.rag_async_ingest_min_chunks
                    ):
                        from src.tender_research.rag.durable_async import (
                            DurableTenderAsyncIndex,
                        )

                        background_progress = DurableTenderAsyncIndex(
                            repo, platform_client,
                            minimum_async_chunks=config.rag_async_ingest_min_chunks,
                            batch_size=config.rag_async_ingest_batch_size,
                        ).advance(tender.id)
                        indexed_chunks_count = background_progress.completed
                        embeddings_created_count = background_progress.completed
                    else:
                        platform_result = DataPlatformTenderIndexer(
                            repo, platform_client,
                        ).build_for_tender(tender.id)
                        indexed_chunks_count = platform_result.chunks_indexed
                        embeddings_created_count = platform_result.embeddings_created
                if background_progress is not None and not background_progress.ready:
                    step.status = "pending"
                    step.message = (
                        "Data Platform background indexing pending: "
                        f"completed={background_progress.completed}/{background_progress.expected}, "
                        f"queued_or_running={background_progress.running}"
                    )
                    step.details = (
                        f"collection={background_progress.collection_id}; "
                        f"submitted={background_progress.submitted}; "
                        f"next_offset={background_progress.next_offset}"
                    )
                    warnings.append(step.message)
                elif background_progress is not None:
                    step.status = "completed"
                    step.message = f"Background index verified ({background_progress.completed} chunks)"
                    step.details = f"collection={background_progress.collection_id}"
                else:
                    if (
                        indexed_chunks_count == chunks_count
                        and embeddings_created_count == chunks_count
                    ):
                        step.status = "completed"
                        step.message = (
                            "Indexed "
                            f"{indexed_chunks_count} tender chunk(s) in Data Platform"
                        )
                        step.details = (
                            f"collection={platform_result.collection_id}; "
                            f"platform_chunks={platform_result.platform_chunks_created}; "
                            f"embeddings={embeddings_created_count}"
                        )
                    else:
                        step.status = "failed"
                        step.message = (
                            "Data Platform indexing incomplete: "
                            f"indexed={indexed_chunks_count}/{chunks_count}, "
                            f"embeddings={embeddings_created_count}"
                        )
                        warnings.append(step.message)
            except (DataPlatformError, ValueError) as e:
                logger.error(
                    "Data Platform indexing failed for %s: %s",
                    registry_number,
                    e,
                )
                step.status = "failed"
                step.message = f"Data Platform indexing failed: {e}"
                warnings.append(step.message)
        emit_progress(90, "build_embeddings", step.message)

        step = TenderPreparationStep(
            "readiness_check",
            "in_progress",
            "Checking readiness...",
        )
        steps.append(step)
        emit_progress(100, "readiness_check", step.message)
        final_chunks = repo.count_chunks_by_tender(tender.id)
        final_docs_with_text = repo.count_extracted_documents_by_tender(tender.id)

        final_embeddings = embeddings_created_count
        ready = (
            final_chunks > 0
            and indexed_chunks_count == final_chunks
            and final_embeddings == final_chunks
        )
        if ready:
            step.status = "completed"
            step.message = (
                "Ready for analysis via Data Platform "
                f"(chunks={final_chunks}, embeddings={final_embeddings})"
            )
        elif background_progress is not None and not background_progress.ready:
            step.status = "pending"
            step.message = (
                "Data Platform background index is not yet searchable "
                f"({background_progress.completed}/{final_chunks} chunks complete)"
            )
        elif final_chunks == 0:
            step.status = "failed"
            step.message = _missing_indexable_source_reason(
                documents_total=len(tender.documents),
                documents_downloaded=sum(
                    doc.download_status == "downloaded" for doc in tender.documents
                ),
                extracted_texts_total=final_docs_with_text,
            )
            errors.append(step.message)
        else:
            step.status = "failed"
            step.message = (
                "Data Platform index is incomplete "
                f"(indexed={indexed_chunks_count}/{final_chunks}, "
                f"embeddings={final_embeddings})"
            )
            errors.append(step.message)
        emit_progress(100, "readiness_check", step.message)

        overall_status = "completed" if ready else "completed_with_warnings"
        if ready and ocr_review_documents:
            overall_status = "completed_with_warnings"
        if errors:
            overall_status = "failed"

        return TenderPreparationResult(
            status=overall_status,
            registry_number=registry_number,
            ready_for_analysis=ready,
            steps=steps,
            tender_found=True,
            documents_total=len(tender.documents),
            documents_downloaded=sum(1 for d in tender.documents if d.download_status == "downloaded"),
            extracted_texts_total=final_docs_with_text,
            chunks_total=final_chunks,
            chunks_created=sum(s.name == "build_chunks" and s.status == "completed" for s in steps),
            embeddings_total=final_embeddings,
            embeddings_created=embeddings_created_count,
            warnings=warnings,
            errors=errors,
            tender_id=tender.id,
            document_coverage=registered_document_coverage(tender.documents),
        )
    finally:
        if own_session:
            session.close()


def check_preparation_status(
    registry_number: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    session: Session | None = None,
) -> dict:
    own_session = False
    if session is None:
        session = _get_session()
        own_session = True

    try:
        config = load_config()
        if provider:
            object.__setattr__(config, "rag_embeddings_provider", provider)
        if model:
            object.__setattr__(config, "rag_embeddings_model", model)

        repo = TenderRepository(session)
        retrieval_backend_name(config)
        tender = repo.get_tender_by_registry_number(registry_number)

        if not tender:
            return {
                "registry_number": registry_number,
                "tender_found": False,
                "documents_total": 0,
                "documents_downloaded": 0,
                "extracted_texts_total": 0,
                "chunks_total": 0,
                "embeddings_total": 0,
                "ready_for_analysis": False,
                "missing": ["tender"],
            }

        docs_total = len(tender.documents)
        integrity_blocked = any(
            doc.download_status == "failed"
            and isinstance(doc.error_message, str)
            and doc.error_message.startswith("Original integrity failed:")
            for doc in tender.documents
        )
        docs_downloaded = sum(1 for d in tender.documents if d.download_status == "downloaded")
        docs_with_text = repo.count_extracted_documents_by_tender(tender.id)
        chunks_total = repo.count_chunks_by_tender(tender.id)
        platform_error = None
        canonical_collection_id = build_tender_collection_id(repo, tender.id)
        platform_collection_id = canonical_collection_id
        embeddings_total = 0
        if canonical_collection_id and chunks_total > 0 and not integrity_blocked:
            try:
                with build_data_platform_client(config) as platform_client:
                    resolved_collection_id = resolve_tender_collection_id(
                        repo, platform_client, tender.id
                    )
                    if resolved_collection_id is None:
                        raise DataPlatformError("Data Platform tender index is missing")
                    platform_collection_id = resolved_collection_id
                    stats = platform_client.collection_stats(resolved_collection_id)
                embeddings_total = int(stats.get("embeddings", 0))
                platform_ready = complete_index_counts(stats, chunks_total)
                if config.rag_async_ingest_enabled:
                    from src.tender_research.rag.durable_async import (
                        AsyncTenderIndexPending,
                        require_existing_background_ready,
                    )

                    try:
                        require_existing_background_ready(
                            repo, tender.id, enabled=True,
                            minimum_async_chunks=config.rag_async_ingest_min_chunks,
                            collection_stats=stats,
                        )
                    except AsyncTenderIndexPending:
                        platform_ready = False
                        platform_error = "async_index_pending"
            except (DataPlatformError, ValueError) as exc:
                platform_ready = False
                platform_error = type(exc).__name__
        else:
            platform_ready = False
        missing = []
        if integrity_blocked:
            missing.append("original_integrity")
        if not tender:
            missing.append("tender")
        if docs_total == 0:
            missing.append("documents")
        if docs_with_text == 0:
            missing.append("extracted_text")
        if chunks_total == 0:
            missing.append("chunks")
        if not platform_ready:
            missing.append("data_platform_index")
        ready = chunks_total > 0 and platform_ready and not integrity_blocked

        return {
            "registry_number": registry_number,
            "tender_found": True,
            "documents_total": docs_total,
            "documents_downloaded": docs_downloaded,
            "extracted_texts_total": docs_with_text,
            "chunks_total": chunks_total,
            "embeddings_total": embeddings_total,
            "ready_for_analysis": ready,
            "document_coverage": registered_document_coverage(tender.documents),
            "missing": missing,
            "retrieval_backend": "data_platform",
            "data_platform_collection_id": platform_collection_id,
            "data_platform_error": platform_error,
        }
    finally:
        if own_session:
            session.close()
