//! 한 번에 쓴 음절의 획을 초·중·종성으로 나눈다(JAMO_PIPELINE 4절).
//!
//! 획 순서가 역할을 나눈다고 가정한다. 한 음절의 획은 `[초성][중성][종성]`처럼 순서상 이어진 구간이므로 분리는 획 사이
//! 경계를 고르는 문제다. 경계 후보마다 각 획이 맡은 역할 구역(`guide`)에서 얼마나 벗어났는지를 더해 가장 작은 후보를
//! 고른다. 구역은 안내 글자에 맞춰 칸을 넉넉히 나눈 것이라 필체가 조금 달라도 순서 제약이 나머지를 메운다.

use ink_contract::{Role, Stroke};

use crate::{guide::role_regions, guide::CellBox, jamo::Syllable};

/// 획 하나를 다시 찍는 점 수. 획 길이와 상관없이 같은 수라 짧은 획과 긴 획이 같은 무게를 갖는다.
const RESAMPLE: usize = 16;

/// 역할별 비용 `[L, V, T]`. 호 길이 기준으로 고르게 다시 찍은 점이 그 역할 구역에서 떨어진 거리(칸 한 변 비율)의 평균이다.
/// 구역 안이면 0이다. 받침 없는 음절의 T는 무한대다. 구역 표에 없는 음절이거나 점이 없으면 `None`.
pub fn role_costs(stroke: &Stroke) -> Option<[f64; 3]> {
    let regions = role_regions(char::from_u32(stroke.syllable)?)?;
    let points = resample(&stroke.cell_points().collect::<Vec<_>>())?;
    let cost = |boxes: &[CellBox]| {
        if boxes.is_empty() {
            return f64::INFINITY;
        }
        let far = |&(x, y): &(f64, f64)| {
            boxes
                .iter()
                .map(|b| (b.x0 - x).max(x - b.x1).max(0.0).hypot((b.y0 - y).max(y - b.y1).max(0.0)))
                .fold(f64::INFINITY, f64::min)
        };
        points.iter().map(far).sum::<f64>() / points.len() as f64
    };
    Some([cost(regions.l), cost(regions.v), cost(regions.t)])
}

/// 호 길이 기준으로 고르게 [`RESAMPLE`]개. 제자리에서 찍은 점은 그 점 하나를 되풀이한다.
fn resample(points: &[(f64, f64)]) -> Option<Vec<(f64, f64)>> {
    let first = *points.first()?;
    let mut acc = vec![0.0];
    for w in points.windows(2) {
        acc.push(acc.last().unwrap() + (w[1].0 - w[0].0).hypot(w[1].1 - w[0].1));
    }
    let total = *acc.last().unwrap();
    if total <= 0.0 {
        return Some(vec![first; RESAMPLE]);
    }
    let mut out = Vec::with_capacity(RESAMPLE);
    let mut k = 0;
    for i in 0..RESAMPLE {
        let d = total * i as f64 / (RESAMPLE - 1) as f64;
        while k + 2 < acc.len() && acc[k + 1] < d {
            k += 1;
        }
        let (a, b) = (points[k], points[k + 1]);
        let t = if acc[k + 1] > acc[k] { ((d - acc[k]) / (acc[k + 1] - acc[k])).clamp(0.0, 1.0) } else { 0.0 };
        out.push((a.0 + (b.0 - a.0) * t, a.1 + (b.1 - a.1) * t));
    }
    Some(out)
}

/// 자모의 표준 획수(교과서 필순). 흘려 쓰면 적어지므로 경계 비용에 약하게만 더한다.
const L_STROKES: [usize; 19] = [1, 2, 1, 2, 4, 3, 3, 4, 8, 2, 4, 1, 2, 4, 3, 2, 3, 4, 3];
const V_STROKES: [usize; 21] = [2, 3, 3, 4, 2, 3, 3, 4, 2, 4, 5, 3, 3, 2, 4, 5, 3, 3, 1, 2, 1];
const T_STROKES: [usize; 28] = [0, 1, 2, 3, 1, 3, 4, 2, 3, 4, 6, 7, 5, 6, 7, 6, 3, 4, 6, 2, 4, 1, 2, 3, 2, 3, 4, 3];

/// 표준 획수와 한 획 차이 날 때의 비용(칸 한 변 비율의 평균 거리와 같은 단위).
///
/// 경계 근처 획은 두 구역 비용 차이가 0.02–0.07이라 필체가 안내 글자보다 좁으면 앞 역할로 붙는다. 한 획을 경계 너머로
/// 옮기면 양쪽 획수 차이가 하나씩 반대로 움직이므로, 이 비용은 두 역할이 같은 방향으로 어긋날 때만 결과를 바꾼다.
/// 한 자모만 흘려 써서 획수가 적어도 경계를 끌어가지 않는다.
const STROKE_PRIOR: f64 = 0.05;

/// 음절의 역할별 표준 획수 `[L, V, T]`. 받침이 없으면 T는 0이다. 음절이 아니면 `None`.
pub fn expected_strokes(syllable: u32) -> Option<[usize; 3]> {
    let s = Syllable::decompose(syllable)?;
    Some([L_STROKES[s.l as usize], V_STROKES[s.v as usize], T_STROKES[s.t as usize]])
}

/// 고른 경계. `roles`는 획 순서대로의 역할이다.
#[derive(Debug, Clone, PartialEq)]
pub struct Segmentation {
    pub roles: Vec<Role>,
    /// 2위 후보와의 비용 차이. 후보가 하나뿐이면 무한대다. 작으면 확인을 권하는 데만 쓰며 확률이 아니다.
    pub margin: f64,
}

/// 획 순서대로의 역할 비용(`role_costs`)과 표준 획수(`expected_strokes`)로 경계를 고른다. `expected[2] == 0`이면 받침 없는 음절이다.
///
/// - `pinned`: 앞 획들의 고정 역할(막대로 고쳤거나 저장소에서 복원한 획). 이 획들은 그대로 두고 뒤 획만 나눈다.
/// - `complete = false`(쓰는 중): 앞 역할부터 채운다. 초성만, 초·중성만도 된다. 중간 역할을 건너뛰지는 않는다.
///   아직 획이 더 올 수 있는 마지막 역할은 표준 획수를 넘을 때만 획수 비용을 받는다.
/// - `complete = true`(음절을 마칠 때): 모든 역할에 획이 있어야 한다.
/// - 첫 획은 늘 초성이고, 역할마다 최대 획수(`max_strokes`)를 넘는 후보는 고르지 않는다.
///
/// 비용이 같으면 앞 역할에 획을 더 준다. 조건을 만족하는 후보가 없으면 `None`(획이 모자라거나 고정 역할이 막는다).
pub fn segment(costs: &[[f64; 3]], expected: [usize; 3], pinned: &[Role], complete: bool) -> Option<Segmentation> {
    let n = costs.len();
    let has_final = expected[2] > 0;
    let span = |r: usize, a: usize, b: usize| costs[a..b].iter().map(|c| c[r]).sum::<f64>();
    let prior = |counts: [usize; 3]| {
        let open = if complete { None } else { counts.iter().rposition(|&c| c > 0) };
        let off = (0..3).map(|r| match open {
            Some(o) if r >= o => counts[r].saturating_sub(expected[r]),
            _ => counts[r].abs_diff(expected[r]),
        });
        STROKE_PRIOR * off.sum::<usize>() as f64
    };
    let fits = |i: usize, j: usize| pinned.iter().enumerate().all(|(k, &p)| p == role_at(k, i, j));
    let limit = max_strokes(expected);

    // `capped`: 최대 획수를 넘는 후보를 뺀다. 반환은 (최소 비용, 경계 i, 경계 j, 2위 비용).
    let search = |capped: bool| {
        let mut best: Option<(f64, usize, usize)> = None;
        let mut second = f64::INFINITY;
        // 경계를 뒤에서부터 보므로 비용이 같으면 먼저 본(앞 역할에 획이 많은) 후보가 남는다.
        for i in (0..=n).rev() {
            for j in (i..=n).rev() {
                let counts = [i, j - i, n - j];
                if !has_final && counts[2] > 0 {
                    continue;
                }
                let [l, v, t] = counts;
                let ok = if complete {
                    l > 0 && v > 0 && (t > 0 || !has_final)
                } else {
                    (n == 0 || l > 0) && (t == 0 || v > 0)
                };
                if !ok || !fits(i, j) || (capped && (0..3).any(|r| counts[r] > limit[r])) {
                    continue;
                }
                let cost = span(0, 0, i) + span(1, i, j) + span(2, j, n) + prior(counts);
                match best {
                    Some((b, ..)) if cost >= b => second = second.min(cost),
                    _ => {
                        if let Some((b, ..)) = best {
                            second = second.min(b);
                        }
                        best = Some((cost, i, j));
                    }
                }
            }
        }
        best.map(|(cost, i, j)| (cost, i, j, second))
    };
    // 막대로 고정한 역할이나 덧쓴 획이 최대 획수를 넘으면 제한만 풀고 다시 고른다.
    let (cost, i, j, second) = search(true).or_else(|| search(false))?;
    Some(Segmentation { roles: (0..n).map(|k| role_at(k, i, j)).collect(), margin: second - cost })
}

/// 경계 `i`·`j`로 나눴을 때 `k`번째 획의 역할.
fn role_at(k: usize, i: usize, j: usize) -> Role {
    if k < i {
        Role::L
    } else if k < j {
        Role::V
    } else {
        Role::T
    }
}

/// 역할별 최대 획수. 모음은 곧은 획뿐이라 표준 획수를 넘지 않는다('김'에서 ㄱ·ㅣ 다음 획은 받침이다).
/// 자음은 모서리를 끊어 쓰기도 해서(ㅁ을 네 획) 한 획 더 둔다.
fn max_strokes(expected: [usize; 3]) -> [usize; 3] {
    let [l, v, t] = expected;
    [l + 1, v, if t > 0 { t + 1 } else { 0 }]
}

#[cfg(test)]
mod tests {
    use super::*;
    use ink_contract::*;
    use Role::{L, T, V};

    fn stroke(syllable: char, samples: &[(f64, f64)]) -> Stroke {
        Stroke {
            schema_version: SCHEMA_VERSION,
            stroke_id: "s".into(),
            sample_id: "x".into(),
            role: Role::L,
            syllable: syllable as u32,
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

    fn roles_of(syllable: char, strokes: &[&[(f64, f64)]], complete: bool) -> Vec<Role> {
        let costs: Vec<[f64; 3]> = strokes.iter().map(|s| role_costs(&stroke(syllable, s)).unwrap()).collect();
        segment(&costs, expected_strokes(syllable as u32).unwrap(), &[], complete).unwrap().roles
    }

    #[test]
    fn splits_strokes_written_in_order() {
        // 가: ㄱ 한 획, ㅏ 두 획.
        let ga: [&[(f64, f64)]; 3] =
            [&[(0.1, 0.2), (0.45, 0.2), (0.4, 0.8)], &[(0.75, 0.05), (0.75, 0.95)], &[(0.75, 0.5), (0.9, 0.5)]];
        assert_eq!(roles_of('가', &ga, true), [L, V, V]);
        // 쓰는 중에는 ㄱ만 쓴 상태도 된다.
        assert_eq!(roles_of('가', &ga[..1], false), [L]);
        // 고: ㄱ, ㅗ의 짧은 세로획과 긴 가로획.
        let go: [&[(f64, f64)]; 3] =
            [&[(0.2, 0.15), (0.8, 0.15), (0.75, 0.45)], &[(0.5, 0.6), (0.5, 0.75)], &[(0.1, 0.8), (0.9, 0.8)]];
        assert_eq!(roles_of('고', &go, true), [L, V, V]);
        // 곶: 고 + 받침 ㅈ(두 획).
        let gojs: [&[(f64, f64)]; 5] = [
            &[(0.25, 0.1), (0.75, 0.1), (0.7, 0.3)],
            &[(0.5, 0.38), (0.5, 0.48)],
            &[(0.1, 0.5), (0.9, 0.5)],
            &[(0.2, 0.68), (0.8, 0.68)],
            &[(0.5, 0.7), (0.25, 0.9), (0.8, 0.9)],
        ];
        assert_eq!(roles_of('곶', &gojs, true), [L, V, V, T, T]);
    }

    #[test]
    fn boundaries_respect_order_and_pins() {
        let c = |l: f64, v: f64, t: f64| [l, v, t];
        let costs = [c(0.0, 1.0, 1.0), c(1.0, 0.0, 1.0), c(0.0, 1.0, 0.0)];
        // 마지막 획은 초성 구역에 있어도 중성을 건너뛰어 초성으로 돌아가지 않는다.
        let s = segment(&costs, [1, 1, 1], &[], true).unwrap();
        assert_eq!(s.roles, [L, V, T]);
        // 받침 없는 음절에는 T가 없다.
        assert_eq!(segment(&costs, [1, 2, 0], &[], true).unwrap().roles, [L, V, V]);
        // 역할마다 획이 있어야 마칠 수 있다.
        assert_eq!(segment(&costs[..2], [1, 1, 1], &[], true), None);
        // 쓰는 중에는 초성만 있어도 된다. 중성 없이 종성만 생기지는 않는다.
        assert_eq!(segment(&[c(0.0, 1.0, 1.0)], [1, 1, 1], &[], false).unwrap().roles, [L]);
        assert_eq!(segment(&[c(0.0, 1.0, 1.0), c(1.0, 1.0, 0.0)], [2, 1, 1], &[], false).unwrap().roles, [L, L]);
        // 고정한 앞 획은 비용이 달라도 그대로 둔다.
        let vowels = [c(0.0, 1.0, 1.0), c(1.0, 0.0, 1.0), c(1.0, 0.0, 1.0)];
        assert_eq!(segment(&vowels, [1, 2, 0], &[], false).unwrap().roles, [L, V, V]);
        assert_eq!(segment(&vowels, [1, 2, 0], &[L, L], false).unwrap().roles, [L, L, V]);
        // 비용이 같으면 앞 역할에 획을 준다.
        assert_eq!(segment(&[c(0.0, 0.0, 0.0); 3], [1, 1, 0], &[], true).unwrap().roles, [L, L, V]);
        assert_eq!(segment(&[], [1, 1, 1], &[], false).unwrap().roles, []);
        assert!(s.margin > 0.0);
    }

    #[test]
    fn stroke_counts_pull_boundary_only_when_both_roles_disagree() {
        let c = |l: f64, v: f64| [l, v, f64::INFINITY];
        // 실기기 '가': 안내 글자보다 좁게 써서 ㅏ 세로획이 초성 구역 안에 들어왔다. 구역 비용만으로는 LLV.
        let ga = [c(0.0, 0.202), c(0.0, 0.021), c(0.124, 0.002)];
        let expected = expected_strokes('가' as u32).unwrap();
        assert_eq!(expected, [1, 2, 0]);
        assert_eq!(segment(&ga, expected, &[], true).unwrap().roles, [L, V, V]);
        // 쓰는 중에도 ㄱ 다음 세로획은 중성이다.
        assert_eq!(segment(&ga[..2], expected, &[], false).unwrap().roles, [L, V]);
        // ㄱ을 두 획으로 흘려 써도(초성 획수만 다름) 구역 비용이 분명하면 그대로다.
        let two = [c(0.0, 0.3), c(0.0, 0.2), c(0.2, 0.0), c(0.1, 0.0)];
        assert_eq!(segment(&two, expected, &[], true).unwrap().roles, [L, L, V, V]);
    }

    #[test]
    fn vowel_never_exceeds_its_stroke_count() {
        let c = |l: f64, v: f64, t: f64| [l, v, t];
        let expected = expected_strokes('김' as u32).unwrap();
        assert_eq!(expected, [1, 1, 3]);
        // ㄱ, ㅣ 다음 획이 중성·종성 구역 경계에 걸쳐도 ㅣ는 한 획뿐이라 받침이다.
        let gim = [c(0.0, 0.2, 0.3), c(0.2, 0.0, 0.3), c(0.1, 0.0, 0.05)];
        assert_eq!(segment(&gim, expected, &[], false).unwrap().roles, [L, V, T]);
        // 막대로 ㅣ를 두 획으로 고정하면 제한을 풀고 고정을 따른다.
        assert_eq!(segment(&gim, expected, &[L, V, V], false).unwrap().roles, [L, V, V]);
    }

    #[test]
    fn unknown_syllable_has_no_costs() {
        assert_eq!(role_costs(&stroke('뷁', &[(0.5, 0.5)])), None);
        assert!(role_costs(&stroke('가', &[(0.5, 0.5)])).unwrap()[2].is_infinite());
    }
}
