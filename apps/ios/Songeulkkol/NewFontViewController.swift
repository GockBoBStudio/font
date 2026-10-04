import CaptureKit
import UIKit

/// 새 글씨체 이름 입력(시안 1b). 원고지 칸에 이름이 채워지고, 시작 버튼은 도구줄에 있어 키보드에 가리지 않는다.
/// 입력은 보이지 않는 UITextField가 받고 칸은 보여 주기만 한다.
final class NewFontViewController: UIViewController, UITextFieldDelegate {
    private let field = UITextField()
    private let cells = UIStackView()
    private let counter = Theme.label("", size: 14, color: Theme.sub)
    private lazy var start = Theme.primaryButton("시작하기") { [weak self] in self?.begin() }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.bg
        field.delegate = self
        field.autocorrectionType = .no
        field.returnKeyType = .done
        field.alpha = 0.02
        field.addTarget(self, action: #selector(changed), for: .editingChanged)

        let back = Theme.outlineButton("닫기") { [weak self] in self?.navigationController?.popViewController(animated: true) }
        let title = Theme.label("새 글씨체", size: 18, bold: true, serif: true)
        let toolbar = Theme.toolbar(left: [back], right: [start], center: title)

        cells.axis = .horizontal
        // 칸마다 테두리가 있으므로 1pt 겹쳐 칸 사이 선이 시안처럼 한 줄로 보이게 한다.
        cells.spacing = -1
        cells.layer.borderWidth = 2
        cells.layer.borderColor = Theme.grid.cgColor
        cells.addGestureRecognizer(TapGesture { [weak self] in self?.field.becomeFirstResponder() })

        let step = Theme.label("1 / 4 · 이름 정하기", size: 15, color: Theme.sub)
        let heading = Theme.label("글씨체 이름을\n먼저 적어 주세요", size: 38, bold: true, serif: true)
        heading.numberOfLines = 0
        let note = Theme.label("다음 화면에서 펜으로 \(SampleSpec.aiReferences.count)자를 써요. 나머지 글자는 AI가 만들어요.", size: 16)
        note.numberOfLines = 0
        let noteBox = UIView()
        noteBox.backgroundColor = Theme.surface
        noteBox.layer.cornerRadius = 16
        noteBox.layer.borderWidth = 1
        noteBox.layer.borderColor = Theme.line.cgColor
        // 참고 글자 미리보기: 칸 12개 + 「외 N자」.
        let refs = SampleSpec.aiReferences.map(\.character)
        let refRow = UIStackView()
        refRow.spacing = 4
        refRow.alignment = .center
        for c in refs.prefix(12) {
            let box = UILabel()
            box.text = c
            box.font = Theme.dodum(22)
            box.textColor = Theme.faint
            box.textAlignment = .center
            box.layer.borderWidth = 1
            box.layer.borderColor = Theme.gridSoft.cgColor
            box.widthAnchor.constraint(equalToConstant: 40).isActive = true
            box.heightAnchor.constraint(equalToConstant: 40).isActive = true
            refRow.addArrangedSubview(box)
        }
        if refs.count > 12 { refRow.addArrangedSubview(Theme.label("  외 \(refs.count - 12)자", size: 14, color: Theme.sub)) }
        refRow.addArrangedSubview(UIView())
        let noteStack = UIStackView(arrangedSubviews: [note, refRow])
        noteStack.axis = .vertical
        noteStack.spacing = 14
        noteStack.translatesAutoresizingMaskIntoConstraints = false
        noteBox.addSubview(noteStack)
        NSLayoutConstraint.activate([
            noteStack.topAnchor.constraint(equalTo: noteBox.topAnchor, constant: 22),
            noteStack.bottomAnchor.constraint(equalTo: noteBox.bottomAnchor, constant: -22),
            noteStack.leadingAnchor.constraint(equalTo: noteBox.leadingAnchor, constant: 24),
            noteStack.trailingAnchor.constraint(equalTo: noteBox.trailingAnchor, constant: -24),
        ])
        let wrap = UIStackView()
        wrap.axis = .horizontal
        wrap.addArrangedSubview(cells)
        wrap.addArrangedSubview(UIView())
        let content = UIStackView(arrangedSubviews: [step, heading, wrap, counter, noteBox, field])
        content.axis = .vertical
        content.spacing = 20
        content.setCustomSpacing(44, after: heading)
        content.setCustomSpacing(52, after: counter)
        for v in [toolbar, content] { v.translatesAutoresizingMaskIntoConstraints = false; view.addSubview(v) }
        let guide = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            toolbar.topAnchor.constraint(equalTo: guide.topAnchor),
            toolbar.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            toolbar.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            content.topAnchor.constraint(equalTo: toolbar.bottomAnchor, constant: 72),
            content.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 64),
            content.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -64),
            field.heightAnchor.constraint(equalToConstant: 1),
        ])
        changed()
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        field.becomeFirstResponder()
    }

    func textField(_ textField: UITextField, shouldChangeCharactersIn range: NSRange, replacementString string: String) -> Bool {
        // 조합 중인 글자는 막지 않는다. 확정된 길이만 제한한다.
        let current = textField.text ?? ""
        guard let r = Range(range, in: current) else { return true }
        return current.replacingCharacters(in: r, with: string).count <= FontLibrary.maxName
    }

    func textFieldShouldReturn(_: UITextField) -> Bool {
        begin()
        return true
    }

    @objc private func changed() {
        let chars = Array(field.text ?? "").map(String.init)
        cells.arrangedSubviews.forEach { $0.removeFromSuperview() }
        let count = max(7, chars.count + 1)
        // 칸이 화면 폭을 넘지 않게 줄인다(긴 이름도 커서가 보이게).
        let side = min(84, (view.bounds.width - 128) / CGFloat(count))
        for i in 0 ..< count {
            let cell = UILabel()
            cell.textAlignment = .center
            cell.font = Theme.batang(48)
            cell.textColor = Theme.ink
            cell.text = i < chars.count ? chars[i] : ""
            cell.layer.borderWidth = 1
            cell.layer.borderColor = Theme.gridSoft.cgColor
            cell.widthAnchor.constraint(equalToConstant: side).isActive = true
            cell.heightAnchor.constraint(equalToConstant: side).isActive = true
            if i == chars.count { addCursor(to: cell, side: side) }
            cells.addArrangedSubview(cell)
        }
        counter.text = "\(chars.count) / \(FontLibrary.maxName)자 · 나중에 바꿀 수 있어요"
        Theme.setEnabled(start, !(field.text ?? "").trimmingCharacters(in: .whitespaces).isEmpty)
    }

    /// 커서 칸(시안 1b): 칸 테두리 안쪽에 얇은 빨간 세로 막대만 둔다(84pt 칸 기준 높이 52·왼쪽 여백 14의 비율).
    private func addCursor(to cell: UIView, side: CGFloat) {
        let bar = UIView()
        bar.backgroundColor = Theme.accent
        bar.translatesAutoresizingMaskIntoConstraints = false
        cell.addSubview(bar)
        NSLayoutConstraint.activate([
            bar.widthAnchor.constraint(equalToConstant: 3),
            bar.heightAnchor.constraint(equalToConstant: side * 52 / 84),
            bar.leadingAnchor.constraint(equalTo: cell.leadingAnchor, constant: side * 14 / 84),
            bar.centerYAnchor.constraint(equalTo: cell.centerYAnchor),
        ])
    }

    private func begin() {
        let name = (field.text ?? "").trimmingCharacters(in: .whitespaces)
        guard !name.isEmpty else { return }
        let entry = FontLibrary.shared.add(name: name)
        guard let project = FontLibrary.shared.project(entry.id), let nav = navigationController else { return }
        // 이름 화면은 스택에서 빼고 작성 화면으로 간다(뒤로 가면 홈).
        nav.setViewControllers([nav.viewControllers[0], CaptureViewController(project: project, fontId: entry.id)], animated: true)
    }
}
