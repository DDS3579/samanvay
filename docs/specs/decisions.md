# Decisions specification (S-07, spec only)

Status: **Spec only**. The decision engine does not exist. Target: S-10 to S-14.

## Real vs Unavailable in current backend

- `GET /api/state` returns `intelligence.decision: {available: false, reason:
  "not_implemented"}`. The flag exists; the content does not.
- No decision endpoint, no decision record shape, no decision WebSocket event.
- No alternatives-considered field, no agent trace, no model name.

Until the engine exists, every decision surface shows one honest waiting state:
"No decision to show yet. Samanvay is waiting for enough real data to make its
first decision."

## Progressive disclosure

The page reveals information in this order. Later layers are collapsed.

1. **Plain-language outcome**
   - What happened, in one or two sentences.
   - Who benefited, who waited, and for how long.
   - No numbers that the backend did not supply.
2. **Decision explanation**
   - The reason exactly as stored. No paraphrase, no added justification.
3. **Evidence and sensor information**
   - Readings used, with timestamp, unit and provenance.
   - Raw versus calibrated is visible. Stale evidence is marked stale.
4. **Urgency calculations**
   - The stored urgency score, its inputs and its formula version.
   - Missing inputs are shown as missing, never as zero.
5. **Allocation details**
   - Quantity, unit, consumer and window, exactly as stored.
   - If the backend reports an allocation without a unit, the unit is shown as
     "unit not supplied".
6. **Technical agent/model trace**
   - Prompt/model identifiers, tool calls, validator results.
   - Engineer View only (see below).

## View rules

- Operator View shows layers 1–5.
- Engineer View shows layers 1–6, including LLM versus template traces and
  validator output.
- Presentation View shows layer 1 only, with the outcome first.

## Must not be invented

- Reasons for a decision.
- Agent reasoning, thoughts or intermediate steps not stored by the backend.
- Alternatives considered, rejected options or trade-off weights.
- Confidence numbers.
- Times, durations or quantities not in the stored record.

## Waiting and unavailable states

- No decision exists: waiting state, no skeleton shape that looks like content.
- Decision exists but the layout for a field is unknown: show the field name and
  "not available in this build", never a placeholder value.
- Backend unreachable: "The decision source is not reachable", with the time of
  the last successful read.
