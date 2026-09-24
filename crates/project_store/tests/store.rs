use ink_contract::{
    fixtures::commands as fixture, fixtures::strokes as fixture_strokes, Command, CommandEnvelope, Role, RoleAssignment,
};
use project_store::{ProjectStore, PublishOutcome, StoreError};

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
fn assign_roles_updates_column_and_body_atomically() {
    let (_dir, mut store) = open_with_project();
    let mut revision = 0;
    for env in fixture("layouts_6.json").into_iter().take(3) {
        revision = store.apply(&env).unwrap().revision;
    }
    let before = store.active_strokes("fixture-project").unwrap();
    let target = before[0].clone();
    let envelope = |request: &str, revision: u64, command: Command| CommandEnvelope {
        schema_version: ink_contract::SCHEMA_VERSION,
        project_id: "fixture-project".into(),
        revision,
        request_id: request.into(),
        command,
    };
    let assign = |assignments: &[(&str, Role)]| Command::AssignRoles {
        sample_id: target.sample_id.clone(),
        assignments: assignments.iter().map(|&(id, role)| RoleAssignment { stroke_id: id.into(), role }).collect(),
    };

    // 한 획이라도 없으면 아무것도 바꾸지 않는다.
    let bad = assign(&[(&target.stroke_id, Role::T), ("missing", Role::V)]);
    assert!(matches!(store.apply(&envelope("bad", revision, bad)), Err(StoreError::TargetNotFound(_))));
    assert_eq!(store.active_strokes("fixture-project").unwrap(), before);

    revision = store.apply(&envelope("ok", revision, assign(&[(&target.stroke_id, Role::T)]))).unwrap().revision;
    let after = store.active_strokes("fixture-project").unwrap();
    assert_eq!(after[0].role, Role::T);
    assert_eq!(after[1..], before[1..]);
    // 역할별 조회(재작성)도 바뀐 역할을 본다.
    let rewrite = Command::RewriteRole { sample_id: target.sample_id.clone(), role: Role::T };
    store.apply(&envelope("rewrite", revision, rewrite)).unwrap();
    assert!(store.active_strokes("fixture-project").unwrap().iter().all(|s| s.stroke_id != target.stroke_id));
}

#[test]
fn apply_all_commits_together_or_not_at_all() {
    let (_dir, mut store) = open_with_project();
    let mut cmds = fixture("layouts_6.json").into_iter();
    let (a, b) = (cmds.next().unwrap(), cmds.next().unwrap());
    let undo_missing = CommandEnvelope {
        revision: 2,
        request_id: "undo-missing".into(),
        command: Command::UndoStroke { stroke_id: "missing".into() },
        ..b.clone()
    };

    // 뒤 명령이 실패하면 앞 명령도 남지 않는다.
    assert!(matches!(store.apply_all(&[a.clone(), b.clone(), undo_missing]), Err(StoreError::TargetNotFound(_))));
    assert_eq!(store.revision("fixture-project").unwrap(), 0);
    assert!(store.active_strokes("fixture-project").unwrap().is_empty());

    // 리비전은 봉투마다 하나씩 오른다. 같은 묶음을 다시 보내면 모두 중복이다.
    let applied = store.apply_all(&[a.clone(), b.clone()]).unwrap();
    assert_eq!(applied.iter().map(|x| (x.revision, x.duplicate)).collect::<Vec<_>>(), [(1, false), (2, false)]);
    let again = store.apply_all(&[a, b]).unwrap();
    assert!(again.iter().all(|x| x.duplicate));
    assert_eq!(store.revision("fixture-project").unwrap(), 2);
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
    let published = |outcome| match outcome {
        PublishOutcome::Published(path) => path,
        other => panic!("게시되지 않음: {other:?}"),
    };
    let first = published(store.publish_file("fixture-project", "ttf", 1, b"one").unwrap());
    let second = published(store.publish_file("fixture-project", "ttf", 2, b"two").unwrap());
    assert!(!first.exists());
    assert_eq!(std::fs::read(&second).unwrap(), b"two");
    assert_eq!(store.artifact_path("fixture-project", "ttf").unwrap(), Some(second.clone()));

    // 중단된 게시의 잔여 임시 파일
    std::fs::write(dir.path().join("files/.leftover.tmp"), b"x").unwrap();
    assert_eq!(store.remove_orphan_files().unwrap(), 1);
    assert!(second.exists());
}

#[test]
fn older_revision_does_not_replace_published_file() {
    let (_dir, mut store) = open_with_project();
    let PublishOutcome::Published(newer) = store.publish_file("fixture-project", "ttf", 5, b"new").unwrap() else {
        panic!("게시되지 않음");
    };
    assert_eq!(
        store.publish_file("fixture-project", "ttf", 3, b"old").unwrap(),
        PublishOutcome::Superseded { current: 5 }
    );
    assert_eq!(store.artifact_path("fixture-project", "ttf").unwrap(), Some(newer.clone()));
    assert_eq!(std::fs::read(&newer).unwrap(), b"new");
    // 게시하지 않은 바이트는 파일로도 남기지 않는다.
    assert_eq!(store.remove_orphan_files().unwrap(), 0);
    // 같은 리비전은 다시 게시할 수 있다(재생성).
    assert!(matches!(store.publish_file("fixture-project", "ttf", 5, b"again").unwrap(), PublishOutcome::Published(_)));
}

/// 스냅샷 뒤에 실행 취소가 커밋되면, 더 새로운 산출물이 아직 없어도 그 스냅샷으로 만든 결과를 게시하지 않는다.
#[test]
fn snapshot_invalidated_by_later_command_is_not_published() {
    let (_dir, mut store) = open_with_project();
    let cmds = fixture("layouts_6.json");
    for env in &cmds[..2] {
        store.apply(env).unwrap();
    }
    let PublishOutcome::Published(normal) = store.publish_file("fixture-project", "ttf", 2, b"normal").unwrap() else {
        panic!("게시되지 않음");
    };

    for env in &cmds[2..4] {
        store.apply(env).unwrap();
    }
    let snapshot = store.generation_snapshot("fixture-project").unwrap();
    assert_eq!(snapshot.revision, 4);
    let Command::CommitStroke { stroke } = &cmds[3].command else { unreachable!() };
    store
        .apply(&CommandEnvelope {
            revision: 4,
            request_id: "undo-after-snapshot".into(),
            command: Command::UndoStroke { stroke_id: stroke.stroke_id.clone() },
            ..cmds[0].clone()
        })
        .unwrap();

    assert_eq!(
        store.publish_file("fixture-project", "ttf", snapshot.revision, b"stale").unwrap(),
        PublishOutcome::Superseded { current: 5 }
    );
    assert_eq!(store.artifact_path("fixture-project", "ttf").unwrap(), Some(normal.clone()));
    assert_eq!(std::fs::read(&normal).unwrap(), b"normal");
    assert_eq!(store.remove_orphan_files().unwrap(), 0);
}

#[test]
fn generation_snapshot_matches_applied_commands() {
    let (_dir, mut store) = open_with_project();
    let cmds = fixture("layouts_6.json");
    for env in &cmds {
        store.apply(env).unwrap();
    }
    let snapshot = store.generation_snapshot("fixture-project").unwrap();
    assert_eq!(snapshot.revision, cmds.len() as u64);
    assert_eq!(snapshot.strokes, fixture_strokes("layouts_6.json"));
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
fn resume_state_counts_undone_strokes_and_sample_query_filters() {
    let (_dir, mut store) = open_with_project();
    let cmds = fixture("undo_rewrite.json");
    for env in &cmds {
        store.apply(env).unwrap();
    }
    // 각: 획 4개(순서 0..3) → T 실행 취소, V 재작성. 활성은 L 하나지만 다음 순서는 4다.
    let state = store.resume_state("fixture-project").unwrap();
    assert_eq!(state.active.len(), 1);
    assert_eq!(state.next_order, vec![("sample-AC01".to_string(), 4)]);

    let Command::CommitStroke { stroke } = &cmds[0].command else { panic!("commit fixture") };
    store.attach_native_original("fixture-project", &stroke.stroke_id, b"pk").unwrap();
    let saved = store.sample_strokes("fixture-project", "sample-AC01").unwrap();
    assert_eq!(saved.len(), 1);
    assert_eq!(saved[0].native_original.as_deref(), Some(&b"pk"[..]));
    assert!(store.sample_strokes("fixture-project", "sample-AC00").unwrap().is_empty());

    // 원본을 읽을 수 없으면 표본 전체가 실패하지 않고 원본만 없음으로 돌아온다.
    let files = _dir.path().join("files");
    for entry in std::fs::read_dir(&files).unwrap() {
        let p = entry.unwrap().path();
        std::fs::remove_file(&p).unwrap();
        std::fs::create_dir(&p).unwrap(); // 파일 대신 디렉터리: NotFound가 아닌 읽기 오류
    }
    let saved = store.sample_strokes("fixture-project", "sample-AC01").unwrap();
    assert_eq!(saved.len(), 1);
    assert_eq!(saved[0].native_original, None);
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
    assert_eq!(store.native_original("fixture-project", &stroke.stroke_id).unwrap(), Some(b"pk-2".to_vec()));
    assert_eq!(store.native_original("fixture-project", "missing").unwrap(), None);

    // 원본 파일이 사라져도 오류가 아니라 없음으로 본다.
    std::fs::remove_file(&second).unwrap();
    assert_eq!(store.native_original("fixture-project", &stroke.stroke_id).unwrap(), None);
}
