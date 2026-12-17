# Validation on public benchmark datasets

Generated 2026-12-17 19:35 by `python -m scripts.validate_public_datasets` (raw numbers: `data/public/results.json`).

## Bearing fault diagnosis - CWRU Bearing Data Center

CWRU 12k drive-end, SKF 6205, loads 0-3 hp; 40 recordings cut into 395 one-second segments. Classes: normal, inner race, outer race, ball.

| Method / test condition | Accuracy | Macro F1 | Fault detection (top class) | False alarms (top class) | Segments |
|---|---|---|---|---|---|
| Rule-based envelope analysis (exact 6205 BPFO/BPFI/BSF), all data | 57.7% | 0.510 | 63.3% | 0.0% | 395 |
| Random forest - trained loads 0-2 hp, tested on unseen load 3 hp | 90.0% | 0.899 | 100.0% | 20.0% | 100 |
| Random forest - trained 0.007/0.014 in faults, tested on unseen 0.021 in | 65.4% | 0.597 | 100.0% | 50.0% | 130 |

At the app's alarm threshold (P(fault) >= 0.7): unseen load - detection 98.9%, false alarms 0.0%; unseen severity - detection 100.0%, false alarms 0.0%. Only 10 healthy segments are in each test split, so false-alarm rates are coarse.

All classifier features are scale-free (kurtosis, crest factor, envelope peaks normalised by the envelope floor at bearing defect orders), so the model does not depend on sensor sensitivity or units. An absolute vibration-level feature scored about 6 points higher on CWRU but was rejected: on CWRU it mostly separates the healthy recordings by level, which does not carry over to other sensors and machines.

Top features: BPFI_1x (0.191), BPFO_1x (0.087), BPFO_2x (0.084), band_kurtosis (0.061), BPFO_3x (0.057), BSF2_1x (0.055)

Confusion matrix (cross-load test), rows = true, columns = predicted ['normal', 'inner_race', 'outer_race', 'ball']:

```
[8, 0, 0, 2]
[0, 30, 0, 0]
[0, 0, 24, 6]
[0, 0, 2, 28]
```

Caveat: CWRU faults are seeded (EDM) on a laboratory rig; field faults develop gradually and plant noise is higher. Re-validate on recordings from your plant before relying on the classifier for decisions.

## Remaining useful life - NASA C-MAPSS FD001

NASA C-MAPSS FD001 (100 train / 100 test engines); protocol: piece-wise linear RUL capped at 125; last cycle of each test engine.

| Metric | FactoryMind GBR | Predict-the-mean baseline |
|---|---|---|
| RMSE (cycles) | 11.94 | 41.94 |
| RMSE without the engine-age feature (ablation) | 13.33 | - |
| MAE (cycles) | 8.61 | - |
| PHM08 score (lower is better) | 217.5 | - |
| Engines predicted within ±20 cycles | 92% | - |

Compare with published results only under the same protocol (RUL cap 125, last cycle of each test engine).
