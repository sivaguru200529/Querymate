"""Main natural-language query endpoint for QueryMate (M8 Stage 4)."""

from collections.abc import Sequence

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.api.dependencies import (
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
from backend.models.api import (
    APIExecutionPayload,
    APIQueryStatus,
    APIValidationSummary,
    ErrorAPIResponse,
    QueryAPIRequest,
    QueryAPIResponse,
)
from backend.models.query_execution import (
    QueryExecutionRequest,
    QueryExecutionStatus,
    ResultExplanation,
    ResultExplanationStatus,
)
from backend.services.nl2sql_service import NL2SQLService
from backend.services.query_executor import QueryExecutor
from backend.services.result_explainer import ResultExplainer
from backend.services.schema_introspector import SchemaIntrospector
from backend.services.sql_validator import SQLValidator

router = APIRouter(prefix="/api/v1", tags=["Query"])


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
) -> QueryAPIResponse | JSONResponse:
    """Orchestrate M3 -> M5 -> M6 -> M7 -> ResultExplainer safely.

    Never accepts client-supplied SQL, never executes unvalidated SQL, refreshes
    schema once when ``force_schema_refresh=true`` so M5 and M6 share the same
    snapshot, masks default and opt-in PII columns in API rows, and preserves
    retrieved results even when Gemini result explanation is unavailable.
    """
    request_id = resolve_request_id(request)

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
        return build_execution_error_response(execution_result, request_id=request_id)

    # 5. Mask PII columns in API execution rows without mutating execution_result.
    additional_masks = payload.additional_masked_columns or None
    api_execution = APIExecutionPayload.from_execution_result(
        execution_result,
        additional_masked_columns=additional_masks,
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
        warnings=_merge_warnings(
            validation_result.warnings,
            execution_result.warnings,
        ),
    )
