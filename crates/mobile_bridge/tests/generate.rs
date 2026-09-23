//! 브리지 `generate` 왕복: 저장 → 스냅샷 → TTF 생성·검증 → 게시.

use std::path::PathBuf;

use mobile_bridge::StoreHandle;

#[test]
fn generate_publishes_validated_ttf() {
    let dir = tempfile::tempdir().unwrap();
    let store = StoreHandle::open(dir.path().to_string_lossy().into_owned()).unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    let cmds = ink_contract::fixtures::commands("layouts_6.json");
    for env in cmds.iter().cloned() {
        store.apply(env).unwrap();
    }

    let result = store.generate("fixture-project".into(), "테스트".into()).unwrap();
    assert_eq!(result.revision, cmds.len() as u64);
    assert_eq!(result.report.mapped, "가각값고과곽국");
    assert!(result.report.written_unmapped.is_empty());
    let bytes = std::fs::read(&result.ttf_path).unwrap();
    assert_eq!(font_core::ttf::validate(&bytes).unwrap().mapped.len(), 7);

    // 같은 리비전으로 다시 생성하면 새 파일로 교체되고 이전 파일은 지워진다.
    let again = store.generate("fixture-project".into(), "테스트".into()).unwrap();
    assert_ne!(again.ttf_path, result.ttf_path);
    assert!(!PathBuf::from(&result.ttf_path).exists());
}

/// 같은 리비전의 생성을 동시에 여러 번 불러도 직렬로 실행되어 게시본 파일 하나만 남는다.
#[test]
fn concurrent_generations_leave_one_published_file() {
    let dir = tempfile::tempdir().unwrap();
    let store = StoreHandle::open(dir.path().to_string_lossy().into_owned()).unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    for env in ink_contract::fixtures::commands("layouts_6.json") {
        store.apply(env).unwrap();
    }
    let finished = std::sync::Mutex::new(Vec::new());
    std::thread::scope(|scope| {
        for family in ["첫째", "둘째", "셋째", "넷째"] {
            let (store, finished) = (&store, &finished);
            scope.spawn(move || {
                let result = store.generate("fixture-project".into(), family.into()).unwrap();
                finished.lock().unwrap().push(result.ttf_path);
            });
        }
    });
    // 게시가 직렬이면 마지막 게시본 하나만 남고, 나머지 반환 경로는 모두 교체되어 지워졌다.
    let finished = finished.into_inner().unwrap();
    assert_eq!(finished.iter().filter(|p| PathBuf::from(p).exists()).count(), 1);
    let files = std::fs::read_dir(dir.path().join("files")).unwrap().count();
    assert_eq!(files, 1);
}
