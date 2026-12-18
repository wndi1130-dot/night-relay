//! No I/O or dependencies. The same bounds run on the laptop and on the phone.
#![cfg_attr(target_arch = "wasm32", no_std)]

#[cfg(target_arch = "wasm32")]
#[panic_handler]
fn stop(_: &core::panic::PanicInfo<'_>) -> ! {
    core::arch::wasm32::unreachable()
}

/// Numeric class includes the drink condition. The offer must be fixed before consent.
#[no_mangle]
pub extern "C" fn nr_alternate(a: i32, price: i32, walk: i32,
                               b: i32, other_price: i32, other_walk: i32) -> i32 {
    let valid = (1..=4).contains(&a) && a == b
        && (1..=1_000_000).contains(&price) && (1..=price).contains(&other_price)
        && (1..=15).contains(&walk) && (1..=15).contains(&other_walk)
        && other_walk <= walk + 3;
    i32::from(valid)
}

/// Service-day minutes include next-day trains. Missing destinations are handled by the caller.
#[no_mangle]
pub extern "C" fn nr_margin(start: i32, dwell: i32, station: i32, last: i32) -> i32 {
    if !(0..=1_620).contains(&start) || !(1..=360).contains(&dwell)
        || !(0..=180).contains(&station) || !(0..=1_800).contains(&last) {
        return -10_000;
    }
    last - (start + 15 + dwell + station + 10)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn consent_ceiling_and_drinks() {
        for p in [15_999, 16_000, 16_001] {
            for m in 1..=18 {
                for k in 1..=4 {
                    let ok = k == 3 && p <= 16_000 && m <= 14;
                    assert_eq!(nr_alternate(3, 16_000, 11, k, p, m) == 1, ok);
                }
            }
        }
        assert_eq!(nr_alternate(1, 1000, 15, 1, 1, 16), 0);
        assert_eq!(nr_alternate(9, 1, i32::MAX, 9, 1, i32::MAX), 0);
    }
    #[test]
    fn seongsu_to_jamsil() {
        for start in 1230..=1350 {
            assert_eq!(nr_margin(start,50,6,1422), 1341-start);
        }
        assert_eq!(nr_margin(1345,50,6,1422), -4);
        assert_eq!(nr_margin(1345,40,4,1422), 8);
        assert_eq!(nr_margin(1345,50,6,1484), 58);
        assert_eq!(nr_margin(0,i32::MAX,0,0), -10_000);
    }
}
