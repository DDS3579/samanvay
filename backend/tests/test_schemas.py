import json
from pathlib import Path

import pytest

from jsonschema import Draft202012Validator

from backend.app.schemas import (
    FarmTelemetry,
    ReservoirTelemetry,
    CommandMessage,
    AcknowledgementMessage,
)


ROOT = Path(__file__).resolve().parents[2]

EXAMPLES = [
    (
        "telemetry_farm.json",
        FarmTelemetry,
        "telemetry_farm.json",
    ),
    (
        "telemetry_reservoir.json",
        ReservoirTelemetry,
        "telemetry_reservoir.json",
    ),
    (
        "cmd_on.json",
        CommandMessage,
        "cmd.json",
    ),
    (
        "ack_started.json",
        AcknowledgementMessage,
        "ack.json",
    ),
]


@pytest.mark.parametrize(
    "example_name,model,schema_name",
    EXAMPLES,
)
def test_contract_example(example_name, model, schema_name):
    example_path = (
        ROOT / "contract" / "examples" / example_name
    )

    schema_path = (
        ROOT / "contract" / "schemas" / schema_name
    )

    payload = json.loads(example_path.read_text())
    schema = json.loads(schema_path.read_text())

    # Validate JSON Schema itself.
    Draft202012Validator.check_schema(schema)

    # Validate the example against JSON Schema.
    Draft202012Validator(schema).validate(payload)

    # Validate the example using Pydantic.
    model.model_validate(payload)


def test_on_command_requires_duration():
    with pytest.raises(ValueError):
        CommandMessage(
            v=1,
            cmd_id="test-001",
            node_id="farm_a",
            actuator="pump",
            command="on",
        )


def test_on_command_rejects_duration_over_limit():
    with pytest.raises(ValueError):
        CommandMessage(
            v=1,
            cmd_id="test-002",
            node_id="farm_a",
            actuator="pump",
            command="on",
            duration_s=120,
        )


def test_rejected_ack_requires_reason():
    with pytest.raises(ValueError):
        AcknowledgementMessage(
            v=1,
            cmd_id="test-003",
            node_id="farm_a",
            state="rejected",
            pump_on=False,
        )