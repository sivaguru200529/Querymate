import type { ValidatedQueryRequestDTO } from "@/lib/backend/types";

export const QUERY_LIMITS = {
  minQuestionLength: 3,
  maxQuestionLength: 2000,
  maxBusinessContextLength: 2000,
  maxSchemaNameLength: 128,
  minMaxRows: 1,
  maxMaxRows: 1000,
  minTimeoutMs: 100,
  maxTimeoutMs: 30_000,
  maxAdditionalMaskedColumns: 50,
  maxColumnNameLength: 256,
} as const;

export interface QueryFormValues {
  readonly question: string;
  readonly businessContext: string;
  readonly schemaName: string;
  readonly maxRows: string;
  readonly timeoutMs: string;
  readonly includeExplanation: boolean;
  readonly forceSchemaRefresh: boolean;
  readonly additionalMaskedColumns: string;
}

export const DEFAULT_QUERY_FORM_VALUES: QueryFormValues = {
  question: "",
  businessContext: "",
  schemaName: "",
  maxRows: "",
  timeoutMs: "",
  includeExplanation: true,
  forceSchemaRefresh: false,
  additionalMaskedColumns: "",
};

export interface QueryFieldErrors {
  question?: string;
  businessContext?: string;
  schemaName?: string;
  maxRows?: string;
  timeoutMs?: string;
  additionalMaskedColumns?: string;
}

export type QueryFormValidationResult =
  | { readonly ok: true; readonly payload: ValidatedQueryRequestDTO }
  | { readonly ok: false; readonly errors: QueryFieldErrors };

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

function parseOptionalBoundedInt(
  raw: string,
  label: string,
  min: number,
  max: number,
):
  | { readonly ok: true; readonly value: number | undefined }
  | { readonly ok: false; readonly error: string } {
  const cleaned = raw.trim();
  if (!cleaned) {
    return { ok: true, value: undefined };
  }
  if (!/^\d+$/.test(cleaned)) {
    return { ok: false, error: `${label} must be a whole number.` };
  }
  const parsed = Number(cleaned);
  if (!Number.isSafeInteger(parsed) || parsed < min || parsed > max) {
    return {
      ok: false,
      error: `${label} must be between ${min} and ${max}.`,
    };
  }
  return { ok: true, value: parsed };
}

/**
 * Validate query workspace inputs against the exact BFF/FastAPI contract
 * (`web/src/lib/backend/validation.ts` and `backend/models/api.py`).
 */
export function validateQueryForm(
  values: QueryFormValues,
): QueryFormValidationResult {
  const errors: QueryFieldErrors = {};

  const questionTrimmed = values.question.trim();
  if (!questionTrimmed) {
    errors.question = "Please enter a question to query the database.";
  } else if (hasDisallowedControlChars(values.question, true)) {
    errors.question = "Question contains unsupported control characters.";
  } else if (questionTrimmed.length < QUERY_LIMITS.minQuestionLength) {
    errors.question = `Question must be at least ${QUERY_LIMITS.minQuestionLength} characters long.`;
  } else if (questionTrimmed.length > QUERY_LIMITS.maxQuestionLength) {
    errors.question = `Question must not exceed ${QUERY_LIMITS.maxQuestionLength} characters.`;
  } else if (!/[A-Za-z0-9]/.test(questionTrimmed)) {
    errors.question = "Question must include letters or numbers.";
  }

  let businessContext: string | undefined;
  if (values.businessContext.trim()) {
    if (hasDisallowedControlChars(values.businessContext, true)) {
      errors.businessContext =
        "Business context contains unsupported control characters.";
    } else if (
      values.businessContext.trim().length >
      QUERY_LIMITS.maxBusinessContextLength
    ) {
      errors.businessContext = `Business context must not exceed ${QUERY_LIMITS.maxBusinessContextLength} characters.`;
    } else {
      businessContext = values.businessContext.trim();
    }
  }

  let schemaName: string | undefined;
  if (values.schemaName.trim()) {
    if (hasDisallowedControlChars(values.schemaName, false)) {
      errors.schemaName =
        "Schema name contains unsupported control characters.";
    } else if (
      values.schemaName.trim().length > QUERY_LIMITS.maxSchemaNameLength
    ) {
      errors.schemaName = `Schema name must not exceed ${QUERY_LIMITS.maxSchemaNameLength} characters.`;
    } else {
      schemaName = values.schemaName.trim();
    }
  }

  const maxRowsResult = parseOptionalBoundedInt(
    values.maxRows,
    "Max rows",
    QUERY_LIMITS.minMaxRows,
    QUERY_LIMITS.maxMaxRows,
  );
  if (!maxRowsResult.ok) {
    errors.maxRows = maxRowsResult.error;
  }

  const timeoutResult = parseOptionalBoundedInt(
    values.timeoutMs,
    "Timeout (ms)",
    QUERY_LIMITS.minTimeoutMs,
    QUERY_LIMITS.maxTimeoutMs,
  );
  if (!timeoutResult.ok) {
    errors.timeoutMs = timeoutResult.error;
  }

  let additionalMaskedColumns: string[] | undefined;
  if (values.additionalMaskedColumns.trim()) {
    const rawEntries = values.additionalMaskedColumns.split(",");
    const deduped: string[] = [];
    let maskedError: string | undefined;

    for (const entry of rawEntries) {
      const cleaned = entry.trim();
      if (!cleaned) {
        continue;
      }
      if (hasDisallowedControlChars(cleaned, true)) {
        maskedError =
          "Masked column names contain unsupported control characters.";
        break;
      }
      if (cleaned.length > QUERY_LIMITS.maxColumnNameLength) {
        maskedError = `Each masked column name must not exceed ${QUERY_LIMITS.maxColumnNameLength} characters.`;
        break;
      }
      if (!deduped.includes(cleaned)) {
        deduped.push(cleaned);
      }
    }

    if (!maskedError && deduped.length > QUERY_LIMITS.maxAdditionalMaskedColumns) {
      maskedError = `You can specify at most ${QUERY_LIMITS.maxAdditionalMaskedColumns} additional masked columns.`;
    }

    if (maskedError) {
      errors.additionalMaskedColumns = maskedError;
    } else if (deduped.length > 0) {
      additionalMaskedColumns = deduped;
    }
  }

  if (Object.keys(errors).length > 0) {
    return { ok: false, errors };
  }

  const payload: {
    question: string;
    business_context?: string;
    schema_name?: string;
    force_schema_refresh: boolean;
    max_rows?: number;
    timeout_ms?: number;
    include_explanation: boolean;
    additional_masked_columns?: string[];
  } = {
    question: questionTrimmed,
    include_explanation: values.includeExplanation,
    force_schema_refresh: values.forceSchemaRefresh,
  };

  if (businessContext !== undefined) {
    payload.business_context = businessContext;
  }
  if (schemaName !== undefined) {
    payload.schema_name = schemaName;
  }
  if (maxRowsResult.ok && maxRowsResult.value !== undefined) {
    payload.max_rows = maxRowsResult.value;
  }
  if (timeoutResult.ok && timeoutResult.value !== undefined) {
    payload.timeout_ms = timeoutResult.value;
  }
  if (additionalMaskedColumns !== undefined) {
    payload.additional_masked_columns = additionalMaskedColumns;
  }

  return { ok: true, payload };
}

const ISO_TIMESTAMP_RE =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;

export interface FormattedCell {
  readonly text: string;
  readonly kind: "null" | "redacted" | "boolean" | "number" | "date" | "text";
  readonly title?: string;
}

/**
 * Safely convert an arbitrary query result cell into plain text metadata for
 * React rendering (never produces HTML).
 */
export function formatResultCell(
  value: unknown,
  isMaskedColumn: boolean,
): FormattedCell {
  if (value === null || value === undefined) {
    return { text: "NULL", kind: "null" };
  }
  if (isMaskedColumn && value === "[REDACTED]") {
    return { text: "[REDACTED]", kind: "redacted" };
  }
  if (typeof value === "boolean") {
    return { text: value ? "true" : "false", kind: "boolean" };
  }
  if (typeof value === "number") {
    return {
      text: Number.isFinite(value) ? String(value) : String(value),
      kind: "number",
    };
  }
  if (typeof value === "string") {
    if (ISO_TIMESTAMP_RE.test(value)) {
      const parsed = new Date(value);
      if (!Number.isNaN(parsed.getTime())) {
        return {
          text: parsed.toLocaleString([], {
            dateStyle: "medium",
            timeStyle: "medium",
          }),
          kind: "date",
          title: value,
        };
      }
    }
    return { text: value, kind: "text" };
  }
  try {
    return { text: JSON.stringify(value), kind: "text" };
  } catch {
    return { text: "[Unrenderable value]", kind: "text" };
  }
}

export function formatDurationMs(durationMs: number): string {
  if (!Number.isFinite(durationMs) || durationMs < 0) {
    return "0 ms";
  }
  if (durationMs < 1000) {
    return `${durationMs.toFixed(durationMs < 10 ? 1 : 0)} ms`;
  }
  return `${(durationMs / 1000).toFixed(2)} s`;
}
