import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AlertDetailSheet } from "@/components/alerts/alert-detail-sheet";
import { alertRecord } from "@/test/alerts";
import { renderWithProviders } from "@/test/render";
import { useAlertsStore } from "@/store/useAlertsStore";

const BASE = "http://127.0.0.1:8000";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("AlertDetailSheet", () => {
  beforeEach(() => {
    vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", BASE);
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("shows what, where, when and the evidence", () => {
    renderWithProviders(<AlertDetailSheet alert={alertRecord()} onClose={() => {}} />);

    expect(screen.getByText("Alert detail")).toBeInTheDocument();
    expect(screen.getByText("No telemetry for 90 s.")).toBeInTheDocument();
    expect(screen.getByText("farm_a")).toBeInTheDocument();
    expect(screen.getByText("last_received_at")).toBeInTheDocument();
    expect(screen.getByText(/Suggested next step/)).toBeInTheDocument();
  });

  it("acknowledges through the backend and keeps the alert open", async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse(
        alertRecord({
          status: "acknowledged",
          acknowledged_at: 1200,
          acknowledged_by: "operator",
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    useAlertsStore.getState().applyAlerts([alertRecord()]);

    const user = userEvent.setup();
    renderWithProviders(<AlertDetailSheet alert={alertRecord()} onClose={() => {}} />);

    await user.click(screen.getByRole("button", { name: "Acknowledge" }));

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${BASE}/api/alerts/alert-1/acknowledge`);
    expect(init.method).toBe("POST");

    expect(await screen.findByText(/Acknowledged\. The condition stays open/)).toBeInTheDocument();
    expect(useAlertsStore.getState().alerts[0].status).toBe("acknowledged");
    expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
  });

  it("shows a failure and keeps the action available when the update fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({ error: "Alert not found", code: "ALERT_NOT_FOUND" }, 404),
      ),
    );
    const user = userEvent.setup();
    renderWithProviders(<AlertDetailSheet alert={alertRecord()} onClose={() => {}} />);

    await user.click(screen.getByRole("button", { name: "Acknowledge" }));

    expect(await screen.findByText("Alert not found")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Acknowledge" })).toBeEnabled();
  });

  it("has no acknowledgement action for a resolved alert", () => {
    renderWithProviders(
      <AlertDetailSheet
        alert={alertRecord({ status: "resolved", resolved_at: 2000 })}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText(/This alert is resolved/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
  });
});
