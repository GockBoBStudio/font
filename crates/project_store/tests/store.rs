use std::path::PathBuf;

use ink_contract::{Command, CommandEnvelope, Role};
use project_store::{ProjectStore, StoreError};

fn fixture(name: &str) -> Vec<CommandEnvelope> {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../fixtures/ink").join(name);
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

fn open_with_project() -> (tempfile::TempDir, ProjectStore) {
    let dir = tempfile::tempdir().unwrap();
    let mut store = ProjectStore::open(dir.path()).unwrap();
    store.create_project("fixture-project", "테스트").unwrap();
    (dir, store)
}

#[test]
fn ensure_project_is_idempotent() {
    let (_dir, mut store) = open_with_project();
    store.apply(&fixture("no_pressure.json")[0]).unwrap();
    store.ensure_project("fixture-project", "다른 이름").unwrap();
    assert_eq!(store.revision("fixture-project").unwrap(), 1);
}

#[test]
fn replays_fixture_and_survives_reopen() {
    let (dir, mut store) = open_with_project();
    let cmds = fixture("layouts_6.json");
    for env in &cmds {
        assert!(!store.apply(env).unwrap().duplicate);
    }
    assert_eq!(store.revision("fixture-project").unwrap(), cmds.len() as u64);
    let before = store.active_strokes("fixture-project").unwrap();
    drop(store);

    let store = ProjectStore::open(dir.path()).unwrap();
    assert_eq!(store.active_strokes("fixture-project").unwrap(), before);
    assert_eq!(before.len(), cmds.len());
}

#[test]
fn undo_and_rewrite_update_active_strokes() {
    let (_dir, mut store) = open_with_project();
    for env in fixture("undo_rewrite.json") {
        store.apply(&env).unwrap();
    }
    let roles: Vec<Role> = store.active_strokes("fixture-project").unwrap().iter().map(|s| s.role).collect();
    // 각: L 1획, V 2획, T 1획 → T 실행 취소, V 재작성 → L만 남음
    assert_eq!(roles, vec![Role::L]);
}

#[test]
fn duplicate_request_is_idempotent_and_stale_revision_rejected() {
    let (_dir, mut store) = open_with_project();
    let cmds = fixture("no_pressure.json");
    let first = store.apply(&cmds[0]).unwrap();
    let again = store.apply(&cmds[0]).unwrap();
    assert_eq!(again, project_store::Applied { revision: first.revision, duplicate: true });

    let mut stale = cmds[1].clone();
    stale.revision = 0;
    stale.request_id = "other".into();
    assert!(matches!(store.apply(&stale), Err(StoreError::StaleRevision { expected: 0, actual: 1 })));
}

#[test]
fn failed_command_leaves_no_partial_state() {
    let (_dir, mut store) = open_with_project();
    let env = CommandEnvelope {
        schema_version: ink_contract::SCHEMA_VERSION,
        project_id: "fixture-project".into(),
        revision: 0,
        request_id: "undo-missing".into(),
        command: Command::UndoStroke { stroke_id: "missing".into() },
    };
    assert!(matches!(store.apply(&env), Err(StoreError::TargetNotFound(_))));
    assert_eq!(store.revision("fixture-project").unwrap(), 0);
}

#[test]
fn publish_replaces_previous_file_and_cleans_orphans() {
    let (dir, mut store) = open_with_project();
    let first = store.publish_file("fixture-project", "ttf", 1, b"one").unwrap();
    let second = store.publish_file("fixture-project", "ttf", 2, b"two").unwrap();
    assert!(!first.exists());
    assert_eq!(std::fs::read(&second).unwrap(), b"two");
    assert_eq!(store.artifact_path("fixture-project", "ttf").unwrap(), Some(second.clone()));

    // 중단된 게시의 잔여 임시 파일
    std::fs::write(dir.path().join("files/.leftover.tmp"), b"x").unwrap();
    assert_eq!(store.remove_orphan_files().unwrap(), 1);
    assert!(second.exists());
}

#[test]
fn second_store_on_same_root_is_blocked() {
    let (dir, mut store) = open_with_project();
    store.apply(&fixture("no_pressure.json")[0]).unwrap();
    // 배타 잠금: 첫 저장소가 열려 있는 동안 두 번째 저장소는 쓰기에 실패해야 한다.
    let second = ProjectStore::open(dir.path());
    assert!(second.is_err(), "같은 디렉터리에 두 번째 저장 서비스가 열림");
}

#[test]
fn native_original_survives_orphan_cleanup() {
    let (dir, mut store) = open_with_project();
    let cmds = fixture("no_pressure.json");
    store.apply(&cmds[0]).unwrap();
    let Command::CommitStroke { stroke } = &cmds[0].command else { panic!("commit fixture") };
    let first = store.attach_native_original("fixture-project", &stroke.stroke_id, b"pk-1").unwrap();
    let second = store.attach_native_original("fixture-project", &stroke.stroke_id, b"pk-2").unwrap();
    assert!(!first.exists());
    assert!(store.attach_native_original("fixture-project", "missing", b"x").is_err());
    drop(store);

    let store = ProjectStore::open(dir.path()).unwrap();
    assert_eq!(store.remove_orphan_files().unwrap(), 0);
    assert_eq!(std::fs::read(&second).unwrap(), b"pk-2");
}
