//! 플랫폼 공통 획·명령 계약.
//!
//! Swift(PencilKit)·Kotlin(Ink API)·Rust 코어가 공유하는 단일 원천이다.
//! `ffi` 기능으로 UniFFI 바인딩 타입을, `schema` 기능으로 JSON Schema를 파생한다.
//!
//! 계약 규칙 (docs/DEVELOPMENT.md 「공통 데이터·호출·복구 계약」):
//! - 입력 API가 제공하지 않는 속성은 `None`으로 둔다. 0으로 위조하지 않는다.
//! - 예측(predicted) 샘플은 표시 전용이다. 이 계약에는 예측 샘플을 담는 필드가 없으며,
//!   어댑터가 획을 확정할 때 걸러낸다.
//! - 획의 입력 API 출처를 `InputSource`로 기록한다. 가공된 경로를 센서 원시값이라 부르지 않는다.
//! - 취소(cancel)된 획은 명령으로 만들지 않는다. 어댑터가 버린다.
//! - 모든 명령은 `project_id`·`revision`·`request_id`를 포함한 `CommandEnvelope`로 전달한다.

use serde::{Deserialize, Serialize};

#[cfg(feature = "ffi")]
uniffi::setup_scaffolding!();

/// 영구 저장 형식 버전. 필드 의미가 바뀌면 올리고 `project_store` 마이그레이션을 추가한다.
pub const SCHEMA_VERSION: u32 = 1;

/// 음절 안에서 획이 속한 역할. 받침도 자음이므로 자음/모음/받침이 아니라 L/V/T로 구분한다.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[cfg_attr(feature = "ffi", derive(uniffi::Enum))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub enum Role {
    /// 초성
    L,
    /// 중성
    V,
    /// 종성
    T,
}

/// 중성의 배치 방향.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[cfg_attr(feature = "ffi", derive(uniffi::Enum))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub enum VowelLayout {
    /// ㅏㅐㅑㅒㅓㅔㅕㅖㅣ
    Vertical,
    /// ㅗㅛㅜㅠㅡ
    Horizontal,
    /// ㅘㅙㅚㅝㅞㅟㅢ
    Mixed,
}

/// 음절 배치 6종 = 중성 배치 3종 × 받침 유무. 초성 재사용 4그룹과는 다른 개념이다.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub struct SyllableLayout {
    pub vowel: VowelLayout,
    pub has_final: bool,
}

/// 2D 아핀 변환 `[x', y'] = [a c; b d]·[x, y] + [tx, ty]`.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub struct Affine2D {
    pub a: f64,
    pub b: f64,
    pub c: f64,
    pub d: f64,
    pub tx: f64,
    pub ty: f64,
}

impl Affine2D {
    pub const IDENTITY: Self = Self { a: 1.0, b: 0.0, c: 0.0, d: 1.0, tx: 0.0, ty: 0.0 };

    pub fn apply(&self, x: f64, y: f64) -> (f64, f64) {
        (self.a * x + self.c * y + self.tx, self.b * x + self.d * y + self.ty)
    }

    pub fn inverse(&self) -> Option<Self> {
        let det = self.a * self.d - self.b * self.c;
        if det.abs() < f64::EPSILON {
            return None;
        }
        let (a, b, c, d) = (self.d / det, -self.b / det, -self.c / det, self.a / det);
        Some(Self { a, b, c, d, tx: -(a * self.tx + c * self.ty), ty: -(b * self.tx + d * self.ty) })
    }
}

/// 샘플 좌표가 기록된 좌표계.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[cfg_attr(feature = "ffi", derive(uniffi::Enum))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub enum CoordSpace {
    /// 네이티브 캔버스 좌표(iOS point / Android px), y축 아래 방향.
    /// `Stroke::canvas_to_cell`로 음절 칸 좌표로 변환한다.
    Canvas,
    /// 음절 칸 정규화 좌표 [0,1]×[0,1], y축 아래 방향. 합성 fixture에서 사용한다.
    Cell,
}

/// 샘플 시간 기준.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[cfg_attr(feature = "ffi", derive(uniffi::Enum))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub enum TimeBase {
    /// 획 첫 샘플 기준 경과 밀리초.
    StrokeRelativeMs,
}

/// 획 데이터를 제공한 입력 API.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[cfg_attr(feature = "ffi", derive(uniffi::Enum))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub enum InputSource {
    /// PencilKit `PKStrokePath`. 프레임워크가 가공한 경로이며 센서 원시값이 아니다.
    PencilKitStrokePath,
    /// Jetpack Ink API의 확정 입력.
    AndroidInk,
    /// Android `MotionEvent` 좌표·시간·필압(펜일 때만). Ink 확정 콜백 전에 화면이 멈춰 먼저 저장한 획이며
    /// 기울기·방향각과 네이티브 원본이 없다.
    AndroidMotionEvent,
    /// 테스트용 합성 데이터.
    Synthetic,
}

/// 확정된 실제 샘플 하나. 예측 샘플은 여기에 담지 않는다.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub struct InkSample {
    pub x: f64,
    pub y: f64,
    /// `TimeBase` 기준 시간.
    pub t_ms: f64,
    /// 0..1 정규화 필압. 미지원이면 `None`.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pressure: Option<f32>,
    /// 화면 수직 기준 기울기(라디안, 0 = 수직). 미지원이면 `None`.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tilt_rad: Option<f32>,
    /// 방위각(라디안). 미지원이면 `None`.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub azimuth_rad: Option<f32>,
}

/// 브러시 식별. MVP 브러시는 재현 가능한 한 종류로 제한한다.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub struct ToolInfo {
    pub brush_id: String,
    pub brush_version: u32,
    /// 음절 칸 좌표 기준 기본 두께.
    pub nominal_width: f64,
}

/// 확정된 획 하나의 공통 형식. 네이티브 고유 원본은 `project_store`가 별도로 보존한다.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub struct Stroke {
    pub schema_version: u32,
    pub stroke_id: String,
    /// 표본(안내 음절 칸) ID. 문서의 행 순서를 영구 ID로 쓰지 않는다.
    pub sample_id: String,
    /// 획이 속한 역할. 단계 입력은 펜 다운 시점에 정하고, 한 번 입력은 확정 뒤 `AssignRoles`로 바뀔 수 있다.
    pub role: Role,
    /// 안내 음절의 코드포인트(U+AC00..U+D7A3).
    pub syllable: u32,
    pub layout: SyllableLayout,
    /// 표본 안에서의 획 순서.
    pub order: u32,
    pub coord_space: CoordSpace,
    /// 샘플 좌표 → 음절 칸 정규화 좌표. 펜 다운 시점에 고정한다.
    pub canvas_to_cell: Affine2D,
    pub time_base: TimeBase,
    pub samples: Vec<InkSample>,
    pub tool: ToolInfo,
    pub input_source: InputSource,
}

impl Stroke {
    /// 샘플의 음절 칸 정규화 좌표.
    pub fn cell_points(&self) -> impl Iterator<Item = (f64, f64)> + '_ {
        self.samples.iter().map(|s| match self.coord_space {
            CoordSpace::Canvas => self.canvas_to_cell.apply(s.x, s.y),
            CoordSpace::Cell => (s.x, s.y),
        })
    }
}

/// 공통 이력에 기록하는 명령. 네이티브 실행 취소와 어긋나지 않도록 모두 이 형식을 거친다.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
#[cfg_attr(feature = "ffi", derive(uniffi::Enum))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub enum Command {
    /// 획 확정. 트랜잭션 커밋 후에만 저장 완료로 표시한다.
    CommitStroke { stroke: Stroke },
    /// 특정 획 실행 취소.
    UndoStroke { stroke_id: String },
    /// 한 표본의 한 역할을 비우고 다시 쓴다.
    RewriteRole { sample_id: String, role: Role },
    /// 한 번에 쓴 표본의 획 역할을 다시 정한다(자동 분리가 바꿨거나 사용자가 경계 막대로 고쳤다).
    AssignRoles { sample_id: String, assignments: Vec<RoleAssignment> },
}

/// 획 하나의 새 역할.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub struct RoleAssignment {
    pub stroke_id: String,
    pub role: Role,
}

/// 명령 봉투. `revision`은 명령이 기대하는 프로젝트 리비전이며, 다르면 거부된다.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
#[cfg_attr(feature = "ffi", derive(uniffi::Record))]
#[cfg_attr(feature = "schema", derive(schemars::JsonSchema))]
pub struct CommandEnvelope {
    pub schema_version: u32,
    pub project_id: String,
    pub revision: u64,
    /// 중복 호출 방지용. 같은 `request_id`는 한 번만 적용된다.
    pub request_id: String,
    pub command: Command,
}

/// `CommandEnvelope` 전체(획 포함)의 JSON Schema. `schema/` 골든 파일로 산출한다.
#[cfg(feature = "schema")]
pub fn json_schema() -> schemars::Schema {
    schemars::schema_for!(CommandEnvelope)
}

/// `fixtures/ink/`의 기준 사례. 테스트·예제 전용.
#[cfg(feature = "fixtures")]
pub mod fixtures {
    use super::{Command, CommandEnvelope, Stroke};

    pub fn commands(name: &str) -> Vec<CommandEnvelope> {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../fixtures/ink/").to_owned() + name;
        serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
    }

    /// 획 확정 명령만 있는 사례의 획(확정 순서).
    pub fn strokes(name: &str) -> Vec<Stroke> {
        commands(name)
            .into_iter()
            .map(|env| match env.command {
                Command::CommitStroke { stroke } => stroke,
                other => panic!("{name}: 획 확정이 아닌 명령 {other:?}"),
            })
            .collect()
    }
}
