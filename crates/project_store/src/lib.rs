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
use rusqlite::{params, Connection, OptionalExtension, Transaction, TransactionBehavior};

const DB_FILE: &str = "store.sqlite3";
const FILES_DIR: &str = "files";

/// 순서대로 적용하는 스키마 마이그레이션. 인덱스 + 1 = `PRAGMA user_version`.
const MIGRATIONS: &[&str] = &[
    r#"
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
"#,
    // 단계마다 앱이 종료돼도 하던 것을 이어 하려는 진행 상태. 본문은 호스트가 정하는 불투명한 문자열이다.
    r#"
CREATE TABLE progress (
    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    body TEXT NOT NULL
);
"#,
];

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
    /// SQLite·파일 어느 쪽이든 공간 부족. 트랜잭션은 되돌려졌으므로 공간을 확보한 뒤 같은 명령을 다시 적용하면 된다.
    #[error("저장 공간이 부족하다")]
    StorageFull,
    #[error("SQLite: {0}")]
    Sqlite(rusqlite::Error),
    #[error("파일: {0}")]
    Io(std::io::Error),
    #[error("직렬화: {0}")]
    Json(#[from] serde_json::Error),
}

impl From<rusqlite::Error> for StoreError {
    fn from(e: rusqlite::Error) -> Self {
        match e.sqlite_error_code() {
            Some(rusqlite::ErrorCode::DiskFull) => Self::StorageFull,
            _ => Self::Sqlite(e),
        }
    }
}

impl From<std::io::Error> for StoreError {
    fn from(e: std::io::Error) -> Self {
        match e.kind() {
            std::io::ErrorKind::StorageFull => Self::StorageFull,
            _ => Self::Io(e),
        }
    }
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
        let mut applied = self.apply_all(std::slice::from_ref(env))?;
        Ok(applied.remove(0))
    }

    /// 명령 여러 개를 순서대로 한 트랜잭션에 적용한다. 하나라도 실패하면 아무것도 바뀌지 않는다.
    /// 한 사용자 동작이 만든 명령들(새 획과 앞 획 역할 재배정 등)이 중간 상태로 남지 않게 한다.
    /// 봉투마다 리비전이 하나씩 오르므로 `revision`은 앞 봉투보다 1 커야 한다.
    pub fn apply_all(&mut self, envs: &[CommandEnvelope]) -> Result<Vec<Applied>> {
        let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let applied = envs.iter().map(|env| apply_in(&tx, env)).collect::<Result<Vec<_>>>()?;
        tx.commit()?;
        Ok(applied)
    }
}

/// 트랜잭션 안에서 명령 하나를 적용한다. 이미 적용한 `request_id`면 바꾸지 않고 그때 리비전을 돌려준다.
fn apply_in(tx: &Transaction, env: &CommandEnvelope) -> Result<Applied> {
    if env.schema_version != SCHEMA_VERSION {
        return Err(StoreError::UnsupportedContract(env.schema_version));
    }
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
        Command::AssignRoles { sample_id, assignments } => {
            // 역할은 조회용 열과 획 본문에 함께 있다. 둘 다 바꿔야 생성·복원이 같은 역할을 본다.
            for a in assignments {
                let n = tx.execute(
                    "UPDATE strokes SET role = ?4, body = json_set(body, '$.role', ?4)
                         WHERE project_id = ?1 AND sample_id = ?2 AND stroke_id = ?3 AND active = 1",
                    params![env.project_id, sample_id, a.stroke_id, role_key(a.role)],
                )?;
                if n == 0 {
                    return Err(StoreError::TargetNotFound(a.stroke_id.clone()));
                }
            }
        }
    }

    let next = current + 1;
    tx.execute(
        "INSERT INTO commands (project_id, revision, request_id, body) VALUES (?1, ?2, ?3, ?4)",
        params![env.project_id, next as i64, env.request_id, serde_json::to_string(&env.command)?],
    )?;
    tx.execute("UPDATE projects SET revision = ?2 WHERE id = ?1", params![env.project_id, next as i64])?;
    Ok(Applied { revision: next, duplicate: false })
}

impl ProjectStore {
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

    /// 진행 상태(호스트가 정한 문자열)를 저장한다. 앱이 어느 단계에서 종료돼도 하던 화면·선택·위치로 돌아가는 데 쓴다.
    pub fn set_progress(&mut self, project_id: &str, body: &str) -> Result<()> {
        self.revision(project_id)?;
        self.conn.execute(
            "INSERT INTO progress (project_id, body) VALUES (?1, ?2)
             ON CONFLICT(project_id) DO UPDATE SET body = excluded.body",
            params![project_id, body],
        )?;
        Ok(())
    }

    /// 저장한 진행 상태. 없으면 `None`.
    pub fn progress(&self, project_id: &str) -> Result<Option<String>> {
        Ok(self
            .conn
            .query_row("SELECT body FROM progress WHERE project_id = ?1", params![project_id], |r| r.get(0))
            .optional()?)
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
        let path = self.write_and_link(&format!("{project_id}-{kind}-r{revision}"), bytes, |tx, file_name| {
            tx.execute(
                "INSERT INTO artifacts (project_id, kind, file_name, revision) VALUES (?1, ?2, ?3, ?4)
                 ON CONFLICT (project_id, kind) DO UPDATE SET file_name = excluded.file_name, revision = excluded.revision",
                params![project_id, kind, file_name, revision as i64],
            )?;
            Ok(previous.map(|(name, _)| name))
        })?;
        Ok(PublishOutcome::Published(path))
    }

    /// 확정된 획에 플랫폼 고유 원본을 붙인다. 공통 획 커밋과 별도로, 저장 큐에서 이어서 호출한다.
    pub fn attach_native_original(&mut self, project_id: &str, stroke_id: &str, bytes: &[u8]) -> Result<PathBuf> {
        self.write_and_link(&format!("{project_id}-native-{stroke_id}"), bytes, |tx, file_name| {
            let previous = tx
                .query_row(
                    "SELECT native_original FROM strokes WHERE project_id = ?1 AND stroke_id = ?2",
                    params![project_id, stroke_id],
                    |r| r.get::<_, Option<String>>(0),
                )
                .optional()?
                .ok_or_else(|| StoreError::TargetNotFound(stroke_id.into()))?;
            tx.execute(
                "UPDATE strokes SET native_original = ?3 WHERE project_id = ?1 AND stroke_id = ?2",
                params![project_id, stroke_id, file_name],
            )?;
            Ok(previous)
        })
    }

    /// 새 파일 기록 → `link`로 DB 참조 교체(트랜잭션 하나) → `link`가 돌려준 이전 파일 삭제.
    /// 임시 파일은 기록·동기화한 뒤 최종 이름으로 바꾼다. 참조가 바뀌기 전 어느 단계든 실패하면 새 파일을 지운다.
    /// 저장 큐가 1초마다 다시 시도하므로, 공간이 부족할 때 실패한 시도의 잔여물이 복구에 필요한 공간을 잡지 않게 한다.
    fn write_and_link(
        &mut self,
        stem: &str,
        bytes: &[u8],
        link: impl FnOnce(&rusqlite::Transaction, &str) -> Result<Option<String>>,
    ) -> Result<PathBuf> {
        let dir = self.root.join(FILES_DIR);
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
        let file_name = format!("{stem}-{nanos}");
        let tmp = dir.join(format!(".{file_name}.tmp"));
        let path = dir.join(&file_name);
        let linked = (|| -> Result<Option<String>> {
            let mut f = File::create(&tmp)?;
            f.write_all(bytes)?;
            f.sync_all()?;
            fs::rename(&tmp, &path)?;
            sync_dir(&dir)?;
            let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
            let previous = link(&tx, &file_name)?;
            tx.commit()?;
            Ok(previous)
        })();
        match linked {
            Ok(previous) => {
                if let Some(prev) = previous {
                    let _ = fs::remove_file(dir.join(prev));
                }
                Ok(path)
            }
            Err(e) => {
                let _ = fs::remove_file(&tmp);
                let _ = fs::remove_file(&path);
                Err(e)
            }
        }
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
    /// 정리는 공간 회수용이다. 지우지 못한 항목(하위 디렉터리·권한 등)은 건너뛰고 지운 개수만 센다.
    pub fn remove_orphan_files(&self) -> Result<usize> {
        // 파일을 참조하는 모든 테이블을 합친다. 새 참조 컬럼을 추가하면 여기에도 넣는다.
        let mut stmt = self.conn.prepare(
            "SELECT file_name FROM artifacts
             UNION SELECT native_original FROM strokes WHERE native_original IS NOT NULL",
        )?;
        let referenced: std::collections::HashSet<String> =
            stmt.query_map([], |r| r.get(0))?.collect::<std::result::Result<_, _>>()?;
        let mut removed = 0;
        for entry in fs::read_dir(self.root.join(FILES_DIR))?.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            if !referenced.contains(&name) && fs::remove_file(entry.path()).is_ok() {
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
    migrate_with(conn, MIGRATIONS)
}

/// 단계마다 스키마 변경과 `user_version`을 한 트랜잭션으로 적용한다. 실패하면 그 단계 전 버전에 머문다.
fn migrate_with(conn: &mut Connection, migrations: &[&str]) -> Result<()> {
    let version: u32 = conn.pragma_query_value(None, "user_version", |r| r.get(0))?;
    let supported = migrations.len() as u32;
    if version > supported {
        return Err(StoreError::UnsupportedSchema { found: version, supported });
    }
    for (i, sql) in migrations.iter().enumerate().skip(version as usize) {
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

/// 연결 내부(페이지 한도·임시 트리거·마이그레이션 목록)를 건드려 실패를 주입하는 복구 테스트.
#[cfg(test)]
mod tests {
    use super::*;
    use ink_contract::fixtures::{commands as fixture, strokes as fixture_strokes};

    const PROJECT: &str = "fixture-project";

    fn open_with_project() -> (tempfile::TempDir, ProjectStore) {
        let dir = tempfile::tempdir().unwrap();
        let mut store = ProjectStore::open(dir.path()).unwrap();
        store.create_project(PROJECT, "테스트").unwrap();
        (dir, store)
    }

    fn files(dir: &tempfile::TempDir) -> Vec<String> {
        let mut names: Vec<String> = fs::read_dir(dir.path().join(FILES_DIR))
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        names.sort();
        names
    }

    /// 획 하나를 확정하고 TTF·원본(`ttf-1`·`pk-1`)을 게시한 저장소. 반환: (게시한 TTF 경로, 획 ID).
    fn with_published_files(store: &mut ProjectStore) -> (PathBuf, String) {
        store.apply(&fixture("no_pressure.json")[0]).unwrap();
        let id = fixture_strokes("no_pressure.json")[0].stroke_id.clone();
        let PublishOutcome::Published(ttf) = store.publish_file(PROJECT, "ttf", 1, b"ttf-1").unwrap() else {
            panic!("게시되지 않음");
        };
        store.attach_native_original(PROJECT, &id, b"pk-1").unwrap();
        (ttf, id)
    }

    #[test]
    fn storage_full_rolls_back_and_same_command_resumes() {
        let (_dir, mut store) = open_with_project();
        let pages: u32 = store.conn.pragma_query_value(None, "page_count", |r| r.get(0)).unwrap();
        store.conn.pragma_update(None, "max_page_count", pages).unwrap();

        let cmds = fixture("layouts_6.json");
        let failed = cmds
            .iter()
            .position(|env| match store.apply(env) {
                Ok(_) => false,
                Err(StoreError::StorageFull) => true,
                Err(e) => panic!("공간 부족이 아닌 오류: {e}"),
            })
            .expect("페이지 한도 안에 모든 명령이 들어감");
        assert_eq!(store.revision(PROJECT).unwrap(), failed as u64);
        let rows: i64 = store.conn.query_row("SELECT COUNT(*) FROM strokes", [], |r| r.get(0)).unwrap();
        let commands: i64 = store.conn.query_row("SELECT COUNT(*) FROM commands", [], |r| r.get(0)).unwrap();
        assert_eq!((rows, commands), (failed as i64, failed as i64));

        // 공간이 생기면 저장 큐가 같은 봉투(같은 request_id)로 다시 적용해 이어진다.
        store.conn.pragma_update(None, "max_page_count", 1_000_000).unwrap();
        for env in &cmds[failed..] {
            assert!(!store.apply(env).unwrap().duplicate);
        }
        assert_eq!(store.revision(PROJECT).unwrap(), cmds.len() as u64);
        assert_eq!(store.active_strokes(PROJECT).unwrap().len(), cmds.len());
    }

    #[cfg(unix)]
    #[test]
    fn failed_file_write_keeps_previous_and_leaves_nothing() {
        use std::os::unix::fs::PermissionsExt;

        let (dir, mut store) = open_with_project();
        let (ttf, id) = with_published_files(&mut store);
        let before = files(&dir);

        let files_dir = dir.path().join(FILES_DIR);
        fs::set_permissions(&files_dir, fs::Permissions::from_mode(0o555)).unwrap();
        let publish = store.publish_file(PROJECT, "ttf", 1, b"ttf-2");
        let attach = store.attach_native_original(PROJECT, &id, b"pk-2");
        fs::set_permissions(&files_dir, fs::Permissions::from_mode(0o755)).unwrap();

        assert!(publish.is_err() && attach.is_err());
        assert_eq!(store.artifact_path(PROJECT, "ttf").unwrap(), Some(ttf));
        assert_eq!(store.native_original(PROJECT, &id).unwrap(), Some(b"pk-1".to_vec()));
        assert_eq!(files(&dir), before);
    }

    #[test]
    fn failed_db_update_removes_new_file() {
        let (dir, mut store) = open_with_project();
        let (ttf, id) = with_published_files(&mut store);
        let before = files(&dir);

        // 파일 기록은 성공하고 참조 갱신만 실패하게 한다. 임시 트리거는 이 연결에만 있고 스키마를 바꾸지 않는다.
        store
            .conn
            .execute_batch(
                "CREATE TEMP TRIGGER fail_artifact BEFORE INSERT ON main.artifacts BEGIN SELECT RAISE(ABORT, 'test'); END;
                 CREATE TEMP TRIGGER fail_stroke BEFORE UPDATE ON main.strokes BEGIN SELECT RAISE(ABORT, 'test'); END;",
            )
            .unwrap();
        assert!(matches!(store.publish_file(PROJECT, "ttf", 1, b"ttf-2"), Err(StoreError::Sqlite(_))));
        assert!(matches!(store.attach_native_original(PROJECT, &id, b"pk-2"), Err(StoreError::Sqlite(_))));

        assert_eq!(files(&dir), before);
        assert_eq!(store.artifact_path(PROJECT, "ttf").unwrap(), Some(ttf));
        assert_eq!(store.native_original(PROJECT, &id).unwrap(), Some(b"pk-1".to_vec()));
    }

    #[test]
    fn failed_migration_keeps_previous_version_and_data() {
        let (dir, mut store) = open_with_project();
        store.apply(&fixture("no_pressure.json")[0]).unwrap();

        // 두 번째 단계가 테이블을 만든 뒤 실패한다. 그 단계 전체가 되돌려져야 한다.
        let broken = [MIGRATIONS[0], MIGRATIONS[1], "CREATE TABLE added (a); INSERT INTO missing VALUES (1);"];
        assert!(migrate_with(&mut store.conn, &broken).is_err());
        let version: u32 = store.conn.pragma_query_value(None, "user_version", |r| r.get(0)).unwrap();
        let added: i64 =
            store.conn.query_row("SELECT COUNT(*) FROM sqlite_master WHERE name = 'added'", [], |r| r.get(0)).unwrap();
        assert_eq!((version, added), (2, 0));
        drop(store);

        let store = ProjectStore::open(dir.path()).unwrap();
        assert_eq!(store.revision(PROJECT).unwrap(), 1);
        assert_eq!(store.active_strokes(PROJECT).unwrap().len(), 1);
    }

    #[test]
    fn progress_is_saved_overwritten_and_survives_reopen() {
        let (dir, mut store) = open_with_project();
        assert_eq!(store.progress(PROJECT).unwrap(), None);
        store.set_progress(PROJECT, r#"{"stage":"review"}"#).unwrap();
        store.set_progress(PROJECT, r#"{"stage":"fixing"}"#).unwrap();
        assert!(store.set_progress("없는-프로젝트", "x").is_err());
        drop(store);
        let store = ProjectStore::open(dir.path()).unwrap();
        assert_eq!(store.progress(PROJECT).unwrap().as_deref(), Some(r#"{"stage":"fixing"}"#));
    }

    #[test]
    fn version_one_store_opens_and_gains_the_progress_table() {
        let dir = tempfile::tempdir().unwrap();
        {
            let mut conn = Connection::open(dir.path().join(DB_FILE)).unwrap();
            migrate_with(&mut conn, &MIGRATIONS[..1]).unwrap();
            conn.execute("INSERT INTO projects (id, name) VALUES ('p', 'n')", []).unwrap();
        }
        fs::create_dir_all(dir.path().join(FILES_DIR)).unwrap();
        let mut store = ProjectStore::open(dir.path()).unwrap();
        store.set_progress("p", "{}").unwrap();
        assert_eq!(store.progress("p").unwrap().as_deref(), Some("{}"));
    }

    #[test]
    fn newer_schema_is_refused_without_touching_it() {
        let (dir, mut store) = open_with_project();
        store.apply(&fixture("no_pressure.json")[0]).unwrap();
        store.conn.pragma_update(None, "user_version", 99).unwrap();
        drop(store);

        assert!(matches!(
            ProjectStore::open(dir.path()),
            Err(StoreError::UnsupportedSchema { found: 99, supported: 2 })
        ));
        let conn = Connection::open(dir.path().join(DB_FILE)).unwrap();
        let version: u32 = conn.pragma_query_value(None, "user_version", |r| r.get(0)).unwrap();
        let revision: i64 = conn.query_row("SELECT revision FROM projects", [], |r| r.get(0)).unwrap();
        assert_eq!((version, revision), (99, 1));
    }

    #[test]
    fn orphan_cleanup_skips_what_it_cannot_remove() {
        let (dir, store) = open_with_project();
        let files_dir = dir.path().join(FILES_DIR);
        fs::create_dir(files_dir.join("stray-dir")).unwrap();
        fs::write(files_dir.join(".leftover.tmp"), b"x").unwrap();

        assert_eq!(store.remove_orphan_files().unwrap(), 1);
        assert_eq!(files(&dir), ["stray-dir"]);
    }
}
