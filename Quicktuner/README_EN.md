# Quicktuner for rusEFI v0.8.13

[日本語](README.md) | English

An independent Python tuning utility from Garage Masa's [Bonsai ECU](https://masastudio.jp/car/bonsaiecu/) project, inspired by the keyboard-oriented workflow of the Freedom ECU. Focused on fuel VE, ignition timing and target AFR maps. Use TunerStudio or rusEFI Tuner for initial ECU configuration.

## Requirements and validation

- Windows 11 intended; Python 3.12+ (3.12 or 3.13 recommended), Tkinter, pyserial >=3.5,<4.
- Only uaEFI PRO F7 is supported by the existing compatibility checks. An exactly matching firmware INI and supported map layout are required. Other ECUs and firmware versions are not guaranteed.
- v0.8.8: map editing and Burn were reported to work on a NA6CE Roadster with uaEFI PRO F7.
- v0.8.13: the developer reported successful in-vehicle operation on 2026-12-16. This is not comprehensive validation of every function or operating condition. Physical MSQ restoration and persistence after power cycling remain separately unverified.

## Installation and launch

**[Download v0.8.13 ZIP](https://github.com/masana6ce/masana6ce-rusEFI/raw/refs/heads/main/Quicktuner/Quicktuner_for_rusEFI_v0.8.13.zip)** (approximately 45 KB). Python source distribution; no batch files or EXE needed. Includes the six runtime Python modules, requirements.txt and Japanese/English README files. Development tests and vehicle-specific configuration are excluded. Source files are also available in this directory.

SHA-256: `d1ddd346c8118151e79a74b5683507e5aa8bacc1dcf073f0b4ac8d65b6f3f83a`

Install [Python for Windows](https://www.python.org/downloads/windows/) with Tcl/Tk. Extract the source files into a writable local directory. Open Command Prompt or PowerShell in that directory:

```shell
python -m pip install -r requirements.txt
python quicktuner.py
```

Install dependencies once. pyserial is the only external dependency. Tkinter is included with standard Windows Python when Tcl/Tk is installed. Substitute py if python is unavailable.

Before launching, save an independent backup using the official tuner, close other tuning tools, disconnect unrelated serial devices, park safely and connect the powered ECU via USB with the engine stopped. The application automatically probes serial ports and searches connected drive roots, local cache and the official rusEFI service for a matching INI. Compare all maps, axes and live values with the official tuner before first use.

## Controls

| Key | Action |
|---|---|
| F1 / F2 / F3 | VE / ignition / target AFR |
| F4 | Combined view (matching axes required) |
| F5 | Toggle 2D/3D |
| Alt+V / I / A | Select edit target |
| Arrow keys | Move between cells |
| Space | Jump to current operating point and capture live snapshot |
| U / X | Increase |
| D / Z | Decrease |
| Enter / numeric typing / double-click | Edit value |
| Esc | Cancel pending numeric entry |

Seven live readings: RPM, MAP, ignition timing, TPS, measured AFR, coolant and intake temperature. Current readings appear above the snapshot captured from the latest received sample when Space is pressed. The snapshot remains fixed until the next successful capture and clears on disconnect. Polling is about 300 ms plus processing time. The display wraps automatically. Measured AFR is bank 1 on the gasoline scale (afrGasolineScale, or lambdaValue × 14.7); it requires a configured wideband sensor. Verify sensor warm-up and validity separately. Coolant at 95°C and intake at 55°C trigger visual warnings only, not ECU protection.

## Safety

**Confirmed cell edits write immediately to ECU RAM. Burn persists changes to flash.** Test with the engine stopped and the vehicle safely parked. Never operate while driving or tune on public roads. Burn requires a zero-RPM reading, confirmation and a successful backup. Keep the ECU powered and connected until completion and verify with the official tuner.

Automatic MSQ/BIN backups cover the primary configuration page, not all ECU settings. Physical MSQ restoration is unverified. Always keep independent official backups. Never bypass firmware signature or layout checks. Do not publish vehicle-specific backups or INI caches.

## Distribution and license

Experimental personal project; not an official rusEFI product. Verify compatibility and operation individually to avoid vehicle or engine damage and accidents. Licensing terms have not yet been selected; public availability does not itself grant permission to modify or redistribute the software.

Report issues at [GitHub Issues](https://github.com/masana6ce/masana6ce-rusEFI/issues), including OS, Python version, ECU, firmware signature and reproduction steps. Do not include personal information or vehicle-specific configuration files.

References: [rusEFI](https://rusefi.com/) / [rusEFI GitHub](https://github.com/rusefi/rusefi)

Updated: 2026-12-16
