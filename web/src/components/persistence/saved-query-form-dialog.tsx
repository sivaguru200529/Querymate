"use client";

import { useId, useRef, useState, type FormEvent } from "react";
import { AlertCircle } from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
import { Button, Dialog, Input, Textarea } from "@/components/ui";
import {
  createSavedQuery,
  updateSavedQuery,
} from "@/lib/backend/browser-client";
import {
  EMPTY_SAVED_QUERY_FORM,
  savedQueryToFormValues,
  validateSavedQueryCreateForm,
  validateSavedQueryUpdateForm,
  type SavedQueryFieldErrors,
  type SavedQueryFormValues,
} from "@/lib/backend/persistence-form-validation";
import type { SavedQueryDTO } from "@/lib/backend/types";

export interface SavedQueryFormDialogProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly mode: "create" | "edit";
  readonly existing?: SavedQueryDTO | null;
  readonly initialValues?: Partial<SavedQueryFormValues>;
  readonly onSuccess: (saved: SavedQueryDTO) => void;
  readonly onReloadConflict?: () => void;
}

export function SavedQueryFormDialog(props: SavedQueryFormDialogProps) {
  if (!props.open) {
    return null;
  }
  const formKey =
    props.mode === "edit" && props.existing
      ? `edit-${props.existing.id}-${props.existing.version}`
      : "create";
  return <SavedQueryFormDialogInner key={formKey} {...props} />;
}

function SavedQueryFormDialogInner({
  open,
  onClose,
  mode,
  existing,
  initialValues,
  onSuccess,
  onReloadConflict,
}: SavedQueryFormDialogProps) {
  const { markUnauthenticated } = useAuth();
  const formId = useId();
  const [values, setValues] = useState<SavedQueryFormValues>(() =>
    mode === "edit" && existing
      ? savedQueryToFormValues(existing)
      : { ...EMPTY_SAVED_QUERY_FORM, ...initialValues },
  );
  const [fieldErrors, setFieldErrors] = useState<SavedQueryFieldErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [conflictDetected, setConflictDetected] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const inFlightRef = useRef(false);

  function updateField<K extends keyof SavedQueryFormValues>(
    key: K,
    nextValue: SavedQueryFormValues[K],
  ) {
    setValues((prev) => ({ ...prev, [key]: nextValue }));
    if (key in fieldErrors) {
      setFieldErrors((prev) => {
        const next = { ...prev };
        delete next[key as keyof SavedQueryFieldErrors];
        return next;
      });
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlightRef.current) {
      return;
    }

    setSubmitError(null);
    setConflictDetected(false);

    if (mode === "edit") {
      if (!existing) {
        return;
      }
      const check = validateSavedQueryUpdateForm(values, existing);
      if (!check.ok) {
        setFieldErrors(check.errors);
        return;
      }
      inFlightRef.current = true;
      setFieldErrors({});
      setIsSubmitting(true);
      try {
        const result = await updateSavedQuery(existing.id, check.payload);
        if (result.ok) {
          onSuccess(result.data);
          return;
        }
        if (result.error.status === 401) {
          markUnauthenticated();
          return;
        }
        if (result.error.status === 409) {
          setConflictDetected(true);
          setSubmitError(
            "This saved query changed on the server or the name is already in use. Reload the list before editing again.",
          );
          return;
        }
        setSubmitError(result.error.message);
      } finally {
        inFlightRef.current = false;
        setIsSubmitting(false);
      }
      return;
    }

    const check = validateSavedQueryCreateForm(values);
    if (!check.ok) {
      setFieldErrors(check.errors);
      return;
    }
    inFlightRef.current = true;
    setFieldErrors({});
    setIsSubmitting(true);
    try {
      const result = await createSavedQuery(check.payload);
      if (result.ok) {
        onSuccess(result.data);
        return;
      }
      if (result.error.status === 401) {
        markUnauthenticated();
        return;
      }
      if (result.error.status === 409) {
        setSubmitError(
          "A saved query with this name already exists in the shared workspace. Choose a different name.",
        );
        return;
      }
      setSubmitError(result.error.message);
    } finally {
      inFlightRef.current = false;
      setIsSubmitting(false);
    }
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      preventClose={isSubmitting}
      title={mode === "edit" ? "Edit Saved Query" : "Create Saved Query"}
      description={
        mode === "edit" && existing
          ? `Updates template version ${existing.version} in the shared demo workspace. Stored templates never execute SQL directly.`
          : "Save a reusable natural-language question template. Stored templates never contain generated SQL or result rows."
      }
      footer={
        <>
          {conflictDetected && onReloadConflict ? (
            <Button
              type="button"
              variant="outline"
              disabled={isSubmitting}
              onClick={onReloadConflict}
              className="min-h-11 sm:min-h-10"
            >
              Reload Latest
            </Button>
          ) : null}
          <Button
            type="button"
            variant="secondary"
            disabled={isSubmitting}
            onClick={onClose}
            className="min-h-11 sm:min-h-10"
          >
            Cancel
          </Button>
          <Button
            type="submit"
            form={formId}
            variant="primary"
            isLoading={isSubmitting}
            disabled={isSubmitting}
            className="min-h-11 sm:min-h-10"
          >
            {mode === "edit" ? "Save Changes" : "Save Query"}
          </Button>
        </>
      }
    >
      <form
        id={formId}
        onSubmit={handleSubmit}
        noValidate
        className="flex flex-col gap-4"
      >
        {submitError ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-error-border bg-error-soft px-3.5 py-2.5 text-xs leading-relaxed text-error"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{submitError}</span>
          </div>
        ) : null}

        <div className="flex flex-col gap-1.5">
          <label
            htmlFor={`${formId}-name`}
            className="text-xs font-medium text-secondary"
          >
            Name{" "}
            <span className="text-error" aria-hidden="true">
              *
            </span>
          </label>
          <Input
            id={`${formId}-name`}
            value={values.name}
            onChange={(event) => updateField("name", event.target.value)}
            disabled={isSubmitting}
            hasError={Boolean(fieldErrors.name)}
            placeholder="e.g., Top 5 Customers by Revenue"
            maxLength={120}
            className="h-11 sm:h-10"
          />
          {fieldErrors.name ? (
            <p role="alert" className="text-xs text-error">
              {fieldErrors.name}
            </p>
          ) : null}
        </div>

        <div className="flex flex-col gap-1.5">
          <label
            htmlFor={`${formId}-description`}
            className="text-xs font-medium text-secondary"
          >
            Description (optional)
          </label>
          <Textarea
            id={`${formId}-description`}
            rows={2}
            value={values.description}
            onChange={(event) => updateField("description", event.target.value)}
            disabled={isSubmitting}
            hasError={Boolean(fieldErrors.description)}
            placeholder="Brief note explaining what this query answers."
            maxLength={1000}
          />
          {fieldErrors.description ? (
            <p role="alert" className="text-xs text-error">
              {fieldErrors.description}
            </p>
          ) : null}
        </div>

        <div className="flex flex-col gap-1.5">
          <label
            htmlFor={`${formId}-question`}
            className="text-xs font-medium text-secondary"
          >
            Natural-language question{" "}
            <span className="text-error" aria-hidden="true">
              *
            </span>
          </label>
          <Textarea
            id={`${formId}-question`}
            rows={3}
            value={values.question}
            onChange={(event) => updateField("question", event.target.value)}
            disabled={isSubmitting}
            hasError={Boolean(fieldErrors.question)}
            placeholder="e.g., Show the top 5 customers by completed order revenue."
            maxLength={2000}
          />
          {fieldErrors.question ? (
            <p role="alert" className="text-xs text-error">
              {fieldErrors.question}
            </p>
          ) : null}
        </div>

        <div className="flex flex-col gap-1.5">
          <label
            htmlFor={`${formId}-context`}
            className="text-xs font-medium text-secondary"
          >
            Business context (optional)
          </label>
          <Textarea
            id={`${formId}-context`}
            rows={2}
            value={values.businessContext}
            onChange={(event) =>
              updateField("businessContext", event.target.value)
            }
            disabled={isSubmitting}
            hasError={Boolean(fieldErrors.businessContext)}
            placeholder="e.g., Exclude cancelled orders from revenue."
            maxLength={2000}
          />
          {fieldErrors.businessContext ? (
            <p role="alert" className="text-xs text-error">
              {fieldErrors.businessContext}
            </p>
          ) : null}
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <label
              htmlFor={`${formId}-schema`}
              className="text-xs font-medium text-secondary"
            >
              Schema name (optional)
            </label>
            <Input
              id={`${formId}-schema`}
              value={values.schemaName}
              onChange={(event) => updateField("schemaName", event.target.value)}
              disabled={isSubmitting}
              hasError={Boolean(fieldErrors.schemaName)}
              placeholder="Default (e.g., public)"
              maxLength={128}
              className="h-11 sm:h-10"
            />
            {fieldErrors.schemaName ? (
              <p role="alert" className="text-xs text-error">
                {fieldErrors.schemaName}
              </p>
            ) : null}
          </div>

          <div className="flex flex-col gap-1.5">
            <label
              htmlFor={`${formId}-explanation`}
              className="text-xs font-medium text-secondary"
            >
              Result explanation
            </label>
            <select
              id={`${formId}-explanation`}
              value={values.includeExplanation}
              onChange={(event) =>
                updateField("includeExplanation", event.target.value)
              }
              disabled={isSubmitting}
              className="h-11 w-full rounded-lg border border-border bg-elevated px-3 text-sm text-foreground hover:border-border-strong disabled:opacity-60 sm:h-10"
            >
              <option value="true">Include AI explanation</option>
              <option value="false">Skip AI explanation</option>
              <option value="">Use backend default</option>
            </select>
          </div>

          <div className="flex flex-col gap-1.5">
            <label
              htmlFor={`${formId}-max-rows`}
              className="text-xs font-medium text-secondary"
            >
              Max rows (1–1000)
            </label>
            <Input
              id={`${formId}-max-rows`}
              type="number"
              inputMode="numeric"
              min={1}
              max={1000}
              value={values.maxRows}
              onChange={(event) => updateField("maxRows", event.target.value)}
              disabled={isSubmitting}
              hasError={Boolean(fieldErrors.maxRows)}
              placeholder="Backend default (100)"
              className="h-11 sm:h-10"
            />
            {fieldErrors.maxRows ? (
              <p role="alert" className="text-xs text-error">
                {fieldErrors.maxRows}
              </p>
            ) : null}
          </div>

          <div className="flex flex-col gap-1.5">
            <label
              htmlFor={`${formId}-timeout`}
              className="text-xs font-medium text-secondary"
            >
              Timeout in ms (100–30000)
            </label>
            <Input
              id={`${formId}-timeout`}
              type="number"
              inputMode="numeric"
              min={100}
              max={30000}
              step={100}
              value={values.timeoutMs}
              onChange={(event) => updateField("timeoutMs", event.target.value)}
              disabled={isSubmitting}
              hasError={Boolean(fieldErrors.timeoutMs)}
              placeholder="Backend default (5000)"
              className="h-11 sm:h-10"
            />
            {fieldErrors.timeoutMs ? (
              <p role="alert" className="text-xs text-error">
                {fieldErrors.timeoutMs}
              </p>
            ) : null}
          </div>
        </div>

        <div className="flex flex-col gap-1.5">
          <label
            htmlFor={`${formId}-masked`}
            className="text-xs font-medium text-secondary"
          >
            Additional masked columns (comma-separated)
          </label>
          <Input
            id={`${formId}-masked`}
            value={values.additionalMaskedColumns}
            onChange={(event) =>
              updateField("additionalMaskedColumns", event.target.value)
            }
            disabled={isSubmitting}
            hasError={Boolean(fieldErrors.additionalMaskedColumns)}
            placeholder="e.g., address, tax_id"
            className="h-11 sm:h-10"
          />
          {fieldErrors.additionalMaskedColumns ? (
            <p role="alert" className="text-xs text-error">
              {fieldErrors.additionalMaskedColumns}
            </p>
          ) : null}
        </div>

        <label
          htmlFor={`${formId}-refresh`}
          className="inline-flex min-h-11 cursor-pointer items-center gap-2.5 text-xs text-foreground sm:min-h-0"
        >
          <input
            id={`${formId}-refresh`}
            type="checkbox"
            checked={values.forceSchemaRefresh}
            onChange={(event) =>
              updateField("forceSchemaRefresh", event.target.checked)
            }
            disabled={isSubmitting}
            className="h-4 w-4 accent-[var(--qm-accent)]"
          />
          Refresh database schema before generating SQL
        </label>
      </form>
    </Dialog>
  );
}
