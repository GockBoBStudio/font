//! 작성 화면의 흐린 안내 글자(Noto Sans KR 부분 글꼴)와 그 글자의 역할 영역(JAMO_PIPELINE 「흐린 안내 글자」).
//!
//! 영역은 칸 전체를 초·중·종성으로 나눈 구역이다. 경계는 안내 글자의 자모 사이 빈틈 한가운데이고, 역할마다 띠 폭이
//! 칸의 1/4 이상이다. 따라 쓰기 틀이 아니라 사람마다 다른 필체를 넉넉히 받는 자리이며, 한 번에 쓴 획을 역할로 나눌 때
//! 어느 구역에 그렸는지의 기준이 된다. 획을 자르는 마스크가 아니다.
//! 표는 `scripts/gen_guide.py`가 만든다(`guide_data.rs`). `coverage::guide_syllables`가 바뀌면 다시 만든다.

use ink_contract::Role;

use crate::guide_data::REGIONS;

/// 음절 칸 [0,1]² 위 사각형(y 아래).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct CellBox {
    pub x0: f64,
    pub y0: f64,
    pub x1: f64,
    pub y1: f64,
}

/// 안내 글자 한 자의 역할별 구역(사각형 1~2개, 섞임 배치의 중성은 ㄱ자라 2개). 받침 없는 음절은 `t`가 비어 있다.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RoleRegions {
    pub l: &'static [CellBox],
    pub v: &'static [CellBox],
    pub t: &'static [CellBox],
}

impl RoleRegions {
    pub fn get(&self, role: Role) -> &'static [CellBox] {
        match role {
            Role::L => self.l,
            Role::V => self.v,
            Role::T => self.t,
        }
    }
}

/// 표에 없는 음절(목록 밖)은 `None`. 호출자는 배치 템플릿으로 대신한다.
pub fn role_regions(syllable: char) -> Option<RoleRegions> {
    REGIONS.binary_search_by_key(&syllable, |(c, _)| *c).ok().map(|i| REGIONS[i].1)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{coverage::guide_syllables, jamo::Syllable};

    /// 역할 구역 사각형의 최소 가로·세로(칸 한 변 비율). `scripts/gen_guide.py`의 `MIN_BAND`와 같다.
    const MIN_BAND: f64 = 0.25;
    /// 표가 소수 셋째 자리까지라 경계 반올림 오차를 허용한다.
    const ROUNDING: f64 = 1e-3;

    #[test]
    fn covers_every_guide_syllable() {
        for s in guide_syllables() {
            assert!(
                role_regions(s.to_char()).is_some(),
                "{} 영역 없음: 목록이 바뀌었으면 `python3 scripts/gen_guide.py`를 다시 실행",
                s.to_char()
            );
        }
        assert!(REGIONS.windows(2).all(|w| w[0].0 < w[1].0), "코드포인트 순이 아님");
        assert_eq!(role_regions('A'), None);
    }

    #[test]
    fn regions_tile_the_cell_and_match_final() {
        let area = |b: &CellBox| (b.x1 - b.x0) * (b.y1 - b.y0);
        for (c, r) in REGIONS {
            let has_final = Syllable::decompose(c as u32).unwrap().has_final();
            assert!(!r.l.is_empty() && !r.v.is_empty() && r.t.is_empty() != has_final, "{c}");
            let all: Vec<&CellBox> = r.l.iter().chain(r.v).chain(r.t).collect();
            for b in &all {
                assert!(0.0 <= b.x0 && b.x0 < b.x1 && b.x1 <= 1.0 && 0.0 <= b.y0 && b.y0 < b.y1 && b.y1 <= 1.0, "{c}");
            }
            // 겹치지 않고 넓이 합이 1이면 칸을 빈틈없이 나눈다.
            for (i, a) in all.iter().enumerate() {
                for b in &all[i + 1..] {
                    assert!(a.x1 <= b.x0 || b.x1 <= a.x0 || a.y1 <= b.y0 || b.y1 <= a.y0, "{c} 겹침");
                }
            }
            assert!((all.iter().map(|b| area(b)).sum::<f64>() - 1.0).abs() < 1e-6, "{c} 빈틈");
            for b in &all {
                assert!(b.x1 - b.x0 >= MIN_BAND - ROUNDING && b.y1 - b.y0 >= MIN_BAND - ROUNDING, "{c} 너무 좁음");
            }
        }
    }
}
