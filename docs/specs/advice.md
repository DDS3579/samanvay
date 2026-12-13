# Advice specification (S-07, spec only)

Status: **Spec only**. No advice endpoint, no advice UI. Target: S-16 to S-18.

## Real vs Unavailable in current backend

- No advice endpoint and no advice WebSocket event.
- No agent identity source, no confidence source, no approval endpoint.
- The dashboard therefore provides no advice list and no approve button.

## Recommendation states

| State | Meaning | UI |
| --- | --- | --- |
| Pending | Waiting for a human decision | Neutral badge + "Pending" text, approve and reject actions only when the approval endpoint exists |
| Approved | A human approved it, backend confirmed | "Approved" + who/when from the backend |
| Rejected | A human rejected it, backend confirmed | "Rejected" + reason if stored |

State comes from the backend only. The UI never sets a state locally and never
shows "Approved" after a local click alone.

## Fields per recommendation

- Agent: agent identifier as stored. No invented agent names.
- Affected consumer: node ID and label.
- Explanation: stored text, not rewritten.
- Supporting evidence: readings with timestamp, unit, provenance and freshness.
- Confidence or qualification: shown only when the backend supplies it. If the
  backend supplies no confidence, the field is absent, not "0%".
- Human approval status: pending/approved/rejected plus the stored approver and
  time when present.

## Safety rule

Advice never becomes a hardware command by itself.

1. Advice arrives with state `pending`.
2. A human approves it. This changes advice state only.
3. A separate command is issued through the pump command endpoint, with its own
   confirmation and its own acknowledgement state machine.

No code path may go from an advice record straight to a pump command.

## Empty and unavailable states

- Advice source missing: "Advice is not available in this backend version." No
  empty-list claim, because an empty list can look like an all-clear.
- Source present, zero recommendations: "No recommendations" with the time of
  the last read.
- Stale recommendation: mark with its age; do not hide it.
- Action unavailable (no approval endpoint): actions disabled with the reason
  "Approval endpoint not available".

## Must not be invented

- Advice text, agents, confidence, evidence, approval status or approver.
