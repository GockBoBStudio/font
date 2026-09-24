//! 브리지 `open`: 고아 파일 정리가 실패해도 저장소는 열린다.

#![cfg(unix)]

use std::os::unix::fs::PermissionsExt;

use mobile_bridge::StoreHandle;

/// 정리가 실패해 열기가 막히면 저장 큐가 1초마다 실패만 반복하고 입력이 대기량 한도에서 풀리지 않는다.
#[test]
fn open_survives_failed_orphan_cleanup() {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path().to_string_lossy().into_owned();
    drop(StoreHandle::open(root.clone()).unwrap());

    // 목록을 읽을 수 없는 files/: 정리는 실패하지만 쓰기는 된다.
    let files = dir.path().join("files");
    std::fs::set_permissions(&files, std::fs::Permissions::from_mode(0o300)).unwrap();
    let opened = StoreHandle::open(root);
    std::fs::set_permissions(&files, std::fs::Permissions::from_mode(0o755)).unwrap();

    let store = opened.unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    assert_eq!(store.revision("fixture-project".into()).unwrap(), 0);
}
