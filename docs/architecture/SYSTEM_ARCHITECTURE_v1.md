# SAMANVAY - SYSTEM ARCHITECTURE V1

Status: APPROVED DESIGN BASELINE
Date: 12 December 2026

## 1. System Overview

Samanvay is a domain-agnostic resource coordination engine initially implemented for shared-water irrigation management.

## 2. Deployment Configuration

- Maximum farm capacity: 4
- Initial active farms: 2
- Active farm IDs: `farm_a`, `farm_b`
- Reserved farm IDs: `farm_c`, `farm_d`
- Reservoir ID: `reservoir`

## 3. Physical Layer

Farm nodes use ESP32 boards, soil moisture and temperature sensors, an air temperature/humidity sensor, and a relay-controlled pump. The reservoir node uses an ESP32 with ultrasonic level, light and rain sensors.

## 4. Communication Layer

The broker is Eclipse Mosquitto 2.1.4 using MQTT 3.1.1. Physical and simulated nodes use contract v1.0.

## 5. Backend

FastAPI runs on Python 3.15.1 and SQLite stores local state. Responsibilities include MQTT bridging, ingestion, calibration, cleaning, world state, forecasting, allocation, safety validation, actuation, REST and WebSocket events.

## 6. Intelligence Layer

Forecasting, urgency, allocation and drought policy remain deterministic. The irrigation, climate, crop and soil agents provide structured advice; LangGraph orchestrates them and an LLM explainer remains grounded and unable to control hardware.

## 7. Frontend

Next.js, TypeScript, Tailwind CSS, Zustand and Recharts form the dashboard. It represents four farm slots, showing Farm C and Farm D as not deployed until activated.

## 8. Domain Independence

The engine operates on generic Resource, Consumer, Actuator and Policy concepts. Irrigation-specific definitions belong in scenario packs.

## 9. Operational Principles

- Local-first execution
- Human override
- Hardware failsafes
- Timed commands
- No unsafe actuation
- Explicit simulation labels
- Auditable decisions
