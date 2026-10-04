//! 브리지 `generate` 왕복: 저장 → 스냅샷 → TTF 생성·검증 → 게시.

use std::{path::PathBuf, time::Instant};

use ink_contract::{Command, CommandEnvelope, Role, Stroke};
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
    // 7자로는 빈 슬롯이 남아 목록의 표본을 더 요청한다. 요청 이유를 모두 더하면 빈 슬롯 수와 같다.
    let supplement = &result.report.supplement;
    let reasons: usize = supplement.iter().map(|q| q.slots.len()).sum();
    assert_eq!(reasons, result.report.missing_slot_count as usize);
    assert_eq!(supplement[0].group_label, "A");
    assert!(supplement.iter().any(|q| q.group_label == "M·보완"));
    // 초성 요청은 모음 묶음(예: `초성 ㄱ(ㅗㅛ·받침 없음)`)으로 표기하고, 종성 요청은 모음 배치로 표기한다.
    assert!(supplement.iter().flat_map(|q| &q.slots).any(|s| s.starts_with("초성 ") && s.contains("ㅗㅛ")));
    assert!(supplement.iter().flat_map(|q| &q.slots).any(|s| s.starts_with("종성 ") && s.ends_with("(섞임)")));
    // 반환 바이트는 게시 파일과 같고, 버전 문자열에 스냅샷 리비전이 들어간다.
    assert_eq!(std::fs::read(&result.ttf_path).unwrap(), result.ttf);
    let checked = font_core::ttf::validate(&result.ttf).unwrap();
    assert_eq!(checked.mapped.len(), 7);
    assert_eq!(checked.version, font_core::ttf::version_string(result.revision));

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

/// 표본 목록 A–M의 모든 역할을 쓰면 11,172자 전체가 매핑되고 검증을 통과한다.
/// 시간·크기는 `cargo test --release -p mobile_bridge --test generate -- --nocapture`로 본다.
#[test]
fn full_sample_list_generates_every_syllable() {
    let dir = tempfile::tempdir().unwrap();
    let store = StoreHandle::open(dir.path().to_string_lossy().into_owned()).unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    let template = ink_contract::fixtures::commands("layouts_6.json").remove(0);
    let Command::CommitStroke { stroke } = &template.command else { panic!("획 확정이 아님") };
    let groups = mobile_bridge::sample_groups();
    assert_eq!(groups.iter().map(|g| g.syllables.len()).sum::<usize>(), 236);
    let kinds: Vec<(&str, bool)> = groups.iter().map(|g| (g.id.as_str(), g.supplementary)).collect();
    let mut expected: Vec<(&str, bool)> =
        ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L"].map(|id| (id, false)).into();
    expected.push(("M", true));
    assert_eq!(kinds, expected);
    let labels: Vec<&str> = groups.iter().map(|g| g.label.as_str()).collect();
    assert_eq!(&labels[..12], ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L"]);
    assert_eq!(labels[12], "M·보완");
    assert_eq!(mobile_bridge::sample_summary(), "모두 236자(기본 228 + 받침 보완 8)");

    let mut revision = 0;
    for &syllable in groups.iter().flat_map(|g| &g.syllables) {
        let d = mobile_bridge::decompose(syllable).unwrap();
        let roles: &[Role] = if d.t_char.is_some() { &[Role::L, Role::V, Role::T] } else { &[Role::L, Role::V] };
        for (order, &role) in roles.iter().enumerate() {
            let sample_id = format!("sample-{syllable:04X}");
            let stroke = Stroke {
                stroke_id: format!("{sample_id}-{order}"),
                sample_id,
                role,
                syllable,
                layout: d.layout,
                order: order as u32,
                ..stroke.clone()
            };
            let env = CommandEnvelope {
                revision,
                request_id: stroke.stroke_id.clone(),
                command: Command::CommitStroke { stroke },
                ..template.clone()
            };
            revision = store.apply(env).unwrap().revision;
        }
    }

    let started = Instant::now();
    let result = store.generate("fixture-project".into(), "테스트".into()).unwrap();
    let elapsed = started.elapsed();
    assert_eq!(result.report.mapped.chars().count(), 11_172);
    assert_eq!(result.report.missing_slot_count, 0);
    assert!(result.report.written_unmapped.is_empty());
    assert!(result.report.supplement.is_empty());
    assert_eq!(font_core::ttf::validate(&result.ttf).unwrap().mapped.len(), 11_172);
    println!("전체 생성 {elapsed:?}, TTF {} B", result.ttf.len());
}

/// 떼기 골든의 실제 DM-Font 출력 이미지를 서버 응답(`DMF1`) 형식으로 만든다.
fn golden_response() -> Vec<u8> {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../fixtures/split/golden.json");
    let g: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
    let cases = g["cases"].as_array().unwrap();
    let mut out = font_core::ai_font::MAGIC.to_vec();
    out.extend(128u16.to_le_bytes());
    for v in [0.0f32, 880.0, 1000.0 / 128.0, 1000.0 / 128.0] {
        out.extend(v.to_le_bytes());
    }
    out.extend((cases.len() as u32).to_le_bytes());
    for case in cases {
        let ch = case["ch"].as_str().unwrap().chars().next().unwrap();
        let hex = case["ink"].as_str().unwrap();
        let bits: Vec<u8> =
            (0..hex.len() / 2).map(|i| u8::from_str_radix(&hex[2 * i..2 * i + 2], 16).unwrap()).collect();
        out.extend((ch as u32).to_le_bytes());
        out.extend((0..128 * 128).map(|i| if bits[i / 8] >> (i % 8) & 1 == 1 { 0u8 } else { 255 }));
    }
    out
}

/// 조합 폰트: 쓴 음절은 그대로 두고 AI 조각이 빈 슬롯을 채워 매핑이 늘며, 어긋난 리비전은 게시하지 않는다.
#[test]
fn composed_font_fills_missing_slots_from_ai_pieces() {
    let dir = tempfile::tempdir().unwrap();
    let store = StoreHandle::open(dir.path().to_string_lossy().into_owned()).unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    let cmds = ink_contract::fixtures::commands("layouts_6.json");
    for env in cmds.iter().cloned() {
        store.apply(env).unwrap();
    }
    let revision = cmds.len() as u64;
    let plain = store.generate("fixture-project".into(), "테스트".into()).unwrap();

    let result =
        store.build_composed_font("fixture-project".into(), "조합".into(), revision, golden_response()).unwrap();
    assert_eq!(result.revision, revision);
    assert!(!result.report.ai_slots.is_empty());
    assert!(result.report.missing_slot_count < plain.report.missing_slot_count);
    assert!(result.report.mapped.chars().count() > plain.report.mapped.chars().count());
    for ch in plain.report.mapped.chars() {
        assert!(result.report.mapped.contains(ch), "{ch} 쓴 음절이 빠짐");
    }
    assert_eq!(result.report.components.len(), plain.report.components.len());
    let checked = font_core::ttf::validate(&result.ttf).unwrap();
    assert_eq!(checked.mapped.len(), result.report.mapped.chars().count());
    assert_eq!(std::fs::read(&result.ttf_path).unwrap(), result.ttf);

    let stale = store.build_composed_font("fixture-project".into(), "조합".into(), revision - 1, golden_response());
    assert!(matches!(stale, Err(mobile_bridge::BridgeError::Superseded { .. })));
}

/// 고치기: 같은 음절을 새 표본으로 다시 쓰면 그 슬롯이 새 표본으로 바뀌고, 보관한 AI 응답으로 모델 없이 조합만 다시 한다.
#[test]
fn rebuild_after_rewrite_keeps_ai_pieces_and_prefers_latest_sample() {
    let dir = tempfile::tempdir().unwrap();
    let store = StoreHandle::open(dir.path().to_string_lossy().into_owned()).unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    let cmds = ink_contract::fixtures::commands("layouts_6.json");
    for env in cmds.iter().cloned() {
        store.apply(env).unwrap();
    }
    let revision = cmds.len() as u64;
    let before =
        store.build_composed_font("fixture-project".into(), "조합".into(), revision, golden_response()).unwrap();

    // 첫 확정 획을 새 표본 ID로 다시 커밋한다(이전 표본은 남는다).
    let Command::CommitStroke { stroke } =
        &cmds.iter().find(|c| matches!(c.command, Command::CommitStroke { .. })).unwrap().command
    else {
        unreachable!()
    };
    let old_sample = stroke.sample_id.clone();
    let fixed = Stroke { stroke_id: "fix-stroke-1".into(), sample_id: "fix-1".into(), ..stroke.clone() };
    store
        .apply(CommandEnvelope {
            schema_version: cmds[0].schema_version,
            project_id: "fixture-project".into(),
            revision,
            request_id: "fix-request-1".into(),
            command: Command::CommitStroke { stroke: fixed },
        })
        .unwrap();

    let after = store.rebuild_composed_font("fixture-project".into(), "조합".into(), Vec::new()).unwrap();
    assert_eq!(after.revision, revision + 1);
    // 다시 쓴 슬롯의 출처가 새 표본으로 바뀌고, 그 밖의 슬롯과 AI 조각은 그대로다.
    assert!(after.report.components.iter().any(|c| c.sample_id == "fix-1"));
    let owned_by =
        |r: &mobile_bridge::GenerationReport, id: &str| r.components.iter().filter(|c| c.sample_id == id).count();
    assert!(owned_by(&after.report, &old_sample) < owned_by(&before.report, &old_sample));
    assert_eq!(after.report.components.len(), before.report.components.len());
    assert_eq!(after.report.ai_slots.len(), before.report.ai_slots.len());
    assert_eq!(after.report.mapped, before.report.mapped);
    assert_eq!(font_core::ttf::validate(&after.ttf).unwrap().mapped.len(), after.report.mapped.chars().count());
    // 이전 표본의 획은 저장소에 남는다(되돌리기 후보).
    let kept = store.sample_strokes("fixture-project".into(), old_sample).unwrap();
    assert!(!kept.is_empty());
}

/// AI 응답을 보관한 적이 없으면 쓴 획만으로 다시 만든다.
#[test]
fn rebuild_without_kept_response_uses_written_strokes_only() {
    let dir = tempfile::tempdir().unwrap();
    let store = StoreHandle::open(dir.path().to_string_lossy().into_owned()).unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    for env in ink_contract::fixtures::commands("layouts_6.json") {
        store.apply(env).unwrap();
    }
    let result = store.rebuild_composed_font("fixture-project".into(), "조합".into(), Vec::new()).unwrap();
    assert!(result.report.ai_slots.is_empty());
    // 쓴 7자에 더해, 받침 재사용·겹받침 합성(`Rules::ALL`)이 채운 자리로 괎·굾이 만들어진다.
    assert_eq!(result.report.mapped, "가각값고과곽괎국굾");
}

/// 화면 비트맵을 주면 쓴 슬롯 윤곽을 비트맵에서 따고, AI 입력도 같은 비트맵으로 만든다.
#[test]
fn bitmaps_feed_both_the_ai_input_and_the_composed_font() {
    let dir = tempfile::tempdir().unwrap();
    let store = StoreHandle::open(dir.path().to_string_lossy().into_owned()).unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    for env in ink_contract::fixtures::commands("layouts_6.json") {
        store.apply(env).unwrap();
    }
    let strokes = store.active_strokes("fixture-project".into()).unwrap();
    let bitmaps = || -> Vec<mobile_bridge::SampleBitmap> {
        font_core::ink_bitmap::draw_role_bitmaps(&strokes)
            .into_iter()
            .map(|b| mobile_bridge::SampleBitmap { sample_id: b.sample_id, role: b.role, pixels: b.pixels })
            .collect()
    };
    let input = store.ai_input("fixture-project".into(), bitmaps()).unwrap();
    assert_eq!(input.revision, strokes.len() as u64);
    // 참고 7자(가각값고과곽국)를 담은 입력이다: 참고 수 u32가 맨 앞에 있다.
    assert_eq!(u32::from_le_bytes(input.input[..4].try_into().unwrap()), 7);
    // 비트맵으로도 획으로 만든 것과 같은 음절이 만들어진다.
    let result = store.rebuild_composed_font("fixture-project".into(), "조합".into(), bitmaps()).unwrap();
    assert_eq!(result.report.mapped, "가각값고과곽괎국굾");
    // 빈 입력과 크기가 맞지 않는 비트맵은 오류다(조용히 빠뜨리지 않는다).
    assert!(store.ai_input("fixture-project".into(), Vec::new()).is_err());
    let mut short = bitmaps();
    short[0].pixels.truncate(10);
    assert!(store.ai_input("fixture-project".into(), short.clone()).is_err());
    assert!(store.rebuild_composed_font("fixture-project".into(), "조합".into(), short).is_err());
}

#[test]
fn affected_glyphs_counts_syllables_sharing_a_slot() {
    let target = font_core::jamo::Syllable::decompose('가' as u32).unwrap();
    let expected = font_core::coverage::affected(target, font_core::glyphs::MODEL).len() as u32;
    let info = mobile_bridge::affected_glyphs('가' as u32).unwrap();
    assert_eq!(info.count, expected);
    assert!(info.count > 0 && info.samples.len() <= 8 && !info.samples.contains(&('가' as u32)));
    assert!(mobile_bridge::affected_glyphs('A' as u32).is_none());
}

/// 검수 글자는 쓴 획만으로 정해지고, 고른 글자는 그 조각을 만든 글자 목록이 된다.
#[test]
fn review_chars_and_rewrite_list_follow_the_written_strokes() {
    let dir = tempfile::tempdir().unwrap();
    let store = StoreHandle::open(dir.path().to_string_lossy().into_owned()).unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    for env in ink_contract::fixtures::commands("layouts_6.json") {
        store.apply(env).unwrap();
    }
    let review = store.review_chars("fixture-project".into()).unwrap();
    assert!(review.windows(2).all(|w| w[0] < w[1]));
    assert!(!review.is_empty());
    assert!(store.rewrite_chars("fixture-project".into(), vec![]).unwrap().is_empty());
    let list = store.rewrite_chars("fixture-project".into(), vec![review[0]]).unwrap();
    assert!(!list.is_empty() && list.len() <= 3 && list.windows(2).all(|w| w[0] < w[1]));
}

/// 검수 화면용 역할별 폰트: 조합 폰트를 게시할 때 함께 게시되어 앱이 읽을 수 있고, 폰트가 새 리비전이 되면 옛 것은 쓰지 않는다.
#[test]
fn composed_font_publishes_role_fonts_for_the_review_screen() {
    let dir = tempfile::tempdir().unwrap();
    let store = StoreHandle::open(dir.path().to_string_lossy().into_owned()).unwrap();
    store.create_project("fixture-project".into(), "테스트".into()).unwrap();
    let cmds = ink_contract::fixtures::commands("layouts_6.json");
    let (last, early) = cmds.split_last().unwrap();
    for env in early.iter().cloned() {
        store.apply(env).unwrap();
    }
    // 만들기 전에는 역할별 폰트가 없다. 만든 뒤에는 초·중·종성 순 세 개가 있다.
    assert!(store.review_role_fonts("fixture-project".into()).unwrap().is_empty());
    store.build_composed_font("fixture-project".into(), "조합".into(), early.len() as u64, golden_response()).unwrap();
    let roles = store.review_role_fonts("fixture-project".into()).unwrap();
    assert_eq!(roles.len(), 3);
    for ttf in &roles {
        font_core::ttf::validate(ttf).unwrap();
    }
    // 획이 더 커밋된 뒤 역할별 폰트 없이 폰트만 새 리비전으로 게시되면, 옛 역할별 폰트는 현재 글자와 어긋나므로 쓰지 않는다.
    store.apply(last.clone()).unwrap();
    store.generate("fixture-project".into(), "테스트".into()).unwrap();
    assert!(store.review_role_fonts("fixture-project".into()).unwrap().is_empty());
    // 같은 리비전에서 다시 만들어도 마찬가지다: 일반 생성은 역할별 폰트를 만들지 않으므로 이전 묶음과 짝이 맞지 않는다.
    let revision = cmds.len() as u64;
    store.build_composed_font("fixture-project".into(), "조합".into(), revision, golden_response()).unwrap();
    assert_eq!(store.review_role_fonts("fixture-project".into()).unwrap().len(), 3);
    store.generate("fixture-project".into(), "테스트".into()).unwrap();
    assert!(store.review_role_fonts("fixture-project".into()).unwrap().is_empty(), "같은 리비전의 다른 TTF");
    // 폰트에 든 글자를 읽는다.
    let chars = mobile_bridge::font_chars(store.generate("fixture-project".into(), "테스트".into()).unwrap().ttf);
    assert!(chars.contains(&('가' as u32)));
    assert!(mobile_bridge::font_chars(vec![1, 2, 3]).is_empty());
    // 같은 슬롯이면 글자가 달라도 번호가 같다(갂·낚의 ㄲ). 완성형이 아닌 글자는 세 칸 모두 -1이다.
    let ids = mobile_bridge::slot_ids_of(vec!['갂' as u32, '낚' as u32, 'a' as u32]);
    assert_eq!(ids.len(), 9);
    assert_eq!(ids[2], ids[5]);
    assert_eq!(&ids[6..], &[-1, -1, -1]);
}
