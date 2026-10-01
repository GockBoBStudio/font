//! 공통 생성 코어.
//!
//! 처리 순서: 안내 음절 분해(`jamo`) → 필요 슬롯 계산(`coverage`) → 역할별 획 윤곽(`outline`)
//! → 슬롯별 컴포넌트·음절 조합(`glyphs`) → TTF(`ttf`). 미작성 음절 평가(`evaluate`)는 같은 글리프를 거친 래스터(`raster`)로 잰다.
//! 작성 화면의 흐린 안내 글자와 역할 영역은 `guide`, 한 번에 쓴 획의 역할 나누기는 `segment`, AI 음절 이미지에서 자모 조각 떼기는 `split`.

pub mod ai_font;
pub mod consensus;
pub mod coverage;
pub mod dm_input;
pub mod evaluate;
pub mod experiment;
pub mod glyphs;
pub mod guide;
mod guide_data;
pub mod jamo;
mod ks_x_1001;
pub mod outline;
pub mod raster;
pub mod redraw;
pub mod segment;
pub mod split;
pub mod trace;
pub mod ttf;

/// 캐시 무효화 키에 들어가는 엔진 버전.
pub const ENGINE_VERSION: &str = env!("CARGO_PKG_VERSION");
