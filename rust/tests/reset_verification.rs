use adxl355::error::Error;
use adxl355::{Adxl355, Transport};

/// Corrupts the shadow registers after the first `glitches` resets.
struct Glitching {
    glitches: u8,
    resets: u8,
}

impl Transport for &mut Glitching {
    type Error = ();

    fn read_register(&mut self, reg: u8, len: u8) -> Result<Vec<u8>, ()> {
        Ok(match reg {
            0x00 => vec![0xAD],
            0x01 => vec![0x1D],
            0x02 => vec![0xED],
            0x2C | 0x2D => vec![0x01],
            0x50 if self.resets > 0 && self.resets <= self.glitches => vec![0xEE; len as usize],
            _ => vec![0; len as usize],
        })
    }

    fn write_register(&mut self, reg: u8, _data: &[u8]) -> Result<(), ()> {
        if reg == 0x2F {
            self.resets += 1;
        }
        Ok(())
    }

    fn delay_ms(&mut self, _ms: u32) {}
}

#[test]
fn reset_repeats_until_shadow_matches_and_is_bounded() {
    for (glitches, resets, ok) in [(0, 1, true), (2, 3, true), (9, 5, false)] {
        let mut bus = Glitching {
            glitches,
            resets: 0,
        };
        let mut dev = Adxl355::new(&mut bus);
        dev.probe().unwrap();
        let result = dev.reset();
        assert_eq!(result.is_ok(), ok);
        assert!(ok || matches!(result, Err(Error::ResetVerification)));
        assert_eq!(dev.into_inner().resets, resets);
    }
}
