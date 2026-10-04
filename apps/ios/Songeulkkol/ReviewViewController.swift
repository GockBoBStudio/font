import CaptureKit
import UIKit

/// AI가 만든 조각을 새로 맞춘 글자를 한눈에 보고 잘못된 조각을 고르는 검수 화면(AI 만들기의 마지막 확인, Android `ReviewActivity`).
///
/// 글자는 AI가 만든 음절 그대로가 아니라 초·중·종성 조각을 다른 글자의 것과 맞춘 것이라, 조각 분리가 틀리면 어색하게 보인다.
/// 글자를 누르면 큰 글자와 「초·중·종」 칩이 뜬다. 칩은 여럿 고를 수 있고 누르는 즉시 적용된다(바깥을 누르면 닫힐 뿐 선택은 그대로다).
/// 고른 조각은 같은 조각을 가진 다른 글자에서도 그 부분의 획만 칠해져(역할별 폰트를 겹쳐 그린다) 이미 표시한 줄 알 수 있고, 나머지 부분은 따로 본다.
/// 위쪽 도구줄에 「N조각 다시 쓰기」(고른 조각의 출처 글자만 다시 쓰게 한다, `SaveQueue.rewriteSlots`)와
/// 「다음 단계」(지금 폰트로 미리보기·내보내기)가 있다. 다 쓰고 나면 다시 검수하지 않고 곧바로 폰트를 만든다(`CaptureViewController.finishFix`).
/// 만들지 못한 글자는 처음부터 모든 조각을 표시하고 「못 만듦」이라고 적는다. 역할별 폰트가 없으면 글자 전체를 칠한다.
final class ReviewViewController: UIViewController {
    private static let roleNames = ["초성", "중성", "종성"]

    private var font: PreviewInfo
    private var chars: [String]
    private let family: String
    private let fontId: String
    /// 고른 조각의 슬롯 번호(`slotIdsOf`). 같은 조각이면 글자가 달라도 번호가 같다.
    private var selected: Set<Int32> = []
    /// 글자마다 초·중·종성 슬롯 번호(없으면 -1).
    private var slotsOf: [String: [Int32]] = [:]
    private var missing: Set<String> = []
    private var face: UIFont?
    /// 초·중·종성 순 역할별 폰트. 읽기 전·없으면 `nil`이라 글자 전체로 그린다.
    private var roleFaces: [UIFont]?
    private var sub = UILabel()
    private lazy var rewriteButton = Theme.primaryButton("다시 쓰기", size: 16) { [weak self] in self?.rewrite() }
    private lazy var nextButton = Theme.outlineButton("다음 단계 ›") { [weak self] in self?.showPreview() }
    private var cells: [String: ReviewCell] = [:]
    private weak var openChips: ReviewChipsViewController?

    init(font: PreviewInfo, chars: String, family: String, fontId: String) {
        self.font = font
        self.chars = chars.unicodeScalars.map { String($0) }
        self.family = family
        self.fontId = fontId
        super.init(nibName: nil, bundle: nil)
    }

    /// 앱이 종료됐다 다시 켜졌을 때: 저장소에서 폰트·검수 글자·고른 조각을 스스로 불러온다(`FontLibrary.preview`, `reviewChars`, `Progress.selected`).
    /// 글자를 못 구하면(폰트·검수 글자 없음) 열지 않고 홈으로 돌아간다.
    convenience init(resuming project: CaptureProject, family: String, fontId: String) {
        self.init(font: PreviewInfo(data: Data(), revision: 0, glyphs: 0, mapped: nil, aiSlots: 0, unmapped: [], seconds: 0), chars: "", family: family, fontId: fontId)
        resumeFrom = project
    }

    private var resumeFrom: CaptureProject?

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.bg
        guard let project = resumeFrom else { return build() }
        project.restoreIfNeeded { [weak self] result in
            guard let self else { return }
            // 복원에 실패하면 저장된 선택을 못 읽으므로 처음 상태로 열었다가 그 선택을 덮어쓰지 않게 닫는다.
            guard case .success = result else { return fail() }
            loadSaved(project)
        }
    }

    /// 앱이 종료됐다 돌아왔을 때 저장소에서 폰트와 검수 글자를 불러온다. 폰트 요약이 없으면(저장에 실패했거나 옛 글씨체) 저장소에서
    /// 다시 조합한다. 읽기가 실패하면 검수 단계를 그대로 두고 닫는다(홈 카드를 다시 누르면 다시 시도한다): 실패를 「검수할 글자 없음」으로
    /// 읽어 미리보기로 넘기지 않는다.
    private func loadSaved(_ project: CaptureProject) {
        func withFont(_ onReady: @escaping (PreviewInfo) -> Void) {
            if let saved = FontLibrary.shared.preview(fontId) { return onReady(saved) }
            project.saveQueue.rebuildComposed(family: family, render: InkBitmaps.render) { [weak self] result in
                guard let self else { return }
                guard case let .success(font) = result else { return fail() }
                onReady(FontLibrary.shared.saveBuilt(fontId, font, firstBuild: false))
            }
        }
        withFont { [weak self] saved in
            guard let self else { return }
            project.saveQueue.reviewChars { [weak self] result in
                guard let self else { return }
                guard let chars = try? result.get() else { return fail() }
                if chars.isEmpty {
                    // 읽기가 성공했고 검수할 글자가 없을 때만 미리보기로 간다.
                    project.setProgress(Progress(stage: .done))
                    return navigationController?.setViewControllers([navigationController!.viewControllers[0], PreviewViewController(font: saved, family: family, fontId: fontId)], animated: false) ?? ()
                }
                // 저장해 둔 요약에는 만든 글자가 없어서, 만들지 못한 글자를 가려내려고 폰트에서 읽는다. TTF 전체를 검증하므로 메인 스레드 밖에서 한다.
                DispatchQueue.global(qos: .userInitiated).async {
                    let inFont = String(String.UnicodeScalarView(fontChars(ttf: saved.data).compactMap(Unicode.Scalar.init)))
                    DispatchQueue.main.async { [weak self] in
                        guard let self else { return }
                        font = saved.with(mapped: inFont)
                        self.chars = chars.unicodeScalars.map { String($0) }
                        build()
                    }
                }
            }
        }
    }

    private func fail() {
        Theme.presentDialog(on: self, message: "검수 화면을 열지 못했어요. 홈에서 다시 눌러 주세요.") { [weak self] in self?.leave() }
    }

    private func leave() { navigationController?.popViewController(animated: false) }

    private func build() {
        // 만든 폰트를 못 읽으면 시스템 글꼴이 멀쩡한 글자처럼 보여 검수가 무의미해진다. 승인하지 못하게 닫는다.
        guard let face = try? FontPreview.makeFont(data: font.data, size: 46) else {
            DispatchQueue.main.async { [self] in
                Theme.presentDialog(on: self, message: "만든 폰트를 읽지 못했어요. 작성 화면에서 다시 만들어 주세요.") { [weak self] in self?.navigationController?.popViewController(animated: true) }
            }
            return
        }
        self.face = face
        // 조각을 못 떼 만들지 못한 글자는 시스템 글꼴로 멀쩡히 보이므로 처음부터 모든 조각을 표시해 둔다. 다시 쓰기가 그 조각의 출처 글자를 다시 쓰게 한다.
        if let mapped = font.mapped { missing = Set(chars.filter { !mapped.contains($0) }) }
        let ids = slotIdsOf(codepoints: chars.map { $0.unicodeScalars.first!.value })
        for (i, c) in chars.enumerated() { slotsOf[c] = Array(ids[3 * i ..< 3 * i + 3]) }
        // 고른 조각: 앱이 종료됐다 돌아왔으면 저장소 값, 처음이면 만들지 못한 글자의 조각이다.
        if let project = FontLibrary.shared.project(fontId), project.progress.stage == .review, project.progress.touched {
            selected = Set(project.progress.selected.map(Int32.init))
        } else {
            for c in missing { selected.formUnion(slotsOf[c, default: []].filter { $0 >= 0 }) }
        }
        FontLibrary.shared.project(fontId)?.saveQueue.reviewRoleFonts { [weak self] result in
            guard let self else { return }
            if let fonts = try? result.get(), fonts.count == 3 {
                let faces = fonts.compactMap { try? FontPreview.makeFont(data: $0, size: 46) }
                roleFaces = faces.count == 3 ? faces : nil
            }
            // 역할별 폰트가 있으면 칸마다 글자 전체 대신 세 겹으로 바꿔 그린다.
            chars.forEach(paint)
        }

        let back = Theme.squareButton("‹") { [weak self] in self?.navigationController?.popViewController(animated: true) }
        let (titleBox, _, sub) = Theme.titleBlock(title: "글자 검수")
        self.sub = sub
        let toolbar = Theme.toolbar(left: [back, titleBox], right: [rewriteButton, nextButton])

        let guide = UIView()
        guide.backgroundColor = Theme.surface
        let guideText = Theme.label("모양이 이상한 글자를 눌러 이상한 부분(초성·중성·종성)을 표시하세요. 만들지 못한 글자는 미리 표시해 두었어요.", size: 15, color: Theme.sub)
        guideText.numberOfLines = 0
        let clear = Theme.textButton("모두 해제") { [weak self] in self?.clearAll() }
        let guideRow = UIStackView(arrangedSubviews: [guideText, clear])
        guideRow.alignment = .center
        guideRow.translatesAutoresizingMaskIntoConstraints = false
        guide.addSubview(guideRow)
        let line = UIView()
        line.backgroundColor = Theme.line
        line.translatesAutoresizingMaskIntoConstraints = false
        guide.addSubview(line)
        NSLayoutConstraint.activate([
            guideRow.topAnchor.constraint(equalTo: guide.topAnchor, constant: 12), guideRow.bottomAnchor.constraint(equalTo: guide.bottomAnchor, constant: -12),
            guideRow.leadingAnchor.constraint(equalTo: guide.leadingAnchor, constant: 24), guideRow.trailingAnchor.constraint(equalTo: guide.trailingAnchor, constant: -24),
            line.leadingAnchor.constraint(equalTo: guide.leadingAnchor), line.trailingAnchor.constraint(equalTo: guide.trailingAnchor),
            line.bottomAnchor.constraint(equalTo: guide.bottomAnchor), line.heightAnchor.constraint(equalToConstant: 1),
        ])

        let columns = 6
        let rows = stride(from: 0, to: chars.count, by: columns).map { start in
            let row = UIStackView(arrangedSubviews: (start ..< start + columns).map { i in
                guard i < chars.count else { return UIView() }
                let c = chars[i]
                let cell = ReviewCell(missing: missing.contains(c)) { [weak self] cell in self?.showChips(c, from: cell) }
                cells[c] = cell
                return cell
            })
            row.distribution = .fillEqually
            row.spacing = 10
            return row
        }
        let grid = UIStackView(arrangedSubviews: rows)
        grid.axis = .vertical
        grid.spacing = 10
        let scroll = UIScrollView()
        for v in [toolbar, guide, scroll, grid] { v.translatesAutoresizingMaskIntoConstraints = false }
        view.addSubview(toolbar)
        view.addSubview(guide)
        view.addSubview(scroll)
        scroll.addSubview(grid)
        let safe = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            toolbar.topAnchor.constraint(equalTo: safe.topAnchor), toolbar.leadingAnchor.constraint(equalTo: view.leadingAnchor), toolbar.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            guide.topAnchor.constraint(equalTo: toolbar.bottomAnchor), guide.leadingAnchor.constraint(equalTo: view.leadingAnchor), guide.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: guide.bottomAnchor), scroll.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: view.trailingAnchor), scroll.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            grid.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor, constant: 16),
            grid.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor, constant: -16),
            grid.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 24), grid.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -24),
        ])
        chars.forEach(paint)
        refresh()
    }

    /// 칩을 누를 때마다 바로 적용한다. 같은 조각을 가진 모든 칸과 열려 있는 큰 글자를 함께 다시 칠한다.
    private func saveSelection() {
        FontLibrary.shared.project(fontId)?.setProgress(Progress(stage: .review, selected: selected.map(Int.init).sorted(), touched: true))
    }

    private func toggleSlot(_ id: Int32) {
        if selected.contains(id) { selected.remove(id) } else { selected.insert(id) }
        saveSelection()
        chars.forEach(paint)
        openChips?.reload()
        refresh()
    }

    /// 칸을 누르면 큰 글자와 초·중·종성 칩을 띄운다. 확인 버튼은 없고, 바깥을 누르면 닫히며 선택은 그대로다.
    private func showChips(_ c: String, from cell: UIView) {
        guard let ids = slotsOf[c] else { return }
        let chips = ReviewChipsViewController(char: c, ids: ids, source: self)
        chips.modalPresentationStyle = .popover
        chips.popoverPresentationController?.sourceView = cell
        chips.popoverPresentationController?.sourceRect = cell.bounds
        chips.popoverPresentationController?.permittedArrowDirections = [.up, .down]
        openChips = chips
        present(chips, animated: true)
    }

    private func clearAll() {
        selected = []
        saveSelection()
        chars.forEach(paint)
        openChips?.reload()
        refresh()
    }

    private func paint(_ c: String) {
        guard let ids = slotsOf[c] else { return }
        let parts = (0 ..< 3).filter { selected.contains(ids[$0]) }.map { String(Self.roleNames[$0].prefix(1)) }
        cells[c]?.set(parts: parts, missing: missing.contains(c))
        cells[c]?.glyph.update(char: c, ids: ids, selected: selected, fullFace: face, roleFaces: faces(for: c))
    }

    private func refresh() {
        let n = selected.count
        sub.text = "\(chars.count)자"
        rewriteButton.setTitle(n == 0 ? "다시 쓰기" : "표시한 \(n)조각 다시 쓰기", for: .normal)
        // 표시한 조각이 없으면 다시 쓸 것이 없다. 그대로 쓰려면 「다음 단계」.
        Theme.setEnabled(rewriteButton, n > 0)
    }

    /// 지금 폰트가 최종본이다. 미리보기·내보내기로 간다. 만들지 못한 글자는 시스템 글꼴로 보인다.
    private func showPreview() {
        FontLibrary.shared.project(fontId)?.setProgress(Progress(stage: .done))
        guard let nav = navigationController else { return }
        nav.setViewControllers([nav.viewControllers[0], PreviewViewController(font: font, family: family, fontId: fontId)], animated: true)
    }

    /// 표시한 조각의 출처 글자만 다시 쓰러 간다. 다 쓰면 작성 화면이 바로 폰트를 다시 조합해 미리보기로 보낸다.
    private func rewrite() {
        guard let project = FontLibrary.shared.project(fontId), let nav = navigationController else { return }
        Theme.setEnabled(rewriteButton, false)
        project.saveQueue.rewriteSlots(Array(selected)) { [weak self] result in
            guard let self else { return }
            Theme.setEnabled(rewriteButton, !selected.isEmpty)
            let list = (try? result.get())?.map { $0 } ?? []
            guard !list.isEmpty, project.beginFix(list, groupLabel: "다시 쓰기", review: selected.map(Int.init).sorted()) else {
                return Theme.presentDialog(on: self, message: "다시 쓸 글자를 정하지 못했어요. 잠시 뒤 다시 눌러 주세요.")
            }
            nav.setViewControllers([nav.viewControllers[0], CaptureViewController(project: project, fontId: fontId)], animated: true)
        }
    }

    // 칩 팝오버가 읽고 바꾸는 선택 상태.
    fileprivate func isSelected(_ id: Int32) -> Bool { selected.contains(id) }
    fileprivate func toggleFromChips(_ id: Int32) { toggleSlot(id) }
    fileprivate var fullFace: UIFont? { face }

    /// 만들지 못한 글자는 역할별 폰트에 없어 세 겹이 모두 시스템 글꼴로 글자 전체를 덧그리므로 글자 전체로 칠한다(`nil`).
    fileprivate func faces(for c: String) -> [UIFont]? { missing.contains(c) ? nil : roleFaces }
    fileprivate var selectedSlots: Set<Int32> { selected }
}

/// 글자 하나를 같은 칸에 겹쳐 그리는 글자판: 글자 전체 1장, 초·중·종성 3장. 역할별 폰트가 있으면 세 겹을 조각마다 칠하고,
/// 없으면 글자 전체를 하나라도 골랐을 때 칠한다.
private final class GlyphLayersView: UIView {
    private let layers = (0 ..< 4).map { _ in UILabel() }
    private let size: CGFloat

    init(size: CGFloat) {
        self.size = size
        super.init(frame: .zero)
        for l in layers {
            l.textAlignment = .center
            l.textColor = Theme.ink
            l.translatesAutoresizingMaskIntoConstraints = false
            addSubview(l)
            NSLayoutConstraint.activate([l.centerXAnchor.constraint(equalTo: centerXAnchor), l.centerYAnchor.constraint(equalTo: centerYAnchor)])
        }
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    func update(char: String, ids: [Int32], selected: Set<Int32>, fullFace: UIFont?, roleFaces: [UIFont]?) {
        for l in layers { l.text = char }
        layers[0].font = fullFace?.withSize(size)
        layers[0].isHidden = roleFaces != nil
        layers[0].textColor = ids.contains(where: selected.contains) ? Theme.accent : Theme.ink
        for role in 0 ..< 3 {
            let l = layers[role + 1]
            // 그 역할이 없는 글자(받침 없는 음절의 종성)는 폰트에 없어 시스템 글꼴이 글자 전체를 덧그리므로 숨긴다.
            l.isHidden = roleFaces == nil || ids[role] < 0
            if let roleFaces { l.font = roleFaces[role].withSize(size) }
            l.textColor = selected.contains(ids[role]) ? Theme.accent : Theme.ink
        }
    }
}

/// 검수 칸 하나: 만든 글씨체로 글자를 보여 주고, 눌러 조각을 고르게 한다. 정사각형이다.
private final class ReviewCell: UIControl {
    let glyph = GlyphLayersView(size: 46)
    private let badge = UILabel()
    init(missing: Bool, onTap: @escaping (ReviewCell) -> Void) {
        super.init(frame: .zero)
        layer.cornerRadius = 10
        glyph.isUserInteractionEnabled = false
        badge.font = Theme.dodum(12)
        badge.textAlignment = .center
        badge.layer.cornerRadius = 11
        badge.layer.masksToBounds = true
        for v in [glyph, badge] {
            v.translatesAutoresizingMaskIntoConstraints = false
            addSubview(v)
        }
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalTo: widthAnchor),
            glyph.topAnchor.constraint(equalTo: topAnchor), glyph.bottomAnchor.constraint(equalTo: bottomAnchor),
            glyph.leadingAnchor.constraint(equalTo: leadingAnchor), glyph.trailingAnchor.constraint(equalTo: trailingAnchor),
            badge.topAnchor.constraint(equalTo: topAnchor, constant: 6), badge.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -6),
        ])
        addAction(UIAction { [unowned self] _ in onTap(self) }, for: .touchUpInside)
        set(parts: [], missing: missing)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    /// `parts`는 고른 조각의 이름(초·중·종). 하나라도 골랐으면 테두리와 배지를 켠다. 만들지 못한 글자는 「못 만듦」이다.
    func set(parts: [String], missing: Bool) {
        let on = !parts.isEmpty
        backgroundColor = on ? Theme.selectedBg : Theme.surface
        layer.borderWidth = on ? 3 : 1
        layer.borderColor = (on ? Theme.accent : Theme.line).cgColor
        badge.isHidden = !on
        badge.text = missing ? "못 만듦" : " \(parts.joined(separator: "·")) "
        badge.textColor = missing ? Theme.accent : .white
        badge.backgroundColor = missing ? .clear : Theme.accent
    }
}

/// 칸 위에 뜨는 팝오버: 큰 글자와 초·중·종성 칩. 칩은 여럿 고를 수 있고 누르는 즉시 적용된다. 바깥을 누르면 닫힌다.
private final class ReviewChipsViewController: UIViewController {
    private let char: String
    private let ids: [Int32]
    private unowned let source: ReviewViewController
    private let big = GlyphLayersView(size: 96)
    private var chips: [(role: Int, button: UIButton)] = []

    init(char: String, ids: [Int32], source: ReviewViewController) {
        self.char = char
        self.ids = ids
        self.source = source
        super.init(nibName: nil, bundle: nil)
        preferredContentSize = CGSize(width: 300, height: 260)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.surface
        let hint = Theme.label("이상한 부분을 모두 눌러 표시하세요", size: 14, color: Theme.sub)
        let row = UIStackView()
        row.spacing = 8
        row.distribution = .fillEqually
        for role in 0 ..< 3 where ids[role] >= 0 {
            let b = UIButton(type: .system)
            b.setTitle(["초성", "중성", "종성"][role], for: .normal)
            b.titleLabel?.font = Theme.dodum(16, bold: true)
            b.layer.cornerRadius = 12
            b.heightAnchor.constraint(equalToConstant: 44).isActive = true
            b.addAction(UIAction { [weak self] _ in self?.source.toggleFromChips(self?.ids[role] ?? -1) }, for: .touchUpInside)
            chips.append((role, b))
            row.addArrangedSubview(b)
        }
        let stack = UIStackView(arrangedSubviews: [big, hint, row])
        stack.axis = .vertical
        stack.alignment = .center
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            big.widthAnchor.constraint(equalToConstant: 140), big.heightAnchor.constraint(equalToConstant: 140),
            stack.centerXAnchor.constraint(equalTo: view.centerXAnchor), stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            row.widthAnchor.constraint(equalToConstant: 240),
        ])
        reload()
    }

    /// 선택이 바뀔 때마다 큰 글자와 칩 모양을 다시 맞춘다.
    func reload() {
        guard isViewLoaded else { return }
        big.update(char: char, ids: ids, selected: source.selectedSlots, fullFace: source.fullFace, roleFaces: source.faces(for: char))
        for (role, b) in chips {
            let on = source.isSelected(ids[role])
            b.backgroundColor = on ? Theme.selectedBg : Theme.surface
            b.setTitleColor(on ? Theme.accent : Theme.ink, for: .normal)
            b.layer.borderWidth = on ? 2 : 1
            b.layer.borderColor = (on ? Theme.accent : Theme.line).cgColor
        }
    }
}
