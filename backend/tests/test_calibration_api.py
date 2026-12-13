"""Calibration and measurement-quality REST API tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.tests.conftest import encode, farm_telemetry, topic


class FakeBridge:
    def start(self):
        self.connected = True

    def stop(self):
        self.connected = False


def make_client(settings, db) -> TestClient:
    app = create_app(settings=settings, database=db, bridge_factory=lambda s, i: FakeBridge())
    return TestClient(app)


SOIL_BODY = {
    "node_id": "farm_a",
    "sensor": "soil_moisture",
    "dry_reference_raw": 3200,
    "wet_reference_raw": 1300,
}

LEVEL_BODY = {
    "node_id": "reservoir",
    "sensor": "reservoir_level",
    "empty_distance_cm": 38.0,
    "full_distance_cm": 22.0,
}


def send(client: TestClient, node_id: str, kind: str, payload) -> None:
    client.app.state.ingest.handle_message(topic(node_id, kind), encode(payload))


# =====================================
# CREATE AND LIST
# =====================================


def test_empty_calibration_list(settings, db):
    with make_client(settings, db) as client:
        response = client.get("/api/calibrations")
    assert response.status_code == 200
    assert response.json() == {"count": 0, "calibrations": []}


def test_create_calibration_is_persisted(settings, db):
    with make_client(settings, db) as client:
        response = client.post("/api/calibrations", json={**SOIL_BODY, "activate": True})
        assert response.status_code == 201
        body = response.json()
        assert body["id"] == "cal-farm_a-soil_moisture-v1"
        assert body["version"] == 1
        assert body["is_active"] is True
        assert body["parameters"] == {
            "dry_reference_raw": 3200.0,
            "wet_reference_raw": 1300.0,
        }
        assert isinstance(body["created_at"], int)

        listing = client.get("/api/calibrations").json()
        assert listing["count"] == 1
        assert listing["calibrations"][0]["id"] == body["id"]

    # A second app on the same database sees the stored revision.
    with make_client(settings, db) as client:
        assert client.get("/api/calibrations").json()["count"] == 1


def test_create_is_inactive_by_default(settings, db):
    with make_client(settings, db) as client:
        body = client.post("/api/calibrations", json=SOIL_BODY).json()
        assert body["is_active"] is False
        assert client.get("/api/calibrations/farm_a/soil_moisture").status_code == 404


def test_list_can_filter_by_node_and_sensor(settings, db):
    with make_client(settings, db) as client:
        client.post("/api/calibrations", json=SOIL_BODY)
        client.post("/api/calibrations", json=LEVEL_BODY)
        by_node = client.get("/api/calibrations", params={"node_id": "reservoir"}).json()
        by_sensor = client.get(
            "/api/calibrations", params={"sensor": "soil_moisture"}
        ).json()

    assert [item["node_id"] for item in by_node["calibrations"]] == ["reservoir"]
    assert [item["sensor"] for item in by_sensor["calibrations"]] == ["soil_moisture"]


def test_node_listing_returns_revision_history(settings, db):
    with make_client(settings, db) as client:
        client.post("/api/calibrations", json=SOIL_BODY)
        client.post(
            "/api/calibrations",
            json={
                "node_id": "farm_a",
                "sensor": "soil_moisture",
                "dry_reference_raw": 3100,
                "wet_reference_raw": 1200,
            },
        )
        listing = client.get("/api/calibrations/farm_a").json()
        active_only = client.get(
            "/api/calibrations/farm_a", params={"active_only": True}
        ).json()

    assert [item["version"] for item in listing["calibrations"]] == [2, 1]
    assert active_only["count"] == 0


def test_sensor_listing_documents_parameters(settings, db):
    with make_client(settings, db) as client:
        body = client.get("/api/calibrations/sensors").json()
    sensors = {item["sensor"]: item for item in body["sensors"]}
    assert sensors["soil_moisture"]["parameters"] == [
        "dry_reference_raw",
        "wet_reference_raw",
    ]
    assert sensors["reservoir_level"]["raw_unit"] == "cm"


# =====================================
# ERRORS
# =====================================


def test_unknown_node_is_404(settings, db):
    with make_client(settings, db) as client:
        response = client.post(
            "/api/calibrations", json={**SOIL_BODY, "node_id": "farm_z"}
        )
    assert response.status_code == 404
    assert response.json()["code"] == "UNKNOWN_NODE"


def test_unsupported_sensor_is_400(settings, db):
    with make_client(settings, db) as client:
        response = client.post(
            "/api/calibrations", json={**SOIL_BODY, "sensor": "pressure"}
        )
    assert response.status_code == 400
    assert response.json()["code"] == "UNSUPPORTED_SENSOR"


def test_sensor_for_the_wrong_node_type_is_400(settings, db):
    with make_client(settings, db) as client:
        response = client.post(
            "/api/calibrations", json={**SOIL_BODY, "node_id": "reservoir"}
        )
    assert response.status_code == 400
    assert response.json()["code"] == "UNSUPPORTED_SENSOR"


def test_missing_required_field_is_422(settings, db):
    with make_client(settings, db) as client:
        response = client.post(
            "/api/calibrations",
            json={"node_id": "farm_a", "sensor": "soil_moisture", "dry_reference_raw": 3200},
        )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "CALIBRATION_INVALID"
    assert "wet_reference_raw" in body["error"]


def test_identical_references_are_422(settings, db):
    with make_client(settings, db) as client:
        response = client.post(
            "/api/calibrations",
            json={
                "node_id": "farm_a",
                "sensor": "soil_moisture",
                "dry_reference_raw": 2000,
                "wet_reference_raw": 2000,
            },
        )
    assert response.status_code == 422
    assert "identical" in response.json()["error"].lower() or (
        response.json()["code"] == "CALIBRATION_INVALID"
    )


def test_reversed_reservoir_references_are_422(settings, db):
    with make_client(settings, db) as client:
        response = client.post(
            "/api/calibrations",
            json={
                "node_id": "reservoir",
                "sensor": "reservoir_level",
                "empty_distance_cm": 22.0,
                "full_distance_cm": 38.0,
            },
        )
    assert response.status_code == 422
    assert response.json()["code"] == "CALIBRATION_INVALID"


def test_value_outside_the_adc_range_is_422(settings, db):
    with make_client(settings, db) as client:
        response = client.post(
            "/api/calibrations",
            json={
                "node_id": "farm_a",
                "sensor": "soil_moisture",
                "dry_reference_raw": 5000,
                "wet_reference_raw": 1300,
            },
        )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_failed_validation_stores_nothing(settings, db):
    with make_client(settings, db) as client:
        client.post(
            "/api/calibrations",
            json={
                "node_id": "farm_a",
                "sensor": "soil_moisture",
                "dry_reference_raw": 5000,
                "wet_reference_raw": 1300,
            },
        )
        assert client.get("/api/calibrations").json()["count"] == 0


def test_activate_unknown_calibration_is_404(settings, db):
    with make_client(settings, db) as client:
        response = client.post("/api/calibrations/cal-missing-v9/activate")
    assert response.status_code == 404
    assert response.json()["code"] == "UNKNOWN_CALIBRATION"


def test_unknown_node_filter_is_404(settings, db):
    with make_client(settings, db) as client:
        assert client.get("/api/calibrations/farm_z").status_code == 404
        assert (
            client.get("/api/measurements/quality", params={"node_id": "farm_z"}).status_code
            == 404
        )


# =====================================
# ACTIVATION
# =====================================


def test_activate_revision_moves_the_active_flag(settings, db):
    with make_client(settings, db) as client:
        first = client.post("/api/calibrations", json={**SOIL_BODY, "activate": True}).json()
        second = client.post(
            "/api/calibrations",
            json={
                "node_id": "farm_a",
                "sensor": "soil_moisture",
                "dry_reference_raw": 3100,
                "wet_reference_raw": 1200,
            },
        ).json()
        assert client.get("/api/calibrations/farm_a/soil_moisture").json()["id"] == first["id"]

        activated = client.post(f"/api/calibrations/{second['id']}/activate")
        assert activated.status_code == 200
        assert activated.json()["version"] == 2

        active = client.get("/api/calibrations/farm_a/soil_moisture").json()
        assert active["id"] == second["id"]

        revisions = client.get("/api/calibrations/farm_a").json()["calibrations"]
        history = {item["id"]: item for item in revisions}
        assert history[first["id"]]["is_active"] is False


# =====================================
# MEASUREMENT QUALITY AND COMPATIBILITY
# =====================================


def test_quality_endpoint_reports_uncalibrated_raw(settings, db):
    with make_client(settings, db) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        body = client.get("/api/measurements/quality").json()

    measurements = {
        (item["node_id"], item["metric"]): item for item in body["measurements"]
    }
    soil = measurements[("farm_a", "soil_raw")]
    assert soil["quality"] == "uncalibrated"
    assert soil["quality_reason"] == "no_active_calibration"
    assert soil["raw"] == 2310
    assert soil["value"] == 2310
    assert soil["raw_unit"] == "adc"
    assert soil["calibrated"] is False
    assert body["freshness_threshold_s"] == 60.0


def test_quality_endpoint_reports_calibrated_estimate(settings, db):
    with make_client(settings, db) as client:
        client.post("/api/calibrations", json={**SOIL_BODY, "activate": True})
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        body = client.get(
            "/api/measurements/quality", params={"node_id": "farm_a"}
        ).json()

    soil = next(item for item in body["measurements"] if item["metric"] == "soil_raw")
    assert soil["quality"] == "valid"
    assert soil["calibrated"] is True
    assert soil["value"] == 46.84
    assert soil["unit"] == "%"
    assert soil["raw"] == 2310
    assert soil["calibration_id"] == "cal-farm_a-soil_moisture-v1"
    assert soil["calibration_version"] == 1


def test_quality_endpoint_filters_by_status(settings, db):
    with make_client(settings, db) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        only_uncalibrated = client.get(
            "/api/measurements/quality", params={"quality": "uncalibrated"}
        ).json()
        only_missing = client.get(
            "/api/measurements/quality", params={"quality": "missing"}
        ).json()

    assert {item["metric"] for item in only_uncalibrated["measurements"]} == {"soil_raw"}
    assert only_missing["count"] == 0


def test_state_exposes_calibrated_readings_with_provenance(settings, db):
    with make_client(settings, db) as client:
        client.post("/api/calibrations", json={**SOIL_BODY, "activate": True})
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        body = client.get("/api/state").json()

    farm_a = next(farm for farm in body["farms"] if farm["node_id"] == "farm_a")
    soil = next(item for item in farm_a["metrics"] if item["metric"] == "soil_raw")

    # Existing fields keep their meaning and names.
    assert soil["metric"] == "soil_raw"
    assert soil["raw"] == 2310
    assert soil["value"] == 46.84
    assert soil["unit"] == "%"
    assert soil["calibrated"] is True
    assert soil["raw_unit"] == "adc"
    assert soil["calibrated_value"] == 46.84
    assert soil["calibrated_unit"] == "%"
    assert soil["calibration_id"] == "cal-farm_a-soil_moisture-v1"
    assert soil["calibration_version"] == 1

    temperature = next(
        item for item in farm_a["metrics"] if item["metric"] == "soil_temp_c"
    )
    assert temperature["calibrated"] is False
    assert temperature["value"] == 24.1
    assert temperature["unit"] == "C"


def test_readings_keep_their_own_calibration_provenance(settings, db):
    with make_client(settings, db) as client:
        send(client, "farm_a", "telemetry", farm_telemetry(seq=0))
        client.post("/api/calibrations", json={**SOIL_BODY, "activate": True})
        send(client, "farm_a", "telemetry", farm_telemetry(seq=1))
        rows = [
            row
            for row in client.get(
                "/api/readings", params={"node_id": "farm_a", "metric": "soil_raw"}
            ).json()
        ]

    assert len(rows) == 2
    assert rows[0]["ts"] <= rows[1]["ts"]
    assert rows[0]["calibrated"] is False
    assert rows[0]["calibration_id"] is None
    assert rows[0]["quality"] == "uncalibrated"
    assert rows[0]["value"] == 2310
    assert rows[1]["calibrated"] is True
    assert rows[1]["calibration_version"] == 1
    assert rows[1]["value"] == 46.84
