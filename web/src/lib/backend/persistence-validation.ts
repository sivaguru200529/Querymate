import "server-only";

import type {
  PersistedQuerySettingsDTO,
  QueryHistoryBulkDeleteDTO,
  QueryHistoryDeleteDTO,
  QueryHistoryItemDTO,
  QueryHistoryListDTO,
  QueryHistoryStatus,
  QueryHistorySummaryDTO,
  SavedQueryCreateRequestDTO,
  SavedQueryDTO,
  SavedQueryDeleteDTO,
  SavedQueryListDTO,
  SavedQueryUpdateRequestDTO,
} from "@/lib/backend/contracts";
import type { ValidationResult } from "@/lib/backend/validation";

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const HISTORY_STATUS_VALUES = new Set<QueryHistoryStatus>([
  "succeeded",
  "empty",
  "ambiguous",
  "unsupported",
  "insufficient_schema",
  "validation_failed",
  "failed",
  "timed_out",
]);

const ALLOWED_HISTORY_LIST_PARAMS = new Set([
  "limit",
  "cursor",
  "status",
  "search",
]);
const ALLOWED_HISTORY_DELETE_PARAMS = new Set(["confirm"]);
const ALLOWED_SAVED_LIST_PARAMS = new Set(["limit", "cursor", "search"]);

const ALLOWED_SAVED_CREATE_KEYS = new Set([
  "name",
  "description",
  "question",
  "business_context",
  "schema_name",
  "max_rows",
  "timeout_ms",
  "include_explanation",
  "force_schema_refresh",
  "additional_masked_columns",
]);

const ALLOWED_SAVED_UPDATE_KEYS = new Set([
  "expected_version",
  "name",
  "description",
  "clear_description",
  "question",
  "business_context",
  "clear_business_context",
  "schema_name",
  "clear_schema_name",
  "max_rows",
  "timeout_ms",
  "include_explanation",
  "force_schema_refresh",
  "additional_masked_columns",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function hasDisallowedControlChars(
  value: string,
  allowNewlinesAndTabs: boolean,
): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code === 127) {
      return true;
    }
    if (code < 32) {
      if (allowNewlinesAndTabs && (code === 9 || code === 10 || code === 13)) {
        continue;
      }
      return true;
    }
  }
  return false;
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

function isNullableString(value: unknown): value is string | null {
  return value === null || value === undefined || typeof value === "string";
}

function isNullableNonNegInt(value: unknown): value is number | null {
  return (
    value === null ||
    value === undefined ||
    (typeof value === "number" && Number.isInteger(value) && value >= 0)
  );
}

function isNullableBool(value: unknown): value is boolean | null {
  return value === null || value === undefined || typeof value === "boolean";
}

export function isValidUuid(raw: string): boolean {
  return UUID_RE.test(raw);
}

function validateMaskedColumnsArray(
  raw: unknown,
): ValidationResult<string[]> {
  if (!Array.isArray(raw)) {
    return {
      ok: false,
      message: "additional_masked_columns must be an array of strings.",
    };
  }
  const deduped: string[] = [];
  for (const item of raw) {
    if (typeof item !== "string" || hasDisallowedControlChars(item, true)) {
      return {
        ok: false,
        message: "additional_masked_columns contains an invalid entry.",
      };
    }
    const cleaned = item.trim();
    if (!cleaned || cleaned.length > 256) {
      return {
        ok: false,
        message:
          "Each additional_masked_columns entry must be 1 to 256 characters.",
      };
    }
    if (!deduped.includes(cleaned)) {
      deduped.push(cleaned);
    }
  }
  if (deduped.length > 50) {
    return {
      ok: false,
      message: "additional_masked_columns must not exceed 50 entries.",
    };
  }
  return { ok: true, data: deduped };
}

function validateCommonListParams(
  url: URL,
  allowedParams: ReadonlySet<string>,
): ValidationResult<{
  limit?: string;
  cursor?: string;
  status?: QueryHistoryStatus;
  search?: string;
}> {
  for (const key of url.searchParams.keys()) {
    if (!allowedParams.has(key)) {
      return { ok: false, message: "Unsupported query parameter." };
    }
  }

  const out: {
    limit?: string;
    cursor?: string;
    status?: QueryHistoryStatus;
    search?: string;
  } = {};

  const limitValues = url.searchParams.getAll("limit");
  if (limitValues.length > 1) {
    return { ok: false, message: "Duplicate limit parameter." };
  }
  if (limitValues.length === 1) {
    const raw = (limitValues[0] ?? "").trim();
    if (!/^\d+$/.test(raw)) {
      return { ok: false, message: "limit must be an integer between 1 and 100." };
    }
    const num = Number(raw);
    if (!Number.isSafeInteger(num) || num < 1 || num > 100) {
      return { ok: false, message: "limit must be an integer between 1 and 100." };
    }
    out.limit = String(num);
  }

  const cursorValues = url.searchParams.getAll("cursor");
  if (cursorValues.length > 1) {
    return { ok: false, message: "Duplicate cursor parameter." };
  }
  if (cursorValues.length === 1) {
    const raw = (cursorValues[0] ?? "").trim();
    if (
      !raw ||
      raw.length > 512 ||
      hasDisallowedControlChars(raw, false) ||
      !/^[A-Za-z0-9_-]+=*$/.test(raw)
    ) {
      return { ok: false, message: "Invalid pagination cursor." };
    }
    out.cursor = raw;
  }

  if (allowedParams.has("status")) {
    const statusValues = url.searchParams.getAll("status");
    if (statusValues.length > 1) {
      return { ok: false, message: "Duplicate status parameter." };
    }
    if (statusValues.length === 1) {
      const raw = (statusValues[0] ?? "").trim();
      if (!HISTORY_STATUS_VALUES.has(raw as QueryHistoryStatus)) {
        return { ok: false, message: "Invalid status filter value." };
      }
      out.status = raw as QueryHistoryStatus;
    }
  }

  const searchValues = url.searchParams.getAll("search");
  if (searchValues.length > 1) {
    return { ok: false, message: "Duplicate search parameter." };
  }
  if (searchValues.length === 1) {
    const raw = searchValues[0] ?? "";
    if (hasDisallowedControlChars(raw, false)) {
      return { ok: false, message: "search contains disallowed control characters." };
    }
    const cleaned = raw.trim();
    if (cleaned.length > 200) {
      return { ok: false, message: "search must not exceed 200 characters." };
    }
    if (cleaned) {
      out.search = cleaned;
    }
  }

  return { ok: true, data: out };
}

export function validateHistoryListParams(url: URL) {
  return validateCommonListParams(url, ALLOWED_HISTORY_LIST_PARAMS);
}

export function validateSavedQueryListParams(url: URL) {
  return validateCommonListParams(url, ALLOWED_SAVED_LIST_PARAMS);
}

export function validateHistoryBulkDeleteParams(
  url: URL,
): ValidationResult<{ confirm: true }> {
  for (const key of url.searchParams.keys()) {
    if (!ALLOWED_HISTORY_DELETE_PARAMS.has(key)) {
      return { ok: false, message: "Unsupported query parameter." };
    }
  }
  const confirmValues = url.searchParams.getAll("confirm");
  if (confirmValues.length !== 1) {
    return {
      ok: false,
      message: "Explicit confirmation (confirm=true) is required to clear query history.",
    };
  }
  const raw = (confirmValues[0] ?? "").trim().toLowerCase();
  if (raw !== "true") {
    return {
      ok: false,
      message: "Explicit confirmation (confirm=true) is required to clear query history.",
    };
  }
  return { ok: true, data: { confirm: true } };
}

export function validateSavedQueryCreateBody(
  rawBody: unknown,
): ValidationResult<SavedQueryCreateRequestDTO> {
  if (!isRecord(rawBody)) {
    return { ok: false, message: "Request body must be a JSON object." };
  }
  for (const key of Object.keys(rawBody)) {
    if (!ALLOWED_SAVED_CREATE_KEYS.has(key)) {
      return { ok: false, message: "Request body contains unsupported fields." };
    }
  }

  if (typeof rawBody.name !== "string" || hasDisallowedControlChars(rawBody.name, false)) {
    return { ok: false, message: "name must be a valid string." };
  }
  const name = rawBody.name.trim();
  if (!name || name.length > 120) {
    return { ok: false, message: "name must be between 1 and 120 characters." };
  }

  if (
    typeof rawBody.question !== "string" ||
    hasDisallowedControlChars(rawBody.question, true)
  ) {
    return { ok: false, message: "question must be a valid string." };
  }
  const question = rawBody.question.trim();
  if (question.length < 3 || question.length > 2000) {
    return { ok: false, message: "question must be between 3 and 2000 characters." };
  }

  const out: {
    name: string;
    description?: string | null;
    question: string;
    business_context?: string | null;
    schema_name?: string | null;
    max_rows?: number | null;
    timeout_ms?: number | null;
    include_explanation?: boolean | null;
    force_schema_refresh?: boolean | null;
    additional_masked_columns?: string[];
  } = { name, question };

  if ("description" in rawBody && rawBody.description !== null) {
    if (
      typeof rawBody.description !== "string" ||
      hasDisallowedControlChars(rawBody.description, true)
    ) {
      return { ok: false, message: "description must be a string or null." };
    }
    const cleaned = rawBody.description.trim();
    if (cleaned.length > 1000) {
      return { ok: false, message: "description must not exceed 1000 characters." };
    }
    out.description = cleaned || null;
  }

  if ("business_context" in rawBody && rawBody.business_context !== null) {
    if (
      typeof rawBody.business_context !== "string" ||
      hasDisallowedControlChars(rawBody.business_context, true)
    ) {
      return { ok: false, message: "business_context must be a string or null." };
    }
    const cleaned = rawBody.business_context.trim();
    if (cleaned.length > 2000) {
      return { ok: false, message: "business_context must not exceed 2000 characters." };
    }
    out.business_context = cleaned || null;
  }

  if ("schema_name" in rawBody && rawBody.schema_name !== null) {
    if (
      typeof rawBody.schema_name !== "string" ||
      hasDisallowedControlChars(rawBody.schema_name, false)
    ) {
      return { ok: false, message: "schema_name must be a string or null." };
    }
    const cleaned = rawBody.schema_name.trim();
    if (cleaned.length > 128) {
      return { ok: false, message: "schema_name must not exceed 128 characters." };
    }
    out.schema_name = cleaned || null;
  }

  if ("max_rows" in rawBody && rawBody.max_rows !== null) {
    if (
      typeof rawBody.max_rows !== "number" ||
      !Number.isInteger(rawBody.max_rows) ||
      rawBody.max_rows < 1 ||
      rawBody.max_rows > 1000
    ) {
      return { ok: false, message: "max_rows must be an integer between 1 and 1000." };
    }
    out.max_rows = rawBody.max_rows;
  }

  if ("timeout_ms" in rawBody && rawBody.timeout_ms !== null) {
    if (
      typeof rawBody.timeout_ms !== "number" ||
      !Number.isInteger(rawBody.timeout_ms) ||
      rawBody.timeout_ms < 100 ||
      rawBody.timeout_ms > 30_000
    ) {
      return { ok: false, message: "timeout_ms must be an integer between 100 and 30000." };
    }
    out.timeout_ms = rawBody.timeout_ms;
  }

  if ("include_explanation" in rawBody && rawBody.include_explanation !== null) {
    if (typeof rawBody.include_explanation !== "boolean") {
      return { ok: false, message: "include_explanation must be a boolean or null." };
    }
    out.include_explanation = rawBody.include_explanation;
  }

  if ("force_schema_refresh" in rawBody && rawBody.force_schema_refresh !== null) {
    if (typeof rawBody.force_schema_refresh !== "boolean") {
      return { ok: false, message: "force_schema_refresh must be a boolean or null." };
    }
    out.force_schema_refresh = rawBody.force_schema_refresh;
  }

  if ("additional_masked_columns" in rawBody) {
    const masked = validateMaskedColumnsArray(rawBody.additional_masked_columns);
    if (!masked.ok) {
      return masked;
    }
    out.additional_masked_columns = masked.data;
  }

  return { ok: true, data: out };
}

export function validateSavedQueryUpdateBody(
  rawBody: unknown,
): ValidationResult<SavedQueryUpdateRequestDTO> {
  if (!isRecord(rawBody)) {
    return { ok: false, message: "Request body must be a JSON object." };
  }
  for (const key of Object.keys(rawBody)) {
    if (!ALLOWED_SAVED_UPDATE_KEYS.has(key)) {
      return { ok: false, message: "Request body contains unsupported fields." };
    }
  }

  if (
    typeof rawBody.expected_version !== "number" ||
    !Number.isInteger(rawBody.expected_version) ||
    rawBody.expected_version < 1
  ) {
    return { ok: false, message: "expected_version must be an integer >= 1." };
  }

  const out: {
    expected_version: number;
    name?: string | null;
    description?: string | null;
    clear_description?: boolean;
    question?: string | null;
    business_context?: string | null;
    clear_business_context?: boolean;
    schema_name?: string | null;
    clear_schema_name?: boolean;
    max_rows?: number | null;
    timeout_ms?: number | null;
    include_explanation?: boolean | null;
    force_schema_refresh?: boolean | null;
    additional_masked_columns?: string[] | null;
  } = { expected_version: rawBody.expected_version };

  if ("name" in rawBody && rawBody.name !== null) {
    if (typeof rawBody.name !== "string" || hasDisallowedControlChars(rawBody.name, false)) {
      return { ok: false, message: "name must be a valid string." };
    }
    const cleaned = rawBody.name.trim();
    if (!cleaned || cleaned.length > 120) {
      return { ok: false, message: "name must be between 1 and 120 characters." };
    }
    out.name = cleaned;
  }

  if ("description" in rawBody) {
    if (rawBody.description === null) {
      out.description = null;
    } else {
      if (
        typeof rawBody.description !== "string" ||
        hasDisallowedControlChars(rawBody.description, true)
      ) {
        return { ok: false, message: "description must be a string or null." };
      }
      const cleaned = rawBody.description.trim();
      if (cleaned.length > 1000) {
        return { ok: false, message: "description must not exceed 1000 characters." };
      }
      out.description = cleaned || null;
    }
  }

  if ("clear_description" in rawBody) {
    if (typeof rawBody.clear_description !== "boolean") {
      return { ok: false, message: "clear_description must be a boolean." };
    }
    out.clear_description = rawBody.clear_description;
  }

  if ("question" in rawBody && rawBody.question !== null) {
    if (
      typeof rawBody.question !== "string" ||
      hasDisallowedControlChars(rawBody.question, true)
    ) {
      return { ok: false, message: "question must be a valid string." };
    }
    const cleaned = rawBody.question.trim();
    if (cleaned.length < 3 || cleaned.length > 2000) {
      return { ok: false, message: "question must be between 3 and 2000 characters." };
    }
    out.question = cleaned;
  }

  if ("business_context" in rawBody) {
    if (rawBody.business_context === null) {
      out.business_context = null;
    } else {
      if (
        typeof rawBody.business_context !== "string" ||
        hasDisallowedControlChars(rawBody.business_context, true)
      ) {
        return { ok: false, message: "business_context must be a string or null." };
      }
      const cleaned = rawBody.business_context.trim();
      if (cleaned.length > 2000) {
        return { ok: false, message: "business_context must not exceed 2000 characters." };
      }
      out.business_context = cleaned || null;
    }
  }

  if ("clear_business_context" in rawBody) {
    if (typeof rawBody.clear_business_context !== "boolean") {
      return { ok: false, message: "clear_business_context must be a boolean." };
    }
    out.clear_business_context = rawBody.clear_business_context;
  }

  if ("schema_name" in rawBody) {
    if (rawBody.schema_name === null) {
      out.schema_name = null;
    } else {
      if (
        typeof rawBody.schema_name !== "string" ||
        hasDisallowedControlChars(rawBody.schema_name, false)
      ) {
        return { ok: false, message: "schema_name must be a string or null." };
      }
      const cleaned = rawBody.schema_name.trim();
      if (cleaned.length > 128) {
        return { ok: false, message: "schema_name must not exceed 128 characters." };
      }
      out.schema_name = cleaned || null;
    }
  }

  if ("clear_schema_name" in rawBody) {
    if (typeof rawBody.clear_schema_name !== "boolean") {
      return { ok: false, message: "clear_schema_name must be a boolean." };
    }
    out.clear_schema_name = rawBody.clear_schema_name;
  }

  if ("max_rows" in rawBody) {
    if (rawBody.max_rows === null) {
      out.max_rows = null;
    } else if (
      typeof rawBody.max_rows !== "number" ||
      !Number.isInteger(rawBody.max_rows) ||
      rawBody.max_rows < 1 ||
      rawBody.max_rows > 1000
    ) {
      return { ok: false, message: "max_rows must be an integer between 1 and 1000." };
    } else {
      out.max_rows = rawBody.max_rows;
    }
  }

  if ("timeout_ms" in rawBody) {
    if (rawBody.timeout_ms === null) {
      out.timeout_ms = null;
    } else if (
      typeof rawBody.timeout_ms !== "number" ||
      !Number.isInteger(rawBody.timeout_ms) ||
      rawBody.timeout_ms < 100 ||
      rawBody.timeout_ms > 30_000
    ) {
      return { ok: false, message: "timeout_ms must be an integer between 100 and 30000." };
    } else {
      out.timeout_ms = rawBody.timeout_ms;
    }
  }

  if ("include_explanation" in rawBody) {
    if (rawBody.include_explanation === null) {
      out.include_explanation = null;
    } else if (typeof rawBody.include_explanation !== "boolean") {
      return { ok: false, message: "include_explanation must be a boolean or null." };
    } else {
      out.include_explanation = rawBody.include_explanation;
    }
  }

  if ("force_schema_refresh" in rawBody) {
    if (rawBody.force_schema_refresh === null) {
      out.force_schema_refresh = null;
    } else if (typeof rawBody.force_schema_refresh !== "boolean") {
      return { ok: false, message: "force_schema_refresh must be a boolean or null." };
    } else {
      out.force_schema_refresh = rawBody.force_schema_refresh;
    }
  }

  if ("additional_masked_columns" in rawBody) {
    if (rawBody.additional_masked_columns === null) {
      out.additional_masked_columns = null;
    } else {
      const masked = validateMaskedColumnsArray(rawBody.additional_masked_columns);
      if (!masked.ok) {
        return masked;
      }
      out.additional_masked_columns = masked.data;
    }
  }

  return { ok: true, data: out };
}

// ---------------------------------------------------------------------------
// Strict Upstream Response Parsers (drop unknown keys & guard shapes)
// ---------------------------------------------------------------------------

function parseQuerySettings(raw: unknown): PersistedQuerySettingsDTO | null {
  if (!isRecord(raw)) return null;
  if (
    !isNullableNonNegInt(raw.max_rows) ||
    !isNullableNonNegInt(raw.timeout_ms) ||
    !isNullableBool(raw.include_explanation) ||
    !isNullableBool(raw.force_schema_refresh)
  ) {
    return null;
  }
  const maskedRaw = raw.additional_masked_columns ?? [];
  if (!isStringArray(maskedRaw)) return null;
  return {
    max_rows: raw.max_rows ?? null,
    timeout_ms: raw.timeout_ms ?? null,
    include_explanation: raw.include_explanation ?? null,
    force_schema_refresh: raw.force_schema_refresh ?? null,
    additional_masked_columns: maskedRaw,
  };
}

export function parseQueryHistorySummary(
  raw: unknown,
): QueryHistorySummaryDTO | null {
  if (!isRecord(raw)) return null;
  if (
    typeof raw.id !== "string" ||
    !isValidUuid(raw.id) ||
    typeof raw.request_id !== "string" ||
    typeof raw.question !== "string" ||
    !isNullableString(raw.business_context) ||
    !isNullableString(raw.schema_name) ||
    !isNullableString(raw.database_name) ||
    typeof raw.status !== "string" ||
    !HISTORY_STATUS_VALUES.has(raw.status as QueryHistoryStatus) ||
    !isNullableString(raw.error_code) ||
    !isNullableNonNegInt(raw.row_count) ||
    !isNullableBool(raw.truncated) ||
    !isNullableNonNegInt(raw.execution_duration_ms) ||
    !isStringArray(raw.referenced_tables ?? []) ||
    !isStringArray(raw.masked_columns ?? []) ||
    !isStringArray(raw.warnings ?? []) ||
    typeof raw.created_at !== "string"
  ) {
    return null;
  }
  const settings = parseQuerySettings(raw.query_settings ?? {});
  if (!settings) return null;

  // Deliberately omit generated_sql even if an upstream response included it.
  return {
    id: raw.id,
    request_id: raw.request_id,
    question: raw.question,
    business_context: raw.business_context ?? null,
    schema_name: raw.schema_name ?? null,
    query_settings: settings,
    database_name: raw.database_name ?? null,
    status: raw.status as QueryHistoryStatus,
    error_code: raw.error_code ?? null,
    row_count: raw.row_count ?? null,
    truncated: raw.truncated ?? null,
    execution_duration_ms: raw.execution_duration_ms ?? null,
    referenced_tables: (raw.referenced_tables as string[] | undefined) ?? [],
    masked_columns: (raw.masked_columns as string[] | undefined) ?? [],
    warnings: (raw.warnings as string[] | undefined) ?? [],
    created_at: raw.created_at,
  };
}

export function parseQueryHistoryItem(raw: unknown): QueryHistoryItemDTO | null {
  const summary = parseQueryHistorySummary(raw);
  if (!summary || !isRecord(raw) || !isNullableString(raw.generated_sql)) {
    return null;
  }
  return {
    ...summary,
    generated_sql: raw.generated_sql ?? null,
  };
}

export function parseQueryHistoryList(raw: unknown): QueryHistoryListDTO | null {
  if (!isRecord(raw)) return null;
  if (
    !Array.isArray(raw.items) ||
    !isNullableString(raw.next_cursor) ||
    typeof raw.has_more !== "boolean" ||
    typeof raw.limit !== "number" ||
    !Number.isInteger(raw.limit) ||
    raw.limit < 1 ||
    raw.limit > 100
  ) {
    return null;
  }
  const items: QueryHistorySummaryDTO[] = [];
  for (const item of raw.items) {
    const parsed = parseQueryHistorySummary(item);
    if (!parsed) return null;
    items.push(parsed);
  }
  return {
    items,
    next_cursor: raw.next_cursor ?? null,
    has_more: raw.has_more,
    limit: raw.limit,
  };
}

export function parseQueryHistoryDelete(raw: unknown): QueryHistoryDeleteDTO | null {
  if (!isRecord(raw)) return null;
  if (typeof raw.deleted !== "boolean" || typeof raw.id !== "string" || !isValidUuid(raw.id)) {
    return null;
  }
  return { deleted: raw.deleted, id: raw.id };
}

export function parseQueryHistoryBulkDelete(
  raw: unknown,
): QueryHistoryBulkDeleteDTO | null {
  if (!isRecord(raw)) return null;
  if (
    typeof raw.deleted_count !== "number" ||
    !Number.isInteger(raw.deleted_count) ||
    raw.deleted_count < 0
  ) {
    return null;
  }
  return { deleted_count: raw.deleted_count };
}

export function parseSavedQuery(raw: unknown): SavedQueryDTO | null {
  if (!isRecord(raw)) return null;
  const maskedRaw = raw.additional_masked_columns ?? [];
  if (
    typeof raw.id !== "string" ||
    !isValidUuid(raw.id) ||
    typeof raw.name !== "string" ||
    !isNullableString(raw.description) ||
    typeof raw.question !== "string" ||
    !isNullableString(raw.business_context) ||
    !isNullableString(raw.schema_name) ||
    !isNullableNonNegInt(raw.max_rows) ||
    !isNullableNonNegInt(raw.timeout_ms) ||
    !isNullableBool(raw.include_explanation) ||
    !isNullableBool(raw.force_schema_refresh) ||
    !isStringArray(maskedRaw) ||
    typeof raw.version !== "number" ||
    !Number.isInteger(raw.version) ||
    raw.version < 1 ||
    typeof raw.created_at !== "string" ||
    typeof raw.updated_at !== "string"
  ) {
    return null;
  }
  return {
    id: raw.id,
    name: raw.name,
    description: raw.description ?? null,
    question: raw.question,
    business_context: raw.business_context ?? null,
    schema_name: raw.schema_name ?? null,
    max_rows: raw.max_rows ?? null,
    timeout_ms: raw.timeout_ms ?? null,
    include_explanation: raw.include_explanation ?? null,
    force_schema_refresh: raw.force_schema_refresh ?? null,
    additional_masked_columns: maskedRaw,
    version: raw.version,
    created_at: raw.created_at,
    updated_at: raw.updated_at,
  };
}

export function parseSavedQueryList(raw: unknown): SavedQueryListDTO | null {
  if (!isRecord(raw)) return null;
  if (
    !Array.isArray(raw.items) ||
    !isNullableString(raw.next_cursor) ||
    typeof raw.has_more !== "boolean" ||
    typeof raw.limit !== "number" ||
    !Number.isInteger(raw.limit) ||
    raw.limit < 1 ||
    raw.limit > 100
  ) {
    return null;
  }
  const items: SavedQueryDTO[] = [];
  for (const item of raw.items) {
    const parsed = parseSavedQuery(item);
    if (!parsed) return null;
    items.push(parsed);
  }
  return {
    items,
    next_cursor: raw.next_cursor ?? null,
    has_more: raw.has_more,
    limit: raw.limit,
  };
}

export function parseSavedQueryDelete(raw: unknown): SavedQueryDeleteDTO | null {
  if (!isRecord(raw)) return null;
  if (typeof raw.deleted !== "boolean" || typeof raw.id !== "string" || !isValidUuid(raw.id)) {
    return null;
  }
  return { deleted: raw.deleted, id: raw.id };
}
