# masana6ce-rusEFI

[日本語](README.md) | English

## Mazda Roadster NA6CE × rusEFI

This project brings the open-source **rusEFI** engine management system to a 1992 Eunos Roadster (NA6CE, nicknamed Masa). The aim is to minimize modifications to the factory vehicle harness by using a 48-pin adapter and retain the ability to revert to the previous Freedom ECU.

**Project status: Running in the vehicle; tuning in progress (2026-12-05)**

## 1. Technical documentation

| Document | Description |
|---|---|
| [Pinout reference](docs/pinout-NA6CE.en.md) | Current wiring baseline dated 2026-11-28 |
| [Changelog](CHANGELOG.en.md) | Fabrication, implementation and validation history |
| [Known issues](docs/known-issues.en.md) | Outstanding checks, tuning issues and future extensions |
| [Bonsai ECU](https://masastudio.jp/car/bonsaiecu/) | Illustrated build log and experimentation (Japanese) |

GitHub maintains current specifications and reproducible technical documentation. Bonsai ECU provides a chronological build log.

## 2. Vehicle and current configuration

| Item | Specification |
|---|---|
| Vehicle | Eunos Roadster / Mazda MX-5 Miata NA6CE |
| Model year | 1992 |
| Engine | B6 (1.6 L, naturally aspirated) |
| ECU | uaEFI PRO F7 rev.e |
| Previous ECU | Freedom (reversibility is a design goal) |
| Intake | NB6 intake manifold |
| Injectors | NB6 injectors (documented as 210 cc/min) |
| Fuel injection | Grouped injection (cylinders 1/3 and 2/4) |
| Ignition | Factory wasted-spark ignition (cylinders 1/4 and 2/3) |
| MAP | Toyota sensor retained from the Freedom installation; actual part number unknown |
| TPS | NA8C four-pin linear TPS; closed-throttle switch not connected |
| IAT | Existing intake air temperature sensor retained |
| ISCV | NA8C two-pin idle speed control valve, PWM controlled |
| Fuel pump | Relay controlled by uaEFI; removal of the old AFM jumper and final circuit checks remain outstanding |
| A/C | Request input circuit and relay control implemented; basic operation verified |

Wiring is managed using the factory wiring diagram and investigation of modifications made during the Freedom installation. Vehicle-specific modifications mean compatibility with other cars is not guaranteed.

## 3. ECU and adapter

The uaEFI PRO F7 was purchased in October 2026. USB communication and recognition by TunerStudio were confirmed, followed by installation in the vehicle, engine startup and tuning.

Firmware identification recorded at initial connection:

`rusEFI master.2026.01.07.uaefi_pro.2246748328`

This is a historical record, not a guarantee of the currently installed version.

- Vehicle-side 48-pin connector: TE Connectivity 174917-6
- Adapter PCB: based on the [public rusEFI 48-pin breakout board](https://github.com/rusefi/rusefi/tree/master/hardware/Breakout_48pin_174917-Connector)
- Current wiring: see the [pinout reference](docs/pinout-NA6CE.en.md)
- Continue validating power and ground wiring, current-carrying capacity for high-current loads, insulation, mechanical mounting and continuity.

## 4. Development progress

The following reflects reported in-vehicle progress. A checked item does not imply validation under all conditions.

- [x] ECU acquisition, USB communication and TunerStudio recognition
- [x] 48-pin adapter PCB and conversion harness fabrication
- [x] Current pinout baseline established
- [x] In-vehicle installation and engine startup
- [x] Basic idle tuning
- [x] VE, ignition timing and target AFR map adjustments
- [x] A/C control operation verified (November 23)
- [x] Fuel pump control operation verified (November 27)
- [x] In-vehicle map changes and Burn operation using Quicktuner (November 23)
- [ ] Systematic documentation of road-test conditions, results and logs
- [ ] Optimize cold start, warm-up and idle under changing loads
- [ ] Final validation of purge and electric fan control
- [ ] Final validation of power, grounds and load capacity
- [ ] Install and validate onboard wideband O2 control (LSU 4.9)
- [ ] Track testing with uaEFI installed

## 5. Tuning software and version control

TunerStudio was used for initial setup. The current approach is to primarily use the official rusEFI Tuner and contribute feedback to the community and improvements to the official tool.

The custom **[Quicktuner for rusEFI](Quicktuner/README_EN.md)** supports VE, ignition timing and target AFR maps. Version 0.8.8 was tested in the vehicle for map changes and the Burn operation. On December 16, 2026, the developer reported successful operation of v0.8.13 in the vehicle. See the [Quicktuner documentation](Quicktuner/README_EN.md) for installation, controls and compatibility. Full MSQ restoration and persistence after power cycling require separate validation.

- The `main` branch stores the current baseline and technical documentation.
- Manage MSQ files read from the ECU together with the corresponding firmware identification.
- ECU settings in the vehicle may differ from those on GitHub.
- Defer full MSQ application until safety and compatibility have been verified.
- Consider Git tags or similar records for validation milestones.

No configuration file retrieved from the actual vehicle has been published in this repository yet.

## 6. Validation status

| Status | Meaning |
|---|---|
| Verified | In-vehicle operation confirmed within the stated scope |
| Implemented | Implemented, but comprehensive validation is incomplete |
| Planned | Intended for future implementation |
| Unverified | Implementation, operation or wiring still requires confirmation |

See [known issues](docs/known-issues.en.md) for details.

## 7. Future development

Near-term priorities are startup, idle and driving calibration. Future extensions under consideration include sequential injection, individual ignition, knock sensing, oil temperature and pressure sensors, CAN-based auxiliary gauges and a GPS lap timer.

Technical documentation will be split into hardware, harness, sensors, idle control, A/C, fuel pump, initial setup and test results as needed, once actual measurements, schematics and configuration files are available.

## 8. References

- [rusEFI official website](https://rusefi.com/)
- [rusEFI GitHub](https://github.com/rusefi/rusefi)
- [Official uaEFI pinout](https://rusefi.com/docs/pinouts/hellen/uaefi/)
- [Garage Masa](https://masastudio.jp/car/)

## 9. Disclaimer

This is an independent research, fabrication and validation project. Successful startup and operation in one vehicle do not establish safety across all pins, loads and operating conditions. Incorrect wiring or ECU settings can damage vehicle electrical systems or engines and cause accidents. Independently verify compatibility with the target vehicle, ECU revision and firmware before use.

---

**Project: masana6ce-rusEFI**

Garage Masa / Japan

*Last updated: 2026-12-16*
