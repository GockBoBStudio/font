use std::{fs, path::PathBuf};

use ink_contract::{CommandEnvelope, SCHEMA_VERSION};

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

/// `fixtures/ink/*.json`은 모두 `CommandEnvelope` 배열이다.
/// 알 수 없는 필드는 거부되고, 직렬화 왕복 후 원본 JSON 값과 같아야 한다.
#[test]
fn ink_fixtures_roundtrip() {
    let dir = repo_root().join("fixtures/ink");
    let mut count = 0;
    for entry in fs::read_dir(&dir).unwrap() {
        let path = entry.unwrap().path();
        if path.extension().is_none_or(|e| e != "json") {
            continue;
        }
        let text = fs::read_to_string(&path).unwrap();
        let original: serde_json::Value = serde_json::from_str(&text).unwrap();
        let parsed: Vec<CommandEnvelope> =
            serde_json::from_str(&text).unwrap_or_else(|e| panic!("{}: {e}", path.display()));
        assert!(!parsed.is_empty(), "{}: 빈 fixture", path.display());
        for env in &parsed {
            assert_eq!(env.schema_version, SCHEMA_VERSION, "{}", path.display());
        }
        assert_eq!(serde_json::to_value(&parsed).unwrap(), original, "{}", path.display());
        count += 1;
    }
    assert!(count > 0, "fixtures/ink에 fixture가 없음");
}

/// 계약 변경을 리뷰에서 드러내기 위한 골든 스키마. 의도한 변경이면 `UPDATE_GOLDEN=1`로 갱신한다.
#[test]
fn json_schema_matches_golden() {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("schema/command_envelope.schema.json");
    let actual = serde_json::to_string_pretty(&ink_contract::json_schema()).unwrap() + "\n";
    if std::env::var_os("UPDATE_GOLDEN").is_some() {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, &actual).unwrap();
    }
    let expected = fs::read_to_string(&path).expect("골든 스키마 없음: UPDATE_GOLDEN=1 cargo test");
    assert_eq!(actual, expected, "스키마 변경됨: 의도한 변경이면 SCHEMA_VERSION 검토 후 UPDATE_GOLDEN=1");
}

#[test]
fn affine_inverse_roundtrip() {
    let m = ink_contract::Affine2D { a: 0.01, b: 0.0, c: 0.0, d: 0.01, tx: -1.2, ty: -0.4 };
    let inv = m.inverse().unwrap();
    let (x, y) = m.apply(123.0, 456.0);
    let (bx, by) = inv.apply(x, y);
    assert!((bx - 123.0).abs() < 1e-9 && (by - 456.0).abs() < 1e-9);
}
