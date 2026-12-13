# Domain swap specification (S-07, spec only)

Status: **Spec only**. Live swapping is not possible in this backend.

## Real vs Unavailable in current backend

- `GET /api/state` and `/api/health` expose `active_pack` (currently
  `"irrigation"`). That is a read-only value.
- There is no `pack_change` WebSocket event, no pack endpoint and no pack switch
  endpoint.
- The dashboard maps the current pack to labels through a local profile
  (`src/lib/pack.ts`), which mirrors `packs/irrigation.yaml`. No other pack
  profile ships in this build.
- A pack file on disk never makes a domain active.

## Trigger

A **backend-confirmed** `pack_change` event is the only trigger. Until that
event exists, the UI shows the current pack only and offers no swap control.

## Sequence (when the capability exists)

1. **Brief notification** — small toast or inline banner naming the new pack.
2. **Terminology update** — resource, consumer and actuator labels switch to the
   new pack vocabulary.
3. **Icon swap** — icons come from a fixed registry keyed by role
   (resource, consumer, actuator). No icon is guessed from a word.
4. **Unit update** — unit labels come from the pack. Values already displayed are
   re-labelled only if the backend re-sends them; otherwise the chart shows a
   clear break.
5. **Schematic re-render** — layout is rebuilt from the new pack and its node
   roles.
6. **Visual language preserved** — tokens, status palette, typography and
   accessibility rules do not change.
7. **Transition marker** — for a short moment the header shows
   "Previous: <old pack> → Current: <new pack>", so a viewer cannot mistake old
   data for new data.

## Rules

- The UI never switches domain because a file exists, because of a URL
  parameter, or because of a local setting.
- In-flight telemetry from the old pack is labelled with the old pack until the
  backend confirms new data.
- If the event is missed (reconnect), the next `/api/state` read wins.
- No fabricated pack names, labels or units. Unknown packs fall back to generic
  role labels.

## S-07 behaviour

The dashboard shows "irrigation" from the backend. No swap control exists.
