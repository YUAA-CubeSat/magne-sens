# Magne-sens

LIS3MDL magnetic-field demo for the **Nucleo F429ZI**. Embassy Rust firmware reads I2C and streams signed XYZ counts over the ST-LINK virtual COM port. A standard-library Python backend serves a local dashboard with an interactive 3D vector, field magnitude, per-axis µT, raw decimal/hex counts, 30-second plots, and serial diagnostics. No CDN, JavaScript package installation, or internet connection is needed to run the dashboard.

## Wiring

| LIS3MDL / breakout | Nucleo F429ZI |
| --- | --- |
| VDD / compatible 3.3 V power input | 3V3 |
| VDD_IO, if separate | 3V3 |
| GND | GND |
| SCL | PB8 (Arduino D15) |
| SDA | PB9 (Arduino D14) |
| CS | 3V3 (select I2C) |
| SDO / SA1 | GND for **7-bit address 0x1C** |

Use I2C pull-ups to **3.3 V**, typically 4.7 kΩ, if the breakout does not already include them. The bare sensor is not 5 V tolerant. Use the breakout's labeling/schematic for its power input. Address depends on SA1: low = `0x1C`, high = `0x1E`; there is no universal breakout default. This project defaults to `0x1C` and supports `address-high` when wired high.

Connect the PC to **ST-LINK USB CN1**, not the user USB connector. USART3 TX on PD8 is routed to ST-LINK VCP on the standard board; no extra UART cable is required. Close other readers using this Nucleo. DRDY is unused: firmware polls the status register asynchronously.

## Build and flash the Embassy firmware

Install Rust's `thumbv7em-none-eabihf` target and `probe-rs`, then:

```sh
cd firmware
cargo build --release --locked
probe-rs download --chip STM32F429ZITx target/thumbv7em-none-eabihf/release/magne-sens-firmware
probe-rs reset --chip STM32F429ZITx
```

Flashing replaces whatever application is currently on the board, including the sun-sensor firmware. To build for SA1 high, add `--features address-high` to the build command. Run build commands from `firmware` so Cargo reads its target/linker configuration.

Embassy uses the internal HSI clock (16 MHz default F429 configuration), I2C1 at 100 kHz, async DMA I2C/UART, TIM2 time driver, and USART3 at 115200 8N1. I2C operations have explicit 100 ms async deadlines (the STM32 I2C-v1 async path does not enforce the driver configuration timeout). A UART boot banner is sent before sensor initialization. The firmware checks WHO_AM_I (`0x3D`), resets the sensor, verifies control-register readback, and configures 20 Hz, ±4 gauss, ultra-high-performance XYZ, continuous conversion, little-endian output, and block data update. It reads all six XYZ bytes together with address autoincrement after ZYXDA. Errors are reported and initialization is retried; a missing data-ready condition times out after one second. An electrically stuck I2C bus may require a sensor power cycle.

## Run the companion

Python 3.10+; macOS/Linux require no Python dependencies. Windows hardware mode requires `python -m pip install pyserial`.

From the `magne-sens` folder:

```sh
python3 magne_sens.py                 # Detect serial port and open browser
python3 magne_sens.py --list-ports
python3 magne_sens.py --port /dev/cu.usbmodemXXXX --csv measurements.csv
python3 magne_sens.py --demo          # Simulation only; never opens serial
```

Dashboard: http://127.0.0.1:8766. Options: `--no-browser`, `--http-port`, `--baud` (firmware uses 115200). Multiple detected ports require `--port`. Ctrl+C stops the backend. CSV is created exclusively, so an existing recording is never overwritten. Reconnect is automatic.

Drag the vector view to orbit, scroll to zoom, or use the XY/XZ/YZ and Reset view buttons. Keyboard: focus the canvas, use arrows to orbit and +/− to zoom. **Normalize length** shows direction with unit length; otherwise the axis scale in µT is shown below the view and adjusts to field magnitude. Measurements remain in the sensor's XYZ frame as the camera moves.

Readings older than one second, failed reads and disconnected states hide the live arrow. Last numeric values remain labeled stale. ADC rails suppress the arrow; overrun is explicitly flagged. Simulated data has a persistent banner. Raw counts remain signed and unmodified.

## Protocol and units

```text
telemetry=lis3mdl-v1 range_gauss=4 rate_hz=20
mag=-6842,0,6842 seq=7 ms=350 fs=4 status=8
MAG error: xyz_read
```

Every sample carries XYZ signed 16-bit counts, wrapping uint32 sequence, device uptime in milliseconds, full scale in gauss, and decimal status-register byte. Unknown/malformed/oversized records are discarded. Firmware emits only fresh data; errors do not become zero vectors. At ±4 gauss, `field_µT = raw × 100 / 6842`; the parser also supports the documented 8/12/16-gauss sensitivities. Magnitude is `sqrt(Bx² + By² + Bz²)`.

This displays magnetic field, not geographic heading or attitude. Hard-iron/soft-iron compensation is not applied. Do not subtract a stationary reading as a “dark baseline”: that would remove the real ambient magnetic field. Frame alignment and installed-system calibration remain separate tasks.

Reference: [ST LIS3MDL datasheet DS9463 Rev 7](https://www.st.com/resource/en/datasheet/lis3mdl.pdf), sensitivity table, I2C address table, and registers 0x0F/0x20–0x2D.

## Structure and validation

- `firmware/src/main.rs`: Embassy acquisition and UART telemetry.
- `firmware/src/lib.rs`: signed wire decoding.
- `magne_sens/protocol.py`: strict decoding and unit conversion.
- `magne_sens/serial_io.py`: serial discovery/transport adapted from the sun-sensor companion.
- `magne_sens/monitor.py`: acquisition, reconnect, CSV and synchronized snapshots.
- `magne_sens/cli.py`: HTTP service and lifecycle.
- `magne_sens/web/`: local dashboard assets.

```sh
python3 -m unittest discover -s tests -v
cd firmware
cargo test --no-default-features --target aarch64-apple-darwin --lib
cargo build --release --locked
```

Use your host target instead of `aarch64-apple-darwin` on another OS. Tests cover signed decoding, units, malformed records, stale/error handling, and a real pseudo-terminal → Python → HTTP/CSV path. Hardware wiring and magnetic accuracy require bench verification; the project is not automatically flashed by creating it.
