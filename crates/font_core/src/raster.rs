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
}
