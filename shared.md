SAMANVAY S-07 — SHARED PREAMBLE (apply to every checkpoint)

PROJECT
Samanvay is a domain-agnostic resource coordination engine demonstrated via shared-water irrigation. Repo: C:\Projects\NSS\samanvay. OS: Windows 11 (use PowerShell syntax). Active branch: Project.

BRANCH RULE
Work only on branch `Project`. Do not change branches. Do not commit or push.

TERMINOLOGY
- "View" = Presentation / Operator / Engineer. Use "View" everywhere (routing, i18n keys, component names).
- "Operating mode" = AUTO / MANUAL / OBSERVE only. Never apply "mode" to the three Views.

VIEW STATE AND URL
- View state lives in `useUiStore`.
- URL sync via query param: `?view=operator` (default on load), `?view=presentation` for exhibition launches, `?view=engineer` for advanced.
- Opening the dashboard without a param defaults to Operator.

DATA PROVENANCE (non-negotiable)
Every value carries correct provenance: REAL (physical ESP32), SIMULATED (simulator pipeline), ESTIMATED (derived/predicted), RAW (uncalibrated), UNKNOWN (no authoritative source).
- Never fabricate telemetry, decisions, benchmarks, alerts, calibration, forecasts or estimates.
- Never infer calibrated % from raw ADC or raw distance.
- Never present an estimate as a measurement, or simulated as physical.
- Missing readings are NOT zero.

PROVENANCE SOURCE — CONTRACT STATUS
- The MQTT contract has no real-vs-simulated field. Do not change it in S-07.
- Option (b) — backend tagging by MQTT publisher username — is RULED OUT. MQTT subscribers cannot see publisher identity, so the broker cannot supply it.
- The agreed plan is a post-S-07, contract v1.1 additive field (e.g. `src: "sim" | "hw"`), delivered through change control, with simulator and firmware updates to send it.
- For S-07 the dashboard uses only the deployment config fallback: label "Simulated — per configuration" when the config authoritatively identifies the simulator; otherwise "Unknown".
- Do not invent, stub or shim a provenance field.

NO FAKE FUNCTIONALITY
- Every visible control must perform its advertised action or be disabled with a clear reason.
- If a backend endpoint is missing: disable the control, show the reason, do not substitute local state or success toasts.
- Synthetic data appears only in isolated dev/test previews, clearly labelled development-only.

STATUS BADGE — ONE PRIMARY STATE PER CARD (priority: first match wins)
1. Reserved deployment → Not Deployed
2. Explicit offline → Offline
3. Active node without an initial valid reading → Awaiting Data
4. Latest required telemetry ≥ 60 s old → Stale
5. Valid critical condition → Critical
6. Warning alert or attention → Attention
7. Valid fresh data, no outstanding issue → Healthy
Every status renders icon + plain-language label + colour. Never colour alone.

STALE THRESHOLD
- Farm reporting: 10 s. Reservoir: 5 s. Stale at ≥ 60 s.
- Freshness labels use real timestamps ("Updated 12 s ago", "Stale — last reading 1 minute ago").
- Freshness is not reset on page refresh.
- Stale telemetry ≠ heartbeat watchdog; a stale reading does not prove a pump stopped.

EMERGENCY STOP
- Until the kill-switch endpoint exists and is verified (target S-15): control is DISABLED with label "Not connected yet" and a note that the physical kill switch is the real safeguard.
- Not actionable in Presentation View. The 3-second exit gesture transitions directly to Operator View, where the control is one tap away (still disabled until S-15).
- Never claim successful shutdown without backend acknowledgement.
- Resume/re-enable is a separate operation that always requires confirmation.

ALERT ACKNOWLEDGEMENT
- Display backend-acknowledged/resolved/active state only.
- No acknowledge button until the backend endpoint exists.

PRESENTATION EXIT
- 3-second press-and-hold exit gesture on a designated area + keyboard-accessible alternative.
- No PIN, no client secret, no server-side credential.
- Exiting transitions to Operator View (`?view=operator`).
- Documented as a kiosk deterrent, not authentication/security.
- Presentation reset returns to attract, resets story progress, preserves all operational data; never deletes records, resets sensors, toggles pumps, changes operating mode, or clears alerts.

SCOPE RESTRICTIONS
- Do not rewrite the backend.
- Do not change MQTT contract v1.0.
- Do not modify ESP32 firmware.
- Do not implement allocator, ML models, LangGraph agents.
- Do not invent agent reasoning, benchmark results, calibration values or sensor data.
- Do not create frontend substitutes for missing backend endpoints.
- Do not create unrelated modules.
- Preserve existing functional components and dependencies.
- No new UI/animation/state libraries beyond the approved list without asking.

APPROVED LIBRARIES (per checkpoint)
- CP1: shadcn/ui subset — button, card, badge, tooltip, sheet, dropdown-menu, popover, separator, skeleton, scroll-area. Map shadcn theme variables to OUR tokens (water blue #2878CB, status palette, small radius, our fonts); do not ship default grey. next-themes (system/Light/Dark, persisted). next/font: Inter, JetBrains Mono, Noto Sans Devanagari (Nirmala UI and Mangal fallbacks). Vitest + React Testing Library.
- CP2: reuse sheet + tooltip. No new packages. Recharts NOT yet.
- CP3: alert-dialog, dialog, switch, select, input, progress, sonner.
- CP4: no new packages.
- CP5: Playwright (dev) + axe.
Custom — do NOT use stock shadcn for: emergency stop, press-and-hold pump activation, status badge with priority rules, provenance marker, NOW panel, schematic map.

VERSIONS AND ENVIRONMENT
- Node 26.12.1 and Python 3.15.1 are what is installed on the developer machine. Treat them as correct; do not question or "correct" them.
- Report installed versions in the CP0 report and plan against them.
- If a package later complains about Node 26, report it at that point — do not pre-emptively downgrade.
- Tailwind major version (v3 or v4) is reported by CP0. shadcn/ui supports both; only setup differs. Do not force an install that does not match the installed Tailwind.
- Backend base URL from env (e.g. NEXT_PUBLIC_BACKEND_URL). No hardcoded localhost in components.
- WebSocket reconnects automatically; on reconnect refetch and reconcile; ignore malformed/unknown events safely.
- Use selective Zustand selectors to avoid full-tree rerenders on telemetry ticks.

SIMULATOR DATA IN THE UI
- The simulator is a real pipeline. Populate the dashboard with its data.
- Label telemetry "Simulated — per configuration" when the config identifies the simulator; otherwise "Unknown".
- The UI is not expected to be a wall of "unavailable" cards; it must surface live simulator data with correct provenance.

I18N
- Centralised JSON dictionaries: i18n/en.json, i18n/ne.json.
- No scattered hardcoded strings for nav, status, alerts, buttons, empty states, presentation narrative.
- Devanagari line-height, wrapping and button width verified. Technical IDs/MQTT topics stay in original form.

MOTION & ACCESSIBILITY
- Honour prefers-reduced-motion.
- Motion only represents real activity; no decorative animation.
- WCAG AA: 4.5:1 normal text, 3:1 large text. Visible focus states. Keyboard-accessible dialogs.

EXPECTED WAITING STATES
- Decisions, benchmarks and advice are not yet implemented (target S-10 to S-21). Where absent, show honest waiting states — never fabricated examples presented as real.

COMPLETION REPORT (every checkpoint)
1. Files created and modified.
2. Build result, lint result, test result.
3. Real vs unavailable per feature.
4. Blockers or newly discovered open decisions.
5. Screenshots only from CP5 onward (an optional screenshot may be requested at the end of CP2).

EVERY CHECKPOINT ENDS:
Run build, lint and tests. Report. STOP and wait for the user's explicit approval before the next checkpoint.