import CaptureKit
import PencilKit
import UIKit

/// 독립 네이티브 작성 화면. 필기 중 입력·잉크 표시·역할 전환·실행 취소를 이 화면이 소유한다.
///
/// 입력 경로에서는 획 변환과 저장 큐 넣기만 한다. 저장·원본 첨부는 `SaveQueue`의 직렬 큐에서 처리한다.
/// 재진입 시 저장된 획을 캔버스에 다시 그리는 복원은 아직 없다.
final class CaptureViewController: UIViewController, PKCanvasViewDelegate {
    private static let toolWidth: CGFloat = 6
    private static let roleColors: [Role: UIColor] = [.l: .systemBlue, .v: .systemRed, .t: .systemGreen]
    private static let roleNames: [Role: String] = [.l: "초성", .v: "중성", .t: "종성"]

    private let session = CaptureSession()
    private var saveQueue: SaveQueue?

    private let canvas = PKCanvasView()
    private let cellView = UIView()
    private let guideLayer = CAShapeLayer()
    private let prompt = UILabel()
    private let saveStatus = UILabel()
    private var roleButtons: [UIButton] = []

    /// 앱이 알고 있는 drawing 획의 ID. `canvas.drawing.strokes`와 같은 순서·개수를 유지한다.
    private var drawnStrokeIds: [String] = []
    /// PencilKit 기본 실행 취소를 끈다. 실행 취소는 공통 이력과 맞추기 위해 이 화면이 소유한다.
    private let disabledUndoManager: UndoManager = {
        let manager = UndoManager()
        manager.disableUndoRegistration()
        return manager
    }()

    override var undoManager: UndoManager? { disabledUndoManager }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "작성"
        view.backgroundColor = .systemBackground

        let root = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("projects")
        saveQueue = SaveQueue(rootDir: root, projectId: "prototype", projectName: "프로토타입") { [weak self] in
            self?.show($0)
        }

        cellView.layer.borderColor = UIColor.separator.cgColor
        cellView.layer.borderWidth = 1
        cellView.isUserInteractionEnabled = false
        guideLayer.fillColor = UIColor.systemYellow.withAlphaComponent(0.15).cgColor
        cellView.layer.addSublayer(guideLayer)

        canvas.drawingPolicy = .pencilOnly
        canvas.isScrollEnabled = false
        canvas.minimumZoomScale = 1
        canvas.maximumZoomScale = 1
        canvas.backgroundColor = .clear
        canvas.isOpaque = false
        canvas.delegate = self

        prompt.font = .systemFont(ofSize: 28, weight: .semibold)
        prompt.textAlignment = .center
        saveStatus.font = .monospacedDigitSystemFont(ofSize: 13, weight: .regular)
        saveStatus.textColor = .secondaryLabel
        saveStatus.textAlignment = .center

        func button(_ title: String, _ action: @escaping () -> Void) -> UIButton {
            let b = UIButton(configuration: .bordered(), primaryAction: UIAction(title: title) { _ in action() })
            roleButtons.append(b)
            return b
        }
        let buttons = UIStackView(arrangedSubviews: [
            button("이전 자모") { [weak self] in self?.previousRole() },
            button("되돌리기") { [weak self] in self?.undo() },
            button("역할 다시 쓰기") { [weak self] in self?.rewrite() },
            button("다음 자모") { [weak self] in self?.nextRole(force: false) },
            button("다음 글자") { [weak self] in self?.nextSample(force: false) },
        ])
        buttons.spacing = 12
        buttons.distribution = .fillEqually

        for v in [prompt, saveStatus, cellView, canvas, buttons] as [UIView] {
            v.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(v)
        }
        let guide = view.safeAreaLayoutGuide
        let preferredCellWidth = cellView.widthAnchor.constraint(equalToConstant: 560)
        preferredCellWidth.priority = .defaultHigh
        NSLayoutConstraint.activate([
            preferredCellWidth,
            prompt.topAnchor.constraint(equalTo: guide.topAnchor, constant: 16),
            prompt.leadingAnchor.constraint(equalTo: guide.leadingAnchor),
            prompt.trailingAnchor.constraint(equalTo: guide.trailingAnchor),
            saveStatus.topAnchor.constraint(equalTo: prompt.bottomAnchor, constant: 4),
            saveStatus.leadingAnchor.constraint(equalTo: guide.leadingAnchor),
            saveStatus.trailingAnchor.constraint(equalTo: guide.trailingAnchor),

            cellView.centerXAnchor.constraint(equalTo: guide.centerXAnchor),
            cellView.centerYAnchor.constraint(equalTo: guide.centerYAnchor),
            cellView.widthAnchor.constraint(equalTo: cellView.heightAnchor),
            cellView.widthAnchor.constraint(lessThanOrEqualTo: guide.widthAnchor, multiplier: 0.8),
            cellView.heightAnchor.constraint(lessThanOrEqualTo: guide.heightAnchor, multiplier: 0.6),

            // 캔버스는 화면 전체. 칸 밖으로 나간 획도 자르지 않고 기록한다.
            canvas.topAnchor.constraint(equalTo: saveStatus.bottomAnchor, constant: 8),
            canvas.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            canvas.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            canvas.bottomAnchor.constraint(equalTo: buttons.topAnchor, constant: -8),

            buttons.leadingAnchor.constraint(equalTo: guide.leadingAnchor, constant: 24),
            buttons.trailingAnchor.constraint(equalTo: guide.trailingAnchor, constant: -24),
            buttons.bottomAnchor.constraint(equalTo: guide.bottomAnchor, constant: -16),
        ])
        refresh()
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        updateGuide()
    }

    /// 음절 칸의 캔버스 좌표.
    private var cellRect: CGRect { cellView.convert(cellView.bounds, to: canvas) }

    // MARK: PKCanvasViewDelegate

    func canvasViewDidBeginUsingTool(_: PKCanvasView) {
        session.beginStroke(cellRect: cellRect, toolWidth: Self.toolWidth)
        setRoleButtonsEnabled(false)
    }

    func canvasViewDidEndUsingTool(_: PKCanvasView) {
        session.endStroke()
        setRoleButtonsEnabled(true)
    }

    func canvasViewDrawingDidChange(_ canvasView: PKCanvasView) {
        let strokes = canvasView.drawing.strokes
        // 앱이 직접 지운 경우 drawnStrokeIds를 먼저 갱신하므로 개수가 같다.
        guard strokes.count > drawnStrokeIds.count else { return }
        for pk in strokes[drawnStrokeIds.count...] {
            let context = session.contextForCommittedStroke(cellRect: cellRect, toolWidth: Self.toolWidth)
            let command = session.commit(context: context) { id, order in
                StrokeConverter.convert(pk, context: context, strokeId: id, order: order)
            }
            guard case let .commitStroke(stroke) = command else { continue }
            drawnStrokeIds.append(stroke.strokeId)
            saveQueue?.enqueue(command, nativeOriginal: pk)
        }
    }

    // MARK: 동작

    private func undo() {
        guard let command = try? session.undoLast(), case let .undoStroke(id) = command else { return }
        removeFromCanvas([id])
        saveQueue?.enqueue(command)
    }

    private func rewrite() {
        guard let (command, removed) = try? session.rewriteRole() else { return }
        removeFromCanvas(removed)
        saveQueue?.enqueue(command)
    }

    private func nextRole(force: Bool) {
        do {
            try session.nextRole(force: force)
            refresh()
        } catch let CaptureSessionError.roleEmpty(role) {
            confirm("\(Self.roleNames[role] ?? "")을 쓰지 않았습니다. 넘어갈까요?") { [weak self] in self?.nextRole(force: true) }
        } catch {}
    }

    private func previousRole() {
        try? session.previousRole()
        refresh()
    }

    private func nextSample(force: Bool) {
        do {
            try session.nextSample(force: force)
            canvas.drawing = PKDrawing()
            drawnStrokeIds = []
            refresh()
        } catch let CaptureSessionError.roleEmpty(role) {
            confirm("\(Self.roleNames[role] ?? "")이 비어 있습니다. 다음 글자로 넘어갈까요?") { [weak self] in
                self?.nextSample(force: true)
            }
        } catch CaptureSessionError.noMoreSamples {
            prompt.text = "프로토타입 7자를 모두 작성했습니다"
        } catch {}
    }

    private func removeFromCanvas(_ ids: [String]) {
        let remove = Set(ids)
        var drawing = canvas.drawing
        var kept: [String] = []
        drawing.strokes = zip(drawing.strokes, drawnStrokeIds).compactMap { stroke, id in
            if remove.contains(id) { return nil }
            kept.append(id)
            return stroke
        }
        drawnStrokeIds = kept
        canvas.drawing = drawing
    }

    // MARK: 표시

    private func refresh() {
        let sample = session.currentSample
        let role = session.currentRole
        let step = "\(session.sampleIndex + 1)/\(session.samples.count)"
        prompt.text = "\(step)  \(sample.character) — \(Self.roleNames[role] ?? "") \(sample.jamo[role] ?? "")"
        let color = Self.roleColors[role] ?? .label
        prompt.textColor = color
        canvas.tool = PKInkingTool(.monoline, color: color, width: Self.toolWidth)
        updateGuide()
    }

    private func updateGuide() {
        let unit = RoleGuide.region(role: session.currentRole, layout: session.currentSample.layout)
        let b = cellView.bounds
        guideLayer.path = UIBezierPath(rect: CGRect(
            x: b.minX + unit.minX * b.width, y: b.minY + unit.minY * b.height,
            width: unit.width * b.width, height: unit.height * b.height
        )).cgPath
    }

    private func show(_ status: SaveQueue.Status) {
        var text = "저장 r\(status.revision)"
        if status.pending > 0 { text += " · 대기 \(status.pending)" }
        if let error = status.lastError { text += " · \(error)" }
        saveStatus.text = text
        saveStatus.textColor = status.lastError == nil ? .secondaryLabel : .systemRed
    }

    private func setRoleButtonsEnabled(_ enabled: Bool) {
        roleButtons.forEach { $0.isEnabled = enabled }
    }

    private func confirm(_ message: String, onConfirm: @escaping () -> Void) {
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "취소", style: .cancel))
        alert.addAction(UIAlertAction(title: "넘어가기", style: .default) { _ in onConfirm() })
        present(alert, animated: true)
    }
}
