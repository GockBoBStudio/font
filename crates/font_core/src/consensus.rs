//! 슬롯의 후보 조각끼리 얼마나 닮았는지(일치도)와 중앙값 후보 고르기(조각 방식의 「이 슬롯의 후보가 전부 나쁜가」 신호).
//!
//! `ml/handwriting/pq_slot_lib.py`(`norm`·`agreement`)를 옮긴 것이다. 같은 입력에서 같은 점수를 낸다(`fixtures/split/agree_golden.json`).
//! 후보 조각마다 (선택: 2픽셀 굵힘) 잉크 상자로 잘라 32×32로 줄여(Pillow 9.5 bicubic, 128 초과가 잉크) 이진 마스크로 만들고,
//! 후보 점수 = 다른 후보와의 IoU 평균, 슬롯 점수 = 후보 점수의 평균, 중앙값 후보 = 후보 점수가 가장 큰 후보(같으면 앞).
//! 후보가 2개 미만이면 일치도가 없다(`None`).

use crate::dm_input::{resize_pillow, Filter};

/// 줄인 한 변.
pub const NORM: usize = 32;

/// 일치도 결과.
#[derive(Debug, Clone, PartialEq)]
pub struct Agreement {
    /// 후보마다 다른 후보와의 IoU 평균.
    pub per: Vec<f64>,
    /// `per`의 평균.
    pub score: f64,
    /// `per`가 가장 큰 후보(같으면 앞).
    pub medoid: usize,
}

/// scipy `binary_dilation(iterations=n)`(십자 구조)과 같다. 이미지 밖은 비어 있다.
fn dilate(p: &[bool], size: usize, iterations: usize) -> Vec<bool> {
    let mut cur = p.to_vec();
    for _ in 0..iterations {
        let mut next = cur.clone();
        for y in 0..size {
            for x in 0..size {
                if cur[y * size + x] {
                    continue;
                }
                next[y * size + x] = (x > 0 && cur[y * size + x - 1])
                    || (x + 1 < size && cur[y * size + x + 1])
                    || (y > 0 && cur[(y - 1) * size + x])
                    || (y + 1 < size && cur[(y + 1) * size + x]);
            }
        }
        cur = next;
    }
    cur
}

/// 조각을 잉크 상자로 잘라 32×32 이진 마스크로 만든다. 잉크가 없으면 `None`.
pub fn norm(piece: &[bool], size: usize, dilate_iterations: usize) -> Option<Vec<bool>> {
    assert_eq!(piece.len(), size * size, "조각 크기");
    let p = if dilate_iterations > 0 { dilate(piece, size, dilate_iterations) } else { piece.to_vec() };
    let (mut x0, mut x1, mut y0, mut y1) = (usize::MAX, 0, usize::MAX, 0);
    for (i, _) in p.iter().enumerate().filter(|(_, &on)| on) {
        let (x, y) = (i % size, i / size);
        (x0, x1, y0, y1) = (x0.min(x), x1.max(x + 1), y0.min(y), y1.max(y + 1));
    }
    if x1 == 0 {
        return None;
    }
    let (w, h) = (x1 - x0, y1 - y0);
    let mut crop = vec![0u8; w * h];
    for y in 0..h {
        for x in 0..w {
            crop[y * w + x] = if p[(y0 + y) * size + x0 + x] { 255 } else { 0 };
        }
    }
    Some(resize_pillow(&crop, w, h, NORM, NORM, Filter::Bicubic).iter().map(|&v| v > 127).collect())
}

fn iou(a: &[bool], b: &[bool]) -> f64 {
    let inter = a.iter().zip(b).filter(|(&x, &y)| x && y).count();
    let union = a.iter().zip(b).filter(|(&x, &y)| x || y).count();
    inter as f64 / union.max(1) as f64
}

/// 후보 조각들(모두 한 변 `size`)의 일치도. 후보가 2개 미만이거나 잉크 없는 조각이 있으면 `None`.
pub fn agreement(pieces: &[Vec<bool>], size: usize, dilate_iterations: usize) -> Option<Agreement> {
    if pieces.len() < 2 {
        return None;
    }
    let ns: Vec<Vec<bool>> = pieces.iter().map(|p| norm(p, size, dilate_iterations)).collect::<Option<_>>()?;
    let per: Vec<f64> = (0..ns.len())
        .map(|i| {
            let others: Vec<f64> = (0..ns.len()).filter(|&j| j != i).map(|j| iou(&ns[i], &ns[j])).collect();
            others.iter().sum::<f64>() / others.len() as f64
        })
        .collect();
    let score = per.iter().sum::<f64>() / per.len() as f64;
    let medoid = per.iter().enumerate().fold(0, |best, (i, &v)| if v > per[best] { i } else { best });
    Some(Agreement { per, score, medoid })
}

/// 슬롯 판정 기준. 값은 사람 라벨(`pq_slot_decide.py`)로 정한다.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Thresholds {
    /// 슬롯 일치도가 이 값 이상이면 AI 조각을 쓴다.
    pub slot_score: f64,
}

/// 슬롯 하나를 어떻게 채울지.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Decision {
    /// 중앙값 후보(인덱스)의 조각으로 채운다.
    Use(usize),
    /// 믿을 수 없으니 사용자에게 써 달라고 한다.
    AskUser,
}

/// 일치도로 슬롯을 판정한다. 일치도가 없으면(후보 1개 이하·빈 조각) 믿을 근거가 없으므로 `AskUser`다.
/// 후보 1개 슬롯을 다른 신호(슬롯 간 일치도)로 구제할지는 호출하는 쪽이 정한다.
pub fn decide(agreement: Option<&Agreement>, t: Thresholds) -> Decision {
    match agreement {
        Some(a) if a.score >= t.slot_score => Decision::Use(a.medoid),
        _ => Decision::AskUser,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decide_uses_medoid_above_threshold_else_asks() {
        let a = Agreement { per: vec![0.5, 0.9, 0.7], score: 0.7, medoid: 1 };
        assert_eq!(decide(Some(&a), Thresholds { slot_score: 0.6 }), Decision::Use(1));
        assert_eq!(decide(Some(&a), Thresholds { slot_score: 0.7 }), Decision::Use(1));
        assert_eq!(decide(Some(&a), Thresholds { slot_score: 0.8 }), Decision::AskUser);
        assert_eq!(decide(None, Thresholds { slot_score: 0.0 }), Decision::AskUser);
    }

    fn square(size: usize, x0: usize, y0: usize, w: usize, h: usize) -> Vec<bool> {
        (0..size * size).map(|i| (x0..x0 + w).contains(&(i % size)) && (y0..y0 + h).contains(&(i / size))).collect()
    }

    #[test]
    fn identical_pieces_agree_fully() {
        let a = square(64, 10, 10, 20, 30);
        let r = agreement(&[a.clone(), a.clone(), a], 64, 0).unwrap();
        assert!((r.score - 1.0).abs() < 1e-12);
        assert_eq!(r.medoid, 0);
    }

    #[test]
    fn single_or_empty_candidate_has_no_agreement() {
        let a = square(64, 10, 10, 20, 30);
        assert!(agreement(std::slice::from_ref(&a), 64, 0).is_none());
        assert!(agreement(&[a, vec![false; 64 * 64]], 64, 0).is_none());
    }

    #[test]
    fn outlier_is_not_the_medoid_and_lowers_the_score() {
        let or = |a: Vec<bool>, b: Vec<bool>| a.iter().zip(&b).map(|(&x, &y)| x || y).collect::<Vec<bool>>();
        // 같은 잉크 상자(잘라서 늘리므로 비율은 사라진다)에 안은 다른 모양: ㄴ 대 ㅗ
        let el = or(square(64, 10, 10, 6, 30), square(64, 10, 34, 24, 6));
        let tee = or(square(64, 10, 34, 24, 6), square(64, 20, 10, 6, 30));
        let r = agreement(&[tee.clone(), el.clone(), el], 64, 0).unwrap();
        assert_ne!(r.medoid, 0);
        assert!(r.score < 0.8, "{}", r.score);
    }

    #[test]
    fn aspect_ratio_is_lost_by_the_crop() {
        // 파이썬 norm과 같다: 속이 찬 사각형은 상자로 잘라 32×32로 늘리므로 비율과 상관없이 같다.
        let a = square(64, 10, 10, 20, 30);
        let b = square(64, 5, 40, 40, 6);
        assert_eq!(norm(&a, 64, 0), norm(&b, 64, 0));
    }

    #[test]
    fn dilation_grows_by_cross_neighbours() {
        let one = square(5, 2, 2, 1, 1);
        let d = dilate(&one, 5, 1);
        assert_eq!(d.iter().filter(|&&v| v).count(), 5); // 십자
        assert_eq!(dilate(&one, 5, 2).iter().filter(|&&v| v).count(), 13); // 마름모
    }
}
