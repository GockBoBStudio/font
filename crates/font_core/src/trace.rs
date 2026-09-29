//! 회색조 글자 이미지 → 닫힌 다각형(AI 생성 글자의 벡터화, `ai_font`).
//!
//! 픽셀 중심을 표본으로 한 marching squares다. 경계는 잉크 0.5 등고선을 두 표본 사이에서 선형 보간한 점을 잇는다.
//! 이미지 둘레에 흰 표본 한 줄을 덧대므로 모든 윤곽이 닫힌다. 선분마다 잉크를 왼쪽(수학 좌표로 보면 양의 방향)에 두어,
//! 바깥 윤곽은 넓이가 양수, 구멍은 음수가 된다. y를 뒤집어 폰트 단위로 옮기면 바깥 윤곽이 시계 방향(TrueType 관례)이다.

/// 잉크 판정 경계(0 흰색 ~ 1 검정).
const LEVEL: f64 = 0.5;

/// 픽셀 좌표(이미지 한 변 [0, size], y 아래) 다각형. 첫 점을 끝에 되풀이하지 않는다.
pub type Contour = Vec<(f64, f64)>;

/// `gray`는 한 변 `size`의 행 우선 회색조(0 검정 = 잉크, 255 흰색)다. 단순화 허용 오차 `tolerance`(픽셀)로 점을 줄이고
/// 넓이가 `min_area`(픽셀²)보다 작은 윤곽(생성 이미지의 잡티, 아주 작은 구멍)은 버린다.
pub fn trace(gray: &[u8], size: usize, tolerance: f64, min_area: f64) -> Vec<Contour> {
    assert_eq!(gray.len(), size * size, "이미지 크기");
    // 덧댄 표본 격자: (i, j)는 원래 픽셀 (i − 1, j − 1)이고 중심 좌표는 (i − 0.5, j − 0.5)다.
    let n = size + 2;
    // 칸마다 모서리 값을 여러 번 읽으므로 잉크 값은 한 번만 계산해 둔다.
    let mut grid = vec![0.0f64; n * n];
    for j in 1..n - 1 {
        for i in 1..n - 1 {
            grid[j * n + i] = 1.0 - gray[(j - 1) * size + (i - 1)] as f64 / 255.0;
        }
    }
    let ink = |i: usize, j: usize| grid[j * n + i];
    let pos = |i: usize, j: usize| (i as f64 - 0.5, j as f64 - 0.5);
    // 변 번호: 가로 변 (i, j)–(i+1, j)는 짝수, 세로 변 (i, j)–(i, j+1)은 홀수.
    let h = |i: usize, j: usize| (j * n + i) * 2;
    let v = |i: usize, j: usize| (j * n + i) * 2 + 1;
    let crossing = |a: (usize, usize), b: (usize, usize)| {
        let (va, vb) = (ink(a.0, a.1), ink(b.0, b.1));
        let t = (LEVEL - va) / (vb - va);
        let (pa, pb) = (pos(a.0, a.1), pos(b.0, b.1));
        (pa.0 + t * (pb.0 - pa.0), pa.1 + t * (pb.1 - pa.1))
    };

    // 시작 변 → (끝 변, 시작점). 교차점마다 들어오는 선분과 나가는 선분이 하나씩이다.
    let mut next: std::collections::HashMap<usize, (usize, (f64, f64))> = std::collections::HashMap::new();
    for j in 0..n - 1 {
        for i in 0..n - 1 {
            let corners = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]; // 좌상, 우상, 우하, 좌하
            let inside = corners.map(|(x, y)| ink(x, y) > LEVEL);
            if inside.iter().all(|&b| b) || inside.iter().all(|&b| !b) {
                continue;
            }
            // 칸의 변: 위, 오른쪽, 아래, 왼쪽. 각 변의 두 끝 모서리 번호.
            let edges = [(h(i, j), 0, 1), (v(i + 1, j), 1, 2), (h(i, j + 1), 3, 2), (v(i, j), 0, 3)];
            let cut: Vec<usize> = (0..4).filter(|&e| inside[edges[e].1] != inside[edges[e].2]).collect();
            let pairs: Vec<(usize, usize)> = if cut.len() == 2 {
                vec![(cut[0], cut[1])]
            } else {
                // 대각선 모서리만 잉크인 안장점. 칸 중심 값으로 두 잉크 모서리가 이어지는지 정한다.
                let center = corners.iter().map(|&(x, y)| ink(x, y)).sum::<f64>() / 4.0;
                if (center > LEVEL) == inside[0] {
                    vec![(0, 1), (2, 3)] // 좌상·우하가 이어짐: 우상·좌하 모서리를 잘라 낸다.
                } else {
                    vec![(3, 0), (1, 2)] // 좌상·우하가 끊김: 좌상·우하 모서리를 잘라 낸다.
                }
            };
            for (e1, e2) in pairs {
                let point = |e: usize| crossing(corners[edges[e].1], corners[edges[e].2]);
                let (a, b) = (point(e1), point(e2));
                // 기준 모서리: 이웃한 두 변이면 공유 모서리, 마주 보는 두 변이면 좌상 모서리(선분 한쪽에 있다).
                let shared = [edges[e1].1, edges[e1].2].into_iter().find(|&c| c == edges[e2].1 || c == edges[e2].2);
                let c = shared.unwrap_or(0);
                let pc = pos(corners[c].0, corners[c].1);
                let cross = (b.0 - a.0) * (pc.1 - a.1) - (b.1 - a.1) * (pc.0 - a.0);
                // 잉크가 선분의 양(왼쪽) 방향에 오게 한다.
                if (cross > 0.0) == inside[c] {
                    next.insert(edges[e1].0, (edges[e2].0, a));
                } else {
                    next.insert(edges[e2].0, (edges[e1].0, b));
                }
            }
        }
    }

    let mut starts: Vec<usize> = next.keys().copied().collect();
    starts.sort_unstable();
    let mut contours = Vec::new();
    for start in starts {
        let Some(&(mut to, first)) = next.get(&start) else { continue };
        next.remove(&start);
        let mut loop_pts = vec![first];
        while to != start {
            let Some((after, p)) = next.remove(&to) else { break };
            loop_pts.push(p);
            to = after;
        }
        let simplified = simplify_closed(&loop_pts, tolerance);
        if simplified.len() >= 3 && area(&simplified).abs() >= min_area {
            contours.push(simplified);
        }
    }
    contours
}

/// 신발끈 공식 넓이. 픽셀 좌표를 수학 좌표로 볼 때 반시계가 양수다.
pub fn area(contour: &[(f64, f64)]) -> f64 {
    let n = contour.len();
    (0..n)
        .map(|k| {
            let (a, b) = (contour[k], contour[(k + 1) % n]);
            a.0 * b.1 - b.0 * a.1
        })
        .sum::<f64>()
        / 2.0
}

/// 닫힌 다각형의 Ramer–Douglas–Peucker. 첫 점과 그에서 가장 먼 점으로 둘로 나눠 각각 줄인다.
fn simplify_closed(pts: &[(f64, f64)], tolerance: f64) -> Vec<(f64, f64)> {
    if pts.len() < 4 {
        return pts.to_vec();
    }
    let dist = |a: (f64, f64), b: (f64, f64)| ((a.0 - b.0).powi(2) + (a.1 - b.1).powi(2)).sqrt();
    let far = (1..pts.len()).max_by(|&a, &b| dist(pts[0], pts[a]).total_cmp(&dist(pts[0], pts[b]))).unwrap();
    let mut ring: Vec<(f64, f64)> = pts.to_vec();
    ring.push(pts[0]);
    let mut out = simplify_open(&ring[..=far], tolerance);
    out.pop();
    out.extend(simplify_open(&ring[far..], tolerance));
    out.pop(); // 끝점 = 첫 점
    out
}

fn simplify_open(pts: &[(f64, f64)], tolerance: f64) -> Vec<(f64, f64)> {
    let mut keep = vec![false; pts.len()];
    keep[0] = true;
    keep[pts.len() - 1] = true;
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

fn segment_distance(p: (f64, f64), a: (f64, f64), b: (f64, f64)) -> f64 {
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let len2 = dx * dx + dy * dy;
    let t = if len2 == 0.0 { 0.0 } else { (((p.0 - a.0) * dx + (p.1 - a.1) * dy) / len2).clamp(0.0, 1.0) };
    ((p.0 - a.0 - t * dx).powi(2) + (p.1 - a.1 - t * dy).powi(2)).sqrt()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// 한 변 `size`의 흰 이미지에 `ink(x, y)`인 픽셀만 검정.
    fn image(size: usize, ink: impl Fn(f64, f64) -> bool) -> Vec<u8> {
        (0..size * size).map(|k| if ink((k % size) as f64 + 0.5, (k / size) as f64 + 0.5) { 0 } else { 255 }).collect()
    }

    fn inside(contours: &[Contour], p: (f64, f64)) -> bool {
        // nonzero 규칙(TrueType과 같음)
        let mut winding = 0;
        for c in contours {
            for k in 0..c.len() {
                let (a, b) = (c[k], c[(k + 1) % c.len()]);
                if (a.1 <= p.1) != (b.1 <= p.1) {
                    let x = a.0 + (p.1 - a.1) / (b.1 - a.1) * (b.0 - a.0);
                    if x > p.0 {
                        winding += if b.1 > a.1 { 1 } else { -1 };
                    }
                }
            }
        }
        winding != 0
    }

    #[test]
    fn ring_keeps_its_hole_with_opposite_direction() {
        // ㅇ 같은 고리: 바깥 윤곽은 양, 구멍은 음의 넓이.
        let size = 64;
        let gray = image(size, |x, y| {
            let r = ((x - 32.0).powi(2) + (y - 32.0).powi(2)).sqrt();
            (12.0..20.0).contains(&r)
        });
        let contours = trace(&gray, size, 0.3, 2.0);
        assert_eq!(contours.len(), 2);
        let mut areas: Vec<f64> = contours.iter().map(|c| area(c)).collect();
        areas.sort_by(f64::total_cmp);
        assert!(areas[0] < 0.0 && areas[1] > 0.0, "{areas:?}");
        assert!(!inside(&contours, (32.0, 32.0)), "구멍이 막힘");
        assert!(inside(&contours, (32.0, 16.0)));
    }

    #[test]
    fn every_pixel_center_keeps_its_side() {
        // 굵은 획 몇 개와 모서리에 닿는 사각형. 단순화 오차보다 먼 픽셀은 모두 원래 쪽에 남는다.
        let size = 48;
        let ink = |x: f64, y: f64| {
            ((6.0..42.0).contains(&x) && (10.0..16.0).contains(&y))
                || ((20.0..27.0).contains(&x) && (10.0..44.0).contains(&y))
                || (x < 5.0 && y < 5.0)
                || ((x - 36.0).abs() + (y - 34.0).abs() < 7.0)
        };
        let contours = trace(&image(size, ink), size, 0.3, 0.5);
        let mut wrong = 0;
        for k in 0..size * size {
            let p = ((k % size) as f64 + 0.5, (k / size) as f64 + 0.5);
            if inside(&contours, p) != ink(p.0, p.1) {
                wrong += 1;
            }
        }
        assert!(wrong <= 4, "{wrong}개 픽셀이 반대쪽");
    }

    #[test]
    fn diagonal_saddle_is_closed() {
        // 대각선으로만 맞닿은 두 픽셀. 모든 윤곽이 닫혀야 한다(끝이 이어지지 않으면 점이 3개 미만이 되거나 남는다).
        let mut gray = vec![255u8; 16];
        gray[5] = 0;
        gray[10] = 0;
        let contours = trace(&gray, 4, 0.0, 0.0);
        assert!(!contours.is_empty());
        let total: f64 = contours.iter().map(|c| area(c)).sum();
        assert!(total > 0.0);
    }

    #[test]
    fn specks_are_dropped() {
        let mut gray = vec![255u8; 32 * 32];
        gray[5 * 32 + 5] = 0;
        assert!(trace(&gray, 32, 0.3, 2.0).is_empty());
    }
}
