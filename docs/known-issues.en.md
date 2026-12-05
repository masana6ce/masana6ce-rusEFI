# Known issues

[日本語](known-issues.md) | English

As of 2026-12-05. See the [pinout reference](pinout-NA6CE.en.md) for the current wiring baseline. This document identifies outstanding checks; it does not instruct wiring modifications.

## 1. Electrical systems and safety (priority)

| Item | Status | Outstanding checks |
|---|---|---|
| Power and GND | Unverified | Supply from 1B to A7/A8, voltage drop, wiring current capacity and heating; whether proposed additional GND bridging was installed and the resulting current paths |
| Fuel pump | Verified (basic operation) | Removal of old AFM jumper, final continuity of FEN/F/P path, control conditions including pump shutdown when the engine stops |
| Electric fan | Unverified | Actual operation of 1R→B8, coordination with A/C, load and temperature conditions |
| Purge solenoid | Unverified | Whether 2X→former B17 has been disconnected; future control strategy |
| A/C | Verified (basic operation) | Request and relay operation confirmed November 23; test across temperatures and loads and document schematic |

## 2. Sensors and engine control

| Item | Status | Outstanding work |
|---|---|---|
| MAP | Implemented | Actual Toyota sensor part number unknown; verify preset calibration against actual pressure |
| TPS | Verified (basic operation) | Document closed- and wide-open-throttle calibration and stability; 1N closed-throttle switch not connected |
| IAT | Implemented | 2P→D15 is the wiring baseline; document individual continuity and temperature characteristics |
| Sensor GND | Unverified (individual paths) | Additional checks if individual MAP/TPS paths to 2C/2D need to be identified |
| ISCV | Implemented | Relationship between PWM frequency, valve opening and engine speed; idle dips and stability under loads such as partial clutch engagement |
| Startup and warm-up | Implemented | Optimize cranking, post-start RPM, cold-start and warm-up enrichment |
| Fuel and ignition | Implemented | VE, ignition and target AFR tuning and log validation; cause of apparent high-RPM misfire remains undetermined |

## 3. Software and configuration management

- rusEFI Tuner: concern about unintended configuration changes when importing a complete MSQ. Defer full application until safety is verified with the version in use. Upstream fix status has not been independently verified for this document.
- Quicktuner v0.8.8: VE, ignition and AFR changes and Burn were verified in the vehicle. Full MSQ restoration and persistence after power cycling remain unverified.
- Keep ECU configuration readbacks, firmware identification, logs and backups together. Do not publish MSQ files or calibration values that have not been obtained.
- Treat road and track evaluations as verified only after documenting conditions, configuration versions and results.

## 4. Future extensions (Planned)

- Onboard wideband O2 control with Bosch LSU 4.9
- Sequential injection and individual ignition
- Knock, oil temperature and oil pressure sensors
- CAN-based auxiliary gauges and GPS lap timer

## 5. Technical documentation

Add schematics, bills of materials, individual sensor calibration values, harness fabrication documentation, configuration files and validation logs as actual data becomes available. The AFM-side seven-pin connector layout, orientation and unused pins cannot be established from the 48-pin reference alone and require separate verification before inclusion in public technical documentation.

See the [README](../README.en.md) for validation status definitions.
