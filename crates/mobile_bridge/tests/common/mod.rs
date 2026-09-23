//! 교차 플랫폼 기준 저장소(`fixtures/store/`)를 읽는 공통 코드. 예제(기대값 기록)와 테스트(비교)가 같이 쓴다.

use std::path::{Path, PathBuf};

use mobile_bridge::StoreHandle;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

pub const PROJECT_ID: &str = "fixture-project";
pub const SAMPLE_ID: &str = "sample-AC00";
pub fn fixture_dir() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../fixtures/store")
}

/// 세 플랫폼이 같은 값을 내야 하는 관찰 결과. 형식은 `fixtures/store/expected.json`.
pub fn observe(store: &StoreHandle) -> Value {
    let resume = store.resume_state(PROJECT_ID.into()).unwrap();
    let sample = store.sample_strokes(PROJECT_ID.into(), SAMPLE_ID.into()).unwrap();
    let generated = store.generate(PROJECT_ID.into(), "기준".into()).unwrap();
    json!({
        "revision": store.revision(PROJECT_ID.into()).unwrap(),
        "active_stroke_ids": resume.active.iter().map(|s| &s.stroke_id).collect::<Vec<_>>(),
        "next_order": resume.next_order.iter().map(|o| (o.sample_id.clone(), json!(o.next))).collect::<serde_json::Map<_, _>>(),
        "sample_strokes": sample.iter().map(|s| json!({
            "stroke_id": s.stroke.stroke_id,
            "input_source": s.stroke.input_source,
            "native_original": s.native_original.as_ref().map(|b| String::from_utf8(b.clone()).unwrap()),
        })).collect::<Vec<_>>(),
        "mapped": generated.report.mapped,
        "missing_slot_count": generated.report.missing_slot_count,
        "ttf_sha256": hex(&Sha256::digest(&generated.ttf)),
    })
}

/// 기준 저장소는 잠금·생성 결과로 바뀌지 않게 임시 디렉터리에 복사해서 연다.
pub fn open_copy(to: &Path) -> std::sync::Arc<StoreHandle> {
    let from = fixture_dir().join("project");
    std::fs::create_dir_all(to.join("files")).unwrap();
    std::fs::copy(from.join("store.sqlite3"), to.join("store.sqlite3")).unwrap();
    for entry in std::fs::read_dir(from.join("files")).unwrap() {
        let entry = entry.unwrap();
        std::fs::copy(entry.path(), to.join("files").join(entry.file_name())).unwrap();
    }
    StoreHandle::open(to.to_string_lossy().into_owned()).unwrap()
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
