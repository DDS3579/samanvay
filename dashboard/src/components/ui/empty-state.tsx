"use client";

import { cn } from "@/lib/utils";

interface EmptyStateProps {
  title: string;
  body: string;
  /**
   * Name of the authoritative source that returned zero records, for example
   * "GET /api/advice". Required: an empty list is only shown when a real source
   * confirms it. Without it this component renders nothing, so a page in its
   * loading phase can never look like an all-clear.
   */
  confirmedBy?: string;
  action?: React.ReactNode;
  className?: string;
}

export function EmptyState({ title, body, confirmedBy, action, className }: EmptyStateProps) {
  if (!confirmedBy) {
    if (process.env.NODE_ENV !== "production") {
      console.warn("EmptyState: confirmedBy is required. Nothing is rendered without it.");
    }
    return null;
  }

  return (
    <div
      data-confirmed-by={confirmedBy}
      className={cn(
        "flex flex-col items-start gap-1 rounded-md border border-dashed border-line bg-surface-muted/60 p-4",
        className,
      )}
    >
      <p className="text-sm font-semibold text-foreground">{title}</p>
      <p className="text-[13px] leading-relaxed text-muted-foreground">{body}</p>
      {action ? <div className="mt-1">{action}</div> : null}
    </div>
  );
}
