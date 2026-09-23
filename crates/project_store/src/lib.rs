//! 프로젝트 저장 서비스.
//!
//! - 한 저장소 디렉터리는 `ProjectStore` 하나만 연다. SQLite 배타 잠금으로 두 번째 연결을 막는다.
//! - 명령은 트랜잭션 하나로 적용하고, 커밋이 끝난 뒤에만 저장 완료로 본다.
//! - 파일은 새 이름으로 기록 → DB 참조 갱신 → 이전 파일 정리 순서로 게시한다. 중간에 종료되면 이전
//!   정상본을 계속 가리킨다.

use std::{
    fs::{self, File},
    io::Write,
    path::{Path, PathBuf},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use ink_contract::{Command, CommandEnvelope, Role, Stroke, SCHEMA_VERSION};
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};

const DB_FILE: &str = "store.sqlite3";
const FILES_DIR: &str = "files";

/// 순서대로 적용하는 스키마 마이그레이션. 인덱스 + 1 = `PRAGMA user_version`.
const MIGRATIONS: &[&str] = &[r#"
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE commands (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    request_id TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (project_id, revision),
    UNIQUE (project_id, request_id)
);
CREATE TABLE strokes (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    stroke_id TEXT NOT NULL,
    sample_id TEXT NOT NULL,
    role TEXT NOT NULL,
    body TEXT NOT NULL,
    active INTEGER NOT NULL,
    -- 플랫폼 고유 원본(PKDrawing / Ink 직렬화) 파일 이름. 충실한 복구용이며 없을 수 있다.
    native_original TEXT,
    PRIMARY KEY (project_id, stroke_id)
);
CREATE INDEX strokes_by_sample ON strokes(project_id, sample_id, role);
CREATE TABLE artifacts (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    file_name TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY (project_id, kind)
);
"#];

#[derive(Debug, thiserror::Error)]
pub enum StoreError {
    #[error("저장소 스키마 v{found}는 이 앱(v{supported})보다 새롭다")]
    UnsupportedSchema { found: u32, supported: u32 },
    #[error("계약 스키마 v{0}는 지원하지 않는다")]
    UnsupportedContract(u32),
    #[error("프로젝트 없음: {0}")]
    ProjectNotFound(String),
    #[error("리비전 불일치: 명령 {expected}, 현재 {actual}")]
    StaleRevision { expected: u64, actual: u64 },
    #[error("명령 대상 없음: {0}")]
    TargetNotFound(String),
    #[error("SQLite: {0}")]
    Sqlite(#[from] rusqlite::Error),
    #[error("파일: {0}")]
    Io(#[from] std::io::Error),
    #[error("직렬화: {0}")]
    Json(#[from] serde_json::Error),
}

pub type Result<T> = std::result::Result<T, StoreError>;

/// 저장된 획과 복구용 플랫폼 고유 원본.
#[derive(Debug, Clone, PartialEq)]
pub struct SavedStroke {
    pub stroke: Stroke,
    /// 붙어 있지 않거나 파일이 사라졌으면 `None`(공통 획으로 복구한다).
    pub native_original: Option<Vec<u8>>,
}

/// 생성 작업이 읽는 특정 리비전의 활성 획.
#[derive(Debug, Clone, PartialEq)]
pub struct Snapshot {
    pub revision: u64,
    /// 확정 순서.
    pub strokes: Vec<Stroke>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PublishOutcome {
    Published(PathBuf),
    /// 스냅샷 뒤에 프로젝트가 바뀌었거나 더 새로운 리비전의 산출물이 이미 있어 게시하지 않았다.
    Superseded {
        current: u64,
    },
}

/// 작성 화면을 이어 쓰기 위한 상태.
#[derive(Debug, Clone, PartialEq)]
pub struct ResumeState {
    /// 확정 순서대로의 활성 획(원본 없음).
    pub active: Vec<Stroke>,
    /// 표본별 다음 획 순서. 실행 취소·재작성된 획까지 포함해 계산하므로 번호가 다시 쓰이지 않는다.
    pub next_order: Vec<(String, u32)>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Applied {
    /// 적용 후 프로젝트 리비전.
    pub revision: u64,
    /// 같은 `request_id`가 이미 적용돼 이번 호출은 아무것도 바꾸지 않았다.
    pub duplicate: bool,
}

pub struct ProjectStore {
    conn: Connection,
    root: PathBuf,
}

impl ProjectStore {
    /// 저장소 디렉터리를 열고 필요한 마이그레이션을 적용한다.
    pub fn open(root: impl AsRef<Path>) -> Result<Self> {
        let root = root.as_ref().to_path_buf();
        fs::create_dir_all(root.join(FILES_DIR))?;
        let mut conn = Connection::open(root.join(DB_FILE))?;
        // 연결은 하나뿐이므로 잠금 대기는 다른 저장 서비스가 열려 있다는 뜻이다. 오래 기다리지 않는다.
        conn.busy_timeout(Duration::from_millis(250))?;
        conn.pragma_update(None, "locking_mode", "EXCLUSIVE")?;
        conn.pragma_update(None, "journal_mode", "WAL")?;
        conn.pragma_update(None, "synchronous", "FULL")?;
        conn.pragma_update(None, "foreign_keys", true)?;
        migrate(&mut conn)?;
        Ok(Self { conn, root })
    }

    pub fn create_project(&mut self, project_id: &str, name: &str) -> Result<()> {
        self.conn.execute("INSERT INTO projects (id, name) VALUES (?1, ?2)", params![project_id, name])?;
        Ok(())
    }

    /// 없을 때만 만든다. 이미 있으면 이름을 바꾸지 않는다.
    pub fn ensure_project(&mut self, project_id: &str, name: &str) -> Result<()> {
        self.conn.execute("INSERT OR IGNORE INTO projects (id, name) VALUES (?1, ?2)", params![project_id, name])?;
        Ok(())
    }

    pub fn revision(&self, project_id: &str) -> Result<u64> {
        self.conn
            .query_row("SELECT revision FROM projects WHERE id = ?1", [project_id], |r| r.get::<_, i64>(0))
            .optional()?
            .map(|r| r as u64)
            .ok_or_else(|| StoreError::ProjectNotFound(project_id.into()))
    }

    /// 명령 하나를 트랜잭션으로 적용한다. `Ok`가 반환되면 디스크에 커밋된 상태다.
    pub fn apply(&mut self, env: &CommandEnvelope) -> Result<Applied> {
        if env.schema_version != SCHEMA_VERSION {
            return Err(StoreError::UnsupportedContract(env.schema_version));
        }
        let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let current = tx
            .query_row("SELECT revision FROM projects WHERE id = ?1", [&env.project_id], |r| r.get::<_, i64>(0))
            .optional()?
            .ok_or_else(|| StoreError::ProjectNotFound(env.project_id.clone()))? as u64;

        let seen: Option<i64> = tx
            .query_row(
                "SELECT revision FROM commands WHERE project_id = ?1 AND request_id = ?2",
                params![env.project_id, env.request_id],
                |r| r.get(0),
            )
            .optional()?;
        if let Some(rev) = seen {
            return Ok(Applied { revision: rev as u64, duplicate: true });
        }
        if env.revision != current {
            return Err(StoreError::StaleRevision { expected: env.revision, actual: current });
        }

        match &env.command {
            Command::CommitStroke { stroke } => {
                if stroke.schema_version != SCHEMA_VERSION {
                    return Err(StoreError::UnsupportedContract(stroke.schema_version));
                }
                tx.execute(
                    "INSERT INTO strokes (project_id, stroke_id, sample_id, role, body, active)
                     VALUES (?1, ?2, ?3, ?4, ?5, 1)",
                    params![
                        env.project_id,
                        stroke.stroke_id,
                        stroke.sample_id,
                        role_key(stroke.role),
                        serde_json::to_string(stroke)?
                    ],
                )?;
            }
            Command::UndoStroke { stroke_id } => {
                let n = tx.execute(
                    "UPDATE strokes SET active = 0 WHERE project_id = ?1 AND stroke_id = ?2 AND active = 1",
                    params![env.project_id, stroke_id],
                )?;
                if n == 0 {
                    return Err(StoreError::TargetNotFound(stroke_id.clone()));
                }
            }
            Command::RewriteRole { sample_id, role } => {
                tx.execute(
                    "UPDATE strokes SET active = 0 WHERE project_id = ?1 AND sample_id = ?2 AND role = ?3",
                    params![env.project_id, sample_id, role_key(*role)],
                )?;
            }
        }

        let next = current + 1;
        tx.execute(
            "INSERT INTO commands (project_id, revision, request_id, body) VALUES (?1, ?2, ?3, ?4)",
            params![env.project_id, next as i64, env.request_id, serde_json::to_string(&env.command)?],
        )?;
        tx.execute("UPDATE projects SET revision = ?2 WHERE id = ?1", params![env.project_id, next as i64])?;
        tx.commit()?;
        Ok(Applied { revision: next, duplicate: false })
    }

    /// 현재 유효한 획을 확정 순서대로 반환한다.
    pub fn active_strokes(&self, project_id: &str) -> Result<Vec<Stroke>> {
        let mut stmt =
            self.conn.prepare("SELECT body FROM strokes WHERE project_id = ?1 AND active = 1 ORDER BY rowid")?;
        let rows = stmt.query_map([project_id], |r| r.get::<_, String>(0))?;
        rows.map(|body| Ok(serde_json::from_str(&body?)?)).collect()
    }

    /// 생성 입력. 연결이 하나뿐이고 쓰기는 `&mut self`라 두 읽기 사이에 명령이 끼어들지 않는다.
    pub fn generation_snapshot(&self, project_id: &str) -> Result<Snapshot> {
        Ok(Snapshot { revision: self.revision(project_id)?, strokes: self.active_strokes(project_id)? })
    }

    /// 이어 쓰기 상태. 원본 파일은 읽지 않는다.
    pub fn resume_state(&self, project_id: &str) -> Result<ResumeState> {
        let mut stmt = self.conn.prepare(
            "SELECT sample_id, MAX(json_extract(body, '$.order')) + 1 FROM strokes
             WHERE project_id = ?1 GROUP BY sample_id ORDER BY sample_id",
        )?;
        let next_order = stmt
            .query_map([project_id], |r| Ok((r.get::<_, String>(0)?, r.get::<_, u32>(1)?)))?
            .collect::<std::result::Result<_, _>>()?;
        Ok(ResumeState { active: self.active_strokes(project_id)?, next_order })
    }

    /// 표본 하나의 활성 획과 원본. 표본 인덱스로 조회하며 한 번의 질의로 원본 참조를 함께 읽는다.
    pub fn sample_strokes(&self, project_id: &str, sample_id: &str) -> Result<Vec<SavedStroke>> {
        let mut stmt = self.conn.prepare(
            "SELECT body, native_original FROM strokes
             WHERE project_id = ?1 AND sample_id = ?2 AND active = 1 ORDER BY rowid",
        )?;
        let rows = stmt.query_map(params![project_id, sample_id], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, Option<String>>(1)?))
        })?;
        rows.map(|row| {
            let (body, original) = row?;
            // 원본은 복구용이다. 읽지 못하면(권한·손상 등) 공통 획으로 복구하도록 없음으로 둔다.
            Ok(SavedStroke {
                stroke: serde_json::from_str(&body)?,
                native_original: self.read_file(original).unwrap_or(None),
            })
        })
        .collect()
    }

    /// 획의 플랫폼 고유 원본. 붙어 있지 않거나 파일이 사라졌으면 `None`(공통 획으로 복구한다).
    pub fn native_original(&self, project_id: &str, stroke_id: &str) -> Result<Option<Vec<u8>>> {
        let name: Option<Option<String>> = self
            .conn
            .query_row(
                "SELECT native_original FROM strokes WHERE project_id = ?1 AND stroke_id = ?2",
                params![project_id, stroke_id],
                |r| r.get(0),
            )
            .optional()?;
        self.read_file(name.flatten())
    }

    /// `files/` 안의 파일. 이름이 없거나 파일이 사라졌으면 `None`.
    fn read_file(&self, name: Option<String>) -> Result<Option<Vec<u8>>> {
        let Some(name) = name else { return Ok(None) };
        match fs::read(self.root.join(FILES_DIR).join(name)) {
            Ok(bytes) => Ok(Some(bytes)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e.into()),
        }
    }

    /// 생성 산출물(TTF 등)을 게시한다. 이전 정상본은 DB 참조가 바뀐 뒤에만 지운다.
    /// `revision`은 산출물을 만든 스냅샷의 리비전이다. 그 뒤로 명령(획 확정·실행 취소·재작성)이 적용됐거나
    /// 더 새로운 리비전의 산출물이 이미 있으면 덮어쓰지 않는다(수정·취소된 생성 작업).
    pub fn publish_file(
        &mut self,
        project_id: &str,
        kind: &str,
        revision: u64,
        bytes: &[u8],
    ) -> Result<PublishOutcome> {
        let previous: Option<(String, u64)> = self
            .conn
            .query_row(
                "SELECT file_name, revision FROM artifacts WHERE project_id = ?1 AND kind = ?2",
                params![project_id, kind],
                |r| Ok((r.get(0)?, r.get::<_, i64>(1)? as u64)),
            )
            .optional()?;
        let project = self.revision(project_id)?;
        let current = previous.as_ref().map_or(project, |(_, published)| project.max(*published));
        if current > revision {
            return Ok(PublishOutcome::Superseded { current });
        }
        let (file_name, path) = self.write_file(&format!("{project_id}-{kind}-r{revision}"), bytes)?;
        let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let previous = previous.map(|(name, _)| name);
        tx.execute(
            "INSERT INTO artifacts (project_id, kind, file_name, revision) VALUES (?1, ?2, ?3, ?4)
             ON CONFLICT (project_id, kind) DO UPDATE SET file_name = excluded.file_name, revision = excluded.revision",
            params![project_id, kind, file_name, revision as i64],
        )?;
        tx.commit()?;
        if let Some(prev) = previous {
            let _ = fs::remove_file(self.root.join(FILES_DIR).join(prev));
        }
        Ok(PublishOutcome::Published(path))
    }

    /// 확정된 획에 플랫폼 고유 원본을 붙인다. 공통 획 커밋과 별도로, 저장 큐에서 이어서 호출한다.
    pub fn attach_native_original(&mut self, project_id: &str, stroke_id: &str, bytes: &[u8]) -> Result<PathBuf> {
        let (file_name, path) = self.write_file(&format!("{project_id}-native-{stroke_id}"), bytes)?;
        let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let previous: Option<Option<String>> = tx
            .query_row(
                "SELECT native_original FROM strokes WHERE project_id = ?1 AND stroke_id = ?2",
                params![project_id, stroke_id],
                |r| r.get(0),
            )
            .optional()?;
        let Some(previous) = previous else {
            drop(tx);
            let _ = fs::remove_file(&path);
            return Err(StoreError::TargetNotFound(stroke_id.into()));
        };
        tx.execute(
            "UPDATE strokes SET native_original = ?3 WHERE project_id = ?1 AND stroke_id = ?2",
            params![project_id, stroke_id, file_name],
        )?;
        tx.commit()?;
        if let Some(prev) = previous {
            let _ = fs::remove_file(self.root.join(FILES_DIR).join(prev));
        }
        Ok(path)
    }

    /// 임시 파일에 기록·동기화한 뒤 최종 이름으로 바꾼다. DB 참조 갱신은 호출자가 한다.
    fn write_file(&self, stem: &str, bytes: &[u8]) -> Result<(String, PathBuf)> {
        let dir = self.root.join(FILES_DIR);
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
        let file_name = format!("{stem}-{nanos}");
        let tmp = dir.join(format!(".{file_name}.tmp"));
        {
            let mut f = File::create(&tmp)?;
            f.write_all(bytes)?;
            f.sync_all()?;
        }
        let path = dir.join(&file_name);
        fs::rename(&tmp, &path)?;
        sync_dir(&dir)?;
        Ok((file_name, path))
    }

    pub fn artifact_path(&self, project_id: &str, kind: &str) -> Result<Option<PathBuf>> {
        let name: Option<String> = self
            .conn
            .query_row(
                "SELECT file_name FROM artifacts WHERE project_id = ?1 AND kind = ?2",
                params![project_id, kind],
                |r| r.get(0),
            )
            .optional()?;
        Ok(name.map(|n| self.root.join(FILES_DIR).join(n)))
    }

    /// DB가 가리키지 않는 파일(중단된 게시의 잔여물)을 지운다. 앱 시작 시 호출한다.
    pub fn remove_orphan_files(&self) -> Result<usize> {
        // 파일을 참조하는 모든 테이블을 합친다. 새 참조 컬럼을 추가하면 여기에도 넣는다.
        let mut stmt = self.conn.prepare(
            "SELECT file_name FROM artifacts
             UNION SELECT native_original FROM strokes WHERE native_original IS NOT NULL",
        )?;
        let referenced: std::collections::HashSet<String> =
            stmt.query_map([], |r| r.get(0))?.collect::<std::result::Result<_, _>>()?;
        let mut removed = 0;
        for entry in fs::read_dir(self.root.join(FILES_DIR))? {
            let entry = entry?;
            let name = entry.file_name().to_string_lossy().into_owned();
            if !referenced.contains(&name) {
                fs::remove_file(entry.path())?;
                removed += 1;
            }
        }
        Ok(removed)
    }
}

fn role_key(role: Role) -> &'static str {
    match role {
        Role::L => "L",
        Role::V => "V",
        Role::T => "T",
    }
}

fn migrate(conn: &mut Connection) -> Result<()> {
    let version: u32 = conn.pragma_query_value(None, "user_version", |r| r.get(0))?;
    let supported = MIGRATIONS.len() as u32;
    if version > supported {
        return Err(StoreError::UnsupportedSchema { found: version, supported });
    }
    for (i, sql) in MIGRATIONS.iter().enumerate().skip(version as usize) {
        let tx = conn.transaction()?;
        tx.execute_batch(sql)?;
        tx.pragma_update(None, "user_version", i as u32 + 1)?;
        tx.commit()?;
    }
    Ok(())
}

#[cfg(unix)]
fn sync_dir(dir: &Path) -> Result<()> {
    File::open(dir)?.sync_all()?;
    Ok(())
}

#[cfg(not(unix))]
fn sync_dir(_dir: &Path) -> Result<()> {
    Ok(())
}
