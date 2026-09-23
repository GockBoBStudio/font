//! 교차 플랫폼 기준 저장소를 다시 만든다: `cargo run -p mobile_bridge --example make_store_fixture`.
//! 저장 형식이 바뀌어 기존 fixture를 열 수 없게 됐을 때만 실행한다(마이그레이션을 먼저 검토).

#[path = "../tests/common/mod.rs"]
mod common;

use std::path::Path;

use common::PROJECT_ID;
use ink_contract::{Command, InputSource};
use mobile_bridge::StoreHandle;

/// 원본 두 종류는 형식 판별만 확인하므로 실제 직렬화 바이트가 아니라 표시용 문자열을 쓴다.
const ANDROID_ORIGINAL: &str = "android-ink-original";
const PENCIL_KIT_ORIGINAL: &str = "pencil-kit-original";

fn main() {
    let dir = common::fixture_dir();
    let project = dir.join("project");
    let _ = std::fs::remove_dir_all(&project);
    build(&project);

    let scratch = tempfile::tempdir().unwrap();
    let expected = common::observe(&common::open_copy(scratch.path()));
    std::fs::write(dir.join("expected.json"), serde_json::to_string_pretty(&expected).unwrap() + "\n").unwrap();
    println!("{}", dir.display());
}

/// `layouts_6` 전체 + 가(`sample-AC00`)에 Android·PencilKit 원본 획과 원본 없는 예비 경로 획, 실행 취소된 획 하나.
pub fn build(root: &Path) {
    let store = StoreHandle::open(root.to_string_lossy().into_owned()).unwrap();
    store.create_project(PROJECT_ID.into(), "기준".into()).unwrap();
    let mut envelopes = ink_contract::fixtures::commands("layouts_6.json");
    for env in &mut envelopes {
        if let Command::CommitStroke { stroke } = &mut env.command {
            match stroke.stroke_id.as_str() {
                "sample-AC00-L-0" => stroke.input_source = InputSource::AndroidInk,
                "sample-AC00-V-1" => stroke.input_source = InputSource::PencilKitStrokePath,
                // 원본 없이 예비 경로로 저장된 획.
                "sample-AC00-V-2" => stroke.input_source = InputSource::AndroidMotionEvent,
                _ => {}
            }
        }
    }
    // 되돌린 획도 순서 번호를 차지한다(이어 쓰기가 번호를 다시 쓰지 않는지 확인용).
    let mut undone = envelopes[2].clone();
    let Command::CommitStroke { stroke } = &mut undone.command else { unreachable!() };
    stroke.stroke_id = "sample-AC00-V-undone".into();
    stroke.order = 3;
    undone.request_id = "fixture-undone".into();
    envelopes.push(undone);
    let mut undo = envelopes[0].clone();
    undo.request_id = "fixture-undo".into();
    undo.command = Command::UndoStroke { stroke_id: "sample-AC00-V-undone".into() };
    envelopes.push(undo);

    for (revision, mut env) in envelopes.into_iter().enumerate() {
        env.revision = revision as u64;
        store.apply(env).unwrap();
    }
    store.attach_native_original(PROJECT_ID.into(), "sample-AC00-L-0".into(), ANDROID_ORIGINAL.into()).unwrap();
    store.attach_native_original(PROJECT_ID.into(), "sample-AC00-V-1".into(), PENCIL_KIT_ORIGINAL.into()).unwrap();
}
