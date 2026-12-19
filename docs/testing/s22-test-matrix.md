# S-22 Test Matrix

## Automated tests

Primary S-22 suite: `backend/tests/test_s22_agents.py` (26 tests).
Dashboard suite: `dashboard/src/components/agents/agents-view.test.tsx` (3 tests) plus existing realtime/i18n/component tests.

| Requirement | Test(s) | Result |
| --- | --- | --- |
| All 11 required nodes exist and execute in documented order | `test_graph_structure_and_isolated_cycles`, `test_agent_graph_runs_with_llm_disabled_and_persists_record` | pass |
| State passes between nodes and cycles have isolated state/identity | `test_graph_structure_and_isolated_cycles`, repeated `run_cycle` assertions | pass |
| Invalid state and invalid proposals are rejected | `test_graph_state_rejects_invalid_state`, `test_invalid_proposals_are_rejected` (12 parametrized invalid cases), `test_structured_proposal_schema_accepts_valid_irrigation` | pass |
| Unknown farm IDs and non-finite values rejected | invalid proposal cases (`farm_unknown`, `NaN`, `Inf` request/timestamp) | pass |
| Missing/invalid sensor inputs, stale quality, unavailable forecast handled honestly | `test_graph_handles_missing_forecast_sources_without_zeroing`, `test_agent_graph_runs_with_llm_disabled_and_persists_record`, existing S-10 urgency tests | pass |
| No unsupported crop/soil recommendations | `test_agent_graph_runs_with_llm_disabled_and_persists_record` (CROP/SOIL `NOT_CONFIGURED`, no proposed request/fertilizer), `test_invalid_proposals_are_rejected` (valid crop/soil rejected) | pass |
| Agent failure isolation and history retention | `test_graph_requires_saved_state_for_actor_failure_isolation` (urgency raises; all nodes run; record saved) | pass |
| Real S-11 allocator used; deterministic identical plans; proposals cannot override limits | `test_graph_uses_real_s11_allocator_and_deterministic_equivalent_plan` compares graph plan to direct `AllocationService.build_plan` identical `plan_id`, consumers, budget, summary; second cycle identical plan | pass |
| Unknown farms cannot receive allocations | allocator unit tests (`backend/tests/test_allocator.py`) + invalid target rejection | pass |
| Every ON passes S-14; blocked never reaches S-12 | `test_auto_dispatch_uses_s12_simulation_and_records_lifecycle`, `test_safety_block_prevents_s12_dispatch_and_kill_switch_blocks_on` (command row count unchanged; no S-12 call) | pass |
| S-12 lifecycle, idempotent IDs, dispatch not reported as completion | `test_auto_dispatch_uses_s12_simulation_and_records_lifecycle` (`simulation_only`, `execution_status=SIMULATED`, `confirmed_complete == (lifecycle == DONE)`, `source=s12_allocator`) | pass |
| AUTO executes eligible simulation commands | `test_auto_dispatch_uses_s12_simulation_and_records_lifecycle` | pass |
| MANUAL evaluates without autonomous dispatch | `test_observe_and_manual_do_not_dispatch_autonomous_commands` | pass |
| OBSERVE blocks ON requests | `test_observe_and_manual_do_not_dispatch_autonomous_commands` | pass |
| Kill switch blocks all ON requests | `test_safety_block_prevents_s12_dispatch_and_kill_switch_blocks_on` | pass |
| Drought restrictions remain enforced | `test_drought_restrictions_remain_enforced` | pass |
| No production MQTT or hardware execution from graph | `test_auto_dispatch_uses_s12_simulation_and_records_lifecycle`, harness `SimMqttCommandTransport` simulation fixture; `test_agent_graph_runs_with_llm_disabled_and_persists_record` (`production_mqtt_access=false`) | pass |
| LLM-disabled end-to-end + deterministic explanation | `test_agent_graph_runs_with_llm_disabled_and_persists_record` (`llm_enabled=false`, explanation source `deterministic_template`) | pass |
| Complete decision record persisted, immutable, full fields | `test_agent_graph_runs_with_llm_disabled_and_persists_record` (snapshot ref, forecast, proposals, plan, safety, commands, explanation, duration, status, persisted log summary; repeated cycle ID does not duplicate/rewrite) | pass |
| API status/history/detail/filter/404 and OpenAPI routes | `test_agent_graph_runs_with_llm_disabled_and_persists_record`, `test_agent_api_errors_and_filters`, `test_api.py::test_routers_are_registered_once`, `test_ws.py` | pass |
| No overlapping decision loops | `test_agent_run_is_non_overlapping` (threaded run, second call `busy/CYCLE_IN_PROGRESS`, one stored record), `test_env` asserts `agents_monitor is None` | pass |
| WebSocket graph events reach dashboard | `test_dashboard_receives_graph_events` (progress/completed `decision`, `advice_new`), `dashboard/src/lib/realtime.test.ts`, `dashboard/src/components/agents/agents-view.test.tsx` | pass |
| Dashboard distinctions and translations | `agents-view.test.tsx` (proposal vs decision vs command notes, unavailable agent, dispatch not confirmed, expandable node details, event store) and `i18n.test.ts` (identical en/ne keys, no empty values) | pass |

## Commands run

```bash
.venv/Scripts/python.exe -m pytest backend/tests/test_s22_agents.py -q
cd dashboard && npx tsc --noEmit --pretty false
cd dashboard && npx vitest run src/components/agents/agents-view.test.tsx src/lib/realtime.test.ts src/i18n/i18n.test.ts --reporter=dot
```

## Recorded results (2026-12-19)

- `backend/tests/test_s22_agents.py`: **26 passed**.
- Full backend regression suite: **918 passed, 2 skipped** (the 2 pre-existing skips are the blueprint-PDF source ambiguity tests in `test_allocator.py` and `test_urgency.py`).
- Full dashboard Vitest suite: **49 files passed, 271 tests passed** (includes 3 new Agents view tests).
- Dashboard TypeScript check (`npx tsc --noEmit`): passed; `npm run build` (Next.js 16.5.1): passed, `/agents` route built.
- Existing OpenAPI path-list tests updated to include the four `/api/agents/...` routes and pass.

## Known test limitations

- The production backend runs in hardware/unknown-provenance mode and has no simulation reservoir; the positive allocation/dispatch tests use the isolated S-13 `SimHarness` fixture (real S-10/S-11/S-14/S-12 services with simulation transport), which is the same pattern as S-13/S-21.
- Crop and soil intelligence cannot have positive tests because S-26/S-27 are not implemented; tests assert honest unavailable results and interface/schema behavior.
- LLM explanation, grounding and prompt evaluation are outside S-22 (S-23/S-24).
- No production MQTT/hardware test exists by design; graph execution is simulation-only.
