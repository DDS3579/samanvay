# S-17 Model Results (Forecaster v1)

This report contains actual metrics from `python -m backend.app.forecast.synthetic_eval` on the S-16 synthetic datasets.
These results are synthetic validation only. They are not real-world forecasting accuracy.

## Provenance and splits

- Training seed: `101`
- Held-out test seed: `202`
- No simulation run appears in both training and test sets.
- Chronological 80/20 validation split with a 60-minute purge gap.
- Persistence baseline: prediction = current calibrated moisture.

## Aggregate held-out comparison

| Horizon | Model MAE | Model R² | Persistence MAE | Persistence R² | Samples | Beats persistence |
|---|---|---|---|---|---|---|
| 30 min | 0.7268 | 0.9365 | 0.9283 | 0.8971 | 14011 | True |
| 60 min | 0.7202 | 0.9244 | 0.9504 | 0.8688 | 13879 | True |

## Per-farm held-out results

| Scenario | Farm | Horizon | Selected model | MAE | R² | Samples | Persistence MAE | Persistence R² | Beats persistence |
|---|---|---|---|---|---|---|---|---|---|
| drought | farm_a | 30 min | ridge | 0.6901 | 0.4087 | 2879 | 0.9332 | -0.0804 | True |
| drought | farm_a | 60 min | ridge | 0.6874 | 0.3913 | 2878 | 0.9310 | -0.1238 | True |
| drought | farm_b | 30 min | ridge | 0.6740 | 0.6017 | 2879 | 0.9068 | 0.2768 | True |
| drought | farm_b | 60 min | ridge | 0.6691 | 0.5863 | 2878 | 0.9143 | 0.2346 | True |
| heatwave | farm_a | 30 min | ridge | 0.7476 | 0.9610 | 2753 | 0.9529 | 0.9367 | True |
| heatwave | farm_a | 60 min | ridge | 0.7337 | 0.9529 | 2710 | 0.9874 | 0.9134 | True |
| heatwave | farm_b | 30 min | ridge | 0.7238 | 0.9692 | 2753 | 0.9302 | 0.9495 | True |
| heatwave | farm_b | 60 min | ridge | 0.7141 | 0.9630 | 2710 | 0.9724 | 0.9311 | True |
| normal_week | farm_a | 30 min | none | n/a | n/a | 0 | 0.9424 | 0.9777 | None |
| normal_week | farm_a | 60 min | none | n/a | n/a | 0 | 0.9607 | 0.9765 | None |
| normal_week | farm_b | 30 min | none | n/a | n/a | 0 | 0.8074 | 0.9708 | None |
| normal_week | farm_b | 60 min | none | n/a | n/a | 0 | 0.8470 | 0.9680 | None |
| rain_forecast | farm_a | 30 min | none | n/a | n/a | 0 | 0.9593 | 0.8972 | None |
| rain_forecast | farm_a | 60 min | none | n/a | n/a | 0 | 1.0267 | 0.8754 | None |
| rain_forecast | farm_b | 30 min | none | n/a | n/a | 0 | 0.9174 | 0.8464 | None |
| rain_forecast | farm_b | 60 min | none | n/a | n/a | 0 | 0.9539 | 0.8254 | None |
| sensor_failure | farm_a | 30 min | none | n/a | n/a | 0 | 0.9579 | 0.6251 | None |
| sensor_failure | farm_a | 60 min | none | n/a | n/a | 0 | 0.9520 | 0.7684 | None |
| sensor_failure | farm_b | 30 min | ridge | 0.8030 | 0.8954 | 2747 | 0.9189 | 0.8632 | True |
| sensor_failure | farm_b | 60 min | ridge | 0.8022 | 0.8830 | 2703 | 0.9502 | 0.8385 | True |

## Time-to-critical evaluation

| Scenario | Farm | Critical | Ground-truth cases | Predicted cases | TTC MAE (h) | Unavailable | Beyond horizon |
|---|---|---|---|---|---|---|---|
| drought | farm_a | 25.0 | 1 | 0 | n/a | 1 | 0 |
| drought | farm_b | 25.0 | 2 | 1 | 1.083 | 1 | 0 |
| heatwave | farm_a | 25.0 | 12 | 5 | 13.067 | 7 | 0 |
| heatwave | farm_b | 25.0 | 8 | 5 | 17.033 | 3 | 0 |
| normal_week | farm_a | 25.0 | 23 | 8 | 1.302 | 15 | 0 |
| normal_week | farm_b | 25.0 | 28 | 13 | 3.179 | 15 | 0 |
| rain_forecast | farm_a | 25.0 | 26 | 9 | 0.944 | 17 | 0 |
| rain_forecast | farm_b | 25.0 | 6 | 3 | 2.194 | 3 | 0 |
| sensor_failure | farm_a | 25.0 | 2 | 0 | n/a | 2 | 0 |
| sensor_failure | farm_b | 25.0 | 5 | 1 | 0.333 | 4 | 0 |

## Selection notes

- `normal_week`, `rain_forecast` and `sensor_failure` farm_a are shown as `none` because Ridge did not beat persistence on seed-101 validation; the model was kept unselected instead of forcing a prediction.
- No simulation run appears in both training and validation/test sets: training uses seed 101 and held-out testing uses seed 202.
- The 30-minute and 60-minute aggregate rows include only selected-model rows, with persistence recomputed on the same held-out rows.

## Environment blocker

- The host Application Control policy blocks scikit-learn compiled DLLs (`_random`, `_argkmin`). `HistGradientBoostingRegressor` is therefore reported as `GRADIENT_BOOSTING_UNAVAILABLE` and the ladder falls back to validated Ridge. The boosting implementation and selection rule exist but are not exercised on this host.

## Limits

- All evaluation rows come from the S-13 simulator via the S-16 synthetic datasets.
- Synthetic validation is not real-world forecasting accuracy.
- No real H-11 observations were available for a separate real-data evaluation.
- TTC rows with no predicted cases are explicitly unavailable (missing drying fit or no stable trajectory), not zero.

