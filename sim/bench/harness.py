"""Isolated paired benchmark harness on top of existing S-13 engine models."""

from __future__ import annotations

import json
import math
import time
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from backend.app.engine import safety as safety_engine
from backend.app.engine.allocator import AllocationPolicy
from backend.app.engine.urgency import UrgencyPolicy
from backend.app.forecast.exponential import fit_exponential_decay, predict_exponential
from backend.app.forecast.features import Observation
from backend.app.pack_config import (
    load_allocation_policy,
    load_resource_policy,
    load_urgency_policy,
)
from backend.app.safety_service import load_safety_config
from sim.bench.metrics import (
    crop_stress_hours,
    jain_fairness,
    prediction_error_metrics,
    response_time_stats,
)
from sim.bench.policies import (
    DecisionContext,
    FarmView,
    PolicyConfig,
    decide,
    normalize_policy,
)
from sim.engine.farm import FarmSimulator
from sim.engine.faults import FaultSpec
from sim.engine.reservoir import ReservoirSimulator
from sim.engine.weather import WeatherModel
from sim.scenarios import Scenario, ScenarioSettings, load_scenario

START_EPOCH = 1_767_225_600.0
DEFAULT_DECISION_INTERVAL_S = 1800.0
DEFAULT_STEP_S = 10.0
PREDICTION_HORIZONS_S = (1800, 3600)


def _iso(epoch: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if epoch is None else epoch, UTC).isoformat()


def _fault_specs(settings: ScenarioSettings, node_id: str) -> list[FaultSpec]:
    return [
        FaultSpec(
            id=item.id,
            type=item.type,
            node_id=item.node_id,
            start_s=item.start_s,
            duration_s=item.duration_s,
            sensor=item.sensor,
            params=dict(item.params),
        )
        for item in settings.faults
        if item.node_id == node_id
    ]


class BenchmarkWorld:
    """Fresh deterministic world for one scenario/seed/policy run."""

    def __init__(
        self,
        scenario_id: str,
        *,
        seed: int,
        duration_s: float | None = None,
        policy_config: PolicyConfig | None = None,
    ) -> None:
        base = load_scenario(scenario_id)
        settings = base.settings
        if duration_s is not None:
            if not math.isfinite(float(duration_s)) or float(duration_s) <= 0:
                raise ValueError("Simulation duration must be a positive number.")
            settings = settings.model_copy(update={"duration_s": float(duration_s)})
        self.scenario: Scenario = Scenario(settings) if settings is not base.settings else base
        self.settings = settings
        self.scenario_id = self.scenario.id
        self.seed = int(seed)
        self.duration_s = float(self.scenario.duration_s)
        self.start_epoch_s = float(self.scenario.start_epoch_s)
        self.policy_config = policy_config or PolicyConfig()
        self.weather_model = WeatherModel(config=self.scenario.weather, seed=self.seed)
        reservoir_faults = [item for item in self.scenario.faults if item.node_id == "reservoir"]
        self.reservoir = ReservoirSimulator(
            self.scenario.reservoir,
            seed=self.seed,
            faults=reservoir_faults,
            start_epoch_s=self.start_epoch_s,
        )
        self.farms: dict[str, FarmSimulator] = {}
        for node_id in self.scenario.active_farms:
            self.farms[node_id] = FarmSimulator(
                self.scenario.farms[node_id],
                seed=self.seed,
                faults=[item for item in self.scenario.faults if item.node_id == node_id],
                start_epoch_s=self.start_epoch_s,
            )
        self.elapsed_s = 0.0
        self.last_weather = self.weather_model.sample(0.0, start_epoch_s=self.start_epoch_s)
        self.truth_samples: dict[str, list[tuple[float, float]]] = {
            node_id: [(self.start_epoch_s, farm.moisture_pct)]
            for node_id, farm in self.farms.items()
        }
        self.truth_by_ts: dict[str, dict[float, float]] = {
            node_id: {round(self.start_epoch_s, 6): farm.moisture_pct}
            for node_id, farm in self.farms.items()
        }
        self.last_completed_at: dict[str, float | None] = {
            # Initial condition only: the benchmark starts 24 h after a prior
            # watering so S-10 has a defined wait component and S-14 soak state.
            node_id: self.start_epoch_s - 24 * 3600.0
            for node_id in self.farms
        }
        self.last_command_id: dict[str, str | None] = {
            node_id: "benchmark-initial-condition" for node_id in self.farms
        }
        self.requested_l: dict[str, float] = {node_id: 0.0 for node_id in self.farms}
        self.dispatched_l: dict[str, float] = {node_id: 0.0 for node_id in self.farms}
        self.delivered_l: dict[str, float] = {node_id: 0.0 for node_id in self.farms}
        self.demand_l: dict[str, float] = {node_id: 0.0 for node_id in self.farms}
        self.allowed_irrigation: dict[str, bool] = {node_id: False for node_id in self.farms}
        self.history: dict[str, list[tuple[float, float]]] = {node_id: [] for node_id in self.farms}
        self.forecast_history: dict[str, list[Observation]] = {
            node_id: [] for node_id in self.farms
        }
        self.forecast_cache: dict[str, dict[str, Any]] = {
            node_id: {"available": False} for node_id in self.farms
        }
        self.forecast_fits: list[dict[str, Any]] = []
        self.observation_cache: dict[str, dict[str, Any]] = {}
        self.reservoir_observed_volume_l = max(
            0.0,
            min(self.scenario.reservoir.capacity_l, self.scenario.reservoir.initial_volume_l),
        )
        self.reservoir_observed_level_pct = (
            100.0 * self.reservoir_observed_volume_l / self.scenario.reservoir.capacity_l
        )
        self.safety_counts: Counter[str] = Counter()
        self.safety_reasons: Counter[str] = Counter()
        self.safety_per_farm: dict[str, Counter[str]] = {
            node_id: Counter() for node_id in self.farms
        }
        self.command_seq = 0
        self.safety_config = load_safety_config("irrigation")
        self.urgency_policy: UrgencyPolicy = load_urgency_policy("irrigation")
        self.allocation_policy: AllocationPolicy = load_allocation_policy("irrigation")
        resource_policy = load_resource_policy("irrigation")
        self.min_level_pct = (
            float(resource_policy.min_level_pct)
            if resource_policy.min_level_pct is not None
            else 15.0
        )
        # Pack reserve floor ratio (reserve_floor 5 L / capacity 50 L) applied
        # to the scenario tank so all policies face the same resource limit.
        pack_ratio = 0.10
        if (
            self.allocation_policy.capacity_l
            and self.allocation_policy.reserve_floor_l is not None
            and self.allocation_policy.capacity_l > 0
        ):
            pack_ratio = self.allocation_policy.reserve_floor_l / self.allocation_policy.capacity_l
        self.reserve_floor_l = self.scenario.reservoir.capacity_l * pack_ratio
        raw = self.settings.model_dump()
        self.drought_activation_pct = float(
            (raw.get("resource") or {}).get("drought_activation_pct", 30.0)
        )
        self.critical_pct = {
            node_id: float(policy.critical if policy and policy.critical is not None else 25.0)
            for node_id in self.farms
            for policy in [self.urgency_policy.consumer(node_id)]
        }
        self.wilt_pct = {
            node_id: float(policy.wilt if policy and policy.wilt is not None else 25.0)
            for node_id in self.farms
            for policy in [self.urgency_policy.consumer(node_id)]
        }
        self.target_pct = {
            node_id: float(policy.target if policy and policy.target is not None else 60.0)
            for node_id in self.farms
            for policy in [self.urgency_policy.consumer(node_id)]
        }
        self._episodes: list[dict[str, Any]] = []
        self._open_episode: dict[str, dict[str, Any] | None] = {
            node_id: None for node_id in self.farms
        }
        self._pending_predictions: list[dict[str, Any]] = []
        self.prediction_unmatched = {str(h): 0 for h in PREDICTION_HORIZONS_S}

    # ------------------------------------------------------------------
    def _sample(self) -> None:
        raw = self.reservoir.build_telemetry(
            elapsed_s=self.elapsed_s,
            weather=self.last_weather,
            weather_model=self.weather_model,
        )
        sensor = self.scenario.reservoir.sensor
        distance = raw.get("dist_cm")
        if isinstance(distance, (int, float)) and math.isfinite(float(distance)):
            fraction = (sensor.empty_distance_cm - float(distance)) / (
                sensor.empty_distance_cm - sensor.full_distance_cm
            )
            fraction = max(0.0, min(1.0, fraction))
            self.reservoir_observed_volume_l = fraction * self.scenario.reservoir.capacity_l
            self.reservoir_observed_level_pct = 100.0 * fraction
        else:
            self.reservoir_observed_volume_l = 0.0
            self.reservoir_observed_level_pct = 0.0

    def _observe_farm(self, node_id: str, now: float) -> dict[str, Any]:
        farm = self.farms[node_id]
        payload = farm.build_telemetry(elapsed_s=self.elapsed_s, weather=self.last_weather)
        raw = payload.get("soil_raw")
        value: float | None = None
        quality = "missing"
        if raw is not None and farm.connected:
            try:
                measured = farm.config.sensor.raw_to_moisture(int(raw))
            except Exception:  # noqa: BLE001
                measured = None
            if measured is not None and math.isfinite(measured):
                if 0.0 <= measured <= 100.0:
                    value = round(measured, 6)
                    quality = "valid"
                else:
                    quality = "out_of_range"
        observation = {
            "raw": raw,
            "value": value,
            "quality": quality,
            "calibrated": True,
            "received_at": now if value is not None else None,
            "observed_at": now,
        }
        farm.telemetry_count += 1
        if value is not None:
            self.history[node_id].append((now, value))
            # Bound history to 12 hours of decision samples to keep runs small.
            cutoff = now - 12 * 3600.0
            self.history[node_id] = [item for item in self.history[node_id] if item[0] >= cutoff]
        self.observation_cache[node_id] = observation
        return observation

    def _decision_context(self) -> DecisionContext:
        self._sample()
        farms: list[FarmView] = []
        for node_id in sorted(self.farms):
            farm = self.farms[node_id]
            obs = self._observe_farm(node_id, self.start_epoch_s + self.elapsed_s)
            farms.append(
                FarmView(
                    node_id=node_id,
                    moisture_pct=obs["value"],
                    quality=obs["quality"],
                    calibrated=bool(obs["calibrated"]),
                    observed_at=obs["observed_at"],
                    connected=farm.connected,
                    target_pct=self.target_pct[node_id],
                    critical_pct=self.critical_pct[node_id],
                    wilt_pct=self.wilt_pct[node_id],
                    flow_lps=float(farm.config.flow_lps),
                    max_run_s=60.0,
                    pct_per_litre=float(farm.config.pct_per_litre),
                    history=tuple(self.history[node_id]),
                    last_completed_at=self.last_completed_at[node_id],
                    last_command_id=self.last_command_id[node_id],
                    observed_reservoir_level_pct=self.reservoir_observed_level_pct,
                    forecast_available=bool(
                        (self.forecast_cache.get(node_id) or {}).get("available")
                    ),
                    forecast_ttc_hours=(self.forecast_cache.get(node_id) or {}).get("ttc_hours"),
                    forecast_model=(self.forecast_cache.get(node_id) or {}).get("model"),
                    forecast_sample_count=int(
                        (self.forecast_cache.get(node_id) or {}).get("sample_count", 0)
                    ),
                    forecast_generated_at=(self.forecast_cache.get(node_id) or {}).get(
                        "generated_at"
                    ),
                )
            )
        # Fairness demand uses ground-truth moisture at each policy decision.
        for node_id, farm in self.farms.items():
            target = self.target_pct[node_id]
            if farm.moisture_pct < target:
                deficit = (target - farm.moisture_pct) / max(1e-9, float(farm.config.pct_per_litre))
                self.demand_l[node_id] += max(0.0, deficit)
        return DecisionContext(
            now=self.start_epoch_s + self.elapsed_s,
            elapsed_s=self.elapsed_s,
            previous_decision_elapsed_s=self.elapsed_s - DEFAULT_DECISION_INTERVAL_S,
            decision_interval_s=DEFAULT_DECISION_INTERVAL_S,
            reservoir_volume_l=self.reservoir_observed_volume_l,
            reservoir_capacity_l=self.scenario.reservoir.capacity_l,
            reserve_floor_l=self.reserve_floor_l,
            min_level_pct=self.min_level_pct,
            drought_activation_pct=self.drought_activation_pct,
            farms=tuple(farms),
            rain_probability_pct=self.last_weather.forecast_probability_pct,
            urgency_policy=self.urgency_policy,
            allocation_policy=self.allocation_policy,
        )

    # ------------------------------------------------------------------
    def _safety_context(
        self, node_id: str, now: float, requested_duration_s: float
    ) -> safety_engine.SafetyContext:
        del requested_duration_s
        nodes: dict[str, safety_engine.NodeSafetyContext] = {}
        for fid, farm in self.farms.items():
            online = bool(farm.connected and not farm._is_offline(self.elapsed_s))
            nodes[fid] = safety_engine.NodeSafetyContext(
                node_id=fid,
                node_type="farm",
                configured=True,
                deployment_status="active",
                connection_state="online" if online else "offline",
                last_contact_at=now if online else None,
                last_status_at=now if online else None,
                last_telemetry_at=now if online else None,
            )
        nodes["reservoir"] = safety_engine.NodeSafetyContext(
            node_id="reservoir",
            node_type="reservoir",
            configured=True,
            deployment_status="active",
            connection_state="online",
            last_contact_at=now,
            last_status_at=now,
            last_telemetry_at=now,
        )
        obs = self.observation_cache.get(node_id) or self._observe_farm(node_id, now)
        quality = obs["quality"]
        moisture = safety_engine.MeasurementContext(
            metric="soil_raw",
            value=obs["value"],
            raw=float(obs["raw"]) if isinstance(obs["raw"], (int, float)) else None,
            unit="%",
            calibrated=bool(obs["calibrated"]),
            quality=quality,
            original_quality=quality,
            received_at=now if obs["value"] is not None else None,
            age_seconds=0.0 if obs["value"] is not None else None,
            provenance="SIMULATED",
        )
        reservoir_measurement = safety_engine.MeasurementContext(
            metric="level_pct",
            value=round(self.reservoir_observed_level_pct, 4),
            unit="%",
            calibrated=True,
            quality="valid",
            original_quality="valid",
            received_at=now,
            age_seconds=0.0,
            provenance="SIMULATED",
        )
        active_ids = [f"{fid}:pump" for fid, farm in self.farms.items() if farm.pump_on]
        completed = self.last_completed_at.get(node_id)
        return safety_engine.SafetyContext(
            evaluated_at=now,
            provenance="SIMULATED",
            nodes=nodes,
            reservoir=reservoir_measurement,
            moisture=moisture,
            watering=safety_engine.WateringEvidence(
                history_known=True,
                last_completed_at=completed,
                command_id=self.last_command_id.get(node_id),
                evidence_source="simulated_actuator_completion"
                if completed is not None
                else "commissioned_no_prior_watering",
                commissioned_no_prior_watering=completed is None,
            ),
            concurrency=safety_engine.ConcurrencyContext(
                active_pump_count=len(active_ids),
                reserved_pump_count=0,
                active_actuator_ids=active_ids,
                reserved_actuator_ids=[],
                pump_state_unknown=False,
            ),
            kill_switch=safety_engine.KillSwitchContext(state="off", source="benchmark_isolated"),
            freshness_threshold_s=60.0,
        )

    def _dispatch(self, command: Any, now: float) -> None:
        node_id = command.node_id
        farm = self.farms.get(node_id)
        if farm is None:
            return
        self.command_seq += 1
        self.requested_l[node_id] += command.duration_s * farm.config.flow_lps
        request = safety_engine.SafetyCommandRequest(
            command_id=f"bench-{self.command_seq}-{node_id}",
            node_id=node_id,
            actuator="pump",
            command="on",
            requested_duration_s=float(command.duration_s),
            origin="automatic",
            origin_trusted=True,
        )
        context = self._safety_context(node_id, now, float(command.duration_s))
        result = safety_engine.evaluate(request, context, self.safety_config)
        self.safety_counts[result.outcome] += 1
        self.safety_per_farm[node_id][result.outcome] += 1
        for code in result.reason_codes:
            self.safety_reasons[code] += 1
        if result.outcome == safety_engine.OUTCOME_BLOCK:
            return
        approved = result.approved_duration_s
        if approved is None or approved < 1:
            return
        payload = {
            "v": 1,
            "cmd_id": request.command_id,
            "node_id": node_id,
            "actuator": "pump",
            "command": "on",
            "duration_s": int(approved),
        }
        ack = farm.handle_command(
            json.dumps(payload),
            now=now,
            elapsed_s=self.elapsed_s,
        )
        self.dispatched_l[node_id] += approved * farm.config.flow_lps
        if ack is None:
            self.safety_counts["NO_ACK"] += 1
            self.safety_per_farm[node_id]["NO_ACK"] += 1
            return
        if ack.state != "started":
            self.safety_counts["REJECTED"] += 1
            self.safety_per_farm[node_id]["REJECTED"] += 1
            if ack.reason:
                self.safety_reasons[f"ACTUATOR_{ack.reason.upper()}"] += 1
            return
        self.allowed_irrigation[node_id] = True
        self.last_command_id[node_id] = request.command_id
        episode = self._open_episode.get(node_id)
        if episode is not None and not episode["responded"]:
            episode["responded"] = True
            episode["first_confirmed_water_timestamp"] = now
            episode["response_time_s"] = max(0.0, now - episode["critical_crossing_timestamp"])

    # ------------------------------------------------------------------
    def _record_forecast(self, node_id: str, now: float, observation: dict[str, Any]) -> None:
        value = observation.get("value")
        if value is None or observation.get("quality") != "valid":
            return
        self.forecast_history[node_id].append(
            Observation(ts=now, soil_moisture_pct=float(value), quality="valid")
        )
        cutoff = now - 2 * 3600.0
        self.forecast_history[node_id] = [
            item for item in self.forecast_history[node_id] if item.ts >= cutoff
        ]
        m_min = float(self.farms[node_id].config.soil.m_min)
        fit = fit_exponential_decay(
            node_id,
            self.forecast_history[node_id],
            end_ts=now,
            m_min=m_min,
        )
        if not fit.valid or fit.k_per_hour is None or fit.m_min is None:
            self.forecast_cache[node_id] = {"available": False}
            return
        ttc_hours: float | None = None
        critical = self.critical_pct[node_id]
        if float(value) <= critical:
            ttc_hours = 0.0
        elif float(value) > fit.m_min and critical > fit.m_min and fit.k_per_hour > 0:
            ttc_hours = max(
                0.0,
                math.log((float(value) - fit.m_min) / (critical - fit.m_min)) / fit.k_per_hour,
            )
        self.forecast_cache[node_id] = {
            "available": ttc_hours is not None,
            "ttc_hours": round(ttc_hours, 6) if ttc_hours is not None else None,
            "model": "s17_exponential_decay",
            "sample_count": int(
                getattr(fit, "sample_count", len(self.forecast_history[node_id])) or 0
            ),
            "generated_at": now,
            "k_per_hour": fit.k_per_hour,
            "m_min": fit.m_min,
        }
        for horizon in PREDICTION_HORIZONS_S:
            predicted = predict_exponential(
                float(value),
                m_min=fit.m_min,
                k_per_hour=fit.k_per_hour,
                hours=float(horizon) / 3600.0,
            )
            if predicted is None:
                continue
            self._pending_predictions.append(
                {
                    "farm_id": node_id,
                    "forecast_created_at": now,
                    "target_timestamp": now + horizon,
                    "horizon_s": horizon,
                    "predicted_moisture": round(predicted, 6),
                    "model": "s17_exponential_decay",
                }
            )

    def _actual_at(
        self, node_id: str, target_ts: float, tolerance_s: float = 600.0
    ) -> float | None:
        exact = self.truth_by_ts[node_id].get(round(target_ts, 6))
        if exact is not None:
            return exact
        best: tuple[float, float] | None = None
        for ts, value in self.truth_samples[node_id]:
            distance = abs(ts - target_ts)
            if distance <= tolerance_s and (best is None or distance < best[0]):
                best = (distance, value)
        return best[1] if best else None

    # ------------------------------------------------------------------
    def _micro_step(self, dt: float) -> None:
        self.elapsed_s += dt
        now = self.start_epoch_s + self.elapsed_s
        weather = self.weather_model.sample(self.elapsed_s, start_epoch_s=self.start_epoch_s)
        self.last_weather = weather
        for farm in self.farms.values():
            farm._handle_connectivity(self.elapsed_s, now)
        requested = 0.0
        requests: dict[str, float] = {}
        for node_id, farm in self.farms.items():
            lps = 0.0
            if farm.connected and farm.pump_on and farm.pump_deadline is not None:
                not_responding = farm._fault(self.elapsed_s, "PUMP_NOT_RESPONDING")
                no_flow = bool(not_responding and not_responding.params.get("mode") == "no_flow")
                if (
                    not no_flow
                    and self.reservoir.tank.volume_l > 0.0
                    and now <= farm.pump_deadline + 1e-9
                ):
                    lps = farm.config.flow_lps
            requests[node_id] = lps
            requested += lps
        result = self.reservoir.step(
            dt_s=dt,
            elapsed_s=self.elapsed_s,
            weather=weather,
            pumped_lps=requested,
        )
        requested_l = requested * dt
        pumped = float(result.get("pumped_l", 0.0))
        scale = 1.0 if requested_l <= 0.0 else min(1.0, max(0.0, pumped / requested_l))
        had_water = pumped > 0.0 or self.reservoir.tank.volume_l > 0.0
        for node_id, farm in self.farms.items():
            previous_moisture = farm.moisture_pct
            was_on = farm.pump_on
            deadline = farm.pump_deadline
            step_now = now
            # Clamp only the step that crosses the deadline so physics delivers
            # the final fraction; a later step must see the deadline and stop.
            if (
                was_on
                and deadline is not None
                and now - dt < deadline - 1e-9
                and now >= deadline - 1e-4
            ):
                step_now = deadline - 1e-4
            before_litres = farm.irrigated_litres
            farm.step(
                now=step_now,
                elapsed_s=self.elapsed_s,
                dt_s=dt,
                weather=weather,
                reservoir_volume_l=1.0 if had_water else 0.0,
                reservoir_capacity_l=self.scenario.reservoir.tank.capacity_l
                if hasattr(self.scenario.reservoir, "tank")
                else self.scenario.reservoir.capacity_l,
                flow_scale=scale if requests.get(node_id, 0.0) > 0 else 0.0,
            )
            self.delivered_l[node_id] += max(0.0, farm.irrigated_litres - before_litres)
            if was_on and not farm.pump_on:
                self.last_completed_at[node_id] = deadline if deadline is not None else now
            current = farm.moisture_pct
            self.truth_samples[node_id].append((now, current))
            self.truth_by_ts[node_id][round(now, 6)] = current
            critical = self.critical_pct[node_id]
            open_episode = self._open_episode.get(node_id)
            if open_episode is None and previous_moisture >= critical and current < critical:
                span = previous_moisture - current
                fraction = (previous_moisture - critical) / span if span > 0 else 1.0
                crossing = now - dt + fraction * dt
                episode = {
                    "farm_id": node_id,
                    "critical_threshold_pct": critical,
                    "critical_crossing_timestamp": round(crossing, 3),
                    "critical_crossing_elapsed_s": round(crossing - self.start_epoch_s, 3),
                    "first_confirmed_water_timestamp": None,
                    "response_time_s": None,
                    "responded": False,
                }
                self._episodes.append(episode)
                self._open_episode[node_id] = episode
            elif open_episode is not None and previous_moisture < critical and current >= critical:
                self._open_episode[node_id] = None

    def advance(self, seconds: float) -> None:
        remaining = max(0.0, seconds)
        while remaining > 1e-9:
            dt = min(DEFAULT_STEP_S, remaining)
            # Split at pump deadlines so a full 60 s command is delivered.
            for farm in self.farms.values():
                if farm.pump_on and farm.pump_deadline is not None:
                    until_deadline = farm.pump_deadline - (self.start_epoch_s + self.elapsed_s)
                    if 1e-9 < until_deadline < dt:
                        dt = until_deadline
            self._micro_step(dt)
            remaining -= dt

    # ------------------------------------------------------------------
    def run(self, policy: str) -> dict[str, Any]:
        policy = normalize_policy(policy)
        started_wall = time.time()
        started_iso = _iso()
        errors: list[str] = []
        try:
            while self.elapsed_s < self.duration_s - 1e-9:
                ctx = self._decision_context()
                if policy == "samanvay":
                    for node_id in sorted(self.farms):
                        self._record_forecast(node_id, ctx.now, self.observation_cache[node_id])
                commands = decide(policy, ctx, self.policy_config)
                for command in commands:
                    self._dispatch(command, ctx.now)
                self.advance(min(DEFAULT_DECISION_INTERVAL_S, self.duration_s - self.elapsed_s))
            status = "completed"
        except Exception as exc:  # noqa: BLE001 - failed runs must stay explicit
            errors.append(f"{exc.__class__.__name__}: {exc}")
            status = "failed"
        ended_iso = _iso()
        ended_wall = time.time()

        water_available = all(node_id in self.farms for node_id in self.farms) and bool(self.farms)
        per_farm_water = {
            node_id: {
                "requested_l": round(self.requested_l[node_id], 6),
                "dispatched_l": round(self.dispatched_l[node_id], 6),
                "delivered_l": round(self.delivered_l[node_id], 6),
                "eligible_cumulative_demand_l": round(self.demand_l[node_id], 6),
            }
            for node_id in sorted(self.farms)
        }
        total_requested = sum(self.requested_l.values())
        total_dispatched = sum(self.dispatched_l.values())
        total_delivered = sum(self.delivered_l.values())
        reservoir_mass_balance = self.reservoir.tank.mass_balance()
        water_metric = {
            "available": water_available,
            "value": round(total_delivered, 6) if water_available else None,
            "total_l": round(total_delivered, 6) if water_available else None,
            "unit": "litres",
            "requested_total_l": round(total_requested, 6),
            "dispatched_total_l": round(total_dispatched, 6),
            "delivered_total_l": round(total_delivered, 6),
            "per_farm": per_farm_water,
            "source": "simulator_authoritative_farm_irrigated_litres",
            "reservoir_pumped_total_l": round(
                float(reservoir_mass_balance.get("pumped_total_l") or 0.0), 6
            ),
            "mass_balance_note": (
                "Total uses farm delivered litres once; reservoir pumped total "
                "is shown for cross-check only."
            ),
        }
        stress = crop_stress_hours(
            self.truth_samples,
            critical_pct=self.critical_pct,
            wilt_pct=self.wilt_pct,
        )
        positive_demand = {
            node_id: (
                min(1.0, self.delivered_l[node_id] / self.demand_l[node_id])
                if self.demand_l[node_id] > 0
                else None
            )
            for node_id in self.farms
        }
        ratio_input = {
            node_id: ratio for node_id, ratio in positive_demand.items() if ratio is not None
        }
        fairness = jain_fairness(ratio_input)
        fairness["eligible_demand_l"] = {
            node_id: round(self.demand_l[node_id], 6) for node_id in sorted(self.farms)
        }
        fairness["delivered_l"] = {
            node_id: round(self.delivered_l[node_id], 6) for node_id in sorted(self.farms)
        }
        fairness["zero_demand_farms_excluded"] = sorted(
            node_id for node_id, ratio in positive_demand.items() if ratio is None
        )
        response = response_time_stats(self._episodes)

        if policy == "samanvay":
            pairs: dict[int, list[tuple[float, float]]] = {
                horizon: [] for horizon in PREDICTION_HORIZONS_S
            }
            unmatched = {horizon: 0 for horizon in PREDICTION_HORIZONS_S}
            for item in self._pending_predictions:
                actual = self._actual_at(item["farm_id"], float(item["target_timestamp"]))
                if actual is None:
                    unmatched[int(item["horizon_s"])] += 1
                else:
                    pairs[int(item["horizon_s"])].append(
                        (float(item["predicted_moisture"]), float(actual))
                    )
            prediction = prediction_error_metrics(
                pairs,
                unmatched_by_horizon=unmatched,
                model="s17_exponential_decay",
                model_version="s17-benchmark-1.0.0",
                provenance="SIMULATED",
            )
        else:
            prediction = {
                "available": False,
                "reason": "BASELINE_POLICY_NO_FORECAST_MODEL",
                "unit": "percentage_points",
                "model": None,
                "version": None,
                "provenance": "SIMULATED",
                "horizons_s": {
                    "1800": {
                        "available": False,
                        "mae": None,
                        "unit": "percentage_points",
                        "sample_count": 0,
                        "matched_count": 0,
                        "unmatched_count": 0,
                        "sum_abs_error": 0.0,
                        "reason": "BASELINE_POLICY_NO_FORECAST_MODEL",
                    },
                    "3600": {
                        "available": False,
                        "mae": None,
                        "unit": "percentage_points",
                        "sample_count": 0,
                        "matched_count": 0,
                        "unmatched_count": 0,
                        "sum_abs_error": 0.0,
                        "reason": "BASELINE_POLICY_NO_FORECAST_MODEL",
                    },
                },
            }

        safety_payload = {
            "requests": int(sum(self.safety_counts.values())),
            "allowed": int(self.safety_counts.get("ALLOW", 0)),
            "clamped": int(self.safety_counts.get("CLAMP", 0)),
            "blocked": int(self.safety_counts.get("BLOCK", 0)),
            "rejected": int(self.safety_counts.get("REJECTED", 0)),
            "no_ack": int(self.safety_counts.get("NO_ACK", 0)),
            "reason_counts": dict(sorted(self.safety_reasons.items())),
            "per_farm": {
                node_id: dict(sorted(counter.items()))
                for node_id, counter in sorted(self.safety_per_farm.items())
            },
            "gateway": "backend.app.engine.safety.evaluate (S-14)",
            "safety_config_source": self.safety_config.source,
        }
        forecast_provenance = {
            "provenance": "SIMULATED",
            "scenario_weather_source": "sim/engine/weather.py seeded WeatherModel",
            "forecast_model": "s17_exponential_decay" if policy == "samanvay" else None,
            "forecast_model_version": "s17-benchmark-1.0.0" if policy == "samanvay" else None,
            "weather_provider": None,
            "weather_status": "SIMULATOR_SEEDED",
            "s20_reservoir_forecast": {
                "available": False,
                "reason": "S20_VOLUME_MAPPING_AND_REFILL_SOURCE_UNAVAILABLE_IN_BENCHMARK",
            },
        }
        return {
            "scenario": self.scenario_id,
            "policy": policy,
            "seed": self.seed,
            "status": status,
            "errors": errors,
            "started_at": started_iso,
            "ended_at": ended_iso,
            "wall_duration_s": round(ended_wall - started_wall, 4),
            "simulation_duration_s": round(self.duration_s, 3),
            "simulated_elapsed_s": round(self.elapsed_s, 3),
            "provenance": "SIMULATED",
            "configuration_version": f"bench-1.0.0+sim-{self.settings.simulation_config_version}",
            "initial_conditions": {
                "reservoir_capacity_l": self.scenario.reservoir.capacity_l,
                "reservoir_initial_volume_l": self.scenario.reservoir.initial_volume_l,
                "farms": {
                    node_id: {
                        "initial_moisture_pct": self.scenario.farms[node_id].initial_moisture_pct,
                        "flow_lps": self.scenario.farms[node_id].flow_lps,
                        "pct_per_litre": self.scenario.farms[node_id].pct_per_litre,
                    }
                    for node_id in sorted(self.scenario.active_farms)
                },
                "weather_seed": self.seed,
                "reserve_floor_l": self.reserve_floor_l,
                "min_level_pct": self.min_level_pct,
                "decision_interval_s": DEFAULT_DECISION_INTERVAL_S,
                "step_s": DEFAULT_STEP_S,
            },
            "metrics": {
                "water_used_l": water_metric,
                "crop_stress": stress,
                "jain_fairness": fairness,
                "response_time_to_critical": response,
                "prediction_error": prediction,
            },
            "safety_outcomes": safety_payload,
            "forecast_provenance": forecast_provenance,
            "data_quality_notes": [
                "Simulator ground truth scores stress and response time.",
                (
                    "Controller decisions use noisy raw telemetry; sensor faults "
                    "make readings missing/invalid."
                ),
                (
                    "Prediction error is calculated only for Samanvay because "
                    "baselines have no forecast model."
                ),
                "Equal Split and Threshold Only ignore urgency ranking and forecasts by design.",
            ],
        }


def run_benchmark_run(
    scenario: str,
    policy: str,
    seed: int,
    *,
    duration_s: float | None = None,
    policy_config: PolicyConfig | None = None,
) -> dict[str, Any]:
    """Execute one independent policy run against a fresh world."""
    policy = normalize_policy(policy)
    try:
        world = BenchmarkWorld(
            scenario,
            seed=int(seed),
            duration_s=duration_s,
            policy_config=policy_config,
        )
        return world.run(policy)
    except Exception as exc:  # noqa: BLE001 - setup failure is an explicit failed run
        return {
            "scenario": scenario,
            "policy": policy,
            "seed": int(seed),
            "status": "failed",
            "errors": [f"{exc.__class__.__name__}: {exc}"],
            "started_at": _iso(),
            "ended_at": _iso(),
            "simulation_duration_s": duration_s,
            "provenance": "SIMULATED",
            "metrics": {
                "water_used_l": {"available": False, "reason": "RUN_FAILED"},
                "crop_stress": {"available": False, "reason": "RUN_FAILED"},
                "jain_fairness": {"available": False, "reason": "RUN_FAILED"},
                "response_time_to_critical": {"available": False, "reason": "RUN_FAILED"},
                "prediction_error": {"available": False, "reason": "RUN_FAILED"},
            },
            "safety_outcomes": {},
            "forecast_provenance": {"provenance": "SIMULATED"},
            "data_quality_notes": ["Run failed before metrics were produced."],
        }
