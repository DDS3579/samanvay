# S-14 Safety Test Matrix

All tests below are automated software tests using fixtures, temporary SQLite
databases and the recording or isolated S-13 simulation transport. No physical
hardware test was performed. No production MQTT broker is used by these tests.

## Test layers

- **Unit / pure engine**: `backend/tests/test_safety_engine.py` calls
  `backend.app.engine.safety.evaluate` directly with typed fixture contexts.
- **Fixture integration**: `backend/tests/test_safety_integration.py` uses a
  real `SafetyService`, real SQLite persistence, real S-08 calibration/ingest,
  real S-09 alerts and S-12 `ActuationService` with a recording simulation
  transport. Fixtures inject explicit kill switch `OFF` and a commissioning
  record; production wiring remains fail-closed `UNKNOWN`.
- **Closed-loop local simulation**: `backend/tests/test_sim_closed_loop.py`
  uses the real backend pipeline against the S-13 virtual world with the real
  backend safety context provider and explicit test safety state/commissioning.
- **Fixture lifecycle tests**: `backend/tests/test_actuation.py` and
  `backend/tests/test_commands_api.py` use an explicit static safety context
  fixture to isolate S-12 lifecycle behaviour from telemetry setup.
- **Physical**: none. S-14 does not commission or control physical hardware.

## Rule coverage

| Rule / area | Test file | Cases |
| --- | --- | --- |
| S1 reservoir minimum | `test_safety_engine.py` | exactly threshold, above, below, missing calibration, stale, invalid value/quality, missing reservoir node, unknown state, manual stale safe vs below minimum |
| S2 runtime maximum | `test_safety_engine.py` | valid, exact max, above max clamp, lower actuator clamp, lower protocol clamp, lowest of all limits, zero/negative/missing/NaN/Inf, invalid/missing actuator config, floor without rounding up, fractional below 1 s, OFF unaffected |
| S3 soak interval | `test_safety_engine.py` | satisfied, exact interval, just below with remaining wait, missing history, explicit commissioning no-prior-watering, corrupt/future timestamps, history query failure, OFF unaffected |
| S4 concurrency | `test_safety_engine.py` | zero, one active with capacity, at max, above max, reserved slot, unknown pump state, negative counts, OFF always permitted |
| S5 saturation | `test_safety_engine.py` | below, exactly at, above, missing, raw ADC only, uncalibrated, stale automatic, manual stale warning, manual cannot bypass saturation with stale value, invalid, sensor error |
| S6 data quality | `test_safety_engine.py` | fresh valid automatic, stale automatic, stale manual WARN only when narrow conditions hold, untrusted manual, missing, uncalibrated, out-of-range, sensor error, unknown quality, missing measurement |
| S7 kill switch | `test_safety_engine.py` | explicit OFF, explicit ON, unknown/empty/other state, spoof fields rejected by typed model, caller trusted flag cannot change state, OFF permitted while ON, evidence preserves state |
| S8 connectivity | `test_safety_engine.py` | active online recent contact, offline/LWT, reserved, stale liveness, missing liveness, unknown node, unknown state, recent telemetry-only contact, offline OFF representable unconfirmed, online OFF still unconfirmed, no heartbeat ACK claimed |
| Combined decisions | `test_safety_engine.py` | all pass ALLOW, one block, several blocks, clamp only, clamp + block precedence, incomplete context block, invalid/missing config block, OFF ignores broken ON state, unknown/agent/untrusted origin rejection, invalid actuator identity, UNKNOWN never pass |
| Pack configuration | `test_safety_engine.py` | exact irrigation thresholds/version, missing pack fail closed, invalid pack thresholds fail closed |

## Integration coverage

| Area | Test | What is verified |
| --- | --- | --- |
| Allocator → gateway → S-12 → simulation | `test_allocator_to_safety_gateway_to_s12_simulation_transport` | linked evaluation + command, contract payload on recording transport, dispatch outcome |
| Block persistence and no dispatch | `test_blocked_command_remains_undispatched_and_audited` | CANCELLED, SAFETY_BLOCK reason, zero attempts, empty transport, audit rule S1 |
| Clamp applied before transport | `test_clamped_duration_is_applied_to_payload_before_s12_transport` | stored duration 20, payload 20, requested 30, warning alert |
| Retry reevaluation blocks | `test_retry_is_reevaluated_and_blocks_when_kill_switch_becomes_active` | no retry transport, cancelled, new evaluation linked, S7 alert |
| Retry allow | `test_retry_success_reuses_command_id_and_records_second_evaluation` | same cmd_id, two evaluations, previous link, retry dispatch outcome |
| OFF during ON kill switch/offline | `test_off_request_is_available_when_kill_switch_active_and_node_offline` | OFF ALLOW, unconfirmed warnings, simulation-only, no done ack |
| OFF with concurrency full | `test_off_request_works_with_concurrency_full` | ON blocked at max, OFF allowed |
| Atomic concurrency | `test_two_simultaneous_requests_cannot_both_take_last_slot` | two threads + barrier, one ALLOW one BLOCK with S4, one transport dispatch |
| Reservation release | `test_rejected_and_completed_commands_release_concurrency_slot` | REJECTED and DONE release slot |
| Reserved-created slot | `test_reserved_created_command_counts_as_concurrency_reservation` | authorised CREATED row counted reserved |
| Alert dedupe/resolution | `test_repeated_safety_failure_dedupes_alert_and_resolves_when_cleared` | one alert/open event, resolves on safe evaluation |
| WS dedupe preview | `test_preview_does_not_broadcast_identical_unchanged_result_twice` | one safety_result event for identical preview |
| Fail-closed default | `test_missing_safety_service_fails_closed_for_on_but_allows_off` | default SafetyService blocks ON, audits OFF, allows unconfirmed OFF |
| Physical isolation | `test_production_mqtt_is_not_imported_or_reachable_from_safety_path`, `test_safety_allow_does_not_enable_physical_transport`, `test_simulation_safety_path_never_opens_a_socket` | no paho/mqtt bridge in safety modules, real transport rejects, non-simulated transport rejected after ALLOW, socket blocked |
| Manual stale exception integration | `test_manual_stale_warning_integration_through_service` | automatic block, trusted manual ALLOW with warning, untrusted manual block |
| Read-only API | `test_safety_api_status_evaluations_and_detail`, `test_safety_api_503_when_service_is_absent`, `test_command_api_includes_safety_fields` | GET only, status/config/kill switch UNKNOWN/counts, list/detail/filter/404/400/422, 503, command link fields |
| Closed-loop S-13 | `test_full_closed_loop_from_telemetry_to_command_and_back`, retry/reject/watchdog tests | real backend safety context permits verified simulation commands and preserves lifecycle |
| Event names | `test_event_bus.py` | exact EVENT_TYPES includes `safety_result`, `safety_alert` |
| OpenAPI paths | `test_api.py`, `test_ws.py` | exact paths include three read-only `/api/safety/...` endpoints |
| Dashboard | `dashboard/src/components/control/safety-panel.test.tsx`, `command-history.test.tsx`, `components/farms/safety-block-notice.test.tsx` | engineer view, S1-S8 detail, evidence, requested/approved, dispatch, plain Farms reasons, EN/NE labels, no override/kill-switch controls |

## Commands executed

```text
.venv/Scripts/python.exe -m pytest -q backend/tests/test_safety_engine.py backend/tests/test_safety_integration.py
.venv/Scripts/python.exe -m pytest -q backend/tests/test_actuation.py backend/tests/test_commands_api.py backend/tests/test_sim_closed_loop.py
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m ruff check backend sim
cd dashboard && npx tsc --noEmit
cd dashboard && npm test -- --run
cd dashboard && npm run lint
cd dashboard && npm run build
git diff --check
```

Final executed results are reported in the completion report. Dashboard visual
review in a browser was not performed; component tests, typecheck, lint and
production build are the UI verification used here.

## Known test gaps / limitations

- No physical hardware, relay, pump or physical kill-switch test exists.
- S-13 per-command pumped volume is not persisted; S3 evidence is completed
  actuator runtime (`done` acknowledgement), not independently metered delivery.
- The live S-11 preview still reports `NO_VALIDATED_VOLUME_MODEL`; closed-loop
  dispatch uses an explicit fixture PREVIEW plan with a proposed runtime.
- The real commissioning record store does not exist yet; the provider interface
  defaults to "no commissioning record" (fail closed for S3). Tests inject an
  explicit commissioning fixture.
