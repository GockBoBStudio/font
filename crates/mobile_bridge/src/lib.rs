//! Swift/Kotlin에서 부르는 얇은 UniFFI 바인딩.
//!
//! 호출 계약:
//! - 펜 샘플을 실시간으로 왕복시키지 않는다. 확정된 획만 `CommandEnvelope`로 넘긴다.
//! - 모든 호출은 동기이며 호출한 스레드를 막는다. 네이티브 쪽이 저장은 직렬 큐,
//!   생성은 별도 작업 큐에서 부른다. 메인 스레드·입력 콜백에서 부르지 않는다.
//! - 버퍼 소유권: `Vec<u8>`·`String`·Record는 경계를 넘을 때 복사된다. 반환값은 호출자가 소유하고
//!   Rust 쪽에 남는 참조는 없다.
//! - `StoreHandle`은 참조 계수 객체다. Swift는 마지막 참조가 사라질 때, Kotlin은 `close()`/`use {}`로
//!   해제한다. 해제 전까지 저장소 디렉터리의 배타 잠금이 유지된다.
//! - 오류는 `BridgeError`로 전달되며 Swift `throws` / Kotlin 예외가 된다. 메시지에 획·파일 내용을 넣지 않는다.

use std::sync::{Arc, Mutex};

use ink_contract::{Affine2D, CommandEnvelope, Role, Stroke, SyllableLayout};

uniffi::setup_scaffolding!();

#[derive(Debug, thiserror::Error, uniffi::Error)]
pub enum BridgeError {
    /// 명령의 리비전이 저장소와 다르다. 호출자는 현재 리비전으로 다시 봉투를 만든다.
    #[error("stale revision: expected {expected}, actual {actual}")]
    StaleRevision { expected: u64, actual: u64 },
    /// 명령이 가리키는 획이 없거나 이미 되돌렸다. 다시 시도해도 같은 결과다.
    #[error("target not found: {id}")]
    TargetNotFound { id: String },
    #[error("store: {detail}")]
    Store { detail: String },
    #[error("font: {detail}")]
    Font { detail: String },
    /// 필요한 자모를 모두 갖춘 음절이 아직 없다. 폰트 오류가 아니라 작성이 더 필요한 상태.
    #[error("nothing to generate yet")]
    NothingToGenerate,
    /// AI 생성 서버 응답을 읽지 못했다(`font_core::ai_font::parse_images`).
    #[error("ai response: {detail}")]
    AiResponse { detail: String },
    /// 이 생성 작업보다 새로운 리비전의 TTF가 이미 게시돼 있어 결과를 버렸다. 최신 결과를 쓰면 된다.
    #[error("superseded by revision {current}")]
    Superseded { current: u64 },
}

impl From<project_store::StoreError> for BridgeError {
    fn from(e: project_store::StoreError) -> Self {
        match e {
            project_store::StoreError::StaleRevision { expected, actual } => Self::StaleRevision { expected, actual },
            project_store::StoreError::TargetNotFound(id) => Self::TargetNotFound { id },
            e => Self::Store { detail: e.to_string() },
        }
    }
}

impl From<font_core::ttf::TtfError> for BridgeError {
    fn from(e: font_core::ttf::TtfError) -> Self {
        Self::Font { detail: e.to_string() }
    }
}

impl From<font_core::ai_font::AiFontError> for BridgeError {
    fn from(e: font_core::ai_font::AiFontError) -> Self {
        match e {
            font_core::ai_font::AiFontError::NothingToMap => Self::NothingToGenerate,
            font_core::ai_font::AiFontError::Format(detail) => Self::AiResponse { detail },
            font_core::ai_font::AiFontError::Ttf(e) => e.into(),
        }
    }
}

impl From<font_core::dm_input::DmInputError> for BridgeError {
    fn from(e: font_core::dm_input::DmInputError) -> Self {
        match e {
            font_core::dm_input::DmInputError::NoSyllables => Self::NothingToGenerate,
            e => Self::Font { detail: e.to_string() },
        }
    }
}

/// 기기 안 AI 생성 입력: `StoreHandle::written_font`의 TTF → 참고 이미지·좌표 변환·만들 글자(`font_core::dm_input`).
/// 형식은 `DmInput::to_bytes`(ml/ondevice/make_input.py의 `dm_input.bin`과 같음).
#[uniffi::export]
pub fn dm_input(ttf: Vec<u8>) -> Result<Vec<u8>, BridgeError> {
    Ok(font_core::dm_input::prepare(&ttf)?.to_bytes())
}

/// 분할 모델 입력(채널 우선 f32, [4,size,size])을 little-endian 바이트로 돌려준다(`font_core::split::seg_input`).
/// `pixels`는 한 변 `size`의 행 우선 회색조(0 검정). 잉크가 없거나 음절이 아니면 `None`.
#[uniffi::export]
pub fn seg_input(pixels: Vec<u8>, size: u32, codepoint: u32) -> Option<Vec<u8>> {
    let size = size as usize;
    if pixels.len() != size * size {
        return None;
    }
    let ch = char::from_u32(codepoint)?;
    let input = font_core::split::seg_input(&pixels, size, ch)?;
    Some(input.iter().flat_map(|v| v.to_le_bytes()).collect())
}

/// 응답(`DMF1`)을 한 번만 읽어 두고 분할 모델 입력을 묶음별로 만든다. 묶음마다 응답을 다시 읽으면 수십 MB를 반복해 읽게 된다.
/// 호스트는 다 쓰면 `close()`/`use {}`로 놓는다(응답 이미지 수십 MB를 들고 있다).
#[derive(uniffi::Object)]
pub struct SegSession {
    images: font_core::ai_font::GlyphImages,
    index: std::collections::HashMap<char, usize>,
}

#[uniffi::export]
impl SegSession {
    #[uniffi::constructor]
    pub fn new(response: Vec<u8>) -> Result<Arc<Self>, BridgeError> {
        let images = font_core::ai_font::parse_images(&response)?;
        let index = images.glyphs.iter().enumerate().map(|(i, (c, _))| (*c, i)).collect();
        Ok(Arc::new(Self { images, index }))
    }

    /// `codepoints`(`StoreHandle::seg_plan`)의 분할 모델 입력. 한꺼번에 많이 받으면 메모리를 많이 쓰므로 작은 묶음으로 부른다.
    pub fn inputs(&self, codepoints: Vec<u32>) -> Vec<SegRequest> {
        codepoints
            .into_iter()
            .filter_map(|cp| {
                let (ch, px) = &self.images.glyphs[*self.index.get(&char::from_u32(cp)?)?];
                let input = font_core::split::seg_input(px, self.images.size, *ch)?;
                Some(SegRequest { codepoint: cp, input: input.iter().flat_map(|v| v.to_le_bytes()).collect() })
            })
            .collect()
    }
}

/// 슬롯 하나의 후보 조각들. 조각은 한 변 `size`의 행 우선 마스크(0이 아니면 잉크)다.
#[derive(Debug, Clone, uniffi::Record)]
pub struct SlotCandidates {
    pub slot: String,
    pub size: u32,
    pub pieces: Vec<Vec<u8>>,
}

/// 슬롯 판정. `use_ai`가 거짓이면 사용자에게 써 달라고 해야 한다(`medoid`는 `use_ai`일 때만 의미 있다).
#[derive(Debug, Clone, uniffi::Record)]
pub struct SlotVerdict {
    pub slot: String,
    /// 슬롯 일치도. 후보가 2개 미만이거나 빈 조각이 있으면 `None`.
    pub score: Option<f64>,
    pub medoid: Option<u32>,
    pub use_ai: bool,
}

/// 슬롯마다 일치도로 AI 조각을 쓸지 정한다(`font_core::consensus`). `slot_score` 이상이면 쓰고, `dilate`는 굵히는 픽셀 수.
/// `use_ai`가 거짓인 슬롯의 목록이 「써 주세요」 목록이다.
#[uniffi::export]
pub fn judge_slots(slots: Vec<SlotCandidates>, slot_score: f64, dilate: u32) -> Vec<SlotVerdict> {
    use font_core::consensus::{agreement, decide, Decision, Thresholds};
    slots
        .into_iter()
        .map(|s| {
            let size = s.size as usize;
            let pieces: Vec<Vec<bool>> = s.pieces.iter().map(|p| p.iter().map(|&v| v != 0).collect()).collect();
            let valid = pieces.iter().all(|p| p.len() == size * size);
            let a = if valid { agreement(&pieces, size, dilate as usize) } else { None };
            let d = decide(a.as_ref(), Thresholds { slot_score });
            SlotVerdict {
                slot: s.slot,
                score: a.as_ref().map(|a| a.score),
                medoid: match d {
                    Decision::Use(i) => Some(i as u32),
                    Decision::AskUser => None,
                },
                use_ai: matches!(d, Decision::Use(_)),
            }
        })
        .collect()
}

/// 호스트가 만드는 `Stroke`·`CommandEnvelope`의 `schema_version`. 리터럴로 쓰지 않는다.
#[uniffi::export]
pub fn schema_version() -> u32 {
    ink_contract::SCHEMA_VERSION
}

#[derive(Debug, Clone, Copy, uniffi::Record)]
pub struct Point {
    pub x: f64,
    pub y: f64,
}

/// `Affine2D` 적용. 변환 규약을 호스트에서 다시 구현하지 않게 한다(테스트·디버그용, 입력 경로에서 부르지 않는다).
#[uniffi::export]
pub fn affine_apply(m: Affine2D, x: f64, y: f64) -> Point {
    let (x, y) = m.apply(x, y);
    Point { x, y }
}

#[derive(Debug, Clone, uniffi::Record)]
pub struct Decomposed {
    pub l: u8,
    pub v: u8,
    pub t: u8,
    pub layout: SyllableLayout,
    /// 표시용 호환 자모. 내부 식별에는 인덱스를 쓴다.
    pub l_char: String,
    pub v_char: String,
    pub t_char: Option<String>,
}

/// 폰트가 글자를 가진(cmap) 글자들의 코드 포인트(순서 있음). 읽을 수 없는 폰트면 빈 목록이다.
/// 검수 화면이 앱을 다시 켠 뒤에도 어느 글자를 만들지 못했는지 알아내는 데 쓴다.
#[uniffi::export]
pub fn font_chars(ttf: Vec<u8>) -> Vec<u32> {
    font_core::ttf::validate(&ttf).map(|v| v.mapped.into_iter().map(|c| c as u32).collect()).unwrap_or_default()
}

/// 글자의 초·중·종성 슬롯 번호(글자마다 세 칸씩 이어 붙이고, 없으면 -1). 같은 슬롯이면 글자가 달라도 번호가 같다.
/// 완성형 음절이 아닌 글자는 세 칸 모두 -1이다.
#[uniffi::export]
pub fn slot_ids_of(codepoints: Vec<u32>) -> Vec<i32> {
    codepoints
        .into_iter()
        .flat_map(|cp| {
            let ids = font_core::jamo::Syllable::decompose(cp)
                .map(font_core::coverage::syllable_slot_ids)
                .unwrap_or_default();
            ids.map(|id| id.map_or(-1, |i| i as i32))
        })
        .collect()
}

/// 완성형 음절이 아니면 `None`.
#[uniffi::export]
pub fn decompose(codepoint: u32) -> Option<Decomposed> {
    use font_core::jamo::{L_CHARS, T_CHARS, V_CHARS};
    font_core::jamo::Syllable::decompose(codepoint).map(|s| Decomposed {
        l: s.l,
        v: s.v,
        t: s.t,
        layout: s.layout(),
        l_char: L_CHARS[s.l as usize].to_string(),
        v_char: V_CHARS[s.v as usize].to_string(),
        t_char: T_CHARS[s.t as usize].map(String::from),
    })
}

/// 음절 칸 [0,1]² 위 사각형(y 아래). `font_core::guide::CellBox`.
#[derive(Debug, Clone, Copy, uniffi::Record)]
pub struct GuideBox {
    pub x0: f64,
    pub y0: f64,
    pub x1: f64,
    pub y1: f64,
}

/// 작성 화면에서 `role`의 안내 구역(`font_core::guide`). 섞임 배치 중성은 사각형 2개, 받침 없는 음절의 종성은 빈 목록이다.
/// 표에 없는 음절은 `None`이며, 안내 글꼴에도 없으므로 호스트는 흐린 안내 글자를 그리지 않는다.
#[uniffi::export]
pub fn guide_regions(codepoint: u32, role: Role) -> Option<Vec<GuideBox>> {
    let r = font_core::guide::role_regions(char::from_u32(codepoint)?)?;
    Some(r.get(role).iter().map(|b| GuideBox { x0: b.x0, y0: b.y0, x1: b.x1, y1: b.y1 }).collect())
}

/// 획 하나의 역할별 비용(`font_core::segment::role_costs`). 받침 없는 음절의 `t`는 무한대다.
#[derive(Debug, Clone, Copy, uniffi::Record)]
pub struct RoleCosts {
    pub l: f64,
    pub v: f64,
    pub t: f64,
}

/// 획 순서대로의 역할과 2위 후보와의 비용 차이(`font_core::segment::Segmentation`).
#[derive(Debug, Clone, uniffi::Record)]
pub struct StrokeSegmentation {
    pub roles: Vec<Role>,
    pub margin: f64,
}

/// 한 번에 쓴 획의 역할 비용. 획을 확정할 때 한 번 계산해 둔다. 구역 표에 없는 음절이거나 점이 없으면 `None`.
#[uniffi::export]
pub fn role_costs(stroke: Stroke) -> Option<RoleCosts> {
    let [l, v, t] = font_core::segment::role_costs(&stroke)?;
    Some(RoleCosts { l, v, t })
}

/// 획 순서대로의 비용과 음절의 표준 획수로 초·중·종성 경계를 고른다(`font_core::segment::segment`).
/// 음절이 아니거나 조건에 맞는 경계가 없으면 `None`.
#[uniffi::export]
pub fn segment_strokes(
    costs: Vec<RoleCosts>,
    syllable: u32,
    pinned: Vec<Role>,
    complete: bool,
) -> Option<StrokeSegmentation> {
    let costs: Vec<[f64; 3]> = costs.iter().map(|c| [c.l, c.v, c.t]).collect();
    let expected = font_core::segment::expected_strokes(syllable)?;
    let s = font_core::segment::segment(&costs, expected, &pinned, complete)?;
    Some(StrokeSegmentation { roles: s.roles, margin: s.margin })
}

/// 진행 표시·보완 요청에 쓰는 그룹 이름. 예: `A`, `E·보완`, `X·실험`.
fn group_label(id: char, kind: Option<&str>) -> String {
    match kind {
        Some(kind) => format!("{id}·{kind}"),
        None => id.to_string(),
    }
}

fn supplementary_label(id: char, supplementary: bool) -> String {
    group_label(id, supplementary.then_some("보완"))
}

/// 작성 표본 그룹 하나. 음절은 작성 순서의 코드 포인트다.
#[derive(Debug, Clone, uniffi::Record)]
pub struct SampleGroupInfo {
    pub id: String,
    /// 진행 표시용 이름(예: `E·보완`).
    pub label: String,
    pub syllables: Vec<u32>,
    /// 세로 배치 받침 보완 그룹(M).
    pub supplementary: bool,
}

/// 작성 표본 목록(A–L 기본, M 보완). 앱은 이 순서대로 작성 화면을 연다.
#[uniffi::export]
pub fn sample_groups() -> Vec<SampleGroupInfo> {
    font_core::coverage::sample_groups()
        .into_iter()
        .map(|g| SampleGroupInfo {
            id: g.id.to_string(),
            label: supplementary_label(g.id, g.supplementary),
            syllables: g.syllables.iter().map(|s| s.codepoint()).collect(),
            supplementary: g.supplementary,
        })
        .collect()
}

/// AI 생성(공개 DM-Font)의 참고 36자(`font_core::coverage::AI_REFERENCES`). 앱의 기본 작성 목록이다(TODO 0단계).
#[uniffi::export]
pub fn ai_reference_group() -> SampleGroupInfo {
    SampleGroupInfo {
        id: "R".into(),
        label: group_label('R', Some("AI 참고")),
        syllables: font_core::coverage::ai_reference_samples().iter().map(|s| s.codepoint()).collect(),
        supplementary: false,
    }
}

/// 시작 전에 알리는 작성량. 예: `모두 236자(기본 228 + 받침 보완 8)`.
/// 생성은 규칙을 쓰지 않으므로(`font_core::glyphs::generate`) 받침 보완도 필수라 합계를 먼저 쓴다.
#[uniffi::export]
pub fn sample_summary() -> String {
    let (supplement, base): (Vec<_>, Vec<_>) =
        font_core::coverage::sample_groups().into_iter().partition(|g| g.supplementary);
    let count = |groups: &[font_core::coverage::SampleGroup]| groups.iter().map(|g| g.syllables.len()).sum::<usize>();
    let (base, supplement) = (count(&base), count(&supplement));
    format!("모두 {}자(기본 {base} + 받침 보완 {supplement})", base + supplement)
}

/// 한 음절을 다시 쓰면 함께 바뀌는 글자. `count`는 전체 수, `samples`는 미리보기로 보여 줄 대표(코드 포인트 순으로 고르게 뽑음).
#[derive(Debug, Clone, uniffi::Record)]
pub struct AffectedGlyphs {
    pub count: u32,
    pub samples: Vec<u32>,
}

/// 고치기가 모델 없이 조합만 다시 하도록 보관하는 AI 응답의 산출물 종류.
const AI_RESPONSE_KIND: &str = "ai_response";
/// 분할 모델 판이 고른 조각(`font_core::ai_font::encode_choices`). 같은 응답의 것일 때만 쓴다.
const AI_SEG_KIND: &str = "ai_seg";
/// 검수 화면용 역할별 폰트 묶음(초·중·종성). 한 파일이라 한 번에 게시되고, 머리에 짝인 TTF의 해시가 있어 그 TTF와 같을 때만 쓴다.
const REVIEW_ROLES_KIND: &str = "review_roles";
const REVIEW_ROLES_MAGIC: &[u8; 4] = b"RVRF";

/// `RVRF`, 짝인 TTF 해시(u64), 폰트 3개마다 길이(u32)와 바이트. little-endian.
fn pack_role_fonts(ttf: &[u8], fonts: &[Vec<u8>]) -> Vec<u8> {
    let mut out = REVIEW_ROLES_MAGIC.to_vec();
    out.extend_from_slice(&font_core::ai_font::response_hash(ttf).to_le_bytes());
    for font in fonts {
        out.extend_from_slice(&(font.len() as u32).to_le_bytes());
        out.extend_from_slice(font);
    }
    out
}

/// `pack_role_fonts`의 역. 짝인 TTF가 `ttf`가 아니거나 형식이 맞지 않으면 `None`.
fn unpack_role_fonts(bytes: &[u8], ttf: &[u8]) -> Option<Vec<Vec<u8>>> {
    let rest = bytes.strip_prefix(REVIEW_ROLES_MAGIC)?;
    let (hash, mut rest) = rest.split_at_checked(8)?;
    if u64::from_le_bytes(hash.try_into().ok()?) != font_core::ai_font::response_hash(ttf) {
        return None;
    }
    let mut out = Vec::new();
    for _ in 0..3 {
        let (len, tail) = rest.split_at_checked(4)?;
        let (font, tail) = tail.split_at_checked(u32::from_le_bytes(len.try_into().ok()?) as usize)?;
        out.push(font.to_vec());
        rest = tail;
    }
    rest.is_empty().then_some(out)
}

/// 미리보기에 보여 줄 대표 글자 수의 상한.
const AFFECTED_SAMPLES: usize = 8;

/// 음절을 다시 쓰면 슬롯 원본이 바뀌어 함께 달라지는 다른 글자. 완성형 음절이 아니면 `None`.
#[uniffi::export]
pub fn affected_glyphs(codepoint: u32) -> Option<AffectedGlyphs> {
    let target = font_core::jamo::Syllable::decompose(codepoint)?;
    let all = font_core::coverage::affected(target, font_core::glyphs::MODEL);
    let step = all.len().div_ceil(AFFECTED_SAMPLES).max(1);
    Some(AffectedGlyphs { count: all.len() as u32, samples: all.iter().step_by(step).map(|s| s.codepoint()).collect() })
}

#[derive(Debug, Clone, Copy, uniffi::Record)]
pub struct AppliedCommand {
    pub revision: u64,
    pub duplicate: bool,
}

#[derive(Debug, Clone, uniffi::Record)]
pub struct SavedStroke {
    pub stroke: Stroke,
    pub native_original: Option<Vec<u8>>,
}

#[derive(Debug, Clone, uniffi::Record)]
pub struct SampleOrder {
    pub sample_id: String,
    pub next: u32,
}

#[derive(Debug, Clone, uniffi::Record)]
pub struct ResumeState {
    pub active: Vec<Stroke>,
    /// 실행 취소·재작성된 획까지 포함한 표본별 다음 순서.
    pub next_order: Vec<SampleOrder>,
}

#[derive(Debug, Clone, uniffi::Record)]
pub struct MissingSlots {
    pub syllable: String,
    /// 사용자 안내용 표기(예: `중성 ㅜ(받침)`).
    pub slots: Vec<String>,
}

#[derive(Debug, Clone, uniffi::Record)]
pub struct ComponentSource {
    pub slot: String,
    pub sample_id: String,
}

/// 빈 슬롯을 채우려고 더 쓸 표본 하나.
#[derive(Debug, Clone, uniffi::Record)]
pub struct SupplementRequest {
    pub syllable: String,
    /// 표본 그룹 이름(예: `E·보완`). `SampleGroupInfo::label`과 같다.
    pub group_label: String,
    /// 이 표본이 채울 빈 슬롯의 사용자 안내용 표기(예: `종성 ㄳ(세로)`). 요청 이유다.
    pub slots: Vec<String>,
}

#[derive(Debug, Clone, uniffi::Record)]
pub struct GenerationReport {
    /// 매핑한 음절을 코드 포인트 순으로 이어 붙인 문자열. 미리보기 텍스트로 바로 쓴다.
    pub mapped: String,
    /// 작성했지만 빠진 슬롯 때문에 만들지 못한 음절.
    pub written_unmapped: Vec<MissingSlots>,
    pub components: Vec<ComponentSource>,
    /// 쓴 획이 없어 AI 조각으로 채운 슬롯(`sample_id`는 조각을 떼어 온 음절).
    pub ai_slots: Vec<ComponentSource>,
    /// 전체 11,172자에 필요한 슬롯 중 아직 없는 수.
    pub missing_slot_count: u32,
    /// 빈 슬롯을 채우려면 더 쓸 표본(목록 순서). 길이가 추가 작성량이다.
    pub supplement: Vec<SupplementRequest>,
}

/// 분할 모델에 돌릴 음절 하나와 입력(`seg_input`과 같은 형식).
#[derive(Debug, Clone, uniffi::Record)]
pub struct SegRequest {
    pub codepoint: u32,
    pub input: Vec<u8>,
}

/// 분할 모델이 한 음절에 낸 역할 마스크: 초·중·종성 순으로 이어 붙이고 역할마다 `size²`비트를 numpy `packbits(bitorder="little")`로
/// 묶은 것(로짓 > 0). 로짓(192KiB)을 들고 있지 않고 호스트가 바로 줄여 넘긴다.
#[derive(Debug, Clone, uniffi::Record)]
pub struct SegOutput {
    pub codepoint: u32,
    pub mask: Vec<u8>,
}

/// 분할 모델 판 조합 결과. `ask_slots`는 조각을 떼지 못해 비어 있는 슬롯(`{:?}` 표기)이다.
#[derive(Debug, Clone, uniffi::Record)]
pub struct SegComposeResult {
    pub generation: GenerationResult,
    pub ask_slots: Vec<String>,
}

#[derive(Debug, Clone, uniffi::Record)]
pub struct GenerationResult {
    /// 검증된 TTF. 게시 파일(`ttf_path`)은 다음 생성 때 교체·삭제되므로 호스트는 이 바이트를 쓴다.
    pub ttf: Vec<u8>,
    pub ttf_path: String,
    /// 생성에 쓴 스냅샷의 리비전.
    pub revision: u64,
    pub report: GenerationReport,
}

impl From<font_core::glyphs::GenerationReport> for GenerationReport {
    fn from(r: font_core::glyphs::GenerationReport) -> Self {
        Self {
            mapped: r.mapped.into_iter().collect(),
            written_unmapped: r
                .written_unmapped
                .into_iter()
                .map(|(ch, slots)| MissingSlots {
                    syllable: ch.to_string(),
                    slots: slots.iter().map(ToString::to_string).collect(),
                })
                .collect(),
            components: r
                .components
                .into_iter()
                .map(|(slot, sample_id)| ComponentSource { slot: slot.to_string(), sample_id })
                .collect(),
            ai_slots: r
                .ai_slots
                .into_iter()
                .map(|(slot, sample_id)| ComponentSource { slot: slot.to_string(), sample_id })
                .collect(),
            missing_slot_count: r.missing_slot_count as u32,
            supplement: r
                .supplement
                .into_iter()
                .map(|q| SupplementRequest {
                    syllable: q.syllable.to_char().to_string(),
                    group_label: supplementary_label(q.group, q.supplementary),
                    slots: q.slots.iter().map(ToString::to_string).collect(),
                })
                .collect(),
        }
    }
}

impl From<font_core::glyphs::GenerateError> for BridgeError {
    fn from(e: font_core::glyphs::GenerateError) -> Self {
        match e {
            font_core::glyphs::GenerateError::NothingToMap => Self::NothingToGenerate,
            font_core::glyphs::GenerateError::Ttf(e) => e.into(),
        }
    }
}

/// 화면(Ink·PencilKit)에 그린 글자 비트맵 한 장: 표본의 한 역할 획만 그린 음절 칸과 그 둘레 여백.
/// `pixels`는 `FRAME_SIZE`²(`font_core::dm_input`) 행 우선 회색조(0 검정 잉크)다. 비트맵은 저장하지 않고 호스트가 필요할 때마다 다시 그려 넘긴다.
#[derive(Debug, Clone, uniffi::Record)]
pub struct SampleBitmap {
    pub sample_id: String,
    pub role: Role,
    pub pixels: Vec<u8>,
}

/// 호스트가 준 비트맵을 코어 형식으로 바꾼다. 크기가 `FRAME_SIZE`²가 아니면(호스트·코어 상수 불일치) 조용히 빠뜨리지 않고 오류로 알린다.
fn role_bitmaps(bitmaps: Vec<SampleBitmap>) -> Result<Vec<font_core::ink_bitmap::RoleBitmap>, BridgeError> {
    let want = font_core::dm_input::FRAME_SIZE * font_core::dm_input::FRAME_SIZE;
    if let Some(bad) = bitmaps.iter().find(|b| b.pixels.len() != want) {
        return Err(BridgeError::Font {
            detail: format!("비트맵 크기 {}B (표본 {}), 기대 {want}B", bad.pixels.len(), bad.sample_id),
        });
    }
    Ok(bitmaps
        .into_iter()
        .map(|b| font_core::ink_bitmap::RoleBitmap { sample_id: b.sample_id, role: b.role, pixels: b.pixels })
        .collect())
}

/// 화면 비트맵으로 만든 AI 생성 입력(`dm_input.bin` 형식)과 그 리비전.
#[derive(Debug, Clone, uniffi::Record)]
pub struct AiInput {
    pub input: Vec<u8>,
    pub revision: u64,
}

/// AI 생성 요청 본문: 쓴 음절을 쓴 그대로 그린 TTF(`font_core::ai_font::written_font`)와 그 리비전.
#[derive(Debug, Clone, uniffi::Record)]
pub struct WrittenFont {
    pub ttf: Vec<u8>,
    pub revision: u64,
}

#[derive(Debug, Clone, uniffi::Record)]
pub struct AiFontResult {
    /// 검증된 TTF. `GenerationResult::ttf`와 같이 호스트는 이 바이트를 쓴다.
    pub ttf: Vec<u8>,
    pub ttf_path: String,
    pub revision: u64,
    /// 매핑한 음절(코드 포인트 순).
    pub mapped: String,
}

/// 저장소 디렉터리 하나에 대한 유일한 저장 서비스.
#[derive(uniffi::Object)]
pub struct StoreHandle {
    inner: Mutex<project_store::ProjectStore>,
    /// 생성 작업을 한 번에 하나씩 실행한다. 같은 리비전의 두 요청이 뒤바뀐 순서로 게시되어
    /// 오래된 요청(예: 이전 폰트 이름)이 새 결과를 덮어쓰고 그 파일을 지우는 일을 막는다.
    generation: Mutex<()>,
}

#[uniffi::export]
impl StoreHandle {
    #[uniffi::constructor]
    pub fn open(root_dir: String) -> Result<Arc<Self>, BridgeError> {
        let store = project_store::ProjectStore::open(root_dir)?;
        // 정리는 공간 회수용이다. 실패해도 저장을 막지 않는다(열기가 실패하면 저장 큐가 영영 비지 않는다).
        let _ = store.remove_orphan_files();
        Ok(Arc::new(Self { inner: Mutex::new(store), generation: Mutex::new(()) }))
    }

    pub fn create_project(&self, project_id: String, name: String) -> Result<(), BridgeError> {
        Ok(self.lock().create_project(&project_id, &name)?)
    }

    /// 없을 때만 만든다. 앱을 다시 실행해도 같은 프로젝트를 이어 쓴다.
    pub fn create_project_if_missing(&self, project_id: String, name: String) -> Result<(), BridgeError> {
        Ok(self.lock().ensure_project(&project_id, &name)?)
    }

    pub fn revision(&self, project_id: String) -> Result<u64, BridgeError> {
        Ok(self.lock().revision(&project_id)?)
    }

    /// 반환되면 디스크에 커밋된 상태다.
    pub fn apply(&self, envelope: CommandEnvelope) -> Result<AppliedCommand, BridgeError> {
        let a = self.lock().apply(&envelope)?;
        Ok(AppliedCommand { revision: a.revision, duplicate: a.duplicate })
    }

    /// 한 동작이 만든 명령들을 한 트랜잭션으로 적용한다(`ProjectStore::apply_all`). 하나라도 실패하면 아무것도 바뀌지 않는다.
    pub fn apply_all(&self, envelopes: Vec<CommandEnvelope>) -> Result<Vec<AppliedCommand>, BridgeError> {
        let applied = self.lock().apply_all(&envelopes)?;
        Ok(applied.into_iter().map(|a| AppliedCommand { revision: a.revision, duplicate: a.duplicate }).collect())
    }

    /// 확정된 획에 플랫폼 고유 원본(PKDrawing 등 직렬화)을 붙인다. `apply` 성공 뒤에 호출한다.
    pub fn attach_native_original(
        &self,
        project_id: String,
        stroke_id: String,
        bytes: Vec<u8>,
    ) -> Result<(), BridgeError> {
        self.lock().attach_native_original(&project_id, &stroke_id, &bytes)?;
        Ok(())
    }

    /// 진행 상태(호스트가 정한 문자열)를 저장한다. 앱이 종료돼도 하던 화면·선택·위치로 이어 가는 데 쓴다.
    pub fn set_progress(&self, project_id: String, body: String) -> Result<(), BridgeError> {
        Ok(self.lock().set_progress(&project_id, &body)?)
    }

    /// 저장한 진행 상태. 없으면 `None`.
    pub fn progress(&self, project_id: String) -> Result<Option<String>, BridgeError> {
        Ok(self.lock().progress(&project_id)?)
    }

    /// 작성 화면 이어 쓰기 상태(원본 없음).
    pub fn resume_state(&self, project_id: String) -> Result<ResumeState, BridgeError> {
        let s = self.lock().resume_state(&project_id)?;
        Ok(ResumeState {
            active: s.active,
            next_order: s.next_order.into_iter().map(|(sample_id, next)| SampleOrder { sample_id, next }).collect(),
        })
    }

    /// 표본 하나의 활성 획과 복구용 원본. 원본이 없으면 호스트가 공통 획에서 재구성한다.
    pub fn sample_strokes(&self, project_id: String, sample_id: String) -> Result<Vec<SavedStroke>, BridgeError> {
        Ok(self
            .lock()
            .sample_strokes(&project_id, &sample_id)?
            .into_iter()
            .map(|s| SavedStroke { stroke: s.stroke, native_original: s.native_original })
            .collect())
    }

    pub fn active_strokes(&self, project_id: String) -> Result<Vec<Stroke>, BridgeError> {
        Ok(self.lock().active_strokes(&project_id)?)
    }

    /// 현재 리비전의 활성 획으로 TTF를 만들고, 검증을 통과하면 게시한다.
    /// 저장소 잠금은 스냅샷을 읽을 때와 게시할 때만 잡으므로 생성하는 동안에도 획 저장이 막히지 않는다.
    /// 생성끼리는 직렬로 실행되며, 나중에 시작한 생성이 항상 나중에 게시한다.
    pub fn generate(&self, project_id: String, family: String) -> Result<GenerationResult, BridgeError> {
        let _serial = self.generation.lock().unwrap_or_else(|p| p.into_inner());
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        let generated = font_core::glyphs::generate(&snapshot.strokes, &family, snapshot.revision)?;
        match self.lock().publish_file(&project_id, "ttf", snapshot.revision, &generated.ttf)? {
            project_store::PublishOutcome::Published(path) => Ok(GenerationResult {
                ttf_path: path.to_string_lossy().into_owned(),
                revision: snapshot.revision,
                report: generated.report.into(),
                ttf: generated.ttf,
            }),
            project_store::PublishOutcome::Superseded { current } => Err(BridgeError::Superseded { current }),
        }
    }

    /// 쓴 획을 우선하고 빠진 슬롯을 AI 글자 이미지에서 뗀 조각으로 채워 조합 폰트를 만들어 게시한다.
    /// `revision`은 `written_font`가 돌려준 값이며, 그사이 획이 더 커밋됐으면 `Superseded`. 생성끼리는 `generate`와 같은 순서 규칙을 따른다.
    pub fn build_composed_font(
        &self,
        project_id: String,
        family: String,
        revision: u64,
        response: Vec<u8>,
    ) -> Result<GenerationResult, BridgeError> {
        let _serial = self.generation.lock().unwrap_or_else(|p| p.into_inner());
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        if snapshot.revision != revision {
            return Err(BridgeError::Superseded { current: snapshot.revision });
        }
        let result = self.compose_and_publish(&project_id, &family, snapshot, Some(&response), &[])?;
        // 고치기(`rebuild_composed_font`)가 모델을 다시 돌리지 않도록 응답을 보관한다. 읽고 조합·게시까지 통과한 응답만 보관하며,
        // 보관에 실패해도 이번 생성은 성공이다.
        let _ = self.lock().publish_file(&project_id, AI_RESPONSE_KIND, revision, &response);
        Ok(result)
    }

    /// 분할 모델에 돌릴 음절(코드 포인트): 쓴 획이 못 채운 슬롯을 한꺼번에 덮는 최소 음절 계획(`coverage::generation_plan`) 중
    /// 응답에 있는 것. `response`는 기기·서버 생성의 `DMF1`. 입력은 크므로 한꺼번에 받지 않고 `SegSession::inputs`를 작은 묶음으로 부른다.
    pub fn seg_plan(&self, project_id: String, response: Vec<u8>) -> Result<Vec<u32>, BridgeError> {
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        let images = font_core::ai_font::parse_images(&response)?;
        Ok(font_core::ai_font::plan_seg_chars(&images, &snapshot.strokes).into_iter().map(|c| c as u32).collect())
    }

    /// `build_composed_font`의 분할 모델 판: `seg_plan`의 음절을 모델에 돌린 `outputs`로 슬롯마다 계획이 정한 음절의 조각을
    /// 그대로 쓴다(일치도 판정 없음, 검수는 사용자가 한다). 조각을 못 뗀 슬롯은 `ask_slots`다. `revision`·순서 규칙·응답 보관은
    /// `build_composed_font`와 같고, 고른 조각도 보관해 고치기(`rebuild_composed_font`)가 같은 조각으로 다시 만든다.
    /// `bitmaps`는 쓴 슬롯의 윤곽을 딸 화면 비트맵이다(`ai_input`에 준 것과 같은 그림). 비어 있으면 획의 고정 굵기 윤곽을 쓴다.
    pub fn build_composed_font_seg(
        &self,
        project_id: String,
        family: String,
        revision: u64,
        response: Vec<u8>,
        outputs: Vec<SegOutput>,
        bitmaps: Vec<SampleBitmap>,
    ) -> Result<SegComposeResult, BridgeError> {
        let _serial = self.generation.lock().unwrap_or_else(|p| p.into_inner());
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        if snapshot.revision != revision {
            return Err(BridgeError::Superseded { current: snapshot.revision });
        }
        let images = font_core::ai_font::parse_images(&response)?;
        let masks: std::collections::BTreeMap<char, Vec<u8>> =
            outputs.into_iter().filter_map(|o| Some((char::from_u32(o.codepoint)?, o.mask))).collect();
        let res = font_core::ai_font::ai_pieces_plan(&images, &snapshot.strokes, &masks);
        let kept =
            font_core::ai_font::encode_choices(font_core::ai_font::response_hash(&response), images.size, &res.chosen);
        drop(images);
        let generated = compose(&snapshot, &family, &res.pieces, &role_bitmaps(bitmaps)?)?;
        // 조각을 못 뗀 슬롯 중 받침 규칙이 채운 것은 비어 있지 않다.
        let ask_slots: Vec<String> = res
            .ask
            .iter()
            .filter(|slot| !generated.report.derived.iter().any(|(derived, _)| derived == *slot))
            .map(|slot| format!("{slot:?}"))
            .collect();
        let generation = self.publish_generated(&project_id, revision, generated)?;
        // 보관에 실패해도 이번 생성은 성공이다. 응답과 조각 중 하나만 남으면 해시가 안 맞아 고치기는 조각을 쓰지 않는다.
        let _ = self.lock().publish_file(&project_id, AI_RESPONSE_KIND, revision, &response);
        let _ = self.lock().publish_file(&project_id, AI_SEG_KIND, revision, &kept);
        Ok(SegComposeResult { generation, ask_slots })
    }

    /// 사용자에게 보여 줄 검수 글자(코드 포인트 순). 만든 음절 그대로가 아니라 조각을 새로 맞춘 글자다(`coverage::review_plan`).
    pub fn review_chars(&self, project_id: String) -> Result<Vec<u32>, BridgeError> {
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        Ok(font_core::ai_font::review_chars(&snapshot.strokes).into_iter().map(|c| c as u32).collect())
    }

    /// 검수에서 잘못이라고 고른 글자들의 초·중·종성 조각을 만든 글자, 곧 다시 쓸 글자(코드 포인트 순, 중복 없음).
    /// 고르지 않았으면 비어 있다. 다시 쓴 뒤의 조합은 `rebuild_composed_font`다.
    pub fn rewrite_chars(&self, project_id: String, touched: Vec<u32>) -> Result<Vec<u32>, BridgeError> {
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        let touched: Vec<char> = touched.into_iter().filter_map(char::from_u32).collect();
        Ok(font_core::ai_font::rewrite_chars(&snapshot.strokes, &touched).into_iter().map(|c| c as u32).collect())
    }

    /// 검수에서 고른 조각(`slot_ids`, `slot_ids_of`가 준 번호)만 만든 글자, 곧 다시 쓸 글자(코드 포인트 순, 중복 없음).
    /// `rewrite_chars`와 달리 고르지 않은 초·중·종성의 출처는 넣지 않는다.
    pub fn rewrite_slots(&self, project_id: String, slot_ids: Vec<u32>) -> Result<Vec<u32>, BridgeError> {
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        Ok(font_core::ai_font::rewrite_chars_for_slots(&snapshot.strokes, &slot_ids)
            .into_iter()
            .map(|c| c as u32)
            .collect())
    }

    /// 마지막으로 게시한 검수용 역할별 폰트(초성·중성·종성 순 TTF). 없으면 빈 목록이다(앱은 글자 통째 표시로 보인다).
    /// 지금 게시된 TTF와 짝인 묶음일 때만 돌려준다. 같은 리비전에서 다시 만들었거나 새 리비전에서 묶음을 만들지·게시하지 못했으면
    /// 옛 묶음이 남아 있어도 빈 목록이다(검수 글자·조각이 바뀌었는데 옛 폰트로 그리면 현재 폰트와 어긋난다).
    pub fn review_role_fonts(&self, project_id: String) -> Result<Vec<Vec<u8>>, BridgeError> {
        let (ttf, roles) = {
            let store = self.lock();
            (store.artifact_path(&project_id, "ttf")?, store.artifact_path(&project_id, REVIEW_ROLES_KIND)?)
        };
        let read = |path: Option<std::path::PathBuf>| path.and_then(|p| std::fs::read(p).ok());
        let (Some(ttf), Some(roles)) = (read(ttf), read(roles)) else { return Ok(Vec::new()) };
        Ok(unpack_role_fonts(&roles, &ttf).unwrap_or_default())
    }

    /// 보관한 AI 응답과 현재 활성 획으로 조합만 다시 해 게시한다. AI 모델은 돌리지 않는다.
    /// 보관본이 없으면 쓴 획만으로 만든다. `bitmaps`는 `build_composed_font_seg`와 같다. 생성끼리는 `generate`와 같은 순서 규칙을 따른다.
    pub fn rebuild_composed_font(
        &self,
        project_id: String,
        family: String,
        bitmaps: Vec<SampleBitmap>,
    ) -> Result<GenerationResult, BridgeError> {
        let bitmaps = role_bitmaps(bitmaps)?;
        let _serial = self.generation.lock().unwrap_or_else(|p| p.into_inner());
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        let kept = match self.lock().artifact_path(&project_id, AI_RESPONSE_KIND)? {
            Some(path) => std::fs::read(path).ok(),
            None => None,
        };
        // 분할 모델 판으로 만든 응답이면 그때 고른 조각으로 다시 만든다(버린 슬롯이 clean 기준으로 다시 채워지지 않게).
        if let Some(response) = kept.as_deref() {
            let seg = match self.lock().artifact_path(&project_id, AI_SEG_KIND)? {
                Some(path) => std::fs::read(path).ok(),
                None => None,
            };
            let images = font_core::ai_font::parse_images(response)?;
            let choices = seg.and_then(|b| {
                font_core::ai_font::decode_choices(&b, font_core::ai_font::response_hash(response), images.size)
            });
            if let Some(choices) = choices {
                let pieces = font_core::ai_font::pieces_from_choices(&images, &snapshot.strokes, &choices);
                drop(images);
                return self.publish_composed(&project_id, &family, snapshot, &pieces, &bitmaps);
            }
        }
        self.compose_and_publish(&project_id, &family, snapshot, kept.as_deref(), &bitmaps)
    }

    /// 기기 안 AI 생성 입력: 현재 리비전의 쓴 음절을 화면 비트맵으로 그린 참고 이미지·좌표 변환·만들 글자(`font_core::ink_bitmap::dm_input`).
    /// `bitmaps`는 활성 획이 있는 표본·역할마다 한 장이다. 쓴 음절이 없으면 `NothingToGenerate`.
    pub fn ai_input(&self, project_id: String, bitmaps: Vec<SampleBitmap>) -> Result<AiInput, BridgeError> {
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        let input = font_core::ink_bitmap::dm_input(&snapshot.strokes, &role_bitmaps(bitmaps)?)?;
        Ok(AiInput { input: input.to_bytes(), revision: snapshot.revision })
    }

    /// AI 생성 서버에 보낼 참고 글자 TTF. 현재 리비전의 활성 획으로 만든다. 쓴 음절이 없으면 `NothingToGenerate`.
    pub fn written_font(&self, project_id: String) -> Result<WrittenFont, BridgeError> {
        let snapshot = self.lock().generation_snapshot(&project_id)?;
        let ttf = font_core::ai_font::written_font(&snapshot.strokes, "Written", snapshot.revision)?;
        Ok(WrittenFont { ttf, revision: snapshot.revision })
    }

    /// 서버 응답(글자 이미지 묶음)으로 TTF를 만들어 `revision`으로 게시한다. `revision`은 `written_font`가 돌려준 값이다.
    /// 그사이 더 새로운 리비전의 TTF가 게시됐으면 `Superseded`. 생성끼리는 `generate`와 같은 순서 규칙을 따른다.
    pub fn build_ai_font(
        &self,
        project_id: String,
        family: String,
        revision: u64,
        response: Vec<u8>,
    ) -> Result<AiFontResult, BridgeError> {
        let _serial = self.generation.lock().unwrap_or_else(|p| p.into_inner());
        let images = font_core::ai_font::parse_images(&response)?;
        drop(response); // 응답(수십 MB)은 윤곽을 만들기 전에 놓는다.
        let font = font_core::ai_font::build(&images, &family, revision)?;
        match self.lock().publish_file(&project_id, "ttf", revision, &font.ttf)? {
            project_store::PublishOutcome::Published(path) => Ok(AiFontResult {
                ttf_path: path.to_string_lossy().into_owned(),
                revision,
                mapped: font.mapped.into_iter().collect(),
                ttf: font.ttf,
            }),
            project_store::PublishOutcome::Superseded { current } => Err(BridgeError::Superseded { current }),
        }
    }
}

/// 조합 폰트 생성. 빈 슬롯은 AI 조각 다음으로 받침 재사용·겹받침 합성(`Rules::ALL`)이 채운다.
/// 쓴 슬롯은 `bitmaps`(화면 비트맵)에서 윤곽을 따고, 비트맵이 없으면 획의 고정 굵기 윤곽을 쓴다.
fn compose(
    snapshot: &project_store::Snapshot,
    family: &str,
    pieces: &[font_core::glyphs::AiPiece],
    bitmaps: &[font_core::ink_bitmap::RoleBitmap],
) -> Result<font_core::glyphs::Generated, BridgeError> {
    let rules = font_core::coverage::Rules::ALL;
    let components = font_core::ink_bitmap::components(
        &snapshot.strokes,
        bitmaps,
        font_core::glyphs::MODEL,
        font_core::outline::EmBox::DEFAULT,
    );
    // 검수 글자만 역할별로 칠할 수 있게 한 벌 더 만든다. 못 만들어도 폰트 생성은 성공이고, 앱은 글자 통째 표시로 돌아간다.
    // AI 조각이 없는 조합(규칙 기반 236자 등)은 검수 화면이 없으므로 만들지 않는다.
    let role_ttfs = if pieces.is_empty() {
        Vec::new()
    } else {
        let review: Vec<char> = font_core::ai_font::review_chars(&snapshot.strokes);
        font_core::glyphs::role_fonts(components.clone(), pieces, rules, &review, snapshot.revision).unwrap_or_default()
    };
    let mut generated = font_core::glyphs::generate_with_components(
        &snapshot.strokes,
        components,
        pieces,
        family,
        snapshot.revision,
        rules,
    )?;
    generated.role_ttfs = role_ttfs;
    Ok(generated)
}

impl StoreHandle {
    fn compose_and_publish(
        &self,
        project_id: &str,
        family: &str,
        snapshot: project_store::Snapshot,
        response: Option<&[u8]>,
        bitmaps: &[font_core::ink_bitmap::RoleBitmap],
    ) -> Result<GenerationResult, BridgeError> {
        let pieces = match response {
            Some(response) => {
                let images = font_core::ai_font::parse_images(response)?;
                font_core::ai_font::ai_pieces(&images, &snapshot.strokes)
            }
            None => Vec::new(),
        };
        self.publish_composed(project_id, family, snapshot, &pieces, bitmaps)
    }

    fn publish_composed(
        &self,
        project_id: &str,
        family: &str,
        snapshot: project_store::Snapshot,
        pieces: &[font_core::glyphs::AiPiece],
        bitmaps: &[font_core::ink_bitmap::RoleBitmap],
    ) -> Result<GenerationResult, BridgeError> {
        let generated = compose(&snapshot, family, pieces, bitmaps)?;
        self.publish_generated(project_id, snapshot.revision, generated)
    }

    fn publish_generated(
        &self,
        project_id: &str,
        revision: u64,
        generated: font_core::glyphs::Generated,
    ) -> Result<GenerationResult, BridgeError> {
        // `match` 대상의 잠금은 분기가 끝날 때까지 살아 있으므로, 안에서 다시 잠그지 않게 결과를 먼저 받는다.
        let outcome = self.lock().publish_file(project_id, "ttf", revision, &generated.ttf)?;
        match outcome {
            project_store::PublishOutcome::Published(path) => {
                // 역할별 폰트는 부가 산출물이라 게시에 실패해도 이번 생성은 성공이다. 묶음이 한 파일이고 짝인 TTF의 해시를 담아,
                // 게시에 실패하면 옛 묶음이 남아도 `review_role_fonts`가 거른다(없으면 앱이 글자 통째 표시로 보인다).
                if generated.role_ttfs.len() == 3 {
                    let bundle = pack_role_fonts(&generated.ttf, &generated.role_ttfs);
                    let _ = self.lock().publish_file(project_id, REVIEW_ROLES_KIND, revision, &bundle);
                }
                Ok(GenerationResult {
                    ttf_path: path.to_string_lossy().into_owned(),
                    revision,
                    report: generated.report.into(),
                    ttf: generated.ttf,
                })
            }
            project_store::PublishOutcome::Superseded { current } => Err(BridgeError::Superseded { current }),
        }
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, project_store::ProjectStore> {
        // 이전 호출이 패닉했더라도 SQLite 트랜잭션은 롤백됐으므로 저장소를 계속 쓴다.
        self.inner.lock().unwrap_or_else(|p| p.into_inner())
    }
}
