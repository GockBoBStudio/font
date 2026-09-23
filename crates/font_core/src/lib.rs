//! 공통 생성 코어.
//!
//! 처리 순서: 안내 음절 분해(`jamo`) → 필요 슬롯 계산(`coverage`) → 역할별 획 윤곽(`outline`)
//! → 슬롯별 컴포넌트·음절 조합(`glyphs`) → TTF(`ttf`).

pub mod coverage;
pub mod glyphs;
pub mod jamo;
pub mod outline;
pub mod ttf;

/// 캐시 무효화 키에 들어가는 엔진 버전.
pub const ENGINE_VERSION: &str = env!("CARGO_PKG_VERSION");
