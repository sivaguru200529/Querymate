import { CSRF_HEADER_NAME, CSRF_HEADER_VALUE } from "@/lib/auth/client";
import type {
  QueryHistoryBulkDeleteDTO,
  QueryHistoryDeleteDTO,
  QueryHistoryItemDTO,
  QueryHistoryListDTO,
  QueryHistoryStatus,
  QueryHistorySummaryDTO,
  QueryOutcomeStatus,
  QueryResponseDTO,
  SanitizedHealthData,
  SavedQueryCreateRequestDTO,
  SavedQueryDTO,
  SavedQueryDeleteDTO,
  SavedQueryListDTO,
  SavedQueryUpdateRequestDTO,
  SchemaResponseDTO,
  ValidatedQueryRequestDTO,
  ValidationIssueSummaryDTO,
} from "@/lib/backend/types";

export interface BffErrorInfo {
  readonly status: number;
  readonly code: string;
  readonly message: string;
  readonly requestId?: string;
  readonly retryAfterSeconds?: number;
  readonly issues?: readonly ValidationIssueSummaryDTO[];
  readonly outcomeUnknown?: boolean;
}

export type HealthFetchResult =
  | {
      readonly ok: true;
      readonly data: SanitizedHealthData;
      readonly requestId?: string;
    }
  | {
      readonly ok: false;
      readonly error: BffErrorInfo;
      readonly data?: SanitizedHealthData;
    };

export type SchemaFetchResult =
  | {
      readonly ok: true;
      readonly data: SchemaResponseDTO;
      readonly requestId?: string;
    }
  | {
      readonly ok: false;
      readonly error: BffErrorInfo;
    };

export type QuerySubmitResult =
  | {
      readonly ok: true;
      readonly data: QueryResponseDTO;
      readonly requestId?: string;
    }
  | {
      readonly ok: false;
      readonly error: BffErrorInfo;
    };

const FRIENDLY_MESSAGES: Record<number, string> = {
  400: "The request was invalid. Please check your input and try again.",
  401: "Your session has expired. Please sign in again.",
  403: "The request could not be verified. Please refresh and try again.",
  404: "The requested resource was not found.",
  409: "The request conflicted with the current state of the resource.",
  413: "The request payload was too large.",
  422: "The request could not be validated by the backend.",
  429: "Too many requests. Please wait a moment before retrying.",
  500: "An internal error occurred while processing the request.",
  502: "The backend returned an unexpected response.",
  503: "The service is temporarily unavailable.",
  504: "The connection timed out while waiting for the backend.",
};

function parseRetryAfter(raw: string | null): number | undefined {
  if (!raw || !/^\d+$/.test(raw.trim())) {
    return undefined;
  }
  const value = Number(raw.trim());
  return Number.isFinite(value) && value > 0 ? value : undefined;
}

function getSafeRequestId(response: Response, bodyReqId?: unknown): string | undefined {
  if (typeof bodyReqId === "string" && bodyReqId.trim()) {
    return bodyReqId.trim().slice(0, 128);
  }
  const hdr = response.headers.get("X-Request-ID");
  if (hdr && hdr.trim()) {
    return hdr.trim().slice(0, 128);
  }
  return undefined;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isSanitizedHealthData(value: unknown): value is SanitizedHealthData {
  if (!isRecord(value)) return false;
  if (
    value.outcome !== "healthy" &&
    value.outcome !== "degraded" &&
    value.outcome !== "database_unavailable"
  ) {
    return false;
  }
  if (value.backendReachable !== true) return false;
  if (!isRecord(value.database) || !isRecord(value.llm)) return false;
  if (value.database.status !== "ok" && value.database.status !== "unavailable") {
    return false;
  }
  if (typeof value.timestamp !== "string") return false;
  return true;
}

function isSchemaResponseDTO(value: unknown): value is SchemaResponseDTO {
  if (!isRecord(value)) return false;
  if (
    typeof value.database_name !== "string" ||
    typeof value.schema_name !== "string" ||
    typeof value.dialect !== "string" ||
    typeof value.table_count !== "number" ||
    !Array.isArray(value.tables) ||
    !Array.isArray(value.relationships) ||
    typeof value.introspected_at !== "string"
  ) {
    return false;
  }
  return true;
}

function parseErrorInfo(response: Response, payload: unknown): BffErrorInfo {
  const retryAfterSeconds = parseRetryAfter(response.headers.get("Retry-After"));
  const fallbackMessage =
    FRIENDLY_MESSAGES[response.status] ?? "The request could not be completed.";

  if (isRecord(payload) && isRecord(payload.error)) {
    const err = payload.error;
    const code =
      typeof err.code === "string" && err.code.trim()
        ? err.code.trim()
        : `HTTP_${response.status}`;
    const message =
      typeof err.message === "string" && err.message.trim()
        ? err.message.trim()
        : fallbackMessage;
    const issues = Array.isArray(err.issues)
      ? (err.issues as ValidationIssueSummaryDTO[])
      : undefined;
    return {
      status: response.status,
      code,
      message,
      requestId: getSafeRequestId(response, err.requestId),
      retryAfterSeconds,
      issues,
    };
  }

  return {
    status: response.status,
    code: `HTTP_${response.status}`,
    message: fallbackMessage,
    requestId: getSafeRequestId(response),
    retryAfterSeconds,
  };
}

const VALID_QUERY_STATUSES = new Set<QueryOutcomeStatus>([
  "succeeded",
  "empty",
  "ambiguous",
  "unsupported",
  "insufficient_schema",
]);

function isQueryResponseDTO(value: unknown): value is QueryResponseDTO {
  if (!isRecord(value)) return false;
  if (
    typeof value.request_id !== "string" ||
    typeof value.status !== "string" ||
    !VALID_QUERY_STATUSES.has(value.status as QueryOutcomeStatus) ||
    typeof value.question !== "string" ||
    !Array.isArray(value.assumptions) ||
    !Array.isArray(value.warnings)
  ) {
    return false;
  }
  if (value.status === "succeeded" || value.status === "empty") {
    if (
      typeof value.sql !== "string" ||
      !isRecord(value.validation) ||
      !isRecord(value.execution) ||
      !Array.isArray(value.execution.columns) ||
      !Array.isArray(value.execution.rows) ||
      !isRecord(value.execution.metadata)
    ) {
      return false;
    }
  }
  return true;
}

function mapFetchException(
  error: unknown,
  options: { markOutcomeUnknown?: boolean } = {},
): BffErrorInfo {
  if (
    error instanceof Error &&
    (error.name === "TimeoutError" || error.name === "AbortError")
  ) {
    return {
      status: 504,
      code: "CLIENT_TIMEOUT",
      message: options.markOutcomeUnknown
        ? "The request timed out before a response arrived. Its execution outcome may be unknown."
        : "The connection timed out while waiting for the backend.",
      outcomeUnknown: options.markOutcomeUnknown || undefined,
    };
  }
  return {
    status: 503,
    code: "BACKEND_UNAVAILABLE",
    message: options.markOutcomeUnknown
      ? "A network error interrupted the request. Its execution outcome may be unknown."
      : "Unable to reach the server. Please check your connection and try again.",
    outcomeUnknown: options.markOutcomeUnknown || undefined,
  };
}

export async function fetchBackendHealth(
  options: { timeoutMs?: number } = {},
): Promise<HealthFetchResult> {
  let response: Response;
  try {
    response = await fetch("/api/backend/health", {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
      signal: AbortSignal.timeout(options.timeoutMs ?? 65_000),
    });
  } catch (error) {
    return { ok: false, error: mapFetchException(error) };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    return {
      ok: false,
      error: {
        status: response.status || 502,
        code: "INVALID_UPSTREAM_RESPONSE",
        message: "Received an unreadable health status response.",
        requestId: getSafeRequestId(response),
      },
    };
  }

  if (response.ok) {
    if (isRecord(payload) && payload.success === true && isSanitizedHealthData(payload.data)) {
      return {
        ok: true,
        data: payload.data,
        requestId: getSafeRequestId(response),
      };
    }
    return {
      ok: false,
      error: {
        status: 502,
        code: "INVALID_UPSTREAM_RESPONSE",
        message: "Status unavailable due to an unexpected response format.",
        requestId: getSafeRequestId(response),
      },
    };
  }

  const errorInfo = parseErrorInfo(response, payload);
  const embeddedHealth =
    isRecord(payload) && isSanitizedHealthData(payload.data)
      ? payload.data
      : undefined;

  return {
    ok: false,
    error: errorInfo,
    data: embeddedHealth,
  };
}

export async function fetchBackendSchema(
  params: { schemaName?: string; refresh?: boolean; timeoutMs?: number } = {},
): Promise<SchemaFetchResult> {
  const search = new URLSearchParams();
  if (params.schemaName && params.schemaName.trim()) {
    search.set("schema_name", params.schemaName.trim());
  }
  if (params.refresh) {
    search.set("refresh", "true");
  }
  const queryString = search.toString();
  const url = queryString
    ? `/api/backend/schema?${queryString}`
    : "/api/backend/schema";

  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
      signal: AbortSignal.timeout(params.timeoutMs ?? 35_000),
    });
  } catch (error) {
    return { ok: false, error: mapFetchException(error) };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    return {
      ok: false,
      error: {
        status: response.status || 502,
        code: "INVALID_UPSTREAM_RESPONSE",
        message: "Received an unreadable schema response.",
        requestId: getSafeRequestId(response),
      },
    };
  }

  if (response.ok) {
    if (isRecord(payload) && payload.success === true && isSchemaResponseDTO(payload.data)) {
      return {
        ok: true,
        data: payload.data,
        requestId: getSafeRequestId(response),
      };
    }
    return {
      ok: false,
      error: {
        status: 502,
        code: "INVALID_UPSTREAM_RESPONSE",
        message: "Received an unexpected schema response format.",
        requestId: getSafeRequestId(response),
      },
    };
  }

  return {
    ok: false,
    error: parseErrorInfo(response, payload),
  };
}

/**
 * Submit a natural-language query through the authenticated Next.js BFF.
 * Never retries automatically — POST /api/backend/query may have already
 * executed before a timeout or network interruption.
 */
export async function submitBackendQuery(
  body: ValidatedQueryRequestDTO,
  options: { timeoutMs?: number } = {},
): Promise<QuerySubmitResult> {
  let response: Response;
  try {
    response = await fetch("/api/backend/query", {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        [CSRF_HEADER_NAME]: CSRF_HEADER_VALUE,
      },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(options.timeoutMs ?? 95_000),
    });
  } catch (error) {
    return {
      ok: false,
      error: mapFetchException(error, { markOutcomeUnknown: true }),
    };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    return {
      ok: false,
      error: {
        status: response.status || 502,
        code: "INVALID_UPSTREAM_RESPONSE",
        message: "Received an unreadable response from the query endpoint.",
        requestId: getSafeRequestId(response),
        outcomeUnknown: response.status >= 500 || undefined,
      },
    };
  }

  if (response.ok) {
    if (
      isRecord(payload) &&
      payload.success === true &&
      isQueryResponseDTO(payload.data)
    ) {
      return {
        ok: true,
        data: payload.data,
        requestId: getSafeRequestId(response, payload.data.request_id),
      };
    }
    return {
      ok: false,
      error: {
        status: 502,
        code: "INVALID_UPSTREAM_RESPONSE",
        message: "Received an unexpected query response format.",
        requestId: getSafeRequestId(response),
      },
    };
  }

  const parsedError = parseErrorInfo(response, payload);
  const outcomeUnknown =
    response.status === 504 &&
    (parsedError.code === "UPSTREAM_TIMEOUT" ||
      parsedError.code === "QUERY_TIMEOUT" ||
      parsedError.code === "CLIENT_TIMEOUT" ||
      parsedError.code === "LLM_TIMEOUT")
      ? true
      : undefined;

  return {
    ok: false,
    error: outcomeUnknown ? { ...parsedError, outcomeUnknown } : parsedError,
  };
}

export type BffResult<T> =
  | {
      readonly ok: true;
      readonly data: T;
      readonly requestId?: string;
    }
  | {
      readonly ok: false;
      readonly error: BffErrorInfo;
    };

async function callPersistenceBff<T>(options: {
  readonly url: string;
  readonly method: "GET" | "POST" | "PATCH" | "DELETE";
  readonly body?: unknown;
  readonly timeoutMs?: number;
  readonly fallbackErrorMessage: string;
  readonly validate: (data: unknown) => data is T;
}): Promise<BffResult<T>> {
  const headers: Record<string, string> = {};
  if (options.method !== "GET") {
    headers["Content-Type"] = "application/json";
    headers[CSRF_HEADER_NAME] = CSRF_HEADER_VALUE;
  }

  let response: Response;
  try {
    response = await fetch(options.url, {
      method: options.method,
      credentials: "same-origin",
      cache: "no-store",
      headers: Object.keys(headers).length > 0 ? headers : undefined,
      body:
        options.method === "GET"
          ? undefined
          : JSON.stringify(options.body ?? {}),
      signal: AbortSignal.timeout(options.timeoutMs ?? 20_000),
    });
  } catch (error) {
    return {
      ok: false,
      error: mapFetchException(error),
    };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    return {
      ok: false,
      error: {
        status: response.status || 502,
        code: "INVALID_UPSTREAM_RESPONSE",
        message: options.fallbackErrorMessage,
        requestId: getSafeRequestId(response),
      },
    };
  }

  if (response.ok) {
    if (
      isRecord(payload) &&
      payload.success === true &&
      options.validate(payload.data)
    ) {
      return {
        ok: true,
        data: payload.data,
        requestId: getSafeRequestId(response),
      };
    }
    return {
      ok: false,
      error: {
        status: 502,
        code: "INVALID_UPSTREAM_RESPONSE",
        message: options.fallbackErrorMessage,
        requestId: getSafeRequestId(response),
      },
    };
  }

  return {
    ok: false,
    error: parseErrorInfo(response, payload),
  };
}

function isHistorySummaryDTO(value: unknown): value is QueryHistorySummaryDTO {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.request_id === "string" &&
    typeof value.question === "string" &&
    typeof value.status === "string" &&
    typeof value.created_at === "string" &&
    Array.isArray(value.referenced_tables) &&
    Array.isArray(value.masked_columns) &&
    Array.isArray(value.warnings)
  );
}

function isHistoryItemDTO(value: unknown): value is QueryHistoryItemDTO {
  if (!isHistorySummaryDTO(value)) return false;
  const sql = (value as unknown as Record<string, unknown>).generated_sql;
  return sql === null || sql === undefined || typeof sql === "string";
}

function isHistoryListDTO(value: unknown): value is QueryHistoryListDTO {
  return (
    isRecord(value) &&
    Array.isArray(value.items) &&
    value.items.every(isHistorySummaryDTO) &&
    typeof value.has_more === "boolean" &&
    typeof value.limit === "number"
  );
}

function isDeleteDTO(value: unknown): value is { deleted: boolean; id: string } {
  return (
    isRecord(value) &&
    typeof value.deleted === "boolean" &&
    typeof value.id === "string"
  );
}

function isBulkDeleteDTO(value: unknown): value is QueryHistoryBulkDeleteDTO {
  return (
    isRecord(value) &&
    typeof value.deleted_count === "number" &&
    Number.isInteger(value.deleted_count) &&
    value.deleted_count >= 0
  );
}

function isSavedQueryDTO(value: unknown): value is SavedQueryDTO {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.name === "string" &&
    typeof value.question === "string" &&
    typeof value.version === "number" &&
    typeof value.created_at === "string" &&
    typeof value.updated_at === "string" &&
    Array.isArray(value.additional_masked_columns)
  );
}

function isSavedQueryListDTO(value: unknown): value is SavedQueryListDTO {
  return (
    isRecord(value) &&
    Array.isArray(value.items) &&
    value.items.every(isSavedQueryDTO) &&
    typeof value.has_more === "boolean" &&
    typeof value.limit === "number"
  );
}

export function listQueryHistory(
  params: {
    limit?: number;
    cursor?: string | null;
    status?: QueryHistoryStatus | "";
    search?: string;
  } = {},
): Promise<BffResult<QueryHistoryListDTO>> {
  const qs = new URLSearchParams();
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.cursor && params.cursor.trim()) qs.set("cursor", params.cursor.trim());
  if (params.status) qs.set("status", params.status);
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  const suffix = qs.toString();
  return callPersistenceBff({
    url: suffix ? `/api/backend/history?${suffix}` : "/api/backend/history",
    method: "GET",
    fallbackErrorMessage: "Received an unexpected query history response.",
    validate: isHistoryListDTO,
  });
}

export function getQueryHistory(
  historyId: string,
): Promise<BffResult<QueryHistoryItemDTO>> {
  return callPersistenceBff({
    url: `/api/backend/history/${encodeURIComponent(historyId)}`,
    method: "GET",
    fallbackErrorMessage: "Received an unexpected query history entry response.",
    validate: isHistoryItemDTO,
  });
}

export function deleteQueryHistory(
  historyId: string,
): Promise<BffResult<QueryHistoryDeleteDTO>> {
  return callPersistenceBff({
    url: `/api/backend/history/${encodeURIComponent(historyId)}`,
    method: "DELETE",
    fallbackErrorMessage: "Received an unexpected delete history response.",
    validate: isDeleteDTO,
  });
}

export function clearQueryHistory(): Promise<BffResult<QueryHistoryBulkDeleteDTO>> {
  return callPersistenceBff({
    url: "/api/backend/history?confirm=true",
    method: "DELETE",
    fallbackErrorMessage: "Received an unexpected clear history response.",
    validate: isBulkDeleteDTO,
  });
}

export function listSavedQueries(
  params: {
    limit?: number;
    cursor?: string | null;
    search?: string;
  } = {},
): Promise<BffResult<SavedQueryListDTO>> {
  const qs = new URLSearchParams();
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.cursor && params.cursor.trim()) qs.set("cursor", params.cursor.trim());
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  const suffix = qs.toString();
  return callPersistenceBff({
    url: suffix
      ? `/api/backend/saved-queries?${suffix}`
      : "/api/backend/saved-queries",
    method: "GET",
    fallbackErrorMessage: "Received an unexpected saved queries response.",
    validate: isSavedQueryListDTO,
  });
}

export function createSavedQuery(
  body: SavedQueryCreateRequestDTO,
): Promise<BffResult<SavedQueryDTO>> {
  return callPersistenceBff({
    url: "/api/backend/saved-queries",
    method: "POST",
    body,
    fallbackErrorMessage: "Received an unexpected create saved query response.",
    validate: isSavedQueryDTO,
  });
}

export function getSavedQuery(
  savedQueryId: string,
): Promise<BffResult<SavedQueryDTO>> {
  return callPersistenceBff({
    url: `/api/backend/saved-queries/${encodeURIComponent(savedQueryId)}`,
    method: "GET",
    fallbackErrorMessage: "Received an unexpected saved query response.",
    validate: isSavedQueryDTO,
  });
}

export function updateSavedQuery(
  savedQueryId: string,
  body: SavedQueryUpdateRequestDTO,
): Promise<BffResult<SavedQueryDTO>> {
  return callPersistenceBff({
    url: `/api/backend/saved-queries/${encodeURIComponent(savedQueryId)}`,
    method: "PATCH",
    body,
    fallbackErrorMessage: "Received an unexpected update saved query response.",
    validate: isSavedQueryDTO,
  });
}

export function deleteSavedQuery(
  savedQueryId: string,
): Promise<BffResult<SavedQueryDeleteDTO>> {
  return callPersistenceBff({
    url: `/api/backend/saved-queries/${encodeURIComponent(savedQueryId)}`,
    method: "DELETE",
    fallbackErrorMessage: "Received an unexpected delete saved query response.",
    validate: isDeleteDTO,
  });
}
