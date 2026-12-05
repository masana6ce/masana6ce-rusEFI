# Masa's NA6CE × uaEFI PRO F7 — Pinout reference

[日本語](pinout-NA6CE.md) | English

2026-11-28 / uaEFI PRO F7 rev.e / 1992 NA6CE B6

Current implementation baseline. This does not mean individual continuity and load tests have been completed for every pin. Disconnected means no connection to uaEFI. B17 is intended to be disconnected because purge control is unverified; completion of physical disconnection is unconfirmed.

This English translation follows the [Japanese pinout reference](pinout-NA6CE.md).

| NA6CE | uaEFI | Function |
|---|---|---|
| 1A | — | Constant 12 V |
| 1B | A7 + A8 | Main relay 12 V |
| 1C | — | START |
| 1D | — | MEN |
| 1E | — | Unused on Japanese-market specification |
| 1F | B16 LS4 | Fuel pump control (FEN repurposed, jumper to F/P; final continuity unverified) |
| 1G | B15 IGN1 | Ignition cylinders 1/4 |
| 1H | B12 IGN3 | Ignition cylinders 2/3 |
| 1I | — | Unused |
| 1J | B7 LS1 | A/C relay |
| 1K | — | TEN |
| 1L | — | Unused |
| 1M | — | Speed switch |
| 1N | — | TPS closed-throttle switch |
| 1O | — | Brake |
| 1P | — | Power steering |
| 1Q | D10 | A/C request (via additional circuit) |
| 1R | B8 | Electric fan (design; actual operation requires confirmation) |
| 1S | — | Candidate blower input |
| 1T | — | Unused |
| 1U | — | Headlights |
| 1V | — | Neutral/clutch |
| 2A | A3 | Power GND |
| 2B | A4 | Power GND |
| 2C | C12 | Sensor GND |
| 2D | C11 | Sensor GND |
| 2E | C6 HALL2 | CAS Ne |
| 2F | — | Unused |
| 2G | C5 HALL1 | CAS G |
| 2H | — | Unused |
| 2I | — | IGf |
| 2J | — | Clutch/neutral GND |
| 2K | D3 | Sensor 5 V |
| 2L | D13 | TPS |
| 2M | — | Disconnected |
| 2N | — | Factory O2 |
| 2O | D9 | MAP |
| 2P | D15 | IAT |
| 2Q | D16 | CLT |
| 2R | — | Unused |
| 2S | — | Unused |
| 2T | — | Unused |
| 2U | B6 INJ1 | Injection cylinders 1/3 |
| 2V | B5 INJ2 | Injection cylinders 2/4 |
| 2W | B18 LS2 | ISCV |
| 2X | — | Purge control on hold (formerly B17) |
| 2Y | — | Unused |
| 2Z | — | Unused |

## Implementation and validation notes

- November 23: A/C control operation verified.
- November 27: Fuel pump control operation verified. Removal of the old AFM jumper and FEN/F/P path require rechecking in the vehicle.
- November 28: 2K→D3, 2M disconnected, 2O→D9 and 2Q→D16 confirmed by the owner. B17 excluded from connections because it is unverified.
- GND follows the October 31 reference design. Whether later proposed ground bridging was implemented remains unconfirmed.
- LSU 4.9, individual ignition, sequential injection, knock, oil temperature and oil pressure are future plans and are not included in this table.

Reference: https://rusefi.com/docs/pinouts/hellen/uaefi/
