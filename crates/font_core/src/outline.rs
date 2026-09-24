//! 역할별 획 → 닫힌 잉크 윤곽.
//!
//! 두 앱의 펜은 굵기가 일정한 모노라인(iOS `.monoline`, Android `ink-marker`)이므로 화면에 보인 모양을 그대로 옮긴다.
//! 중심선을 폰트 단위에서 단순화한 뒤 지름 `nominal_width`, 둥근 끝·이음으로 외곽을 만들고 TrueType 2차 곡선으로 바꾼다.
//! 필압은 저장만 하고 쓰지 않는다. 획 윤곽끼리, 획 안의 꺾임에서 겹치는 부분은 합치지 않고 nonzero 채우기에 맡긴다.

use ink_contract::{CoordSpace, Stroke};
use kurbo::{Affine, BezPath, Cap, Circle, Join, Line, ParamCurveNearest, PathEl, Point, Shape, StrokeOpts};

/// 중심선 단순화 허용 오차(폰트 단위). em의 0.1%.
const SIMPLIFY_TOLERANCE: f64 = 1.0;
/// 곡선 근사 허용 오차(폰트 단위). 좌표는 어차피 정수로 반올림된다.
const CURVE_TOLERANCE: f64 = 0.5;

/// 폰트 단위 좌표(y 위 방향) 윤곽. 직선·2차 곡선만 담으며 윤곽마다 시계 방향이다.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Outline {
    pub path: BezPath,
}

impl Outline {
    /// 다각형 목록으로 만든다. 방향은 그대로 둔다.
    pub fn polygon(contours: &[Vec<(f64, f64)>]) -> Self {
        let mut path = BezPath::new();
        for contour in contours {
            let Some((&first, rest)) = contour.split_first() else { continue };
            path.move_to(first);
            for &p in rest {
                path.line_to(p);
            }
            path.close_path();
        }
        Self { path }
    }

    pub fn is_empty(&self) -> bool {
        self.path.elements().is_empty()
    }

    pub fn extend(&mut self, other: Outline) {
        self.path.extend(other.path);
    }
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
    let pts: Vec<Point> = stroke
        .samples
        .iter()
        .map(|s| {
            let (cx, cy) = to_cell(s.x, s.y);
            em.cell_to_font(cx, cy).into()
        })
        .collect();
    let width = stroke.tool.nominal_width * em.units_per_em as f64;
    let centerline = simplify(&pts, SIMPLIFY_TOLERANCE);
    let expanded = match centerline.as_slice() {
        [] => return Outline::default(),
        // 제자리에서 찍은 점. 스트로커는 길이 0인 경로에서 아무것도 만들지 않는다.
        [p] => Circle::new(*p, width / 2.0).to_path(CURVE_TOLERANCE),
        [first, rest @ ..] => {
            let line = std::iter::once(PathEl::MoveTo(*first)).chain(rest.iter().map(|&p| PathEl::LineTo(p)));
            let style = kurbo::Stroke::new(width).with_caps(Cap::Round).with_join(Join::Round);
            kurbo::stroke(line, &style, &StrokeOpts::default(), CURVE_TOLERANCE)
        }
    };
    Outline { path: clockwise(to_quadratic(&expanded)) }
}

/// 겹받침 합성: 두 홑받침이 함께 차지하던 가로 범위를 반씩 나눠 앞은 왼쪽, 뒤는 오른쪽에 가로로만 줄여 둔다.
/// 세로 위치·크기는 그대로다. 양의 배율이라 윤곽 방향(시계 방향)이 유지된다.
pub fn side_by_side(front: &Outline, back: &Outline) -> Outline {
    let (f, b) = (front.path.bounding_box(), back.path.bounding_box());
    let (x0, x1) = (f.x0.min(b.x0), f.x1.max(b.x1));
    let mid = (x0 + x1) / 2.0;
    let fit = |o: &Outline, from: kurbo::Rect, to0: f64, to1: f64| {
        let scale = Affine::scale_non_uniform((to1 - to0) / from.width().max(1.0), 1.0);
        Outline { path: Affine::translate((to0, 0.0)) * scale * Affine::translate((-from.x0, 0.0)) * &o.path }
    };
    let mut out = fit(front, f, x0, mid);
    out.extend(fit(back, b, mid, x1));
    out
}

/// Ramer–Douglas–Peucker. 끝점은 남기고, 모든 점이 한곳에 모이면 점 하나만 남긴다.
fn simplify(pts: &[Point], tolerance: f64) -> Vec<Point> {
    let Some(&first) = pts.first() else { return Vec::new() };
    if pts.iter().all(|p| p.distance(first) <= tolerance) {
        return vec![first];
    }
    let mut keep = vec![false; pts.len()];
    keep[0] = true;
    keep[pts.len() - 1] = true;
    // 시작점으로 돌아오는 획(ㅇ)은 현의 길이가 0이라 `segment_distance`가 시작점까지의 거리로 가장 먼 점을 고른다.
    let mut stack = vec![(0, pts.len() - 1)];
    while let Some((a, b)) = stack.pop() {
        if b <= a + 1 {
            continue;
        }
        let (i, d) = (a + 1..b)
            .map(|i| (i, segment_distance(pts[i], pts[a], pts[b])))
            .max_by(|x, y| x.1.total_cmp(&y.1))
            .unwrap();
        if d > tolerance {
            keep[i] = true;
            stack.push((a, i));
            stack.push((i, b));
        }
    }
    pts.iter().zip(keep).filter_map(|(&p, k)| k.then_some(p)).collect()
}

fn segment_distance(p: Point, a: Point, b: Point) -> f64 {
    Line::new(a, b).nearest(p, 0.0).distance_sq.sqrt()
}

/// 3차 곡선을 TrueType 2차 곡선으로 바꾸고 윤곽을 모두 닫는다. 스트로커는 둥근 끝(`Cap::Round`)으로 끝난
/// 윤곽을 닫지 않는다.
fn to_quadratic(path: &BezPath) -> BezPath {
    fn close_open(out: &mut BezPath) {
        if !matches!(out.elements().last(), None | Some(PathEl::ClosePath)) {
            out.close_path();
        }
    }
    let mut out = BezPath::new();
    let mut last = Point::ORIGIN;
    for &el in path.elements() {
        match el {
            PathEl::MoveTo(_) => {
                close_open(&mut out);
                out.push(el);
            }
            PathEl::CurveTo(p1, p2, p3) => {
                for (_, _, q) in kurbo::CubicBez::new(last, p1, p2, p3).to_quads(CURVE_TOLERANCE) {
                    out.quad_to(q.p1, q.p2);
                }
            }
            _ => out.push(el),
        }
        if let Some(p) = el.end_point() {
            last = p;
        }
    }
    close_open(&mut out);
    out
}

/// TrueType 바깥 윤곽은 시계 방향이어야 한다. 방향이 섞이면 non-zero 규칙에서 겹친 부분이 비어 보인다.
fn clockwise(path: BezPath) -> BezPath {
    if path.area() > 0.0 {
        path.reverse_subpaths()
    } else {
        path
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ink_contract::*;

    const EM: EmBox = EmBox::DEFAULT;
    const WIDTH: f64 = 0.04;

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
            tool: ToolInfo { brush_id: "mono".into(), brush_version: 1, nominal_width: WIDTH },
            input_source: InputSource::Synthetic,
        }
    }

    /// 칸 좌표 점들을 촘촘히 이은 중심선.
    fn densify(corners: &[(f64, f64)], step: f64) -> Vec<(f64, f64)> {
        let mut out = vec![corners[0]];
        for w in corners.windows(2) {
            let (a, b) = (w[0], w[1]);
            let n = ((b.0 - a.0).hypot(b.1 - a.1) / step).ceil().max(1.0) as usize;
            out.extend((1..=n).map(|i| {
                let t = i as f64 / n as f64;
                (a.0 + (b.0 - a.0) * t, a.1 + (b.1 - a.1) * t)
            }));
        }
        out
    }

    /// 칸 가운데 반지름 0.25 원을 `turn` 바퀴만큼 도는 획.
    fn ring(turn: f64) -> Vec<(f64, f64)> {
        (0..=100)
            .map(|i| {
                let a = i as f64 / 100.0 * std::f64::consts::TAU * turn;
                (0.5 + 0.25 * a.cos(), 0.5 + 0.25 * a.sin())
            })
            .collect()
    }

    fn points(o: &Outline) -> usize {
        o.path.elements().iter().filter(|e| !matches!(e, PathEl::ClosePath)).count()
    }

    /// 격자 점마다 윤곽의 채움(nonzero)과 이상적 모노라인(중심선까지 거리 ≤ `r`)을 비교한다.
    /// 경계 ±2 unit 띠 밖에서 어긋나는 점 수를 돌려준다.
    fn mismatches(o: &Outline, samples: &[(f64, f64)], r: f64) -> usize {
        let center: Vec<Point> = samples.iter().map(|&(x, y)| EM.cell_to_font(x, y).into()).collect();
        // 일직선 위의 점만 빼서 거리 계산을 줄인다(0.01 unit은 비교 띠 2 unit보다 충분히 작다).
        let center = simplify(&center, 0.01);
        let distance = |p: Point| match center.as_slice() {
            [c] => p.distance(*c),
            _ => center.windows(2).map(|w| segment_distance(p, w[0], w[1])).fold(f64::INFINITY, f64::min),
        };
        let area = o.path.bounding_box().union(Circle::new(center[0], r).bounding_box()).inflate(10.0, 10.0);
        let mut bad = 0;
        for gx in (area.x0 as i32..=area.x1 as i32).step_by(2) {
            for gy in (area.y0 as i32..=area.y1 as i32).step_by(2) {
                let p = Point::new(gx as f64, gy as f64);
                let d = distance(p);
                if (d - r).abs() > 2.0 && (o.path.winding(p) != 0) != (d < r) {
                    bad += 1;
                }
            }
        }
        bad
    }

    #[test]
    fn matches_ideal_monoline_shape() {
        let cases: [(&str, Vec<(f64, f64)>); 6] = [
            ("직선", densify(&[(0.1, 0.5), (0.9, 0.5)], 0.003)),
            ("ㄱ 꺾임", densify(&[(0.2, 0.2), (0.8, 0.2), (0.8, 0.8)], 0.003)),
            ("ㄹ 지그재그", densify(&[(0.2, 0.2), (0.8, 0.2), (0.8, 0.4), (0.2, 0.4), (0.2, 0.6), (0.8, 0.6)], 0.003)),
            ("급한 되꺾임", densify(&[(0.2, 0.5), (0.8, 0.5), (0.25, 0.53)], 0.003)),
            ("ㅇ", ring(0.98)),
            ("점", vec![(0.5, 0.5)]),
        ];
        let r = WIDTH * EM.units_per_em as f64 / 2.0;
        for (name, samples) in cases {
            let o = stroke_outline(&stroke(&samples), EM);
            assert_eq!(mismatches(&o, &samples, r), 0, "{name}");
            // 검사가 실제로 모양을 구분하는지: 반지름이 조금만 달라도 어긋난다.
            assert!(mismatches(&o, &samples, r + 4.0) > 0, "{name}");
        }
    }

    #[test]
    fn hole_of_closed_loop_stays_empty() {
        let o = stroke_outline(&stroke(&ring(1.0)), EM);
        assert_eq!(o.path.winding(EM.cell_to_font(0.5, 0.5).into()), 0);
        assert_ne!(o.path.winding(EM.cell_to_font(0.75, 0.5).into()), 0);
    }

    #[test]
    fn dense_samples_are_simplified() {
        let o = stroke_outline(&stroke(&densify(&[(0.1, 0.5), (0.9, 0.5)], 0.004)), EM);
        assert!(points(&o) <= 20, "{}점", points(&o));
    }

    #[test]
    fn contours_are_clockwise_in_both_directions() {
        for pts in [[(0.1, 0.1), (0.5, 0.5)], [(0.5, 0.5), (0.1, 0.1)]] {
            let o = stroke_outline(&stroke(&pts), EM);
            assert_eq!(o.path.elements().iter().filter(|e| matches!(e, PathEl::MoveTo(_))).count(), 1);
            assert!(o.path.area() < 0.0);
        }
    }

    #[test]
    fn only_lines_and_quadratics() {
        let o = stroke_outline(&stroke(&[(0.2, 0.2), (0.8, 0.2), (0.8, 0.8)]), EM);
        assert!(o.path.elements().iter().all(|e| !matches!(e, PathEl::CurveTo(..))));
    }

    #[test]
    fn single_sample_becomes_dot() {
        let o = stroke_outline(&stroke(&[(0.5, 0.5)]), EM);
        assert!(!o.is_empty());
        assert!(o.path.area() < 0.0);
    }

    #[test]
    fn side_by_side_splits_the_shared_width() {
        // 같은 종성 자리에 겹쳐 쓴 두 홑받침(ㄱ·ㅅ 자리 대신 가로 획 두 개).
        let front = stroke_outline(&stroke(&[(0.2, 0.8), (0.8, 0.8)]), EM);
        let back = stroke_outline(&stroke(&[(0.3, 0.85), (0.7, 0.85)]), EM);
        let o = side_by_side(&front, &back);
        let (all, f, b) = (o.path.bounding_box(), front.path.bounding_box(), back.path.bounding_box());
        assert!((all.x0 - f.x0).abs() < 1e-9 && (all.x1 - f.x1).abs() < 1e-9, "합친 가로 범위를 벗어나지 않음");
        assert_eq!((all.y0, all.y1), (f.y0.min(b.y0), f.y1.max(b.y1)));
        let mid = (all.x0 + all.x1) / 2.0;
        let y = |cy: f64| EM.cell_to_font(0.0, cy).1;
        assert_ne!(o.path.winding((mid - 100.0, y(0.8)).into()), 0);
        assert_eq!(o.path.winding((mid + 100.0, y(0.8)).into()), 0, "앞 받침은 왼쪽 반에만");
        assert_ne!(o.path.winding((mid + 100.0, y(0.85)).into()), 0);
        assert_eq!(o.path.winding((mid - 100.0, y(0.85)).into()), 0, "뒤 받침은 오른쪽 반에만");
        assert!(o.path.area() < 0.0);
    }

    #[test]
    fn pressure_does_not_change_the_outline() {
        let mut with = stroke(&[(0.2, 0.2), (0.5, 0.4), (0.8, 0.3)]);
        let without = with.clone();
        for (i, s) in with.samples.iter_mut().enumerate() {
            s.pressure = Some(0.2 + 0.3 * i as f32);
        }
        assert_eq!(stroke_outline(&with, EM), stroke_outline(&without, EM));
    }
}
