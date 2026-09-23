//! 역할별 획 → 닫힌 잉크 윤곽.
//!
//! 현재는 상수 두께의 선분 사각형을 겹쳐 그리는 **자리표시 구현**이다. 필압 반영, 윤곽 합치기(union),
//! 곡선 근사, 획 끝 모양은 1단계에서 PencilKit·Ink 렌더링과 비교하며 구현한다.

use ink_contract::{CoordSpace, Stroke};

/// 폰트 단위 좌표(y 위 방향) 다각형. 각 윤곽은 닫혀 있고 시계 방향이다.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Outline {
    pub contours: Vec<Vec<(f64, f64)>>,
}

/// 음절 칸 [0,1]² (y 아래) → 폰트 단위 (y 위) 변환 기준.
#[derive(Debug, Clone, Copy)]
pub struct EmBox {
    pub units_per_em: u16,
    pub ascender: i16,
    pub descender: i16,
}

impl EmBox {
    pub const DEFAULT: Self = Self { units_per_em: 1000, ascender: 880, descender: -120 };

    pub fn cell_to_font(&self, x: f64, y: f64) -> (f64, f64) {
        let upm = self.units_per_em as f64;
        (x * upm, self.ascender as f64 - y * upm)
    }
}

/// 획 하나를 폰트 단위 윤곽으로 변환한다.
pub fn stroke_outline(stroke: &Stroke, em: EmBox) -> Outline {
    let to_cell = |x, y| match stroke.coord_space {
        CoordSpace::Canvas => stroke.canvas_to_cell.apply(x, y),
        CoordSpace::Cell => (x, y),
    };
    let pts: Vec<(f64, f64)> = stroke
        .samples
        .iter()
        .map(|s| {
            let (cx, cy) = to_cell(s.x, s.y);
            em.cell_to_font(cx, cy)
        })
        .collect();
    let half = stroke.tool.nominal_width * em.units_per_em as f64 / 2.0;
    let mut out = Outline::default();
    match pts.as_slice() {
        [] => {}
        [p] => out.contours.push(square(*p, half)),
        _ => {
            for w in pts.windows(2) {
                if let Some(q) = segment_quad(w[0], w[1], half) {
                    out.contours.push(q);
                }
            }
        }
    }
    out
}

/// 여러 획의 윤곽을 합친다(겹침 제거 없이 윤곽만 모음).
pub fn merge(outlines: impl IntoIterator<Item = Outline>) -> Outline {
    Outline { contours: outlines.into_iter().flat_map(|o| o.contours).collect() }
}

fn square((x, y): (f64, f64), h: f64) -> Vec<(f64, f64)> {
    clockwise(vec![(x - h, y - h), (x - h, y + h), (x + h, y + h), (x + h, y - h)])
}

fn segment_quad(p0: (f64, f64), p1: (f64, f64), h: f64) -> Option<Vec<(f64, f64)>> {
    let (dx, dy) = (p1.0 - p0.0, p1.1 - p0.1);
    let len = (dx * dx + dy * dy).sqrt();
    if len < f64::EPSILON {
        return None;
    }
    // 끝을 h만큼 연장해 이웃 선분과 틈이 생기지 않게 한다.
    let (ux, uy) = (dx / len, dy / len);
    let (nx, ny) = (-uy * h, ux * h);
    let a = (p0.0 - ux * h, p0.1 - uy * h);
    let b = (p1.0 + ux * h, p1.1 + uy * h);
    Some(clockwise(vec![(a.0 + nx, a.1 + ny), (b.0 + nx, b.1 + ny), (b.0 - nx, b.1 - ny), (a.0 - nx, a.1 - ny)]))
}

/// TrueType 바깥 윤곽은 시계 방향이어야 한다. 방향이 섞이면 non-zero 규칙에서 겹친 부분이 비어 보인다.
fn clockwise(mut pts: Vec<(f64, f64)>) -> Vec<(f64, f64)> {
    if signed_area(&pts) > 0.0 {
        pts.reverse();
    }
    pts
}

pub fn signed_area(pts: &[(f64, f64)]) -> f64 {
    let n = pts.len();
    (0..n).map(|i| pts[i].0 * pts[(i + 1) % n].1 - pts[(i + 1) % n].0 * pts[i].1).sum::<f64>() / 2.0
}

#[cfg(test)]
mod tests {
    use super::*;
    use ink_contract::*;

    fn stroke(samples: &[(f64, f64)]) -> Stroke {
        Stroke {
            schema_version: SCHEMA_VERSION,
            stroke_id: "s".into(),
            sample_id: "x".into(),
            role: Role::L,
            syllable: 0xAC00,
            layout: SyllableLayout { vowel: VowelLayout::Vertical, has_final: false },
            order: 0,
            coord_space: CoordSpace::Cell,
            canvas_to_cell: Affine2D::IDENTITY,
            time_base: TimeBase::StrokeRelativeMs,
            samples: samples
                .iter()
                .map(|&(x, y)| InkSample { x, y, t_ms: 0.0, pressure: None, tilt_rad: None, azimuth_rad: None })
                .collect(),
            tool: ToolInfo { brush_id: "mono".into(), brush_version: 1, nominal_width: 0.04 },
            input_source: InputSource::Synthetic,
        }
    }

    #[test]
    fn contours_are_clockwise_in_both_directions() {
        for pts in [[(0.1, 0.1), (0.5, 0.5)], [(0.5, 0.5), (0.1, 0.1)]] {
            let o = stroke_outline(&stroke(&pts), EmBox::DEFAULT);
            assert_eq!(o.contours.len(), 1);
            assert!(signed_area(&o.contours[0]) < 0.0);
        }
    }

    #[test]
    fn single_sample_becomes_dot() {
        let o = stroke_outline(&stroke(&[(0.5, 0.5)]), EmBox::DEFAULT);
        assert_eq!(o.contours.len(), 1);
    }
}
