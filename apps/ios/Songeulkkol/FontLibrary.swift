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
    /// 미리보기 요약(`FontLibrary.preview`)을 저장했는지. 요약이 생기기 전에 만든 글씨체는 false라 한 번 다시 조합해야 한다.
    var summarized = false
    var aiSlots = 0
    var unmapped: [String] = []
    var seconds = 0.0
    /// 앱이 종료돼도 이어 할 수 있게 저장소에 적은 단계의 사본(`CaptureKit.Stage.rawValue`). 홈 카드가 「검수 중」 같은 상태를 보인다.
    var stage = ""
    /// 다시 쓰기 중일 때 글자 수(카드의 「다시 쓰기 N자」용).
    var fixCount = 0

    var isDone: Bool { glyphs > 0 }
}

extension FontEntry {
    /// 요약 필드가 생기기 전에 저장된 목록도 읽는다(없는 키는 기본값).
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        createdAt = try c.decode(Date.self, forKey: .createdAt)
        dir = try c.decode(String.self, forKey: .dir)
        projectId = try c.decode(String.self, forKey: .projectId)
        written = try c.decodeIfPresent(Int.self, forKey: .written) ?? 0
        glyphs = try c.decodeIfPresent(Int.self, forKey: .glyphs) ?? 0
        builtAt = try c.decodeIfPresent(Date.self, forKey: .builtAt)
        summarized = try c.decodeIfPresent(Bool.self, forKey: .summarized) ?? false
        aiSlots = try c.decodeIfPresent(Int.self, forKey: .aiSlots) ?? 0
        unmapped = try c.decodeIfPresent([String].self, forKey: .unmapped) ?? []
        seconds = try c.decodeIfPresent(Double.self, forKey: .seconds) ?? 0
        stage = try c.decodeIfPresent(String.self, forKey: .stage) ?? ""
        fixCount = try c.decodeIfPresent(Int.self, forKey: .fixCount) ?? 0
    }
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
        let p = CaptureProject(rootDir: Self.support(e.dir), projectId: e.projectId, projectName: e.name, samples: SampleSpec.aiReferences) { [weak self] progress in
            // 홈 카드가 보일 단계 사본을 목록에 적는다.
            self?.update(id) { $0.stage = progress.stage.rawValue; $0.fixCount = progress.fix?.characters.count ?? 0 }
        }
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

    /// 글씨체 이름을 바꾼다. 폰트 안의 이름은 만들 때 정해지므로 이미 만든 글씨체는 조합만 다시 해(AI 모델은 돌리지 않는다) 새 이름으로 보관한다
    /// (저장 대기 중이면 다시 만들기가 실패할 수 있다: 이름은 이미 바뀌었고 폰트 안 이름은 다음에 만들 때 맞춰진다). 결과는 `completion`으로 알린다.
    func rename(_ id: String, to name: String, completion: @escaping (PreviewInfo?) -> Void = { _ in }) {
        let done = entry(id)?.isDone == true
        update(id) { $0.name = name }
        guard done, let project = project(id) else { return completion(nil) }
        // 이름을 연달아 바꾸거나 다시 만드는 동안 지우면, 늦게 온 옛 결과가 새 상태를 덮거나 지운 글씨체의 파일을 되살리지 않게 한다.
        let ticket = (renameTickets[id] ?? 0) + 1
        renameTickets[id] = ticket
        project.saveQueue.rebuildComposed(family: name, render: InkBitmaps.render) { [weak self] result in
            guard let self, entry(id) != nil, renameTickets[id] == ticket, case let .success(font) = result else { return completion(nil) }
            completion(saveBuilt(id, font, firstBuild: false))
        }
    }

    func ttfURL(_ id: String) -> URL { Self.support("font-ttf").appendingPathComponent("\(id).ttf") }

    /// 만든 폰트와 미리보기 요약을 보관하고 화면에 넘길 요약을 돌려준다(홈 카드가 그 글씨체로 보이고, 열 때 다시 조합하지 않는다).
    /// 처음 생성(`firstBuild`)이 아니라 다시 맞춘 결과면 처음 생성에 걸린 시간은 저장해 둔 값을 그대로 쓴다(저장해 둔 값이 없으면 이번 값).
    /// 만든 글자가 없으면 보관하지 않는다.
    @discardableResult
    func saveBuilt(_ id: String, _ font: GeneratedFont, firstBuild: Bool) -> PreviewInfo {
        let built = font.preview
        guard built.glyphs > 0 else { return built }
        let kept = entry(id).flatMap { $0.summarized ? $0.seconds : nil }
        let seconds = firstBuild ? built.seconds : kept ?? built.seconds
        let info = built.with(seconds: seconds)
        // 요약은 TTF를 쓴 뒤에만 갱신한다. 쓰기가 실패했는데 요약만 새로 남기면 이전 TTF가 새 요약과 함께 열려 고친 내용이 조용히 사라진다.
        // 실패하면 요약을 무효화해 다음에 열 때 저장소에서 다시 조합하게 한다(방금 만든 결과는 화면에 그대로 넘긴다).
        do {
            try FileManager.default.createDirectory(at: ttfURL(id).deletingLastPathComponent(), withIntermediateDirectories: true)
            try info.data.write(to: ttfURL(id), options: .atomic)
        } catch {
            NSLog("만든 폰트를 저장하지 못함: %@", "\(error)")
            update(id) { $0.summarized = false }
            return info
        }
        update(id) {
            $0.glyphs = info.glyphs; $0.builtAt = Date(); $0.summarized = true
            $0.aiSlots = info.aiSlots; $0.unmapped = info.unmapped; $0.seconds = seconds
        }
        return info
    }

    /// 저장해 둔 폰트와 요약으로 만든 미리보기 입력. 요약이 없거나 파일을 못 읽으면 nil(다시 조합해야 한다).
    func preview(_ id: String) -> PreviewInfo? {
        guard let e = entry(id), e.summarized, let data = try? Data(contentsOf: ttfURL(id)) else { return nil }
        return PreviewInfo(data: data, revision: UInt64((e.builtAt ?? Date()).timeIntervalSince1970 * 1000), glyphs: e.glyphs, mapped: nil, aiSlots: e.aiSlots, unmapped: e.unmapped, seconds: e.seconds)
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
