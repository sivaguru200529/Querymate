export type HealthStatus = "ok" | "degraded" | "unavailable";
export type DatabaseHealthStatus = "ok" | "unavailable";
export type BackendHealthOutcome =
  | "healthy"
  | "degraded"
  | "database_unavailable";

export interface SanitizedHealthData {
  readonly outcome: BackendHealthOutcome;
  readonly backendReachable: true;
  readonly overallStatus: HealthStatus;
  readonly database: {
    readonly status: DatabaseHealthStatus;
    readonly database: string | null;
    readonly error: string | null;
  };
  readonly llm: {
    readonly model: string;
    readonly apiKeyConfigured: boolean;
    readonly timeoutSeconds: number;
    readonly maxOutputTokens: number;
    readonly maxAttempts: number;
    readonly temperature: number;
  };
  readonly timestamp: string;
}

export interface SchemaColumnDTO {
  readonly name: string;
  readonly data_type: string;
  readonly nullable: boolean;
  readonly is_primary_key: boolean;
  readonly is_unique: boolean;
}

export interface SchemaForeignKeyDTO {
  readonly constraint_name: string | null;
  readonly constrained_columns: string[];
  readonly referred_schema: string | null;
  readonly referred_table: string;
  readonly referred_columns: string[];
  readonly on_delete: string | null;
  readonly on_update: string | null;
}

export interface SchemaUniqueConstraintDTO {
  readonly constraint_name: string | null;
  readonly columns: string[];
}

export interface SchemaCheckConstraintDTO {
  readonly constraint_name: string | null;
  readonly sqltext: string;
}

export interface SchemaTableDTO {
  readonly schema_name: string;
  readonly table_name: string;
  readonly columns: SchemaColumnDTO[];
  readonly primary_key: string[];
  readonly primary_key_name: string | null;
  readonly foreign_keys: SchemaForeignKeyDTO[];
  readonly unique_constraints: SchemaUniqueConstraintDTO[];
  readonly check_constraints: SchemaCheckConstraintDTO[];
}

export interface SchemaRelationshipDTO {
  readonly from_table: string;
  readonly from_columns: string[];
  readonly to_table: string;
  readonly to_columns: string[];
  readonly relationship_type: "many_to_one" | "one_to_many" | "one_to_one";
  readonly constraint_name: string | null;
}

export interface SchemaResponseDTO {
  readonly database_name: string;
  readonly schema_name: string;
  readonly dialect: string;
  readonly table_count: number;
  readonly tables: SchemaTableDTO[];
  readonly relationships: SchemaRelationshipDTO[];
  readonly introspected_at: string;
}

export interface ValidatedQueryRequestDTO {
  readonly question: string;
  readonly business_context?: string | null;
  readonly schema_name?: string | null;
  readonly force_schema_refresh?: boolean;
  readonly max_rows?: number | null;
  readonly timeout_ms?: number | null;
  readonly include_explanation?: boolean;
  readonly additional_masked_columns?: string[];
}

export type QueryOutcomeStatus =
  | "succeeded"
  | "empty"
  | "ambiguous"
  | "unsupported"
  | "insufficient_schema";

export interface ValidationIssueSummaryDTO {
  readonly code: string;
  readonly severity: "error" | "warning";
  readonly message: string;
}

export interface QueryValidationSummaryDTO {
  readonly is_valid: boolean;
  readonly is_read_only_ast: boolean;
  readonly is_schema_validated: boolean;
  readonly referenced_tables: string[];
  readonly warnings: string[];
}

export interface QueryColumnMetadataDTO {
  readonly name: string;
  readonly data_type: string | null;
}

export interface QueryExecutionMetadataDTO {
  readonly request_id: string;
  readonly database_name: string;
  readonly schema_name: string;
  readonly row_count: number;
  readonly truncated: boolean;
  readonly max_rows: number;
  readonly timeout_ms: number;
  readonly duration_ms: number;
  readonly executed_at: string;
  readonly read_only_enforced: boolean;
}

export interface QueryExecutionPayloadDTO {
  readonly status: "succeeded" | "empty";
  readonly columns: QueryColumnMetadataDTO[];
  readonly rows: unknown[][];
  readonly metadata: QueryExecutionMetadataDTO;
  readonly masked_columns: string[];
}

export interface LLMUsageMetadataDTO {
  readonly input_tokens: number | null;
  readonly output_tokens: number | null;
  readonly total_tokens: number | null;
}

export interface ResultExplanationDTO {
  readonly status: "explained" | "empty_result" | "skipped" | "unavailable";
  readonly request_id: string;
  readonly summary: string | null;
  readonly key_observations: string[];
  readonly rows_provided_to_llm: number;
  readonly was_truncated_for_llm: boolean;
  readonly masked_columns: string[];
  readonly model: string | null;
  readonly usage_metadata: LLMUsageMetadataDTO | null;
  readonly error_message: string | null;
  readonly created_at: string;
}

export interface QueryResponseDTO {
  readonly request_id: string;
  readonly status: QueryOutcomeStatus;
  readonly question: string;
  readonly sql: string | null;
  readonly explanation_note: string | null;
  readonly assumptions: string[];
  readonly clarification_question: string | null;
  readonly validation: QueryValidationSummaryDTO | null;
  readonly execution: QueryExecutionPayloadDTO | null;
  readonly explanation: ResultExplanationDTO | null;
  readonly warnings: string[];
}

export type QueryHistoryStatus =
  | "succeeded"
  | "empty"
  | "ambiguous"
  | "unsupported"
  | "insufficient_schema"
  | "validation_failed"
  | "failed"
  | "timed_out";

export interface PersistedQuerySettingsDTO {
  readonly max_rows?: number | null;
  readonly timeout_ms?: number | null;
  readonly include_explanation?: boolean | null;
  readonly force_schema_refresh?: boolean | null;
  readonly additional_masked_columns?: string[];
}

export interface QueryHistorySummaryDTO {
  readonly id: string;
  readonly request_id: string;
  readonly question: string;
  readonly business_context: string | null;
  readonly schema_name: string | null;
  readonly query_settings: PersistedQuerySettingsDTO;
  readonly database_name: string | null;
  readonly status: QueryHistoryStatus;
  readonly error_code: string | null;
  readonly row_count: number | null;
  readonly truncated: boolean | null;
  readonly execution_duration_ms: number | null;
  readonly referenced_tables: string[];
  readonly masked_columns: string[];
  readonly warnings: string[];
  readonly created_at: string;
}

export interface QueryHistoryItemDTO extends QueryHistorySummaryDTO {
  readonly generated_sql: string | null;
}

export interface QueryHistoryListDTO {
  readonly items: QueryHistorySummaryDTO[];
  readonly next_cursor: string | null;
  readonly has_more: boolean;
  readonly limit: number;
}

export interface QueryHistoryDeleteDTO {
  readonly deleted: boolean;
  readonly id: string;
}

export interface QueryHistoryBulkDeleteDTO {
  readonly deleted_count: number;
}

export interface SavedQueryCreateRequestDTO {
  readonly name: string;
  readonly description?: string | null;
  readonly question: string;
  readonly business_context?: string | null;
  readonly schema_name?: string | null;
  readonly max_rows?: number | null;
  readonly timeout_ms?: number | null;
  readonly include_explanation?: boolean | null;
  readonly force_schema_refresh?: boolean | null;
  readonly additional_masked_columns?: string[];
}

export interface SavedQueryUpdateRequestDTO {
  readonly expected_version: number;
  readonly name?: string | null;
  readonly description?: string | null;
  readonly clear_description?: boolean;
  readonly question?: string | null;
  readonly business_context?: string | null;
  readonly clear_business_context?: boolean;
  readonly schema_name?: string | null;
  readonly clear_schema_name?: boolean;
  readonly max_rows?: number | null;
  readonly timeout_ms?: number | null;
  readonly include_explanation?: boolean | null;
  readonly force_schema_refresh?: boolean | null;
  readonly additional_masked_columns?: string[] | null;
}

export interface SavedQueryDTO {
  readonly id: string;
  readonly name: string;
  readonly description: string | null;
  readonly question: string;
  readonly business_context: string | null;
  readonly schema_name: string | null;
  readonly max_rows: number | null;
  readonly timeout_ms: number | null;
  readonly include_explanation: boolean | null;
  readonly force_schema_refresh: boolean | null;
  readonly additional_masked_columns: string[];
  readonly version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface SavedQueryListDTO {
  readonly items: SavedQueryDTO[];
  readonly next_cursor: string | null;
  readonly has_more: boolean;
  readonly limit: number;
}

export interface SavedQueryDeleteDTO {
  readonly deleted: boolean;
  readonly id: string;
}
