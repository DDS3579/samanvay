# Control and Emergency Stop Operations (S-15)

## Safety boundary

The S-15 kill switch is a software control. It latches ON blocks and sends OFF
requests to simulated pumps through S-12 and S-14. It does not disconnect
physical power, does not control a relay and does not prove a real pump stopped.
The physical emergency disconnect is separate hardware task H-10.

All S-15 command execution is simulation-only. A hardware-configured backend has
no commissioned kill-switch state, so ON commands fail closed.

## Normal operation

- `GET /api/control/state` shows mode, drought state, kill-switch state and pump
  state.
- `POST /api/control/mode` changes AUTO, MANUAL or OBSERVE and records history.
- `POST /api/control/manual` requests one bounded simulated ON command in MANUAL
  mode. It returns the safety outcome and lifecycle status.
- `POST /api/control/drought/deactivate` requires `confirm=true`.
- `GET /api/control/history` returns mode, drought and kill-switch transitions.

## Emergency stop

1. Open Control and select **Activate emergency stop**.
2. Confirm the action. The backend commits the lock before sending OFF.
3. Check every simulated pump row. Only `CONFIRMED_STOPPED` means the simulator
   reports the pump off. `DISPATCHED_UNCONFIRMED`, `ACKNOWLEDGED` and `FAILED`
   are not stopped confirmation.
4. Keep the kill switch active while any stop is unconfirmed.

## Release

Release requires confirmation. It is refused while any stop request is
unconfirmed, any simulated pump reports ON, or pump state is unknown. Release
does not start a pump. A new eligible command is required after release.

## Drought configuration

The fallback activation threshold is `resource.drought_activation_pct` (default
30%). The drought reserve floor is `resource.drought_reserve_floor_l`. The
current `packs/irrigation.yaml` intentionally does not set a numeric drought
reserve because the project plan does not define one. Until a validated value is
added, drought mode reports `CONFIGURATION_INCOMPLETE` and does not claim the
reserve floor was raised.

## Simulation isolation

Simulation mode requires the dedicated loopback broker on port 18884 and the
isolated simulation database. No production MQTT command is published. The
simulation transport remains the only actuation transport.
