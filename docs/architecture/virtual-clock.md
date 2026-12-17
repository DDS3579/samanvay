# Virtual clock and time acceleration (S-13)

S-13 separates **wall-clock time** (used for process scheduling, MQTT keepalive
and TCP/network work) from **virtual simulation time** (used for all physics,
fault timelines, telemetry schedule and pump/watchdog timers).

## Clock behaviour

- `SimulationClock` is injectable and supports speeds **1x to 60x**
  (`SIM_MAX_SPEED`, default 60).
- At speed `N`, one wall-clock second advances virtual time by `N` seconds.
- Virtual timestamps derive from `virtual_start` (scenario `start_epoch_s`)
  plus elapsed virtual seconds. They do not depend on host wall-clock time.
- Supported controls: start, pause, resume, stop, reset, set speed, and
  deterministic `advance(seconds)` for tests.
- Pause freezes everything virtual: soil, weather, rain, reservoir, pump
  timers, heartbeat watchdog, telemetry due times and fault timeline. MQTT
  connections may remain alive as infrastructure.

```mermaid
flowchart LR
    W[Wall clock] -->|scheduler tick| S[SimulationService loop]
    S -->|dt_virtual = dt_wall * speed| C[SimulationClock]
    C -->|fixed 1 s steps| R[SimulationRuntime]
    R --> P[Soil / tank / weather]
    R --> N[Farm and reservoir nodes]
    R --> F[Fault timeline]
    N -->|scheduled on virtual elapsed| M[MQTT publish]
    C -.->|keepalive stays wall-time| Q[MQTT client network]
```

## Fixed stepping

- The default physics timestep is **1.0 virtual second**.
- The scheduler reconciles wall elapsed time into whole virtual steps, so a
  delayed wall tick advances multiple fixed steps rather than one giant step.
  This keeps numerical results independent of wall-clock jitter and acceleration
  for the same scenario, seed, configuration and virtual start time.
- Telemetry is published on virtual-time schedules: farms every 10 s,
  reservoir every 5 s, heartbeat every 5 s. The node watchdog timeout is 60
  virtual seconds.
- Pump runtimes and command deadlines use virtual time, so completion and
  expiry occur at the same virtual instants at 1x and 60x.
- Historical buffers and published-message histories are bounded; the simulator
  does not write to the database every virtual second.

## Reconciliation and limits

- Very large single wall delays are capped by the runtime's bounded step work
  so a stalled process does not build an unbounded backlog. In normal use,
  tests and the service advance fixed steps and compare results.
- MQTT protocol keepalive stays on wall time. Virtual nodes still enforce the
  contract heartbeat watchdog against virtual received-heartbeat time.
- Changing speed while running affects how fast virtual time advances from that
  point; results for a fixed number of virtual seconds remain deterministic.
