"use client";

import { backendBaseUrl } from "@/lib/api";
import { useT } from "@/i18n";
import { selectConnection, useWorldStore } from "@/store/useWorldStore";

/** Honest connection state. A dropped socket never looks like a quiet system. */
export function ConnectionBanner() {
  const { t } = useT();
  const connection = useWorldStore(selectConnection);

  if (connection === "live" || connection === "idle") {
    return null;
  }

  const hasUrl = backendBaseUrl() !== null;

  const text =
    connection === "error"
      ? hasUrl
        ? t("connection.error")
        : t("connection.no_url")
      : connection === "connecting"
        ? t("connection.connecting")
        : t("connection.reconnecting");

  return (
    <div
      role="status"
      aria-live="polite"
      data-connection={connection}
      className="flex flex-wrap items-center gap-2 rounded-md border border-status-warning-border bg-status-warning-bg px-3 py-2 text-xs text-status-warning-ink"
    >
      <span aria-hidden="true" className="size-1.5 rounded-full bg-status-warning" />
      <span className="font-medium">{text}</span>
      {connection === "error" && hasUrl ? (
        <span className="opacity-90">{t("connection.error_body")}</span>
      ) : null}
    </div>
  );
}
