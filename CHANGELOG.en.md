# Changelog

[日本語](CHANGELOG.md) | English

Fabrication, implementation and validation history of Masa's NA6CE × uaEFI PRO F7. Dates reflect recorded work or reports and do not guarantee exact installation times or validation under all conditions.

## 2026-12-05

- Updated the README to reflect in-vehicle operation and tuning.
- Added this changelog and [known issues](docs/known-issues.en.md).
- The November 28 [pinout reference](docs/pinout-NA6CE.en.md) remains unchanged in technical content.

## 2026-12-04

- Compared the 48-pin and uaEFI terminal tables in the Bonsai ECU article on tracing Freedom wiring with the pinout reference. No discrepancies in MAP, TPS, ISCV or IAT pin numbers.
- Individual sensor ground paths and the AFM-side seven-pin connector layout were not established by this comparison.

## 2026-11-28

- Established the current pinout baseline: 2K→D3, 2M disconnected, 2O→D9 and 2Q→D16 confirmed.
- Decided to exclude purge control (formerly B17) because it is unverified. Physical disconnection has not been confirmed.

## 2026-11-27

- Confirmed fuel pump relay operation and priming under uaEFI control (B16 LS4).
- Removal of the old AFM jumper and final continuity checks of the FEN/F/P path remain outstanding.

## 2026-11-23

- Verified A/C request input and relay control; corrected an improperly connected ECU connector.
- Tested VE, ignition timing and target AFR map changes and Burn in the vehicle using Quicktuner for rusEFI v0.8.8. Full MSQ restoration and persistence after power cycling remain unverified.

## 2026-11-15

- Basic ISCV tuning. Idle speed dips and stability under changing loads remain ongoing issues.

## 2026-11-14

- Fabricated an additional A/C request input circuit.

## 2026-11-10

- Recorded development of Quicktuner for rusEFI.

## 2026-11-09

- Recorded engine startup using the Toyota 89420-02010 preset for initial MAP sensor configuration. Actual sensor part number and calibration match remain unconfirmed.
- This is the date of a startup confirmation record; the exact first-start date requires separate confirmation.

## 2026-10-31

- Investigated vehicle wiring and reviewed pin assignments.

## 2026-10-26

- Recorded arrival of the 48-pin adapter PCB.

## 2026-10-25

- Published the project overview on GitHub.

## 2026-10-15

- Ordered uaEFI PRO F7.
