---
doc_type: manual
asset_type: air_compressor
title: Pneumaxx PX-75 Oil-Injected Rotary Screw Compressor - Service Manual
---

# 1. Overview

The PX-75 is a 75 kW oil-injected rotary screw air compressor delivering 12.8 m³/min at 7.5 bar(g). Air-cooled oil cooler and aftercooler. Controller: PX-Logic with alarms for discharge temperature, pressure and motor overload.

# 2. Operating Limits

Element discharge temperature: normal 75-90 °C. Warning at 95 °C. Shutdown at 110 °C.

Working pressure: loading 6.8 bar, unloading 7.5 bar. Maximum 8.0 bar.

Vibration at motor and element bearings: alarm 4.5 mm/s RMS, shutdown 7.1 mm/s RMS.

# 3. Service Intervals

## Every 2000 hours
1. Replace air filter element PX-AF-75.
2. Replace oil filter PX-OF-75.
3. Clean the oil cooler and aftercooler fins with compressed air (blow from fan side outwards).

## Every 4000 hours
1. Replace oil separator element PX-OS-75.
2. Change compressor oil: 34 litres of PX-Synth 46.
3. Check thermostatic valve operation (opens at 71 °C).

## Every 24000 hours
1. Element and motor bearing overhaul by authorised service.

# 4. Troubleshooting

## High discharge temperature
Probable causes: fouled or blocked oil cooler, low oil level, faulty thermostatic valve, clogged oil filter, high ambient temperature or poor compressor-room ventilation, cooling fan failure.

Corrective actions:
1. Check oil level in the sight glass with the compressor stopped and depressurised; top up with PX-Synth 46 only.
2. Inspect the oil cooler for dust and oil mist build-up; clean with compressed air or degreaser. A fouled cooler typically raises discharge temperature by 10-20 °C over several weeks.
3. Check the cooling fan rotates freely and the fan motor current is normal.
4. Check compressor room temperature: maximum ambient 46 °C. Ensure hot air ducting is not recirculating.
5. Replace the oil filter PX-OF-75 if differential pressure is above 1.0 bar.
6. Test the thermostatic valve; replace kit PX-TV-71 if it does not open.

## Motor current high
Probable causes: high discharge temperature (oil viscosity), separator element blocked (high differential pressure), working pressure set too high, bearing wear.

Corrective actions:
1. Check separator differential pressure; replace PX-OS-75 if above 1.0 bar.
2. Verify the unload pressure setting is 7.5 bar.
3. Resolve any high-temperature condition first.

## Low delivery pressure
Probable causes: air demand above capacity, leaks in the distribution network, air filter blocked, inlet valve not fully opening.

Corrective actions:
1. Perform a leak survey with an ultrasonic detector; leaks commonly waste 20-30% of capacity.
2. Replace air filter PX-AF-75.
3. Inspect the inlet valve and its solenoid.

# 5. Spare Parts
- Air filter PX-AF-75, Oil filter PX-OF-75, Separator PX-OS-75
- Thermostatic valve kit PX-TV-71
- PX-Synth 46 compressor oil (20 L can)

# 6. PX-Logic Alarm and Shutdown Codes

| Code | Meaning | First action |
| A-102 | Element discharge temperature high (warning at 95 °C) | Check oil level, clean oil cooler, check room ventilation |
| S-103 | Element discharge temperature shutdown (110 °C) | Do not restart until cause found; check oil level and cooler |
| A-110 | Separator differential pressure above 1.0 bar | Replace separator element PX-OS-75 |
| A-115 | Oil filter differential pressure above 1.0 bar | Replace oil filter PX-OF-75 |
| S-120 | Main motor overload shutdown | Check separator dP, working pressure setting and motor current |
| A-130 | Cooling fan motor overload | Check fan for obstruction and fan motor bearings |
