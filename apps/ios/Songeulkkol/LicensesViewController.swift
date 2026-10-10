import UIKit

/// 오픈소스 라이선스 고지. 목록에서 누르면 그 항목의 전문을 보인다.
/// 내용은 번들의 `notices.json`(scripts/gen_notices.py가 만든다): items[{name, version, license, text}], texts[전문].
final class LicensesViewController: UIViewController, UITableViewDataSource, UITableViewDelegate {
    private struct Notices: Decodable {
        struct Item: Decodable { let name, version, license: String; let text: Int }
        let items: [Item]
        let texts: [String]
    }

    private static let listTitle = "오픈소스 라이선스"
    private let notices: Notices = {
        guard let url = Bundle.main.url(forResource: "notices", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let n = try? JSONDecoder().decode(Notices.self, from: data) else { return Notices(items: [], texts: []) }
        return n
    }()
    private let table = UITableView(frame: .zero, style: .plain)
    private let detail = UITextView()
    private var titleLabel: UILabel!

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.bg
        let back = Theme.squareButton("‹") { [weak self] in self?.back() }
        let (titleBox, title, _) = Theme.titleBlock(title: Self.listTitle)
        titleLabel = title
        let toolbar = Theme.toolbar(left: [back, titleBox], right: [], height: 64)

        table.dataSource = self
        table.delegate = self
        table.backgroundColor = Theme.bg
        table.separatorStyle = .none
        detail.isEditable = false
        detail.backgroundColor = Theme.bg
        detail.textColor = Theme.ink
        detail.font = .systemFont(ofSize: 13)
        detail.textContainerInset = UIEdgeInsets(top: 16, left: 16, bottom: 32, right: 16)
        detail.isHidden = true

        for v in [toolbar, table, detail] {
            v.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(v)
        }
        NSLayoutConstraint.activate([
            toolbar.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            toolbar.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            toolbar.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ] + [table, detail].flatMap { v in [
            v.topAnchor.constraint(equalTo: toolbar.bottomAnchor),
            v.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            v.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor),
            v.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor),
        ] })
    }

    private func back() {
        guard !detail.isHidden else {
            navigationController?.popViewController(animated: true)
            return
        }
        detail.isHidden = true
        table.isHidden = false
        titleLabel.text = Self.listTitle
    }

    func tableView(_: UITableView, numberOfRowsInSection _: Int) -> Int { notices.items.count }

    func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        let cell = tableView.dequeueReusableCell(withIdentifier: "item") ?? UITableViewCell(style: .subtitle, reuseIdentifier: "item")
        let item = notices.items[indexPath.row]
        var content = cell.defaultContentConfiguration()
        content.text = item.version.isEmpty ? item.name : "\(item.name) \(item.version)"
        content.textProperties.font = Theme.dodum(15)
        content.textProperties.color = Theme.ink
        content.secondaryText = item.license
        content.secondaryTextProperties.font = Theme.dodum(13)
        content.secondaryTextProperties.color = Theme.sub
        cell.contentConfiguration = content
        cell.backgroundColor = Theme.bg
        return cell
    }

    func tableView(_ tableView: UITableView, didSelectRowAt indexPath: IndexPath) {
        tableView.deselectRow(at: indexPath, animated: false)
        let item = notices.items[indexPath.row]
        detail.text = notices.texts[item.text]
        detail.setContentOffset(.zero, animated: false)
        detail.isHidden = false
        table.isHidden = true
        titleLabel.text = item.name
    }
}
