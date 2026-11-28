#![no_std]
#![no_main]
use core::fmt::Write;
use defmt_rtt as _;
use embassy_executor::Spawner;
use embassy_stm32::{
    bind_interrupts, dma,
    i2c::{self, I2c, Master},
    mode::Async,
    peripherals,
    usart::{self, UartTx},
};
use embassy_time::{with_timeout, Duration, Instant, Timer};
use heapless::String;
use magne_sens_firmware::decode;
use panic_probe as _;

#[cfg(feature = "address-high")]
const ADDRESS: u8 = 0x1e;
#[cfg(not(feature = "address-high"))]
const ADDRESS: u8 = 0x1c;
bind_interrupts!(struct Irqs {
    I2C1_EV => i2c::EventInterruptHandler<peripherals::I2C1>;
    I2C1_ER => i2c::ErrorInterruptHandler<peripherals::I2C1>;
    DMA1_STREAM6 => dma::InterruptHandler<peripherals::DMA1_CH6>;
    DMA1_STREAM0 => dma::InterruptHandler<peripherals::DMA1_CH0>;
    DMA1_STREAM3 => dma::InterruptHandler<peripherals::DMA1_CH3>;
});
type Bus = I2c<'static, Async, Master>;
// The STM32 I2C-v1 async path does not enforce Config::timeout.
// Bound the entire operation explicitly, including START and DMA waits.
async fn read(bus: &mut Bus, register: u8, bytes: &mut [u8]) -> Result<(), i2c::Error> {
    with_timeout(
        Duration::from_millis(100),
        bus.write_read(ADDRESS, &[register], bytes),
    )
    .await
    .map_err(|_| i2c::Error::Timeout)?
}
async fn write(bus: &mut Bus, bytes: &[u8]) -> Result<(), i2c::Error> {
    with_timeout(Duration::from_millis(100), bus.write(ADDRESS, bytes))
        .await
        .map_err(|_| i2c::Error::Timeout)?
}
async fn initialize(bus: &mut Bus) -> Result<(), &'static str> {
    let mut id = [0];
    read(bus, 0x0f, &mut id)
        .await
        .map_err(|_| "identity_read")?;
    if id[0] != 0x3d {
        return Err("wrong_identity");
    }
    write(bus, &[0x21, 0x04]).await.map_err(|_| "reset_write")?;
    Timer::after_millis(10).await;
    let mut reset = [0];
    read(bus, 0x21, &mut reset)
        .await
        .map_err(|_| "reset_read")?;
    if reset[0] & 0x04 != 0 {
        return Err("reset_timeout");
    }
    // Ultra-high-performance XYZ, 20 Hz, +/-4 gauss, little-endian, BDU.
    // Set continuous-conversion mode last.
    for (reg, value) in [
        (0x20, 0x74),
        (0x21, 0x00),
        (0x23, 0x0c),
        (0x24, 0x40),
        (0x22, 0x00),
    ] {
        write(bus, &[reg, value])
            .await
            .map_err(|_| "config_write")?;
        let mut actual = [0];
        read(bus, reg, &mut actual)
            .await
            .map_err(|_| "config_read")?;
        if actual[0] != value {
            return Err("config_mismatch");
        }
    }
    Ok(())
}
async fn sample(bus: &mut Bus) -> Result<Option<([i16; 3], u8)>, &'static str> {
    let mut status = [0];
    read(bus, 0x27, &mut status)
        .await
        .map_err(|_| "status_read")?;
    if status[0] & 8 == 0 {
        return Ok(None);
    }
    let mut bytes = [0; 6];
    read(bus, 0x28 | 0x80, &mut bytes)
        .await
        .map_err(|_| "xyz_read")?;
    Ok(Some((decode(bytes), status[0])))
}
async fn send(tx: &mut UartTx<'static, Async>, text: &str) {
    if tx.write(text.as_bytes()).await.is_err() {
        defmt::warn!("UART write failed");
    }
}
#[embassy_executor::main]
async fn main(_spawner: Spawner) {
    // Default F429 clock uses internal HSI: no external oscillator/jumper assumptions.
    let p = embassy_stm32::init(Default::default());
    let mut cfg = i2c::Config::default();
    cfg.timeout = Duration::from_millis(100);
    let mut bus = I2c::new(p.I2C1, p.PB8, p.PB9, p.DMA1_CH6, p.DMA1_CH0, Irqs, cfg);
    let mut uart_cfg = usart::Config::default();
    uart_cfg.baudrate = 115200;
    let mut tx = UartTx::new(p.USART3, p.PD8, p.DMA1_CH3, Irqs, uart_cfg).unwrap();
    send(
        &mut tx,
        "boot=magne-sens firmware=2 i2c=PB8,PB9 uart=PD8 baud=115200\r\n",
    )
    .await;
    let mut seq = 0u32;
    loop {
        if let Err(reason) = initialize(&mut bus).await {
            let mut line: String<128> = String::new();
            writeln!(line, "MAG error: {} address=0x{:02X}\r", reason, ADDRESS).unwrap();
            send(&mut tx, &line).await;
            Timer::after_secs(1).await;
            continue;
        }
        send(&mut tx, "telemetry=lis3mdl-v1 range_gauss=4 rate_hz=20\r\n").await;
        let mut last = Instant::now();
        loop {
            let result = sample(&mut bus).await;
            let reason = match result {
                Ok(Some((xyz, status))) => {
                    let mut line: String<160> = String::new();
                    writeln!(
                        line,
                        "mag={},{},{} seq={} ms={} fs=4 status={}\r",
                        xyz[0],
                        xyz[1],
                        xyz[2],
                        seq,
                        Instant::now().as_millis(),
                        status
                    )
                    .unwrap();
                    send(&mut tx, &line).await;
                    seq = seq.wrapping_add(1);
                    last = Instant::now();
                    None
                }
                Ok(None) if last.elapsed() > Duration::from_secs(1) => Some("data_ready_timeout"),
                Ok(None) => None,
                Err(reason) => Some(reason),
            };
            if let Some(reason) = reason {
                let mut line: String<128> = String::new();
                writeln!(line, "MAG error: {}\r", reason).unwrap();
                send(&mut tx, &line).await;
                Timer::after_secs(1).await;
                break;
            }
            Timer::after_millis(5).await;
        }
    }
}
