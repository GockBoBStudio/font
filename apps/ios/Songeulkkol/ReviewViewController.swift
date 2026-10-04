import CaptureKit
import UIKit

/// AI가 만든 조각을 새로 맞춘 글자를 한눈에 보고 잘못된 것을 누르는 검수 화면(AI 만들기의 마지막 확인, Android `ReviewActivity`).
///
/// 글자는 AI가 만든 음절 그대로가 아니라 초·중·종성 조각을 다른 글자의 것과 맞춘 것이라, 조각 분리가 틀리면 어색하게 보인다.
/// 위쪽 도구줄에 「N자 다시 쓰기」(표시한 글자의 초·중·종성 조각을 만든 글자를 다시 쓰게 한다, `SaveQueue.rewriteChars`)와
/// 「다음 단계」(지금 폰트로 미리보기·내보내기)가 있다. 다 쓰고 나면 다시 검수하지 않고 곧바로 폰트를 만든다(`CaptureViewController.finishFix`).
/// 만들지 못한 글자는 처음부터 표시하고 「못 만듦」이라고 적는다.
final class ReviewViewController: UIViewController {
    private let font: PreviewInfo
    private let chars: [String]
    private let family: String
    private let fontId: String
    private var touched: [String] = []
    private var missing: Set<String> = []
    private var face: UIFont?
    private var sub = UILabel()
    private lazy var rewriteButton = Theme.primaryButton("다시 쓰기", size: 16) { [weak self] in self?.rewrite() }
    private lazy var nextButton = Theme.outlineButton("다음 단계 ›") { [weak self] in self?.showPreview() }
    private var cells: [String: ReviewCell] = [:]

    init(font: PreviewInfo, chars: String, family: String, fontId: String) {
        self.font = font
        self.chars = chars.unicodeScalars.map { String($0) }
        self.family = family
        self.fontId = fontId
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.bg
        // 만든 폰트를 못 읽으면 시스템 글꼴이 멀쩡한 글자처럼 보여 검수가 무의미해진다. 승인하지 못하게 닫는다.
        guard let face = try? FontPreview.makeFont(data: font.data, size: 46) else {
            DispatchQueue.main.async { [self] in
                Theme.presentDialog(on: self, message: "만든 폰트를 읽지 못했어요. 작성 화면에서 다시 만들어 주세요.") { [weak self] in self?.navigationController?.popViewController(animated: true) }
            }
            return
        }
        self.face = face
        // 조각을 못 떼 만들지 못한 글자는 시스템 글꼴로 멀쩡히 보이므로 처음부터 표시해 둔다. 수정하기가 그 조각의 출처 글자를 다시 쓰게 한다.
        if let mapped = font.mapped { missing = Set(chars.filter { !mapped.contains($0) }) }
        touched = chars.filter(missing.contains)

        let back = Theme.squareButton("‹") { [weak self] in self?.navigationController?.popViewController(animated: true) }
        let (titleBox, _, sub) = Theme.titleBlock(title: "글자 검수")
        self.sub = sub
        let toolbar = Theme.toolbar(left: [back, titleBox], right: [rewriteButton, nextButton])

        let guide = UIView()
        guide.backgroundColor = Theme.surface
        let guideText = Theme.label("모양이 이상한 글자를 눌러 표시하세요. 만들지 못한 글자는 미리 표시해 두었어요.", size: 15, color: Theme.sub)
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
                let cell = ReviewCell(char: c, face: face, missing: missing.contains(c)) { [weak self] in self?.toggle(c) }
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

    private func toggle(_ c: String) {
        if let i = touched.firstIndex(of: c) { touched.remove(at: i) } else { touched.append(c) }
        paint(c)
        refresh()
    }

    private func clearAll() {
        let old = touched
        touched = []
        old.forEach(paint)
        refresh()
    }

    private func paint(_ c: String) {
        cells[c]?.set(selected: touched.contains(c))
    }

    private func refresh() {
        let n = touched.count
        sub.text = "\(chars.count)자"
        rewriteButton.setTitle(n == 0 ? "다시 쓰기" : "표시한 \(n)자 다시 쓰기", for: .normal)
        // 표시한 글자가 없으면 다시 쓸 것이 없다. 그대로 쓰려면 「다음 단계」.
        Theme.setEnabled(rewriteButton, n > 0)
    }

    /// 지금 폰트가 최종본이다. 미리보기·내보내기로 간다. 만들지 못한 글자는 시스템 글꼴로 보인다.
    private func showPreview() {
        guard let nav = navigationController else { return }
        nav.setViewControllers([nav.viewControllers[0], PreviewViewController(font: font, family: family, fontId: fontId)], animated: true)
    }

    /// 표시한 글자의 조각을 만든 글자를 다시 쓰러 간다. 다 쓰면 작성 화면이 바로 폰트를 다시 조합해 미리보기로 보낸다.
    private func rewrite() {
        guard let project = FontLibrary.shared.project(fontId), let nav = navigationController else { return }
        Theme.setEnabled(rewriteButton, false)
        project.saveQueue.rewriteChars(touched.joined()) { [weak self] result in
            guard let self else { return }
            Theme.setEnabled(rewriteButton, !touched.isEmpty)
            let list = (try? result.get())?.map { $0 } ?? []
            guard !list.isEmpty, project.beginFix(list, groupLabel: "다시 쓰기") else {
                return Theme.presentDialog(on: self, message: "다시 쓸 글자를 정하지 못했어요. 잠시 뒤 다시 눌러 주세요.")
            }
            nav.setViewControllers([nav.viewControllers[0], CaptureViewController(project: project, fontId: fontId)], animated: true)
        }
    }
}

/// 검수 칸 하나: 만든 글씨체로 글자를 보여 주고, 눌러 표시한다. 정사각형이다.
private final class ReviewCell: UIControl {
    private let glyph = UILabel()
    private let badge = UILabel()
    init(char: String, face: UIFont, missing: Bool, onTap: @escaping () -> Void) {
        super.init(frame: .zero)
        layer.cornerRadius = 10
        glyph.text = char
        glyph.font = face.withSize(46)
        glyph.textColor = Theme.ink
        glyph.textAlignment = .center
        badge.font = Theme.dodum(12)
        badge.textAlignment = .center
        badge.layer.cornerRadius = 11
        badge.layer.masksToBounds = true
        // 만들지 못한 글자는 글자 없이 「못 만듦」, 나머지는 ✓ 배지(눌러 표시했을 때만 보인다).
        badge.text = missing ? "못 만듦" : " ✓ "
        badge.textColor = missing ? Theme.accent : .white
        badge.backgroundColor = missing ? .clear : Theme.accent
        for v in [glyph, badge] {
            v.translatesAutoresizingMaskIntoConstraints = false
            addSubview(v)
        }
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalTo: widthAnchor),
            glyph.centerXAnchor.constraint(equalTo: centerXAnchor), glyph.centerYAnchor.constraint(equalTo: centerYAnchor),
            badge.topAnchor.constraint(equalTo: topAnchor, constant: 6), badge.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -6),
        ])
        addAction(UIAction { _ in onTap() }, for: .touchUpInside)
        set(selected: false)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    func set(selected on: Bool) {
        backgroundColor = on ? Theme.selectedBg : Theme.surface
        layer.borderWidth = on ? 3 : 1
        layer.borderColor = (on ? Theme.accent : Theme.line).cgColor
        badge.isHidden = !on
    }
}
