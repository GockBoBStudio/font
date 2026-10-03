import CaptureKit
import Foundation

/// 홈 목록의 글씨체 한 개. 획 저장소는 `dir`에, 마지막으로 만든 TTF는 `FontLibrary.ttfURL`에 둔다.
struct FontEntry: Codable, Equatable {
    var id: String
    var name: String
    var createdAt: Date
    /// Application Support 기준 저장소 폴더.
    var dir: String
    /// 저장소 안 프로젝트 ID.
    var projectId: String
    /// 지금까지 쓴 글자 수(홈 진행 막대용).
    var written = 0
    /// 만든 폰트의 글자 수. 0이면 아직 만들지 않았다.
    var glyphs = 0
    var builtAt: Date?

    var isDone: Bool { glyphs > 0 }
}

/// 글씨체 목록과 열린 프로젝트. 글씨체마다 저장소 폴더를 따로 쓰므로 한 글씨체를 지워도 다른 글씨체에 영향이 없다.
/// 예전 단일 프로젝트(`projects`, ID `prototype`)는 처음 열 때 첫 글씨체로 목록에 올린다(폴더는 옮기지 않는다).
final class FontLibrary {
    static let shared = FontLibrary()
    static let legacyId = "legacy"
    /// 글씨체 이름 최대 길이(시안: 12칸).
    static let maxName = 12

    private let defaults = UserDefaults.standard
    private let key = "fonts.list"
    private var opened: [String: CaptureProject] = [:]
    private var renameTickets: [String: Int] = [:]

    var all: [FontEntry] {
        if let data = defaults.data(forKey: key), let list = try? JSONDecoder().decode([FontEntry].self, from: data) { return list }
        return migrate()
    }

    func entry(_ id: String) -> FontEntry? { all.first { $0.id == id } }

    func add(name: String) -> FontEntry {
        let id = String(UUID().uuidString.prefix(8)).lowercased()
        let entry = FontEntry(id: id, name: name, createdAt: Date(), dir: "fonts/\(id)", projectId: id)
        save(all + [entry])
        return entry
    }

    func update(_ id: String, _ change: (inout FontEntry) -> Void) {
        save(all.map { e in
            guard e.id == id else { return e }
            var copy = e
            change(&copy)
            return copy
        })
    }

    /// 프로젝트는 한 번 연 뒤 들고 있는다(작성 화면을 다시 열어도 저장소를 다시 열지 않는다).
    func project(_ id: String) -> CaptureProject? {
        if let p = opened[id] { return p }
        guard let e = entry(id) else { return nil }
        let p = CaptureProject(rootDir: Self.support(e.dir), projectId: e.projectId, projectName: e.name)
        opened[id] = p
        return p
    }

    var openProjects: [CaptureProject] { Array(opened.values) }

    /// 목록에서 지우고 저장소·TTF를 삭제한다. 열린 저장소가 있으면 먼저 닫아야 하지만 `SaveQueue`는 폴더 삭제만으로 다음 실행에 새로 열린다.
    func delete(_ id: String) {
        guard let e = entry(id) else { return }
        // 저장 큐가 남은 작업을 지운 폴더에 다시 쓰지 않도록 먼저 비운다.
        opened[id]?.saveQueue.flush()
        opened[id] = nil
        save(all.filter { $0.id != id })
        try? FileManager.default.removeItem(at: Self.support(e.dir))
        try? FileManager.default.removeItem(at: ttfURL(id))
    }

    /// 글씨체 이름을 파일 이름으로 쓸 때: 경로 구분자·예약 문자·제어 문자를 `_`로 바꾼다. 비면 `font`.
    static func fileName(_ name: String) -> String {
        let bad = CharacterSet(charactersIn: "/\\:*?\"<>|").union(.controlCharacters)
        let s = name.unicodeScalars.map { bad.contains($0) ? "_" : String($0) }.joined().trimmingCharacters(in: .whitespaces.union(CharacterSet(charactersIn: ".")))
        return s.isEmpty ? "font" : s
    }

    /// 글씨체 이름을 바꾼다. 폰트 안의 이름은 만들 때 정해지므로 이미 만든 글씨체는 폰트를 다시 만들어 새 이름으로 보관한다
    /// (저장 대기 중이면 다시 만들기가 실패할 수 있다: 이름은 이미 바뀌었고 폰트 안 이름은 다음에 만들 때 맞춰진다). 결과는 `completion`으로 알린다.
    func rename(_ id: String, to name: String, completion: @escaping (GeneratedFont?) -> Void = { _ in }) {
        let done = entry(id)?.isDone == true
        update(id) { $0.name = name }
        guard done, let project = project(id) else { return completion(nil) }
        // 이름을 연달아 바꾸거나 다시 만드는 동안 지우면, 늦게 온 옛 결과가 새 상태를 덮거나 지운 글씨체의 파일을 되살리지 않게 한다.
        let ticket = (renameTickets[id] ?? 0) + 1
        renameTickets[id] = ticket
        project.saveQueue.generate(family: name) { [weak self] result in
            guard let self, entry(id) != nil, renameTickets[id] == ticket, case let .success(font) = result else { return completion(nil) }
            saveTTF(id, data: font.data, glyphs: font.report.mapped.count)
            completion(font)
        }
    }

    func ttfURL(_ id: String) -> URL { Self.support("font-ttf").appendingPathComponent("\(id).ttf") }

    /// 만든 폰트를 홈 카드에서 그 글씨체로 보여 주려고 보관한다.
    func saveTTF(_ id: String, data: Data, glyphs: Int) {
        try? data.write(to: ttfURL(id), options: .atomic)
        update(id) { $0.glyphs = glyphs; $0.builtAt = Date() }
    }

    private func migrate() -> [FontEntry] {
        let legacy = Self.support("projects")
        let has = (try? FileManager.default.contentsOfDirectory(atPath: legacy.path))?.isEmpty == false
        let list = has ? [FontEntry(id: Self.legacyId, name: "내 글씨체", createdAt: Date(), dir: "projects", projectId: "prototype")] : []
        save(list)
        return list
    }

    private func save(_ list: [FontEntry]) {
        if let data = try? JSONEncoder().encode(list) { defaults.set(data, forKey: key) }
    }

    /// 손글씨 원본이 기기 밖으로 나가지 않게 폴더를 iCloud·기기 백업에서 뺀다(Android `allowBackup="false"`와 같은 정책).
    static func support(_ name: String) -> URL {
        var url = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent(name)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? url.setResourceValues(values)
        return url
    }
}
