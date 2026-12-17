# S-16 Test Matrix

All S-16 tests are software tests. No physical sensor or hardware validation is
claimed.

| Area | Test file | Coverage |
|---|---|---|
| 60-day generation | `backend/tests/test_s16_dataset.py` | Every configured farm has at least 60 simulated days; samples reach the full duration |
| Seeds | `backend/tests/test_s16_dataset.py` | Multiple seeds produce distinct runs; identical seed and configuration reproduce identical CSV bytes |
| Scenarios | `backend/tests/test_s16_dataset.py` | Different scenarios produce different initial moisture and weather conditions |
| Virtual time | `backend/tests/test_s16_dataset.py` | Metadata records 60x speed and exact simulated duration; no wall-time wait |
| Filenames and metadata | `backend/tests/test_s16_dataset.py` | All dataset files start with `synthetic_`; metadata has provenance, farms, seeds, duration, parameters, counts, units |
| Data integrity | `backend/tests/test_s16_dataset.py` | Schema fields, valid farm IDs, timestamps, raw versus calibrated separation, quality vocabulary, provenance |
| Missing/invalid sensing | `backend/tests/test_s16_dataset.py` | Collector preserves missing, out-of-range, sensor-error and valid calibrated records |
| Isolation | `backend/tests/test_s16_dataset.py` | No database files; reserved farms rejected; default scenario active farms and duration unchanged |
| Irrigation patterns | `backend/tests/test_s16_dataset.py` | `none` produces zero volume; `daily` produces positive volume |
| CLI validation | `backend/tests/test_s16_dataset.py` | Unknown scenario gives a clear error and exit code 2 |
| Drying filters | `backend/tests/test_s16_validation.py` | Valid dry continuous rows become periods; invalid, missing, uncalibrated, irrigated, rainy, faulted and low rows are excluded; gaps break periods; provenance mixing rejected |
| Real evidence | `backend/tests/test_s16_validation.py` | Missing H-11 files produce explicit `BLOCKED` and no fabricated real dataset |
| Comparison | `backend/tests/test_s16_validation.py` | Real and synthetic datasets load, filter and compare with fixture real data |
| Charts | `backend/tests/test_s16_validation.py` | Synthetic multi-seed chart, generation summary chart and real-vs-simulated fixture chart are generated reproducibly |
| Training provenance | `backend/tests/test_forecast_provenance.py` | No manifest is not trained; synthetic manifest requires simulated badge; real file on disk does not remove badge; mixed and real-only labels; API endpoint |
| Dashboard | `dashboard/src/components/analytics/forecast-provenance-badge.test.tsx` | Simulated badge, mixed label, untrained notice, real-file warning, error state |
| Dashboard i18n | `dashboard/src/i18n/i18n.test.ts` | English and Nepali key coverage |

## Commands executed

```bash
.venv/Scripts/python.exe -m pytest -q backend
.venv/Scripts/python.exe -m ruff check backend sim
cd dashboard && npx tsc --noEmit
cd dashboard && npm test -- --run
cd dashboard && npm run lint
cd dashboard && npm run build
git diff --check
```

## Known test limits

- H-11 real drying curves are absent, so the live comparison is `BLOCKED`. A
  temporary fixture validates the comparison and chart path only.
- Fixture data is never written into the repository as real evidence.
- Short sensor-fault windows may fall between coarse virtual samples. Faulted
  rows that are captured carry `simulated_faults` and are excluded from drying
  validation and training metadata.
