import type { BadgeVariant } from "@/components/ui/badge";
import type {
  QueryHistoryStatus,
  SavedQueryCreateRequestDTO,
  SavedQueryDTO,
  SavedQueryUpdateRequestDTO,
} from "@/lib/backend/types";

export const UUID_CLIENT_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isValidClientUuid(raw: string | null | undefined): raw is string {
  return typeof raw === "string" && UUID_CLIENT_RE.test(raw.trim());
}

export interface HistoryStatusMeta {
  readonly value: QueryHistoryStatus;
  readonly label: string;
  readonly variant: BadgeVariant;
}

/**
 * Exact backend-supported QueryHistoryStatus values (no invented statuses).
 * Note: FastAPI uses "failed" (not "execution_failed").
 */
export const HISTORY_STATUS_OPTIONS: readonly HistoryStatusMeta[] = [
  { value: "succeeded", label: "Succeeded", variant: "success" },
  { value: "empty", label: "Empty", variant: "neutral" },
  { value: "ambiguous", label: "Ambiguous", variant: "warning" },
  { value: "unsupported", label: "Unsupported", variant: "warning" },
  {
    value: "insufficient_schema",
    label: "Insufficient Schema",
    variant: "warning",
  },
  { value: "validation_failed", label: "Validation Failed", variant: "error" },
  { value: "timed_out", label: "Timed Out", variant: "warning" },
  { value: "failed", label: "Failed", variant: "error" },
] as const;

export function getHistoryStatusMeta(status: QueryHistoryStatus): HistoryStatusMeta {
  return (
    HISTORY_STATUS_OPTIONS.find((item) => item.value === status) ?? {
      value: status,
      label: status,
      variant: "neutral",
    }
  );
}

export function formatPersistenceTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString([], {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export interface SavedQueryFormValues {
  readonly name: string;
  readonly description: string;
  readonly question: string;
  readonly businessContext: string;
  readonly schemaName: string;
  readonly maxRows: string;
  readonly timeoutMs: string;
  readonly includeExplanation: string; // "" | "true" | "false"
  readonly forceSchemaRefresh: boolean;
  readonly additionalMaskedColumns: string;
}

export const EMPTY_SAVED_QUERY_FORM: SavedQueryFormValues = {
  name: "",
  description: "",
  question: "",
  businessContext: "",
  schemaName: "",
  maxRows: "",
  timeoutMs: "",
  includeExplanation: "true",
  forceSchemaRefresh: false,
  additionalMaskedColumns: "",
};

export function savedQueryToFormValues(item: SavedQueryDTO): SavedQueryFormValues {
  return {
    name: item.name,
    description: item.description ?? "",
    question: item.question,
    businessContext: item.business_context ?? "",
    schemaName: item.schema_name ?? "",
    maxRows: item.max_rows !== null && item.max_rows !== undefined ? String(item.max_rows) : "",
    timeoutMs:
      item.timeout_ms !== null && item.timeout_ms !== undefined
        ? String(item.timeout_ms)
        : "",
    includeExplanation:
      item.include_explanation === true
        ? "true"
        : item.include_explanation === false
          ? "false"
          : "",
    forceSchemaRefresh: item.force_schema_refresh === true,
    additionalMaskedColumns: item.additional_masked_columns.join(", "),
  };
}

export interface SavedQueryFieldErrors {
  name?: string;
  description?: string;
  question?: string;
  businessContext?: string;
  schemaName?: string;
  maxRows?: string;
  timeoutMs?: string;
  additionalMaskedColumns?: string;
}

function hasControlChars(value: string, allowNewlinesAndTabs: boolean): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code === 127) return true;
    if (code < 32) {
      if (allowNewlinesAndTabs && (code === 9 || code === 10 || code === 13)) {
        continue;
      }
      return true;
    }
  }
  return false;
}

function parseMaskedCols(raw: string):
  | { readonly ok: true; readonly values: string[] }
  | { readonly ok: false; readonly error: string } {
  const deduped: string[] = [];
  for (const part of raw.split(",")) {
    const cleaned = part.trim();
    if (!cleaned) continue;
    if (hasControlChars(cleaned, true)) {
      return {
        ok: false,
        error: "Masked column names contain unsupported control characters.",
      };
    }
    if (cleaned.length > 256) {
      return {
        ok: false,
        error: "Each masked column name must not exceed 256 characters.",
      };
    }
    if (!deduped.includes(cleaned)) deduped.push(cleaned);
  }
  if (deduped.length > 50) {
    return {
      ok: false,
      error: "You can specify at most 50 additional masked columns.",
    };
  }
  return { ok: true, values: deduped };
}

function validateCoreFields(values: SavedQueryFormValues): {
  errors: SavedQueryFieldErrors;
  cleaned: {
    name: string;
    description: string | null;
    question: string;
    business_context: string | null;
    schema_name: string | null;
    max_rows: number | null;
    timeout_ms: number | null;
    include_explanation: boolean | null;
    force_schema_refresh: boolean;
    additional_masked_columns: string[];
  };
} {
  const errors: SavedQueryFieldErrors = {};

  const name = values.name.trim();
  if (!name) {
    errors.name = "Please enter a name for this saved query.";
  } else if (hasControlChars(values.name, false)) {
    errors.name = "Name contains unsupported control characters.";
  } else if (name.length > 120) {
    errors.name = "Name must not exceed 120 characters.";
  }

  let description: string | null = null;
  if (values.description.trim()) {
    if (hasControlChars(values.description, true)) {
      errors.description = "Description contains unsupported control characters.";
    } else if (values.description.trim().length > 1000) {
      errors.description = "Description must not exceed 1000 characters.";
    } else {
      description = values.description.trim();
    }
  }

  const question = values.question.trim();
  if (!question) {
    errors.question = "Please enter a natural-language question.";
  } else if (hasControlChars(values.question, true)) {
    errors.question = "Question contains unsupported control characters.";
  } else if (question.length < 3) {
    errors.question = "Question must be at least 3 characters long.";
  } else if (question.length > 2000) {
    errors.question = "Question must not exceed 2000 characters.";
  }

  let businessContext: string | null = null;
  if (values.businessContext.trim()) {
    if (hasControlChars(values.businessContext, true)) {
      errors.businessContext =
        "Business context contains unsupported control characters.";
    } else if (values.businessContext.trim().length > 2000) {
      errors.businessContext =
        "Business context must not exceed 2000 characters.";
    } else {
      businessContext = values.businessContext.trim();
    }
  }

  let schemaName: string | null = null;
  if (values.schemaName.trim()) {
    if (hasControlChars(values.schemaName, false)) {
      errors.schemaName = "Schema name contains unsupported control characters.";
    } else if (values.schemaName.trim().length > 128) {
      errors.schemaName = "Schema name must not exceed 128 characters.";
    } else {
      schemaName = values.schemaName.trim();
    }
  }

  let maxRows: number | null = null;
  if (values.maxRows.trim()) {
    if (!/^\d+$/.test(values.maxRows.trim())) {
      errors.maxRows = "Max rows must be a whole number.";
    } else {
      const n = Number(values.maxRows.trim());
      if (!Number.isSafeInteger(n) || n < 1 || n > 1000) {
        errors.maxRows = "Max rows must be between 1 and 1000.";
      } else {
        maxRows = n;
      }
    }
  }

  let timeoutMs: number | null = null;
  if (values.timeoutMs.trim()) {
    if (!/^\d+$/.test(values.timeoutMs.trim())) {
      errors.timeoutMs = "Timeout (ms) must be a whole number.";
    } else {
      const n = Number(values.timeoutMs.trim());
      if (!Number.isSafeInteger(n) || n < 100 || n > 30_000) {
        errors.timeoutMs = "Timeout (ms) must be between 100 and 30000.";
      } else {
        timeoutMs = n;
      }
    }
  }

  let additionalMaskedColumns: string[] = [];
  if (values.additionalMaskedColumns.trim()) {
    const parsed = parseMaskedCols(values.additionalMaskedColumns);
    if (!parsed.ok) {
      errors.additionalMaskedColumns = parsed.error;
    } else {
      additionalMaskedColumns = parsed.values;
    }
  }

  const includeExplanation =
    values.includeExplanation === "true"
      ? true
      : values.includeExplanation === "false"
        ? false
        : null;

  return {
    errors,
    cleaned: {
      name,
      description,
      question,
      business_context: businessContext,
      schema_name: schemaName,
      max_rows: maxRows,
      timeout_ms: timeoutMs,
      include_explanation: includeExplanation,
      force_schema_refresh: values.forceSchemaRefresh,
      additional_masked_columns: additionalMaskedColumns,
    },
  };
}

export function validateSavedQueryCreateForm(
  values: SavedQueryFormValues,
):
  | { readonly ok: true; readonly payload: SavedQueryCreateRequestDTO }
  | { readonly ok: false; readonly errors: SavedQueryFieldErrors } {
  const { errors, cleaned } = validateCoreFields(values);
  if (Object.keys(errors).length > 0) {
    return { ok: false, errors };
  }
  const payload: {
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
  } = {
    name: cleaned.name,
    question: cleaned.question,
  };
  if (cleaned.description !== null) payload.description = cleaned.description;
  if (cleaned.business_context !== null) {
    payload.business_context = cleaned.business_context;
  }
  if (cleaned.schema_name !== null) payload.schema_name = cleaned.schema_name;
  if (cleaned.max_rows !== null) payload.max_rows = cleaned.max_rows;
  if (cleaned.timeout_ms !== null) payload.timeout_ms = cleaned.timeout_ms;
  if (cleaned.include_explanation !== null) {
    payload.include_explanation = cleaned.include_explanation;
  }
  if (cleaned.force_schema_refresh) {
    payload.force_schema_refresh = true;
  }
  if (cleaned.additional_masked_columns.length > 0) {
    payload.additional_masked_columns = cleaned.additional_masked_columns;
  }
  return { ok: true, payload };
}

export function validateSavedQueryUpdateForm(
  values: SavedQueryFormValues,
  existing: SavedQueryDTO,
):
  | { readonly ok: true; readonly payload: SavedQueryUpdateRequestDTO }
  | { readonly ok: false; readonly errors: SavedQueryFieldErrors } {
  const { errors, cleaned } = validateCoreFields(values);
  if (Object.keys(errors).length > 0) {
    return { ok: false, errors };
  }
  const payload: {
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
  } = {
    expected_version: existing.version,
  };

  if (cleaned.name !== existing.name) payload.name = cleaned.name;
  if (cleaned.description !== (existing.description ?? null)) {
    if (cleaned.description === null) {
      payload.clear_description = true;
    } else {
      payload.description = cleaned.description;
    }
  }
  if (cleaned.question !== existing.question) payload.question = cleaned.question;
  if (cleaned.business_context !== (existing.business_context ?? null)) {
    if (cleaned.business_context === null) {
      payload.clear_business_context = true;
    } else {
      payload.business_context = cleaned.business_context;
    }
  }
  if (cleaned.schema_name !== (existing.schema_name ?? null)) {
    if (cleaned.schema_name === null) {
      payload.clear_schema_name = true;
    } else {
      payload.schema_name = cleaned.schema_name;
    }
  }
  if (cleaned.max_rows !== (existing.max_rows ?? null)) {
    payload.max_rows = cleaned.max_rows;
  }
  if (cleaned.timeout_ms !== (existing.timeout_ms ?? null)) {
    payload.timeout_ms = cleaned.timeout_ms;
  }
  if (cleaned.include_explanation !== (existing.include_explanation ?? null)) {
    payload.include_explanation = cleaned.include_explanation;
  }
  if (cleaned.force_schema_refresh !== (existing.force_schema_refresh ?? false)) {
    payload.force_schema_refresh = cleaned.force_schema_refresh;
  }
  const existingMasked = existing.additional_masked_columns.join("\0");
  const nextMasked = cleaned.additional_masked_columns.join("\0");
  if (existingMasked !== nextMasked) {
    payload.additional_masked_columns = cleaned.additional_masked_columns;
  }

  return { ok: true, payload };
}
