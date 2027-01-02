"""Main natural-language query endpoint for QueryMate (M8 Stage 4)."""

from collections.abc import Sequence
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.api.dependencies import (
    get_metadata_persistence_service,
    get_nl2sql_service,
    get_query_executor,
    get_result_explainer,
    get_schema_introspector,
    get_sql_validator,
)
from backend.api.errors import (
    build_execution_error_response,
    build_validation_error_response,
    resolve_request_id,
)
from backend.metadata_database import MetadataDatabaseUnavailableError
from backend.models.api import (
    APIErrorCode,
    APIExecutionPayload,
    APIQueryStatus,
    APIValidationSummary,
    ErrorAPIResponse,
    QueryAPIRequest,
    QueryAPIResponse,
)
from backend.models.metadata import (
    PersistedQuerySettings,
    QueryHistoryCreate,
    QueryHistoryStatus,
)
from backend.models.query_execution import (
    QueryExecutionRequest,
    QueryExecutionStatus,
    ResultExplanation,
    ResultExplanationStatus,
)
from backend.repositories.metadata_repository import (
    DuplicateHistoryRequestError,
    MetadataRepositoryError,
)
from backend.services.metadata_persistence import MetadataPersistenceService
from backend.services.nl2sql_service import NL2SQLService
from backend.services.query_executor import QueryExecutor
from backend.services.result_explainer import ResultExplainer
from backend.services.schema_introspector import SchemaIntrospector
from backend.services.sql_validator import SQLValidator

logger = logging.getLogger("querymate.api.query")

router = APIRouter(prefix="/api/v1", tags=["Query"])


def _build_persisted_settings(payload: QueryAPIRequest) -> PersistedQuerySettings:
    return PersistedQuerySettings(
        max_rows=payload.max_rows,
        timeout_ms=payload.timeout_ms,
        include_explanation=payload.include_explanation,
        force_schema_refresh=payload.force_schema_refresh,
        additional_masked_columns=payload.additional_masked_columns,
    )


def _record_history_best_effort(
    metadata_service: MetadataPersistenceService,
    entry: QueryHistoryCreate,
) -> None:
    """Persist metadata-only query history without ever failing the query response.

    Swallows metadata outages and duplicate request_ids with a secret-free
    warning log (never logs SQL, question text, PII, or credentials).
    """
    try:
        metadata_service.record_query_history(entry)
    except (
        MetadataDatabaseUnavailableError,
        DuplicateHistoryRequestError,
        MetadataRepositoryError,
    ) as exc:
        logger.warning(
            "Best-effort query history capture skipped (request_id=%s, error_type=%s)",
            entry.request_id,
            type(exc).__name__,
        )
    except Exception as exc:
        logger.warning(
            "Unexpected error during best-effort query history capture (request_id=%s, error_type=%s)",
            entry.request_id,
            type(exc).__name__,
        )


def _merge_warnings(*warning_groups: Sequence[str]) -> tuple[str, ...]:
    """Deduplicate warning strings across validation and execution preserving order."""
    merged: list[str] = []
    for group in warning_groups:
        for item in group:
            cleaned = item.strip()
            if cleaned and cleaned not in merged:
                merged.append(cleaned)
    return tuple(merged)


@router.post(
    "/query",
    response_model=QueryAPIResponse,
    responses={
        400: {"model": ErrorAPIResponse, "description": "Invalid input parameters."},
        422: {
            "model": ErrorAPIResponse,
            "description": "Invalid request payload or SQL validation/execution rejected.",
        },
        429: {
            "model": ErrorAPIResponse,
            "description": "Query executor busy or LLM rate limit exceeded.",
        },
        500: {"model": ErrorAPIResponse, "description": "Execution or server error."},
        502: {"model": ErrorAPIResponse, "description": "Upstream LLM error."},
        503: {
            "model": ErrorAPIResponse,
            "description": "Database or LLM service unavailable.",
        },
        504: {
            "model": ErrorAPIResponse,
            "description": "Query execution or LLM request timed out.",
        },
    },
    summary="Translate a natural-language question to validated read-only SQL and execute it",
)
def run_query(
    payload: QueryAPIRequest,
    request: Request,
    introspector: SchemaIntrospector = Depends(get_schema_introspector),
    nl2sql_service: NL2SQLService = Depends(get_nl2sql_service),
    sql_validator: SQLValidator = Depends(get_sql_validator),
    query_executor: QueryExecutor = Depends(get_query_executor),
    result_explainer: ResultExplainer = Depends(get_result_explainer),
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> QueryAPIResponse | JSONResponse:
    """Orchestrate M3 -> M5 -> M6 -> M7 -> ResultExplainer safely.

    Never accepts client-supplied SQL, never executes unvalidated SQL, refreshes
    schema once when ``force_schema_refresh=true`` so M5 and M6 share the same
    snapshot, masks default and opt-in PII columns in API rows, captures
    metadata-only query history on a best-effort basis, and preserves retrieved
    results even when Gemini result explanation or metadata persistence is unavailable.
    """
    request_id = resolve_request_id(request)
    persisted_settings = _build_persisted_settings(payload)

    # 1. Obtain/refresh schema snapshot ONCE so M5 and M6 validate against the
    #    exact same metadata and fail fast before invoking Gemini if DB is down.
    schema = introspector.introspect(
        schema_name=payload.schema_name,
        force_refresh=payload.force_schema_refresh,
    )

    # 2. Generate candidate SQL (or structured conversational outcome) via M5.
    #    Pass force_schema_refresh=False because the cache was just primed above.
    nl2sql_request = payload.to_nl2sql_request(force_schema_refresh=False)
    nl2sql_response = nl2sql_service.generate_sql(nl2sql_request)

    if nl2sql_response.status != "generated":
        _record_history_best_effort(
            metadata_service,
            QueryHistoryCreate(
                request_id=request_id,
                question=payload.question,
                business_context=payload.business_context,
                schema_name=payload.schema_name or schema.schema_name,
                query_settings=persisted_settings,
                database_name=schema.database_name,
                generated_sql=None,
                status=QueryHistoryStatus(nl2sql_response.status),
            ),
        )
        return QueryAPIResponse(
            request_id=request_id,
            status=APIQueryStatus(nl2sql_response.status),
            question=payload.question,
            sql=None,
            explanation_note=nl2sql_response.explanation,
            assumptions=nl2sql_response.assumptions,
            clarification_question=nl2sql_response.clarification_question,
            validation=None,
            execution=None,
            explanation=None,
            warnings=(),
        )

    # 3. Validate candidate SQL strictly against the matching schema via M6.
    validation_result = sql_validator.validate_nl2sql_response(nl2sql_response, schema)
    if not (
        validation_result.is_valid
        and validation_result.is_read_only_ast
        and validation_result.is_schema_validated
    ):
        _record_history_best_effort(
            metadata_service,
            QueryHistoryCreate(
                request_id=request_id,
                question=payload.question,
                business_context=payload.business_context,
                schema_name=payload.schema_name or schema.schema_name,
                query_settings=persisted_settings,
                database_name=schema.database_name,
                generated_sql=None,  # Never store unvalidated/rejected SQL.
                status=QueryHistoryStatus.VALIDATION_FAILED,
                error_code=APIErrorCode.SQL_VALIDATION_FAILED.value,
                warnings=validation_result.warnings,
            ),
        )
        return build_validation_error_response(validation_result, request_id=request_id)

    # 4. Execute ONLY validated normalized SQL via M7 read-only executor.
    execution_request = QueryExecutionRequest(
        nl2sql_response=nl2sql_response,
        validation_result=validation_result,
        request_id=request_id,
        max_rows=payload.max_rows,
        timeout_ms=payload.timeout_ms,
        include_explanation=payload.include_explanation,
    )
    execution_result = query_executor.execute(execution_request)
    if execution_result.status not in (
        QueryExecutionStatus.SUCCEEDED,
        QueryExecutionStatus.EMPTY,
    ):
        history_status = (
            QueryHistoryStatus.TIMED_OUT
            if execution_result.status == QueryExecutionStatus.TIMED_OUT
            else QueryHistoryStatus.VALIDATION_FAILED
            if execution_result.status == QueryExecutionStatus.REJECTED
            else QueryHistoryStatus.FAILED
        )
        safe_err_code = (
            APIErrorCode.QUERY_TIMEOUT.value
            if execution_result.status == QueryExecutionStatus.TIMED_OUT
            else APIErrorCode.EXECUTION_REJECTED.value
            if execution_result.status == QueryExecutionStatus.REJECTED
            else APIErrorCode.EXECUTOR_BUSY.value
            if execution_result.status == QueryExecutionStatus.BUSY
            else APIErrorCode.EXECUTION_FAILED.value
        )
        duration_ms = (
            max(0, int(round(execution_result.metadata.duration_ms)))
            if execution_result.metadata is not None
            else None
        )
        _record_history_best_effort(
            metadata_service,
            QueryHistoryCreate(
                request_id=request_id,
                question=payload.question,
                business_context=payload.business_context,
                schema_name=payload.schema_name or schema.schema_name,
                query_settings=persisted_settings,
                database_name=schema.database_name,
                generated_sql=validation_result.normalized_sql,
                status=history_status,
                error_code=safe_err_code,
                execution_duration_ms=duration_ms,
                referenced_tables=validation_result.referenced_tables,
                warnings=execution_result.warnings,
            ),
        )
        return build_execution_error_response(execution_result, request_id=request_id)

    # 5. Mask PII columns in API execution rows without mutating execution_result.
    additional_masks = payload.additional_masked_columns or None
    api_execution = APIExecutionPayload.from_execution_result(
        execution_result,
        additional_masked_columns=additional_masks,
    )

    merged_warnings = _merge_warnings(
        validation_result.warnings,
        execution_result.warnings,
    )
    _record_history_best_effort(
        metadata_service,
        QueryHistoryCreate(
            request_id=request_id,
            question=payload.question,
            business_context=payload.business_context,
            schema_name=api_execution.metadata.schema_name,
            query_settings=persisted_settings,
            database_name=api_execution.metadata.database_name,
            generated_sql=validation_result.normalized_sql,
            status=QueryHistoryStatus(execution_result.status.value),
            row_count=api_execution.metadata.row_count,
            truncated=api_execution.metadata.truncated,
            execution_duration_ms=max(
                0, int(round(api_execution.metadata.duration_ms))
            ),
            referenced_tables=validation_result.referenced_tables,
            masked_columns=api_execution.masked_columns,
            warnings=merged_warnings,
        ),
    )

    # 6. Optionally generate bounded, PII-masked result explanation via M7.
    if payload.include_explanation:
        explanation = result_explainer.explain(
            payload.question,
            execution_result,
            additional_masked_columns=additional_masks,
        )
    else:
        explanation = ResultExplanation(
            status=ResultExplanationStatus.SKIPPED,
            request_id=request_id,
            rows_provided_to_llm=0,
            was_truncated_for_llm=False,
            masked_columns=(),
        )

    return QueryAPIResponse(
        request_id=request_id,
        status=APIQueryStatus(execution_result.status.value),
        question=payload.question,
        sql=validation_result.normalized_sql,
        explanation_note=nl2sql_response.explanation,
        assumptions=nl2sql_response.assumptions,
        clarification_question=None,
        validation=APIValidationSummary.from_validation_result(validation_result),
        execution=api_execution,
        explanation=explanation,
        warnings=merged_warnings,
    )
