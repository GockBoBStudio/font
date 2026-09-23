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

use ink_contract::{CommandEnvelope, Stroke, SyllableLayout};

uniffi::setup_scaffolding!();

#[derive(Debug, thiserror::Error, uniffi::Error)]
pub enum BridgeError {
    #[error("store: {detail}")]
    Store { detail: String },
    #[error("font: {detail}")]
    Font { detail: String },
}

impl From<project_store::StoreError> for BridgeError {
    fn from(e: project_store::StoreError) -> Self {
        Self::Store { detail: e.to_string() }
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

#[derive(Debug, Clone, uniffi::Record)]
pub struct Decomposed {
    pub l: u8,
    pub v: u8,
    pub t: u8,
    pub layout: SyllableLayout,
}

/// 완성형 음절이 아니면 `None`.
#[uniffi::export]
pub fn decompose(codepoint: u32) -> Option<Decomposed> {
    font_core::jamo::Syllable::decompose(codepoint).map(|s| Decomposed { l: s.l, v: s.v, t: s.t, layout: s.layout() })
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

    pub fn revision(&self, project_id: String) -> Result<u64, BridgeError> {
        Ok(self.lock().revision(&project_id)?)
    }

    /// 반환되면 디스크에 커밋된 상태다.
    pub fn apply(&self, envelope: CommandEnvelope) -> Result<AppliedCommand, BridgeError> {
        let a = self.lock().apply(&envelope)?;
        Ok(AppliedCommand { revision: a.revision, duplicate: a.duplicate })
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
