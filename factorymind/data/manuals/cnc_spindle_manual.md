---
doc_type: manual
asset_type: cnc_spindle
title: Precitech PT-VMC 850 - Spindle Maintenance Guide
---

# 1. Spindle Data

12000 rpm BT40 belt-driven spindle with angular-contact ceramic hybrid bearings (front: 7014 pair, rear: 7012 pair), grease lubricated for life. Spindle chiller keeps housing temperature within 2 °C of machine bed temperature.

# 2. Limits

Spindle housing temperature: normal 26-35 °C. Warning 45 °C. Stop machining at 55 °C.

Vibration on spindle nose housing: good below 1.0 mm/s RMS; warning at 1.8 mm/s; stop at 2.8 mm/s.

Tool clamping (drawbar) force: 12 kN ± 1 kN, check monthly with a drawbar force gauge.

# 3. Routine Checks

## Daily
1. Check spindle chiller coolant level and that the chiller runs.
2. Clean the spindle taper and wipe tool holders; chips on the taper cause run-out.
3. Check air pressure for spindle air purge: minimum 5.5 bar.

## Monthly
1. Measure spindle run-out with a test bar: maximum 3 µm at the nose, 8 µm at 300 mm.
2. Measure drawbar clamping force.
3. Check belt tension (poly-V belt PT-PV-8PK).

# 4. Troubleshooting

## Spindle running hot
Probable causes: chiller fault or low coolant, running at maximum speed for long periods without warm-up, bearing preload loss or damage, excessive belt tension.

Corrective actions:
1. Check the chiller alarm and coolant level; clean the chiller condenser filter.
2. Always run the spindle warm-up program (O9001) after a shutdown longer than 4 hours.
3. Check belt tension against the specification.
4. If temperature remains high with rising vibration and noise, the spindle bearings are damaged - spindle cartridge must be replaced or sent for rebuild. Do not attempt bearing replacement on the shop floor.

## Spindle vibration / chatter / poor surface finish
Probable causes: tool holder imbalance, chips on the taper, worn pull stud or low drawbar force, bearing damage, worn belt.

Corrective actions:
1. Clean the taper and try a balanced (G2.5) tool holder.
2. Measure drawbar force; replace disc spring pack PT-DS-40 if below 11 kN.
3. Check run-out with test bar.
4. Inspect and replace the drive belt PT-PV-8PK if cracked or glazed.

# 5. Spare Parts
- Spindle cartridge exchange unit PT-SP-12K
- Drawbar disc spring pack PT-DS-40
- Drive belt PT-PV-8PK
- Pull stud PS-BT40-45

# 6. Spindle Alarm Codes

| Code | Meaning | First action |
| SP-2001 | Spindle overheat - housing above 55 °C | Stop machining; check chiller and coolant level; run warm-up O9001 |
| SP-2003 | Spindle vibration high | Clean taper, use balanced tool holder, check run-out |
| SP-2010 | Tool clamp not confirmed | Measure drawbar force; replace disc spring pack PT-DS-40 if below 11 kN |
| SP-2020 | Spindle chiller alarm | Check chiller coolant level and condenser filter |
