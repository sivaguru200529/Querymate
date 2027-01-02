"use client";

import { AlertCircle } from "lucide-react";

import { Button, Dialog } from "@/components/ui";

export interface ConfirmDeleteDialogProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly onConfirm: () => void;
  readonly title: string;
  readonly description: string;
  readonly confirmLabel: string;
  readonly isDeleting: boolean;
  readonly errorMessage?: string | null;
}

export function ConfirmDeleteDialog({
  open,
  onClose,
  onConfirm,
  title,
  description,
  confirmLabel,
  isDeleting,
  errorMessage,
}: ConfirmDeleteDialogProps) {
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={title}
      description={description}
      preventClose={isDeleting}
      footer={
        <>
          <Button
            type="button"
            variant="secondary"
            disabled={isDeleting}
            onClick={onClose}
            className="min-h-11 sm:min-h-10"
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="danger"
            isLoading={isDeleting}
            disabled={isDeleting}
            onClick={onConfirm}
            className="min-h-11 sm:min-h-10"
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <p className="text-sm leading-relaxed text-secondary">
          This action cannot be undone.
        </p>
        {errorMessage ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-error-border bg-error-soft px-3 py-2 text-xs text-error"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{errorMessage}</span>
          </div>
        ) : null}
      </div>
    </Dialog>
  );
}
