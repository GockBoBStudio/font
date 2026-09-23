//! 기준 저장소(`fixtures/store/`)를 열어 기대값과 비교한다. Android(JVM)·iOS(`swift test`)도 같은 파일로 같은 비교를 한다.

mod common;

#[test]
fn fixture_store_opens_with_expected_state() {
    let dir = tempfile::tempdir().unwrap();
    let observed = common::observe(&common::open_copy(dir.path()));
    let expected: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(common::fixture_dir().join("expected.json")).unwrap()).unwrap();
    assert_eq!(observed, expected);
}
