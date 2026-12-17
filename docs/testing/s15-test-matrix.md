# S-15 Test Matrix

All tests below are software tests against SQLite, the real S-14 safety service,
the S-12 recording/simulation transport and the isolated simulator fixtures. No
physical hardware test is claimed.

| Area | Test file | Coverage |
|---|---|---|
| Operating modes | `backend/tests/test_control_s15.py` | Initial mode, AUTO dispatch, MANUAL blocks automatic, OBSERVE blocks all ON, invalid mode, persistence after restart, audit history |
| Drought activation | `backend/tests/test_control_s15.py` | 29.9% activates, 30.0% and 30.1% do not, stale/missing/sensor-error/uncalibrated evidence does not activate, S-20 forecast path, stale forecast UNKNOWN |
| Drought allocation | `backend/tests/test_control_s15.py` | Critical-only allocator below/equal/above threshold, uncalibrated/stale/missing/out-of-range/sensor-error ineligible, manual request blocked for noncritical farm |
| Drought reserve | `backend/tests/test_control_s15.py` | Missing reserve reports CONFIGURATION_INCOMPLETE, explicit fixture value reports APPLIED, deactivation restores normal floor |
| Manual commands | `backend/tests/test_control_s15.py` | MANUAL-only, idempotent request_id, invalid target/duration, S-14 audit, simulation-only transport |
| Kill switch | `backend/tests/test_control_s15.py` | Latch before fan-out, OFF to every pump, ON blocked from all sources, OFF allowed, unconfirmed/unknown stop truth, repeated activation idempotent, restart persistence, release refusal and safe release |
| API | `backend/tests/test_control_s15.py` | Control state, mode change, manual block, kill activation confirmation, history, 503 when absent |
| Dashboard | `dashboard/src/components/control/control-panel.test.tsx`, `dashboard/src/components/ui/emergency-stop.test.tsx` | Mode, drought indicator, manual controls, kill-switch confirmation, per-pump truth, error state |

## Commands executed

- `.venv/Scripts/python.exe -m pytest -q` (full backend)
- `.venv/Scripts/python.exe -m ruff check backend sim`
- `cd dashboard && npx tsc --noEmit`
- `cd dashboard && npm test -- --run`
- `cd dashboard && npm run lint`
- `cd dashboard && npm run build`
- `git diff --check`

## Limits

- No S-20 forecast implementation exists; the forecast path is tested with an
  explicit fixture provider only.
- No validated reservoir volume model exists, so the allocator still reports
  resource volume unavailable. The drought reserve floor is validated and shown
  in policy, but cannot produce a litre budget without a volume model.
- No physical kill switch, relay or hardware stop test exists.
- The dashboard was verified by component tests, typecheck, lint and build; it
  was not visually inspected in a browser.
