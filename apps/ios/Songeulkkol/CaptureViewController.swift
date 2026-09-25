import CaptureKit
import os
import PencilKit
import UIKit

/// 독립 네이티브 작성 화면. 필기 중 입력·잉크 표시·실행 취소를 이 화면이 소유한다.
///
/// 한 음절을 버튼 없이 이어 쓴다. 획을 확정할 때마다 세션이 역할을 다시 나누고, 화면은 획과 경계 막대를 역할 색으로 칠한다.
/// 틀리면 경계 막대로 고친다(JAMO_PIPELINE 4절). Android `CaptureActivity`와 같은 흐름이다.
///
/// 입력 경로에서는 획 변환과 저장 큐 넣기만 한다. 저장·원본 첨부는 `SaveQueue`의 직렬 큐에서 처리한다.
/// 표본에 들어갈 때 저장된 획을 다시 그린다. 복원이 끝날 때까지 입력을 막아 획 목록이 어긋나지 않게 한다.
final class CaptureViewController: UIViewController, PKCanvasViewDelegate {
    private static let toolWidth: CGFloat = 6
    private static let roleColors: [Role: UIColor] = [.l: .systemBlue, .v: .systemRed, .t: .systemGreen]
    private static let roleNames: [Role: String] = [.l: "초성", .v: "중성", .t: "종성"]
    private static let fontFamily = "손글꼴 프로토타입"
    /// 생성 소요 시간 계측(Instruments). 글자 내용은 남기지 않는다.
    private static let signposter = OSSignposter(subsystem: "app.songeulkkol", category: "generation")

    private let project: CaptureProject
    private var session: CaptureSession { project.session }
    private var saveQueue: SaveQueue { project.saveQueue }

    private let canvas = PKCanvasView()
    private let cellView = GuideCellView()
    private let prompt = UILabel()
    private let saveStatus = UILabel()
    /// 다시 나눈 결과 확인 요청 같은 짧은 안내. 다음 획·글자에서 지운다.
    private let notice = UILabel()
    private lazy var boundaryBar = BoundaryBarView(roleColors: Self.roleColors)
    private var editButtons: [UIButton] = []
    private lazy var generateItem = UIBarButtonItem(
        title: "만들기", primaryAction: UIAction { [weak self] _ in self?.generate() }
    )
    private var isGenerating = false
    /// 복원·다시 그리기·생성이 정한 입력 허용 여부. 저장 밀림과 합쳐 적용한다.
    private var inputRequested = false
    /// 커밋되지 않은 획이 한도를 넘었다. 대기열이 빌 때까지 다음 입력과 버튼을 막는다.
    private var saveBacklogged = false

    /// 레이아웃 뒤 현재 표본을 다시 그려야 한다. 칸 크기가 정해지기 전에는 복원 좌표를 계산할 수 없다.
    private var needsRedraw = false
    /// 앱이 확정 처리한 drawing 획. `canvas.drawing.strokes` 앞쪽과 같은 순서를 유지한다.
    /// `inkRole`은 획 잉크가 지금 띤 역할 색이다(모르면 `nil`). `PKInk.color`를 다시 읽어 비교하지 않는다.
    private var drawn: [(id: String, inkRole: Role?)] = []
    /// 캔버스 도구의 잉크 역할. 바뀔 때만 도구를 다시 정한다.
    private var toolRole: Role?
    /// PencilKit 기본 실행 취소를 끈다. 실행 취소는 공통 이력과 맞추기 위해 이 화면이 소유한다.
    private let disabledUndoManager: UndoManager = {
        let manager = UndoManager()
        manager.disableUndoRegistration()
        return manager
    }()

    override var undoManager: UndoManager? { disabledUndoManager }

    init(project: CaptureProject) {
        self.project = project
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "작성"
        view.backgroundColor = .systemBackground

        saveQueue.onStatus = { [weak self] in self?.show($0) }
        navigationItem.rightBarButtonItem = generateItem

        #if DEBUG
            // 시뮬레이터 확인용. 측정용 release 빌드는 펜만 받는다(Android debug 빌드의 손가락 허용과 같다).
            canvas.drawingPolicy = .anyInput
        #else
            canvas.drawingPolicy = .pencilOnly
        #endif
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
        notice.font = .systemFont(ofSize: 15)
        notice.textColor = .systemOrange
        notice.textAlignment = .center
        notice.numberOfLines = 0
        boundaryBar.onBoundaries = { [weak self] in self?.setBoundaries(first: $0, second: $1) }

        func button(_ title: String, _ action: @escaping () -> Void) -> UIButton {
            let b = UIButton(configuration: .bordered(), primaryAction: UIAction(title: title) { _ in action() })
            editButtons.append(b)
            return b
        }
        let buttons = UIStackView(arrangedSubviews: [
            button("되돌리기") { [weak self] in self?.undo() },
            button("글자 다시 쓰기") { [weak self] in self?.rewrite() },
            button("이전 글자") { [weak self] in self?.previousSample() },
            button("다음 글자") { [weak self] in self?.nextSample(force: false) },
        ])
        buttons.spacing = 12
        buttons.distribution = .fillEqually

        for v in [prompt, saveStatus, notice, cellView, canvas, boundaryBar, buttons] as [UIView] {
            v.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(v)
        }
        let guide = view.safeAreaLayoutGuide
        let preferredCellWidth = cellView.widthAnchor.constraint(equalToConstant: GuideCellView.side)
        preferredCellWidth.priority = .defaultHigh
        NSLayoutConstraint.activate([
            preferredCellWidth,
            prompt.topAnchor.constraint(equalTo: guide.topAnchor, constant: 16),
            prompt.leadingAnchor.constraint(equalTo: guide.leadingAnchor),
            prompt.trailingAnchor.constraint(equalTo: guide.trailingAnchor),
            saveStatus.topAnchor.constraint(equalTo: prompt.bottomAnchor, constant: 4),
            saveStatus.leadingAnchor.constraint(equalTo: guide.leadingAnchor),
            saveStatus.trailingAnchor.constraint(equalTo: guide.trailingAnchor),
            notice.topAnchor.constraint(equalTo: saveStatus.bottomAnchor, constant: 4),
            notice.leadingAnchor.constraint(equalTo: guide.leadingAnchor, constant: 24),
            notice.trailingAnchor.constraint(equalTo: guide.trailingAnchor, constant: -24),

            cellView.centerXAnchor.constraint(equalTo: canvas.centerXAnchor),
            cellView.centerYAnchor.constraint(equalTo: canvas.centerYAnchor),
            cellView.widthAnchor.constraint(equalTo: cellView.heightAnchor),
            cellView.widthAnchor.constraint(lessThanOrEqualTo: guide.widthAnchor, multiplier: 0.8),
            cellView.heightAnchor.constraint(lessThanOrEqualTo: guide.heightAnchor, multiplier: 0.6),

            // 캔버스는 화면 전체. 칸 밖으로 나간 획도 자르지 않고 기록한다.
            canvas.topAnchor.constraint(equalTo: notice.bottomAnchor, constant: 8),
            canvas.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            canvas.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            canvas.bottomAnchor.constraint(equalTo: boundaryBar.topAnchor, constant: -8),

            // 경계 막대는 캔버스 밖 자기 줄에 둔다. 캔버스와 겹치면 막대를 끄는 손가락이 획으로 들어간다.
            boundaryBar.leadingAnchor.constraint(equalTo: guide.leadingAnchor, constant: 24),
            boundaryBar.trailingAnchor.constraint(equalTo: guide.trailingAnchor, constant: -24),
            boundaryBar.bottomAnchor.constraint(equalTo: buttons.topAnchor, constant: -12),

            buttons.leadingAnchor.constraint(equalTo: guide.leadingAnchor, constant: 24),
            buttons.trailingAnchor.constraint(equalTo: guide.trailingAnchor, constant: -24),
            buttons.bottomAnchor.constraint(equalTo: guide.bottomAnchor, constant: -16),
        ])
        refresh()
        restore()
    }

    /// 세션을 복원한 뒤 레이아웃이 끝나면 현재 표본을 다시 그린다. 그동안 입력을 막는다.
    private func restore() {
        setInputEnabled(false)
        project.restoreIfNeeded { [weak self] result in
            guard let self else { return }
            if case .failure = result {
                let alert = UIAlertController(title: nil, message: "저장소를 열지 못했습니다.", preferredStyle: .alert)
                alert.addAction(UIAlertAction(title: "다시 시도", style: .default) { [weak self] _ in self?.restore() })
                present(alert, animated: true)
                return
            }
            refresh()
            requestRedraw()
        }
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        saveQueue.flush()
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        if needsRedraw, !cellRect.isEmpty {
            needsRedraw = false
            redrawCurrentSample()
        }
    }

    /// 다음 레이아웃에서 현재 표본을 다시 그린다. 그때까지 입력을 막는다.
    private func requestRedraw() {
        setInputEnabled(false)
        needsRedraw = true
        view.setNeedsLayout()
    }

    /// 음절 칸의 캔버스 좌표.
    private var cellRect: CGRect { cellView.convert(cellView.bounds, to: canvas) }

    // MARK: PKCanvasViewDelegate

    func canvasViewDidBeginUsingTool(_: PKCanvasView) {
        session.beginStroke(cellRect: cellRect, toolWidth: Self.toolWidth)
        setEditingEnabled(false)
    }

    func canvasViewDidEndUsingTool(_: PKCanvasView) {
        session.endStroke()
        // 펜이 닿아 있는 동안 미룬 다시 칠하기.
        showRoles()
        applyInputState()
    }

    /// 확정 획을 변환해 저장 큐에 넣고, 다시 나눈 역할로 획과 막대를 칠한다.
    /// 뒤 획 때문에 바뀐 앞 획의 역할은 새 획과 한 묶음으로 저장한다.
    func canvasViewDrawingDidChange(_ canvasView: PKCanvasView) {
        let strokes = canvasView.drawing.strokes
        // 앱이 직접 지우거나 다시 칠한 경우 `drawn`을 먼저 맞추므로 개수가 같다.
        guard strokes.count > drawn.count else { return }
        for pk in strokes[drawn.count...] {
            let context = session.contextForCommittedStroke(cellRect: cellRect, toolWidth: Self.toolWidth)
            let committed = session.commit(context: context) { id, order in
                StrokeConverter.convert(pk, context: context, strokeId: id, order: order)
            }
            drawn.append((committed.stroke.strokeId, toolRole))
            saveQueue.enqueue(committed.commands, nativeOriginal: pk)
        }
        strokesChanged()
    }

    // MARK: 동작

    /// 마지막 획을 되돌린다. 남은 획의 역할이 다시 나뉘면 재배정도 함께 저장한다.
    private func undo() {
        guard let commands = try? session.undoLast(), !commands.isEmpty else { return }
        removeFromCanvas(commands.compactMap { if case let .undoStroke(id) = $0 { id } else { nil } })
        saveQueue.enqueue(commands)
        strokesChanged()
    }

    private func rewrite() {
        guard let (commands, removed) = try? session.rewriteSample() else { return }
        removeFromCanvas(removed)
        saveQueue.enqueue(commands)
        strokesChanged()
    }

    private func setBoundaries(first: Int, second: Int) {
        if let command = try? session.setBoundaries(first: first, second: second) { saveQueue.enqueue(command) }
        showRoles()
    }

    /// 음절을 마치며 모든 역할에 획이 있게 다시 나눈다. 역할이 바뀌었거나 경계가 애매하면 색·막대를 보여 주고 머문다.
    /// 한 번 더 누르면 넘어간다.
    private func nextSample(force: Bool) {
        do {
            if !force, let review = try session.completeSample() {
                if let reassign = review.reassign { saveQueue.enqueue(reassign) }
                showRoles()
                notice.text = review.reassign != nil
                    ? "역할을 다시 나눴어요. 색을 확인하고 다음 글자를 눌러 주세요."
                    : "경계가 애매해요. 막대로 확인하고 다음 글자를 눌러 주세요."
                return
            }
            try session.nextSample(force: force)
            refresh()
            requestRedraw()
        } catch let CaptureSessionError.roleEmpty(role) {
            confirm("\(Self.roleNames[role] ?? "")으로 나눈 획이 없습니다. 다음 글자로 넘어갈까요?") { [weak self] in
                self?.nextSample(force: true)
            }
        } catch CaptureSessionError.noMoreSamples {
            prompt.text = "표본을 모두 작성했습니다"
        } catch {}
    }

    private func previousSample() {
        guard (try? session.previousSample()) != nil else { return }
        refresh()
        requestRedraw()
    }

    private func removeFromCanvas(_ ids: [String]) {
        let remove = Set(ids)
        var drawing = canvas.drawing
        var kept: [(id: String, inkRole: Role?)] = []
        drawing.strokes = zip(drawing.strokes, drawn).compactMap { stroke, d in
            if remove.contains(d.id) { return nil }
            kept.append(d)
            return stroke
        }
        drawn = kept
        canvas.drawing = drawing
    }

    /// 현재 표본의 저장된 획을 다시 그린다. 저장 대기 작업을 먼저 처리하므로 방금 쓴 획도 포함된다.
    /// 원본 디코딩은 저장 큐에서 끝내고 메인 스레드에는 완성된 drawing만 넘긴다.
    private func redrawCurrentSample() {
        let sample = session.currentSample
        drawn = []
        canvas.drawing = PKDrawing()
        showRoles()
        // 아직 쓴 획이 없는 표본은 저장소를 읽을 필요가 없다.
        guard !session.currentStrokeIds.isEmpty else { return setInputEnabled(true) }
        setInputEnabled(false)
        let cell = cellRect
        saveQueue.loadSample(sample.sampleId, transform: { saved in
            saved.compactMap { s -> (String, PKStroke)? in
                let ink = PKInk(.monoline, color: Self.roleColors[s.stroke.role] ?? .label)
                return StrokeRestorer.restore(s, into: cell, ink: ink).map { (s.stroke.strokeId, $0) }
            }
        }, completion: { [weak self] result in
            guard let self, session.currentSample.sampleId == sample.sampleId else { return }
            switch result {
            case let .success(restored):
                // 목록을 먼저 바꿔 drawing 변경 콜백이 복원 획을 새 획으로 보지 않게 한다.
                // PencilKit 원본은 저장 당시의 임시 역할 색을 지니므로 색을 모르는 것으로 두고 지금 역할로 다시 칠한다.
                drawn = restored.map { ($0.0, nil) }
                canvas.drawing = PKDrawing(strokes: restored.map(\.1))
                showRoles()
                setInputEnabled(true)
            case .failure:
                // 저장되지 않은 획이 있거나 저장소를 읽지 못했다. 빈 캔버스에 입력을 받지 않고 잠시 후 다시 그린다.
                prompt.text = "저장을 기다리는 중…"
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
                    guard let self, session.currentSample.sampleId == sample.sampleId else { return }
                    refresh()
                    requestRedraw()
                }
            }
        })
    }

    // MARK: 표시

    private func refresh() {
        let sample = session.currentSample
        let step = "\(session.sampleIndex + 1)/\(session.samples.count)" + (sample.groupLabel.map { " (\($0))" } ?? "")
        prompt.text = "\(step)  \(sample.character)"
        cellView.ghost = RoleGuide.hasGhost(sample) ? sample.character : nil
        notice.text = session.rolesFitBar ? nil : "이전 방식으로 쓴 획이라 막대로 고칠 수 없어요. 고치려면 글자 다시 쓰기를 눌러 주세요."
        showRoles()
    }

    /// 획이 더해지거나 지워졌다. 이전 안내를 지우고 다시 칠한다.
    private func strokesChanged() {
        notice.text = nil
        showRoles()
    }

    /// 확정 획과 경계 막대를 세션의 현재 역할로 칠하고, 다음 획의 잉크를 임시 역할 색으로 맞춘다.
    /// 펜이 닿아 있으면 drawing을 바꾸지 않는다(쓰던 획이 끊긴다). 펜을 떼면 `canvasViewDidEndUsingTool`이 다시 부른다.
    private func showRoles() {
        guard !session.isStrokeActive else { return }
        let roles = session.currentRoles
        let roleOf = Dictionary(uniqueKeysWithValues: zip(session.currentStrokeIds, roles))
        if drawn.contains(where: { d in roleOf[d.id].map { $0 != d.inkRole } ?? false }) {
            var strokes = canvas.drawing.strokes
            for i in drawn.indices where i < strokes.count {
                guard let role = roleOf[drawn[i].id], role != drawn[i].inkRole, let color = Self.roleColors[role] else { continue }
                strokes[i].ink = PKInk(strokes[i].ink.inkType, color: color)
                drawn[i].inkRole = role
            }
            // 아직 확정 처리하지 않은 뒤쪽 획은 그대로 넘긴다. 변경 콜백이 이어서 확정한다.
            canvas.drawing = PKDrawing(strokes: strokes)
        }
        if toolRole != session.provisionalRole {
            toolRole = session.provisionalRole
            canvas.tool = PKInkingTool(.monoline, color: Self.roleColors[session.provisionalRole] ?? .label, width: Self.toolWidth)
        }
        boundaryBar.show(roles: roles, hasFinal: session.currentSample.layout.hasFinal, uncertain: session.needsCheck)
    }

    private func show(_ status: SaveQueue.Status) {
        var text = "저장 r\(status.revision)"
        if status.pending > 0 { text += " · 대기 \(status.pending)" }
        if status.backlogged { text += " · 저장이 밀려 잠시 쓸 수 없어요" }
        if let error = status.lastError { text += " · \(error)" }
        saveStatus.text = text
        saveStatus.textColor = status.lastError == nil && !status.backlogged ? .secondaryLabel : .systemRed
        if saveBacklogged != status.backlogged {
            saveBacklogged = status.backlogged
            applyInputState()
        }
    }

    private func setInputEnabled(_ enabled: Bool) {
        inputRequested = enabled
        applyInputState()
    }

    /// 펜이 닿아 있는 동안에는 캔버스를 끄지 않는다(쓰던 획이 끊긴다). 펜을 떼면 다시 적용한다.
    private func applyInputState() {
        guard !session.isStrokeActive else { return }
        let enabled = inputRequested && !saveBacklogged
        canvas.isUserInteractionEnabled = enabled
        setEditingEnabled(enabled)
    }

    /// 펜이 닿아 있거나 복원 중이면 편집 버튼·경계 막대와 함께 만들기도 막는다(펜 접촉 중 생성 유예).
    private func setEditingEnabled(_ enabled: Bool) {
        editButtons.forEach { $0.isEnabled = enabled }
        boundaryBar.isEnabled = enabled
        generateItem.isEnabled = enabled && !isGenerating
    }

    // MARK: 생성

    /// 대기 중인 획을 모두 저장한 뒤 그 리비전으로 폰트를 만들어 미리보기로 넘어간다.
    /// 생성 동안 입력을 막는다. 생성 중 획이 커밋되면 결과가 버려지고(`Superseded`),
    /// 완료 시점에 획을 쓰는 중이면 화면 전환이 획을 끊기 때문이다. 생성은 수십 ms 수준이다.
    private func generate() {
        isGenerating = true
        setInputEnabled(false)
        let interval = Self.signposter.beginInterval("generate")
        saveQueue.generate(family: Self.fontFamily) { [weak self] result in
            Self.signposter.endInterval("generate", interval)
            guard let self else { return }
            isGenerating = false
            setInputEnabled(true)
            switch result {
            case let .success(font):
                navigationController?.pushViewController(
                    PreviewViewController(font: font, family: Self.fontFamily), animated: true
                )
            case let .failure(error):
                showGenerationError(error)
            }
        }
    }

    private func showGenerationError(_ error: Error) {
        let (message, retry): (String, Bool) = switch error {
        case BridgeError.NothingToGenerate:
            ("아직 만들 수 있는 글자가 없어요. 한 글자의 모든 자모를 써 주세요.", false)
        case BridgeError.Superseded:
            ("만드는 동안 작성 내용이 바뀌었어요. 다시 만들어 주세요.", true)
        case SaveQueueError.pendingCommands:
            // 생성 전에 대기열을 비우므로, 남아 있다면 저장이 실패하고 있다는 뜻이다.
            ("저장하지 못한 획이 있어 만들 수 없어요. 위 저장 상태를 확인해 주세요.", true)
        case let BridgeError.Font(detail):
            ("폰트를 만들지 못했어요. (\(detail))", true)
        case SaveQueueError.storeUnavailable:
            ("저장소를 열지 못해 만들 수 없어요.", true)
        default:
            ("폰트를 만들지 못했어요. (\(type(of: error)))", true)
        }
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: retry ? "취소" : "확인", style: .cancel))
        if retry {
            alert.addAction(UIAlertAction(title: "다시 만들기", style: .default) { [weak self] _ in self?.generate() })
        }
        present(alert, animated: true)
    }

    private func confirm(_ message: String, onConfirm: @escaping () -> Void) {
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "취소", style: .cancel))
        alert.addAction(UIAlertAction(title: "넘어가기", style: .default) { _ in onConfirm() })
        present(alert, animated: true)
    }
}
