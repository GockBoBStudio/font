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

use ink_contract::{Affine2D, CommandEnvelope, Stroke, SyllableLayout};

uniffi::setup_scaffolding!();

#[derive(Debug, thiserror::Error, uniffi::Error)]
pub enum BridgeError {
    /// 명령의 리비전이 저장소와 다르다. 호출자는 현재 리비전으로 다시 봉투를 만든다.
    #[error("stale revision: expected {expected}, actual {actual}")]
    StaleRevision { expected: u64, actual: u64 },
    #[error("store: {detail}")]
    Store { detail: String },
    #[error("font: {detail}")]
    Font { detail: String },
}

impl From<project_store::StoreError> for BridgeError {
    fn from(e: project_store::StoreError) -> Self {
        match e {
            project_store::StoreError::StaleRevision { expected, actual } => Self::StaleRevision { expected, actual },
            e => Self::Store { detail: e.to_string() },
        }
    }
}

impl From<font_core::ttf::TtfError> for BridgeError {
    fn from(e: font_core::ttf::TtfError) -> Self {
        Self::Font { detail: e.to_string() }
    }
}

#[uniffi::export]
pub fn core_version() -> String {
    format!("font_core {} / contract v{}", font_core::ENGINE_VERSION, ink_contract::SCHEMA_VERSION)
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

/// FFI 관통 확인용 TTF(가 = 사각형).
#[uniffi::export]
pub fn build_smoke_font() -> Result<Vec<u8>, BridgeError> {
    Ok(font_core::ttf::smoke_font()?)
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

/// 저장소 디렉터리 하나에 대한 유일한 저장 서비스.
#[derive(uniffi::Object)]
pub struct StoreHandle {
    inner: Mutex<project_store::ProjectStore>,
}

#[uniffi::export]
impl StoreHandle {
    #[uniffi::constructor]
    pub fn open(root_dir: String) -> Result<Arc<Self>, BridgeError> {
        let store = project_store::ProjectStore::open(root_dir)?;
        store.remove_orphan_files()?;
        Ok(Arc::new(Self { inner: Mutex::new(store) }))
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
}

impl StoreHandle {
    fn lock(&self) -> std::sync::MutexGuard<'_, project_store::ProjectStore> {
        // 이전 호출이 패닉했더라도 SQLite 트랜잭션은 롤백됐으므로 저장소를 계속 쓴다.
        self.inner.lock().unwrap_or_else(|p| p.into_inner())
    }
}
