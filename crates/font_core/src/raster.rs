//! 평가용 거친 래스터. em 상자를 64×64 칸으로 나누고 칸 중심이 윤곽 안에 있는지 nonzero 규칙(TrueType과 같음)으로 칠한다.
//! 겹침 비율만 재므로 안티앨리어싱은 하지 않는다.

use kurbo::{BezPath, PathEl, Point};

use crate::outline::EmBox;

/// 한 변의 칸 수. 행마다 `u64` 하나.
const SIZE: usize = 64;
/// 곡선 평탄화 허용 오차(폰트 단위). 칸 한 변(약 16단위)보다 충분히 작다.
const FLATTEN_TOLERANCE: f64 = 1.0;

/// 위에서부터 행 순서. 비트 `c`는 왼쪽에서 `c`번째 칸.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Mask([u64; SIZE]);

impl Mask {
    pub fn count(&self) -> u32 {
        self.0.iter().map(|r| r.count_ones()).sum()
    }

    /// 두 마스크가 함께 칠한 칸 수.
    pub fn overlap(&self, other: &Self) -> u32 {
        self.0.iter().zip(&other.0).map(|(a, b)| (a & b).count_ones()).sum()
    }

    /// 상하좌우·대각선으로 한 칸씩 넓힌다.
    fn dilate(&self) -> Self {
        let wide: Vec<u64> = self.0.iter().map(|&r| r | r << 1 | r >> 1).collect();
        Self(std::array::from_fn(|i| {
            wide[i] | if i > 0 { wide[i - 1] } else { 0 } | wide.get(i + 1).copied().unwrap_or(0)
        }))
    }

    /// 한 칸(1/64 em)까지 어긋남을 허용하는 F1. 손글씨 실험의 주 지표이며 `compound_finals.py`의 `score`와 같다.
    /// 가는 획은 한 칸만 밀려도 IoU가 크게 떨어진다. 한쪽이라도 비면 0.
    pub fn f1(&self, other: &Self) -> f64 {
        let (a, b) = (self.count(), other.count());
        if a == 0 || b == 0 {
            return 0.0;
        }
        let precision = self.overlap(&other.dilate()) as f64 / a as f64;
        let recall = other.overlap(&self.dilate()) as f64 / b as f64;
        if precision + recall == 0.0 {
            0.0
        } else {
            2.0 * precision * recall / (precision + recall)
        }
    }

    /// 어긋남을 허용하지 않는 보조 지표.
    pub fn iou(&self, other: &Self) -> f64 {
        let union: u32 = self.0.iter().zip(&other.0).map(|(a, b)| (a | b).count_ones()).sum();
        if union == 0 {
            0.0
        } else {
            self.overlap(other) as f64 / union as f64
        }
    }
}

/// 윤곽을 em 상자(가로 0..upm, 세로 descender..ascender) 위에 칠한다. 상자 밖은 버린다.
pub fn rasterize(path: &BezPath, em: EmBox) -> Mask {
    let mut edges: Vec<(Point, Point)> = Vec::new();
    // 열린 윤곽도 채우기처럼 시작점으로 닫는다. 이미 닫힌 경우 생기는 길이 0 변은 교차 판정에서 걸러진다.
    let (mut start, mut last) = (Point::ZERO, Point::ZERO);
    kurbo::flatten(path, FLATTEN_TOLERANCE, |el| match el {
        PathEl::MoveTo(p) => {
            edges.push((last, start));
            (start, last) = (p, p);
        }
        PathEl::LineTo(p) => {
            edges.push((last, p));
            last = p;
        }
        PathEl::ClosePath => {
            edges.push((last, start));
            last = start;
        }
        _ => unreachable!("flatten은 직선만 낸다"),
    });
    edges.push((last, start));

    let cell_w = em.units_per_em as f64 / SIZE as f64;
    let cell_h = (em.ascender - em.descender) as f64 / SIZE as f64;
    let mut rows = [0u64; SIZE];
    let mut crossings: Vec<(f64, i32)> = Vec::new();
    for (r, row) in rows.iter_mut().enumerate() {
        let y = em.ascender as f64 - (r as f64 + 0.5) * cell_h;
        crossings.clear();
        for &(a, b) in &edges {
            // 아래 끝 포함·위 끝 제외로 꼭짓점을 한 번만 센다.
            let (lo, hi, dir) = if a.y < b.y { (a, b, 1) } else { (b, a, -1) };
            if lo.y <= y && y < hi.y {
                crossings.push((lo.x + (y - lo.y) / (hi.y - lo.y) * (hi.x - lo.x), dir));
            }
        }
        crossings.sort_by(|a, b| a.0.total_cmp(&b.0));
        let mut winding = 0;
        for pair in crossings.windows(2) {
            winding += pair[0].1;
            if winding != 0 {
                // 칸 중심 x = (c + 0.5)·cell_w 가 [x0, x1) 안인 칸.
                let first = ((pair[0].0 / cell_w - 0.5).ceil().max(0.0)) as usize;
                let end = ((pair[1].0 / cell_w - 0.5).ceil().clamp(0.0, SIZE as f64)) as usize;
                for c in first..end {
                    *row |= 1 << c;
                }
            }
        }
    }
    Mask(rows)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::outline::Outline;

    const EM: EmBox = EmBox::DEFAULT;

    fn rect(x0: f64, y0: f64, x1: f64, y1: f64, clockwise: bool) -> Vec<(f64, f64)> {
        let mut pts = vec![(x0, y0), (x0, y1), (x1, y1), (x1, y0)];
        if !clockwise {
            pts.reverse();
        }
        pts
    }

    #[test]
    fn square_fills_its_cells() {
        // 칸 한 변은 가로 1000/64, 세로 1000/64 단위. 16칸 × 16칸.
        let side = 1000.0 / 4.0;
        let o = Outline::polygon(&[rect(0.0, 880.0 - side, side, 880.0, true)]);
        assert_eq!(rasterize(&o.path, EM).count(), 16 * 16);
    }

    #[test]
    fn nonzero_keeps_overlap_and_opposite_hole() {
        let (a, b) = (rect(0.0, 0.0, 500.0, 500.0, true), rect(250.0, 0.0, 750.0, 500.0, true));
        let union = rasterize(&Outline::polygon(&[a.clone(), b]).path, EM);
        let single = rasterize(&Outline::polygon(std::slice::from_ref(&a)).path, EM);
        assert_eq!(union.count(), single.count() * 3 / 2);

        let hole = rasterize(&Outline::polygon(&[a, rect(125.0, 125.0, 375.0, 375.0, false)]).path, EM);
        assert_eq!(hole.count(), single.count() * 3 / 4);
    }

    #[test]
    fn empty_and_outside_paths_are_blank() {
        assert_eq!(rasterize(&BezPath::new(), EM).count(), 0);
        let outside = Outline::polygon(&[rect(2000.0, 0.0, 3000.0, 500.0, true)]);
        assert_eq!(rasterize(&outside.path, EM).count(), 0);
        let a = rasterize(&Outline::polygon(&[rect(0.0, 0.0, 500.0, 500.0, true)]).path, EM);
        let b = rasterize(&Outline::polygon(&[rect(500.0, 0.0, 1000.0, 500.0, true)]).path, EM);
        assert_eq!(a.overlap(&b), 0);
    }

    #[test]
    fn f1_tolerates_one_cell_shift_but_iou_does_not() {
        // 가로 한 칸 폭의 세로 막대. 한 칸 밀면 IoU는 0이지만 F1은 1이다.
        let cell = 1000.0 / 64.0;
        let bar = |x: f64| rasterize(&Outline::polygon(&[rect(x, 0.0, x + cell, 500.0, true)]).path, EM);
        let (a, b, far) = (bar(0.0), bar(cell), bar(3.0 * cell));
        assert_eq!((a.f1(&a), a.iou(&a)), (1.0, 1.0));
        assert_eq!((a.f1(&b), a.iou(&b)), (1.0, 0.0));
        assert_eq!(a.f1(&far), 0.0);
        let blank = rasterize(&BezPath::new(), EM);
        assert_eq!((a.f1(&blank), blank.iou(&blank)), (0.0, 0.0));
    }
}
