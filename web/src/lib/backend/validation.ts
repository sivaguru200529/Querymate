import "server-only";

import type {
  QueryColumnMetadataDTO,
  QueryExecutionMetadataDTO,
  QueryExecutionPayloadDTO,
  QueryOutcomeStatus,
  QueryResponseDTO,
  QueryValidationSummaryDTO,
  ResultExplanationDTO,
  SanitizedHealthData,
  SchemaCheckConstraintDTO,
  SchemaColumnDTO,
  SchemaForeignKeyDTO,
  SchemaRelationshipDTO,
  SchemaResponseDTO,
  SchemaTableDTO,
  SchemaUniqueConstraintDTO,
  ValidatedQueryRequestDTO,
  ValidationIssueSummaryDTO,
} from "@/lib/backend/contracts";

const ALLOWED_QUERY_KEYS = new Set<string>([
  "question",
  "business_context",
  "schema_name",
  "force_schema_refresh",
  "max_rows",
  "timeout_ms",
  "include_explanation",
  "additional_masked_columns",
]);

const ALLOWED_SCHEMA_PARAMS = new Set<string>(["schema_name", "refresh"]);

const QUERY_STATUS_VALUES = new Set<QueryOutcomeStatus>([
  "succeeded",
  "empty",
  "ambiguous",
  "unsupported",
  "insufficient_schema",
]);

const RELATIONSHIP_TYPES = new Set([
  "many_to_one",
  "one_to_many",
  "one_to_one",
]);

const EXPLANATION_STATUSES = new Set([
  "explained",
  "empty_result",
  "skipped",
  "unavailable",
]);

export type ValidationResult<T> =
  | { readonly ok: true; readonly data: T }
  | { readonly ok: false; readonly message: string };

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

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isNonNegativeInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

export function validateSchemaQueryParams(
  url: URL,
): ValidationResult<{ schemaName: string | null; refresh: boolean }> {
  for (const key of url.searchParams.keys()) {
    if (!ALLOWED_SCHEMA_PARAMS.has(key)) {
      return { ok: false, message: "Unsupported query parameter." };
    }
  }

  const schemaValues = url.searchParams.getAll("schema_name");
  if (schemaValues.length > 1) {
    return { ok: false, message: "Duplicate schema_name parameter." };
  }
  let schemaName: string | null = null;
  if (schemaValues.length === 1) {
    const raw = schemaValues[0] ?? "";
    if (hasDisallowedControlChars(raw, false)) {
      return { ok: false, message: "schema_name contains invalid characters." };
    }
    const cleaned = raw.trim();
    if (!cleaned || cleaned.length > 128) {
      return {
        ok: false,
        message: "schema_name must be between 1 and 128 characters.",
      };
    }
    schemaName = cleaned;
  }

  const refreshValues = url.searchParams.getAll("refresh");
  if (refreshValues.length > 1) {
    return { ok: false, message: "Duplicate refresh parameter." };
  }
  let refresh = false;
  if (refreshValues.length === 1) {
    const raw = (refreshValues[0] ?? "").trim().toLowerCase();
    if (raw === "true") {
      refresh = true;
    } else if (raw === "false") {
      refresh = false;
    } else {
      return { ok: false, message: "refresh must be 'true' or 'false'." };
    }
  }

  return { ok: true, data: { schemaName, refresh } };
}

export function validateQueryRequestBody(
  rawBody: unknown,
): ValidationResult<ValidatedQueryRequestDTO> {
  if (!isRecord(rawBody)) {
    return { ok: false, message: "Request body must be a JSON object." };
  }

  for (const key of Object.keys(rawBody)) {
    if (!ALLOWED_QUERY_KEYS.has(key)) {
      return { ok: false, message: "Request body contains unsupported fields." };
    }
  }

  // question (required, 3..2000, alphanumeric, allowed \t\n\r)
  if (typeof rawBody.question !== "string") {
    return { ok: false, message: "question must be a string." };
  }
  if (hasDisallowedControlChars(rawBody.question, true)) {
    return {
      ok: false,
      message: "question contains disallowed control characters.",
    };
  }
  const question = rawBody.question.trim();
  if (question.length < 3 || question.length > 2000) {
    return {
      ok: false,
      message: "question must be between 3 and 2000 characters.",
    };
  }
  if (!/[A-Za-z0-9]/.test(question)) {
    return {
      ok: false,
      message: "question must contain alphanumeric content.",
    };
  }

  const result: {
    question: string;
    business_context?: string | null;
    schema_name?: string | null;
    force_schema_refresh?: boolean;
    max_rows?: number | null;
    timeout_ms?: number | null;
    include_explanation?: boolean;
    additional_masked_columns?: string[];
  } = { question };

  if ("business_context" in rawBody && rawBody.business_context !== null) {
    if (typeof rawBody.business_context !== "string") {
      return { ok: false, message: "business_context must be a string or null." };
    }
    if (hasDisallowedControlChars(rawBody.business_context, true)) {
      return {
        ok: false,
        message: "business_context contains disallowed control characters.",
      };
    }
    const cleaned = rawBody.business_context.trim();
    if (cleaned.length > 2000) {
      return {
        ok: false,
        message: "business_context must not exceed 2000 characters.",
      };
    }
    if (cleaned) {
      result.business_context = cleaned;
    }
  }

  if ("schema_name" in rawBody && rawBody.schema_name !== null) {
    if (typeof rawBody.schema_name !== "string") {
      return { ok: false, message: "schema_name must be a string or null." };
    }
    if (hasDisallowedControlChars(rawBody.schema_name, false)) {
      return {
        ok: false,
        message: "schema_name contains disallowed control characters.",
      };
    }
    const cleaned = rawBody.schema_name.trim();
    if (cleaned.length > 128) {
      return {
        ok: false,
        message: "schema_name must not exceed 128 characters.",
      };
    }
    if (cleaned) {
      result.schema_name = cleaned;
    }
  }

  if ("force_schema_refresh" in rawBody) {
    if (typeof rawBody.force_schema_refresh !== "boolean") {
      return { ok: false, message: "force_schema_refresh must be a boolean." };
    }
    result.force_schema_refresh = rawBody.force_schema_refresh;
  }

  if ("max_rows" in rawBody && rawBody.max_rows !== null) {
    if (
      typeof rawBody.max_rows !== "number" ||
      !Number.isInteger(rawBody.max_rows) ||
      rawBody.max_rows < 1 ||
      rawBody.max_rows > 1000
    ) {
      return {
        ok: false,
        message: "max_rows must be an integer between 1 and 1000.",
      };
    }
    result.max_rows = rawBody.max_rows;
  }

  if ("timeout_ms" in rawBody && rawBody.timeout_ms !== null) {
    if (
      typeof rawBody.timeout_ms !== "number" ||
      !Number.isInteger(rawBody.timeout_ms) ||
      rawBody.timeout_ms < 100 ||
      rawBody.timeout_ms > 30_000
    ) {
      return {
        ok: false,
        message: "timeout_ms must be an integer between 100 and 30000.",
      };
    }
    result.timeout_ms = rawBody.timeout_ms;
  }

  if ("include_explanation" in rawBody) {
    if (typeof rawBody.include_explanation !== "boolean") {
      return { ok: false, message: "include_explanation must be a boolean." };
    }
    result.include_explanation = rawBody.include_explanation;
  }

  if ("additional_masked_columns" in rawBody) {
    if (!Array.isArray(rawBody.additional_masked_columns)) {
      return {
        ok: false,
        message: "additional_masked_columns must be an array of strings.",
      };
    }
    const deduped: string[] = [];
    for (const item of rawBody.additional_masked_columns) {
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
    result.additional_masked_columns = deduped;
  }

  return { ok: true, data: result };
}

export function sanitizeTextForClient(
  value: string,
  maxLength: number,
  secretsToScrub: readonly string[] = [],
): string {
  let scrubbed = value;
  for (const secret of secretsToScrub) {
    if (secret) {
      scrubbed = scrubbed.split(secret).join("[REDACTED]");
    }
  }
  const normalized = scrubbed
    .replace(/[\x00-\x1f\x7f]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (normalized.length > maxLength) {
    return `${normalized.slice(0, maxLength - 3).trimEnd()}...`;
  }
  return normalized;
}

export function parseSanitizedHealthResponse(
  raw: unknown,
  httpStatus: number,
): SanitizedHealthData | null {
  if (!isRecord(raw)) {
    return null;
  }
  const overallStatus = raw.status;
  if (
    overallStatus !== "ok" &&
    overallStatus !== "degraded" &&
    overallStatus !== "unavailable"
  ) {
    return null;
  }
  if (!isRecord(raw.database) || !isRecord(raw.llm)) {
    return null;
  }
  if (typeof raw.timestamp !== "string" || !raw.timestamp.trim()) {
    return null;
  }

  const dbStatus = raw.database.status;
  if (dbStatus !== "ok" && dbStatus !== "unavailable") {
    return null;
  }
  if (!isNullableString(raw.database.database) || !isNullableString(raw.database.error)) {
    return null;
  }

  // Enforce consistency between upstream HTTP status and DB status.
  if (httpStatus === 200 && dbStatus !== "ok") {
    return null;
  }
  if (httpStatus === 503 && dbStatus !== "unavailable") {
    return null;
  }

  const llm = raw.llm;
  if (
    typeof llm.model !== "string" ||
    !llm.model.trim() ||
    typeof llm.api_key_configured !== "boolean" ||
    !isFiniteNumber(llm.timeout_seconds) ||
    !isFiniteNumber(llm.max_output_tokens) ||
    !isFiniteNumber(llm.max_attempts) ||
    !isFiniteNumber(llm.temperature)
  ) {
    return null;
  }

  const outcome =
    dbStatus === "unavailable"
      ? "database_unavailable"
      : overallStatus === "ok"
        ? "healthy"
        : "degraded";

  return {
    outcome,
    backendReachable: true,
    overallStatus,
    database: {
      status: dbStatus,
      database:
        typeof raw.database.database === "string" && raw.database.database.trim()
          ? sanitizeTextForClient(raw.database.database, 256)
          : null,
      error:
        dbStatus === "unavailable"
          ? "Database service is currently unavailable."
          : null,
    },
    llm: {
      model: sanitizeTextForClient(llm.model, 256),
      apiKeyConfigured: llm.api_key_configured,
      timeoutSeconds: llm.timeout_seconds,
      maxOutputTokens: llm.max_output_tokens,
      maxAttempts: llm.max_attempts,
      temperature: llm.temperature,
    },
    timestamp: raw.timestamp,
  };
}

function parseSchemaColumn(raw: unknown): SchemaColumnDTO | null {
  if (!isRecord(raw)) return null;
  if (
    typeof raw.name !== "string" ||
    typeof raw.data_type !== "string" ||
    typeof raw.nullable !== "boolean"
  ) {
    return null;
  }
  return {
    name: raw.name,
    data_type: raw.data_type,
    nullable: raw.nullable,
    is_primary_key: raw.is_primary_key === true,
    is_unique: raw.is_unique === true,
  };
}

function parseSchemaForeignKey(raw: unknown): SchemaForeignKeyDTO | null {
  if (!isRecord(raw)) return null;
  if (
    !isStringArray(raw.constrained_columns) ||
    typeof raw.referred_table !== "string" ||
    !isStringArray(raw.referred_columns) ||
    !isNullableString(raw.constraint_name) ||
    !isNullableString(raw.referred_schema) ||
    !isNullableString(raw.on_delete) ||
    !isNullableString(raw.on_update)
  ) {
    return null;
  }
  return {
    constraint_name: raw.constraint_name ?? null,
    constrained_columns: raw.constrained_columns,
    referred_schema: raw.referred_schema ?? null,
    referred_table: raw.referred_table,
    referred_columns: raw.referred_columns,
    on_delete: raw.on_delete ?? null,
    on_update: raw.on_update ?? null,
  };
}

function parseSchemaUnique(raw: unknown): SchemaUniqueConstraintDTO | null {
  if (!isRecord(raw)) return null;
  if (!isStringArray(raw.columns) || !isNullableString(raw.constraint_name)) {
    return null;
  }
  return {
    constraint_name: raw.constraint_name ?? null,
    columns: raw.columns,
  };
}

function parseSchemaCheck(raw: unknown): SchemaCheckConstraintDTO | null {
  if (!isRecord(raw)) return null;
  if (typeof raw.sqltext !== "string" || !isNullableString(raw.constraint_name)) {
    return null;
  }
  return {
    constraint_name: raw.constraint_name ?? null,
    sqltext: raw.sqltext,
  };
}

function parseSchemaTable(raw: unknown): SchemaTableDTO | null {
  if (!isRecord(raw)) return null;
  const foreignKeysRaw = raw.foreign_keys ?? [];
  const uniqueConstraintsRaw = raw.unique_constraints ?? [];
  const checkConstraintsRaw = raw.check_constraints ?? [];
  if (
    typeof raw.schema_name !== "string" ||
    typeof raw.table_name !== "string" ||
    !Array.isArray(raw.columns) ||
    !isStringArray(raw.primary_key ?? []) ||
    !isNullableString(raw.primary_key_name) ||
    !Array.isArray(foreignKeysRaw) ||
    !Array.isArray(uniqueConstraintsRaw) ||
    !Array.isArray(checkConstraintsRaw)
  ) {
    return null;
  }

  const columns: SchemaColumnDTO[] = [];
  for (const col of raw.columns) {
    const parsed = parseSchemaColumn(col);
    if (!parsed) return null;
    columns.push(parsed);
  }

  const foreignKeys: SchemaForeignKeyDTO[] = [];
  for (const fk of foreignKeysRaw) {
    const parsed = parseSchemaForeignKey(fk);
    if (!parsed) return null;
    foreignKeys.push(parsed);
  }

  const uniqueConstraints: SchemaUniqueConstraintDTO[] = [];
  for (const uq of uniqueConstraintsRaw) {
    const parsed = parseSchemaUnique(uq);
    if (!parsed) return null;
    uniqueConstraints.push(parsed);
  }

  const checkConstraints: SchemaCheckConstraintDTO[] = [];
  for (const chk of checkConstraintsRaw) {
    const parsed = parseSchemaCheck(chk);
    if (!parsed) return null;
    checkConstraints.push(parsed);
  }

  return {
    schema_name: raw.schema_name,
    table_name: raw.table_name,
    columns,
    primary_key: (raw.primary_key as string[] | undefined) ?? [],
    primary_key_name: raw.primary_key_name ?? null,
    foreign_keys: foreignKeys,
    unique_constraints: uniqueConstraints,
    check_constraints: checkConstraints,
  };
}

function parseSchemaRelationship(raw: unknown): SchemaRelationshipDTO | null {
  if (!isRecord(raw)) return null;
  if (
    typeof raw.from_table !== "string" ||
    !isStringArray(raw.from_columns) ||
    typeof raw.to_table !== "string" ||
    !isStringArray(raw.to_columns) ||
    typeof raw.relationship_type !== "string" ||
    !RELATIONSHIP_TYPES.has(raw.relationship_type) ||
    !isNullableString(raw.constraint_name)
  ) {
    return null;
  }
  return {
    from_table: raw.from_table,
    from_columns: raw.from_columns,
    to_table: raw.to_table,
    to_columns: raw.to_columns,
    relationship_type: raw.relationship_type as SchemaRelationshipDTO["relationship_type"],
    constraint_name: raw.constraint_name ?? null,
  };
}

export function parseSchemaResponse(raw: unknown): SchemaResponseDTO | null {
  if (!isRecord(raw)) return null;
  const relationshipsRaw = raw.relationships ?? [];
  if (
    typeof raw.database_name !== "string" ||
    typeof raw.schema_name !== "string" ||
    typeof raw.dialect !== "string" ||
    !isNonNegativeInt(raw.table_count) ||
    !Array.isArray(raw.tables) ||
    !Array.isArray(relationshipsRaw) ||
    typeof raw.introspected_at !== "string"
  ) {
    return null;
  }
  if (raw.table_count !== raw.tables.length) {
    return null;
  }

  const tables: SchemaTableDTO[] = [];
  for (const tbl of raw.tables) {
    const parsed = parseSchemaTable(tbl);
    if (!parsed) return null;
    tables.push(parsed);
  }

  const relationships: SchemaRelationshipDTO[] = [];
  for (const rel of relationshipsRaw) {
    const parsed = parseSchemaRelationship(rel);
    if (!parsed) return null;
    relationships.push(parsed);
  }

  return {
    database_name: raw.database_name,
    schema_name: raw.schema_name,
    dialect: raw.dialect,
    table_count: raw.table_count,
    tables,
    relationships,
    introspected_at: raw.introspected_at,
  };
}

export function parseSanitizedIssues(
  raw: unknown,
  secretsToScrub: readonly string[] = [],
): ValidationIssueSummaryDTO[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  const issues: ValidationIssueSummaryDTO[] = [];
  for (const item of raw.slice(0, 20)) {
    if (!isRecord(item)) continue;
    if (
      typeof item.code !== "string" ||
      (item.severity !== "error" && item.severity !== "warning") ||
      typeof item.message !== "string"
    ) {
      continue;
    }
    issues.push({
      code: sanitizeTextForClient(item.code, 64, secretsToScrub),
      severity: item.severity,
      message: sanitizeTextForClient(item.message, 500, secretsToScrub),
    });
  }
  return issues;
}

function parseValidationSummary(raw: unknown): QueryValidationSummaryDTO | null {
  if (!isRecord(raw)) return null;
  if (
    typeof raw.is_valid !== "boolean" ||
    typeof raw.is_read_only_ast !== "boolean" ||
    typeof raw.is_schema_validated !== "boolean" ||
    !isStringArray(raw.referenced_tables ?? []) ||
    !isStringArray(raw.warnings ?? [])
  ) {
    return null;
  }
  return {
    is_valid: raw.is_valid,
    is_read_only_ast: raw.is_read_only_ast,
    is_schema_validated: raw.is_schema_validated,
    referenced_tables: (raw.referenced_tables as string[] | undefined) ?? [],
    warnings: (raw.warnings as string[] | undefined) ?? [],
  };
}

function parseExecutionPayload(raw: unknown): QueryExecutionPayloadDTO | null {
  if (!isRecord(raw)) return null;
  if (raw.status !== "succeeded" && raw.status !== "empty") return null;
  const columnsRaw = raw.columns ?? [];
  const rowsRaw = raw.rows ?? [];
  const maskedColumnsRaw = raw.masked_columns ?? [];
  if (
    !Array.isArray(columnsRaw) ||
    !Array.isArray(rowsRaw) ||
    !isRecord(raw.metadata) ||
    !isStringArray(maskedColumnsRaw)
  ) {
    return null;
  }

  const columns: QueryColumnMetadataDTO[] = [];
  for (const col of columnsRaw) {
    if (
      !isRecord(col) ||
      typeof col.name !== "string" ||
      !isNullableString(col.data_type)
    ) {
      return null;
    }
    columns.push({ name: col.name, data_type: col.data_type ?? null });
  }

  const rows: unknown[][] = [];
  for (const row of rowsRaw) {
    if (!Array.isArray(row)) {
      return null;
    }
    if (columns.length > 0 && row.length !== columns.length) {
      return null;
    }
    rows.push(row);
  }

  const meta = raw.metadata;
  if (
    typeof meta.request_id !== "string" ||
    typeof meta.database_name !== "string" ||
    typeof meta.schema_name !== "string" ||
    !isNonNegativeInt(meta.row_count) ||
    typeof meta.truncated !== "boolean" ||
    !isNonNegativeInt(meta.max_rows) ||
    !isNonNegativeInt(meta.timeout_ms) ||
    !isFiniteNumber(meta.duration_ms) ||
    meta.duration_ms < 0 ||
    typeof meta.executed_at !== "string" ||
    typeof meta.read_only_enforced !== "boolean"
  ) {
    return null;
  }

  const metadata: QueryExecutionMetadataDTO = {
    request_id: meta.request_id,
    database_name: meta.database_name,
    schema_name: meta.schema_name,
    row_count: meta.row_count,
    truncated: meta.truncated,
    max_rows: meta.max_rows,
    timeout_ms: meta.timeout_ms,
    duration_ms: meta.duration_ms,
    executed_at: meta.executed_at,
    read_only_enforced: meta.read_only_enforced,
  };

  return {
    status: raw.status,
    columns,
    rows,
    metadata,
    masked_columns: (raw.masked_columns as string[] | undefined) ?? [],
  };
}

function parseExplanation(raw: unknown): ResultExplanationDTO | null {
  if (!isRecord(raw)) return null;
  if (
    typeof raw.status !== "string" ||
    !EXPLANATION_STATUSES.has(raw.status) ||
    typeof raw.request_id !== "string" ||
    !isNullableString(raw.summary) ||
    !isStringArray(raw.key_observations ?? []) ||
    !isNonNegativeInt(raw.rows_provided_to_llm ?? 0) ||
    typeof raw.was_truncated_for_llm !== "boolean" ||
    !isStringArray(raw.masked_columns ?? []) ||
    !isNullableString(raw.model) ||
    !isNullableString(raw.error_message) ||
    typeof raw.created_at !== "string"
  ) {
    return null;
  }

  let usageMetadata: ResultExplanationDTO["usage_metadata"] = null;
  if (raw.usage_metadata !== null && raw.usage_metadata !== undefined) {
    if (!isRecord(raw.usage_metadata)) return null;
    const u = raw.usage_metadata;
    usageMetadata = {
      input_tokens: isNonNegativeInt(u.input_tokens) ? u.input_tokens : null,
      output_tokens: isNonNegativeInt(u.output_tokens) ? u.output_tokens : null,
      total_tokens: isNonNegativeInt(u.total_tokens) ? u.total_tokens : null,
    };
  }

  return {
    status: raw.status as ResultExplanationDTO["status"],
    request_id: raw.request_id,
    summary: raw.summary ?? null,
    key_observations: (raw.key_observations as string[] | undefined) ?? [],
    rows_provided_to_llm: (raw.rows_provided_to_llm as number | undefined) ?? 0,
    was_truncated_for_llm: raw.was_truncated_for_llm,
    masked_columns: (raw.masked_columns as string[] | undefined) ?? [],
    model: raw.model ?? null,
    usage_metadata: usageMetadata,
    error_message: raw.error_message ?? null,
    created_at: raw.created_at,
  };
}

export function parseQueryResponse(raw: unknown): QueryResponseDTO | null {
  if (!isRecord(raw)) return null;
  if (
    typeof raw.request_id !== "string" ||
    typeof raw.status !== "string" ||
    !QUERY_STATUS_VALUES.has(raw.status as QueryOutcomeStatus) ||
    typeof raw.question !== "string" ||
    !isNullableString(raw.sql) ||
    !isNullableString(raw.explanation_note) ||
    !isStringArray(raw.assumptions ?? []) ||
    !isNullableString(raw.clarification_question) ||
    !isStringArray(raw.warnings ?? [])
  ) {
    return null;
  }

  const status = raw.status as QueryOutcomeStatus;
  let validation: QueryValidationSummaryDTO | null = null;
  let execution: QueryExecutionPayloadDTO | null = null;
  let explanation: ResultExplanationDTO | null = null;

  if (status === "succeeded" || status === "empty") {
    if (typeof raw.sql !== "string" || !raw.sql.trim()) {
      return null;
    }
    validation = parseValidationSummary(raw.validation);
    execution = parseExecutionPayload(raw.execution);
    if (!validation || !execution) {
      return null;
    }
    if (raw.explanation !== null && raw.explanation !== undefined) {
      explanation = parseExplanation(raw.explanation);
      if (!explanation) {
        return null;
      }
    }
  } else if (raw.sql !== null && raw.sql !== undefined) {
    // Non-generated outcomes must never carry SQL.
    return null;
  }

  return {
    request_id: raw.request_id,
    status,
    question: raw.question,
    sql: raw.sql ?? null,
    explanation_note: raw.explanation_note ?? null,
    assumptions: (raw.assumptions as string[] | undefined) ?? [],
    clarification_question: raw.clarification_question ?? null,
    validation,
    execution,
    explanation,
    warnings: (raw.warnings as string[] | undefined) ?? [],
  };
}
