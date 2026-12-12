# Samanvay Node Registry

Contract: v1.0

Maximum Consumer Capacity: 4
Initially Active Farms: 2

## Farm Nodes

| Node ID | Status | Type | Interval | Actuator |
|---|---|---|---|---|
| farm_a | active | farm | 10 seconds | pump_a |
| farm_b | active | farm | 10 seconds | pump_b |
| farm_c | reserved | farm | 10 seconds | pump_c |
| farm_d | reserved | farm | 10 seconds | pump_d |

## Reservoir

| Node ID | Status | Type | Interval | Actuator |
|---|---|---|---|---|
| reservoir | active | reservoir | 5 seconds | none |

## Registry Rules

1. Each node has a unique node_id.
2. Reserved nodes must not be treated as online.
3. Only active nodes participate in live allocation.
4. The backend supports all four farm identities.
5. Farm telemetry uses the same schema for all farms.
6. Reserved nodes can be activated through configuration.
7. A node is not active merely because its dashboard capacity slot exists.
