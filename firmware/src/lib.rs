#![no_std]
/// XYZ register order: signed little-endian 16-bit counts.
pub fn decode(bytes: [u8; 6]) -> [i16; 3] {
    core::array::from_fn(|i| i16::from_le_bytes([bytes[2 * i], bytes[2 * i + 1]]))
}
#[cfg(test)]
mod tests {
    #[test]
    fn signed_wire_order() {
        assert_eq!(
            super::decode([0, 128, 255, 127, 255, 255]),
            [-32768, 32767, -1]
        );
    }
}
