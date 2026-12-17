---
doc_type: manual
asset_type: induction_motor
title: Bharat Drives BD Series LV Induction Motor - Installation & Maintenance Manual
---

# 1. General

BD series are TEFC squirrel-cage induction motors, 415 V, 50 Hz, insulation class F with class B temperature rise, IP55. Frame sizes 280M (90 kW) and 315L (200 kW), 4-pole, 1480 rpm. Bearings: 315L - DE 6319 C3, NDE 6316 C3; 280M - DE 6317 C3, NDE 6314 C3. Regreasable with polyurea NLGI 2 grease.

# 2. Operating Limits

Bearing temperature: normal 50-70 °C. Alarm at 80 °C. Trip at 95 °C.

Winding temperature (RTD/PT100): alarm 140 °C, trip 155 °C.

Vibration: ISO 10816-3 group 1/2. Alarm at 2.8 mm/s RMS, stop at 4.5 mm/s RMS.

Current: must not exceed nameplate full-load current (200 kW: 335 A; 90 kW: 155 A). Phase current imbalance must stay below 5%; voltage imbalance below 1%.

# 3. Maintenance

## Lubrication
Regrease every 3000 hours: 6319 bearing 45 g, 6316 bearing 33 g. Open the grease drain plug while greasing and run the motor 30 minutes before closing it.

## Insulation resistance
Measure IR with a 1000 V megger every 6 months and after any long shutdown. Minimum acceptable 100 MΩ at 40 °C; polarisation index (PI) should be at least 2.0. Dry the winding if IR is low.

## Cooling
Clean the external fan cowl and cooling fins every month in dusty areas. Blocked fins are the most common cause of high motor temperature.

# 4. Troubleshooting

## Motor overheating
Probable causes: overload, blocked cooling fins or damaged fan, single phasing or voltage imbalance, high ambient temperature, too frequent starts.

Corrective actions:
1. Measure current in all three phases with a clamp meter; compare with nameplate full-load current.
2. Check supply voltage and imbalance at the motor terminal box.
3. Clean cooling fins and fan cowl; check the external fan is intact.
4. Check the driven load for mechanical binding.
5. Check start frequency: maximum 3 cold starts or 2 hot starts per hour.

## High vibration
Probable causes: misalignment with driven machine, soft foot, unbalance, bearing damage, loose fixings, electrical causes (broken rotor bars, eccentric air gap).

Corrective actions:
1. Uncouple and run the motor solo. If vibration disappears, the cause is the driven machine or alignment.
2. Check soft foot: no foot should lift more than 0.05 mm when loosened.
3. Perform laser alignment per SOP-MECH-004; tolerance at 1500 rpm: offset 0.05 mm, angularity 0.05 mm/100 mm.
4. If vibration remains at 2x line frequency (100 Hz) it indicates an electrical problem; check air gap and stator.
5. If sidebands around 1x appear at pole-pass frequency, suspect broken rotor bars; perform current signature analysis (MCSA).

## Motor trips on overload
Probable causes: mechanical overload, low voltage, single phasing, incorrect overload relay setting, bearing seizure.

Corrective actions:
1. Do not reset more than twice. Investigate before restarting.
2. Check overload relay setting equals nameplate current.
3. Rotate the shaft by hand (isolated) to check for bearing seizure.
4. Megger the winding before restarting after a trip.

# 5. Spare Parts
- Bearing set BD-BRG-315 (6319 C3 + 6316 C3)
- Bearing set BD-BRG-280 (6317 C3 + 6314 C3)
- External cooling fan BD-FAN-315
- Terminal box gasket kit BD-TB-GK

# 6. Motor Protection Relay Trip Codes

| Code | Protection | First action |
| MPR-49 | Thermal overload (ANSI 49) | Measure phase currents, check load and cooling; allow motor to cool before restart |
| MPR-46 | Negative sequence / current unbalance (ANSI 46) | Check supply voltage unbalance and loose terminals; suspect single phasing |
| MPR-50N | Earth fault (ANSI 50N) | Do not restart. Megger the winding and cable; minimum 100 MOhm |
