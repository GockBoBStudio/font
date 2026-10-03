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
    private static let roleColors: [Role: UIColor] = [.l: Theme.roleL, .v: Theme.roleV, .t: Theme.roleT]
    /// 칸 확대 배율 단계(1.0 = 16mm). Android와 같다.
    private static let cellScales: [CGFloat] = [0.75, 1, 1.25, 1.5, 2]
    private static let scaleKey = "cellScaleIndex"
    private static let roleNames: [Role: String] = [.l: "초성", .v: "중성", .t: "종성"]
    /// 생성 소요 시간 계측(Instruments). 글자 내용은 남기지 않는다.
    private static let signposter = OSSignposter(subsystem: "app.songeulkkol", category: "generation")

    private let project: CaptureProject
    private let fontId: String
    private var session: CaptureSession { project.session }
    private var saveQueue: SaveQueue { project.saveQueue }

    private let canvas = PKCanvasView()
    /// 확정 획을 역할 색으로 보여 주는 전용 레이어. `canvas` 위에 겹쳐 두되 터치는 안 받는다(`isUserInteractionEnabled
    /// = false`). 색을 바꿀 때 `canvas.drawing`을 통째로 바꾸면, 그 순간 PencilKit이 아직 자기 drawing에 반영
    /// 전인 획(펜을 막 뗀 획)을 덮어써 지운다 — 대입 후 60ms 안에 시작된 획이 예외 없이 사라지는 것으로
    /// 실기기에서 확인했다(재배정을 꺼 보니 씹힘이 완전히 없어짐). 그래서 색이 바뀌어도 `canvas.drawing`은
    /// 절대 안 건드리고, 이 레이어에 역할 색으로 다시 그린 이미지만 얹는다. `canvas.drawing`은 실행 취소·
    /// 다시 쓰기·다음 글자·복원처럼 사용자가 직접 시킨(그리고 정착 상태를 확인한) 동작에서만 바뀐다.
    private let confirmedOverlay = UIImageView()
    private let cellView = GuideCellView()
    private let titleLabel = Theme.label("", size: 17, bold: true, serif: true)
    private let subLabel = Theme.label("", size: 13, color: Theme.sub)
    private let strip = PaperStripView()
    private let emptyHint = Theme.label("쓰면 획이 여기에 나타나요", size: 14, color: Theme.faint)
    private let scaleLabel = Theme.label("", size: 14)
    private var scaleIndex = 1
    private var cellWidth: NSLayoutConstraint!
    /// 저장 상태 문구와 문제 여부. 부제에 붙인다.
    private var saveNote = "자동 저장됨"
    private var saveProblem = false
    /// 다시 나눈 결과 확인 요청 같은 짧은 안내. 다음 획·글자에서 지운다.
    private let notice = UILabel()
    private lazy var boundaryBar = BoundaryBarView(roleColors: Self.roleColors)
    private var editButtons: [UIButton] = []
    private lazy var generateButton = Theme.primaryButton("만들기") { [weak self] in self?.generate() }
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

    /// 원고지 줄 썸네일. 지금 칸은 역할 색이라 칸을 옮기면 잉크색으로 다시 읽는다.
    private static let thumbPx: CGFloat = 128
    private static let thumbRange = 6
    private let thumbs: NSCache<NSString, UIImage> = {
        let cache = NSCache<NSString, UIImage>()
        cache.countLimit = 24
        return cache
    }()
    private var thumbLoading: Set<String> = []
    private var thumbVersion: [String: Int] = [:]
    private var thumbColored: String?
    private var thumbsScheduled = false
    private var thumbFailures = 0
    private var thumbsReady = false
    /// 캔버스 도구의 잉크 역할. 바뀔 때만 도구를 다시 정한다.
    private var toolRole: Role?
    /// 지금 실제로 펜이 캔버스에 닿아 획을 만드는 중인가. PencilKit이 잉크에 쓰는 바로 그 제스처 인식기의
    /// 상태를 직접 읽는다(`PKCanvasView.drawingGestureRecognizer`, 공개 API) — 자체 터치 추적을 새로 만들면
    /// 손바닥(`.pencilOnly`라 원래 무시돼야 함)까지 세거나 해제가 안 되는 등 부수 버그가 생기기 쉽다(실기기 재현).
    private var touchIsDown: Bool {
        switch canvas.drawingGestureRecognizer.state {
        case .began, .changed: true
        default: false
        }
    }

    /// `session.pruneStale()`을 주기적으로 불러 확정이 끝내 안 온 획을 정리한다. 마지막 획이 그런 경우
    /// `canvasViewDrawingDidChange`가 다시 오지 않아, 아무도 안 부르면 큐가 영원히 안 빈다(버튼도 안 풀림).
    private var settleTimer: Timer?
    /// PencilKit 기본 실행 취소를 끈다. 실행 취소는 공통 이력과 맞추기 위해 이 화면이 소유한다.
    private let disabledUndoManager: UndoManager = {
        let manager = UndoManager()
        manager.disableUndoRegistration()
        return manager
    }()

    override var undoManager: UndoManager? { disabledUndoManager }

    /// 칸이 커진 만큼 획 굵기도 키워야 칸 대비 굵기가 같다(생성 결과 굵기 유지). 배치 전에는 기본값.
    /// 만드는 폰트의 내부 이름. 글씨체마다 달라야 같은 기기에 여러 개를 설치해도 겹치지 않는다.
    private var fontFamily: String { FontLibrary.shared.entry(fontId)?.name ?? "손글꼴" }

    private var toolWidth: CGFloat {
        let side = cellView.bounds.width
        return Self.toolWidth * (side > 0 ? side / GuideCellView.side : 1)
    }

    init(project: CaptureProject, fontId: String) {
        self.project = project
        self.fontId = fontId
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    deinit { settleTimer?.invalidate() }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.bg

        saveQueue.onStatus = { [weak self] in self?.show($0) }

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

        // 시간 초과로 확정을 포기한 획이 큐를 막고 있으면 주기적으로 치운다(짧은 탭 등 확정이 끝내 안
        // 오는 경우). 이게 없으면 마지막 획이 그런 경우 아무도 다시 확인하지 않아 버튼이 영원히 안 풀린다.
        // `showRoles()`/`applyInputState()`를 콜백으로(예: `CaptureSession.onSettle`) 큐 변경 시점에
        // 곧장 부르면 안 된다 — `canvasViewDrawingDidChange`의 반복문 한가운데서 큐가 비는 순간 그 콜백이
        // `canvas.drawing`을 건드려, 반복문이 아직 못 따라잡은 `drawn`과 실제 캔버스 획 수가 어긋나고
        // 재진입까지 겹쳐 막 쓰던 획이 사라졌다(실기기 재현·로그로 확인). 그래서 타이머(반복문 밖의
        // 안전한 시점)에서만 확인한다.
        settleTimer = Timer.scheduledTimer(withTimeInterval: 0.3, repeats: true) { [weak self] _ in
            guard let self, !self.session.isSettled else { return }
            guard !self.session.pruneStale().isEmpty, self.session.isSettled else { return }
            self.showRoles()
            self.applyInputState()
        }

        notice.font = Theme.dodum(15)
        notice.textColor = Theme.accent
        notice.textAlignment = .center
        notice.numberOfLines = 0
        scaleIndex = min(Self.cellScales.count - 1, max(0, UserDefaults.standard.object(forKey: Self.scaleKey) as? Int ?? 1))
        boundaryBar.onBoundaries = { [weak self] in self?.setBoundaries(first: $0, second: $1) }

        func edit(_ b: UIButton) -> UIButton {
            editButtons.append(b)
            return b
        }
        let back = Theme.squareButton("‹") { [weak self] in self?.navigationController?.popViewController(animated: true) }
        let titleBox = UIStackView(arrangedSubviews: [titleLabel, subLabel])
        titleBox.axis = .vertical
        titleBox.spacing = 2
        let undoButton = edit(Theme.outlineButton("되돌리기") { [weak self] in self?.undo() })
        let rewriteButton = edit(Theme.outlineButton("글자 지우기") { [weak self] in self?.rewrite() })
        // 제목을 누르면 이름을 바꾼다.
        titleBox.addGestureRecognizer(TapGesture { [weak self] in self?.renameFont() })
        // 시안: 편집 버튼과 주 버튼 사이에 세로 구분선(폭 1·높이 32, 좌우 여백 4).
        let toolDivider = UIView()
        let toolLine = UIView()
        toolLine.backgroundColor = Theme.line
        toolLine.translatesAutoresizingMaskIntoConstraints = false
        toolDivider.addSubview(toolLine)
        NSLayoutConstraint.activate([
            toolDivider.widthAnchor.constraint(equalToConstant: 9),
            toolLine.widthAnchor.constraint(equalToConstant: 1),
            toolLine.heightAnchor.constraint(equalToConstant: 32),
            toolLine.centerXAnchor.constraint(equalTo: toolDivider.centerXAnchor),
            toolLine.centerYAnchor.constraint(equalTo: toolDivider.centerYAnchor),
            toolDivider.heightAnchor.constraint(equalToConstant: 32),
        ])
        let toolbar = Theme.toolbar(left: [back, titleBox], right: [undoButton, rewriteButton, toolDivider, generateButton])

        let previous = edit(Theme.outlineButton("‹\n이전", size: 15, height: 74) { [weak self] in self?.previousSample() })
        let next = edit(Theme.outlineButton("›\n다음", size: 15, height: 74) { [weak self] in self?.nextSample(force: false) })
        for b in [previous, next] {
            b.contentEdgeInsets = .zero
            b.widthAnchor.constraint(equalToConstant: 72).isActive = true
        }
        let scaleMinus = edit(Theme.squareButton("−", side: 36, size: 18) { [weak self] in self?.stepScale(-1) })
        let scalePlus = edit(Theme.squareButton("+", side: 36, size: 18) { [weak self] in self?.stepScale(1) })
        scaleLabel.textAlignment = .center
        scaleLabel.widthAnchor.constraint(equalToConstant: 52).isActive = true

        func legend(_ color: UIColor, _ name: String) -> UIView {
            let dot = UIView()
            dot.backgroundColor = color
            dot.layer.cornerRadius = 3
            dot.widthAnchor.constraint(equalToConstant: 10).isActive = true
            dot.heightAnchor.constraint(equalToConstant: 10).isActive = true
            let row = UIStackView(arrangedSubviews: [dot, Theme.label(name, size: 13, color: Theme.sub)])
            row.spacing = 6
            row.alignment = .center
            return row
        }
        let separator = UIView()
        separator.backgroundColor = Theme.line
        separator.widthAnchor.constraint(equalToConstant: 1).isActive = true
        separator.heightAnchor.constraint(equalToConstant: 20).isActive = true
        let infoRow = UIStackView(arrangedSubviews: [
            Theme.label("획 나누기 · 손잡이를 끌어 고치세요", size: 13, color: Theme.sub), UIView(),
            legend(Theme.roleL, "초성"), legend(Theme.roleV, "중성"), legend(Theme.roleT, "종성"), separator,
            Theme.label("칸 크기", size: 13, color: Theme.sub), scaleMinus, scaleLabel, scalePlus,
        ])
        infoRow.spacing = 16
        infoRow.alignment = .center

        let barWrap = UIView()
        for v in [boundaryBar, emptyHint] as [UIView] {
            v.translatesAutoresizingMaskIntoConstraints = false
            barWrap.addSubview(v)
            NSLayoutConstraint.activate([
                v.topAnchor.constraint(equalTo: barWrap.topAnchor), v.bottomAnchor.constraint(equalTo: barWrap.bottomAnchor),
                v.leadingAnchor.constraint(equalTo: barWrap.leadingAnchor), v.trailingAnchor.constraint(equalTo: barWrap.trailingAnchor),
            ])
        }
        emptyHint.textAlignment = .center
        emptyHint.layer.borderWidth = 1
        emptyHint.layer.borderColor = Theme.outline.cgColor
        emptyHint.layer.cornerRadius = 6
        barWrap.heightAnchor.constraint(equalToConstant: 44).isActive = true

        let stripRow = UIStackView(arrangedSubviews: [previous, strip, next])
        stripRow.spacing = 12
        stripRow.alignment = .center
        let guideText = Theme.label("가운데 빨간 칸에 쓰세요 · 이전/다음을 누르면 글자가 가운데로 옮겨 와요", size: 13, color: Theme.sub)
        guideText.textAlignment = .center

        confirmedOverlay.isUserInteractionEnabled = false
        // 이미지는 `canvas.bounds` 그대로 렌더링하고 뷰도 같은 프레임(아래 제약)으로 두므로 1:1로 맞는다.
        confirmedOverlay.contentMode = .scaleToFill

        // 누를 수 있는 요소는 모두 위쪽(도구줄·원고지 줄)에 둔다. 아래쪽은 쓰는 손바닥이 닿는다.
        let top = UIStackView(arrangedSubviews: [notice, infoRow, barWrap, stripRow, guideText])
        top.axis = .vertical
        top.spacing = 12
        top.setCustomSpacing(24, after: barWrap)
        for v in [toolbar, top, cellView, canvas, confirmedOverlay] as [UIView] {
            v.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(v)
        }
        let guide = view.safeAreaLayoutGuide
        cellWidth = cellView.widthAnchor.constraint(equalToConstant: GuideCellView.side)
        cellWidth.priority = .defaultHigh
        NSLayoutConstraint.activate([
            cellWidth,
            toolbar.topAnchor.constraint(equalTo: guide.topAnchor),
            toolbar.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            toolbar.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            top.topAnchor.constraint(equalTo: toolbar.bottomAnchor, constant: 16),
            top.leadingAnchor.constraint(equalTo: guide.leadingAnchor, constant: 24),
            top.trailingAnchor.constraint(equalTo: guide.trailingAnchor, constant: -24),

            cellView.centerXAnchor.constraint(equalTo: canvas.centerXAnchor),
            cellView.centerYAnchor.constraint(equalTo: canvas.centerYAnchor),
            cellView.widthAnchor.constraint(equalTo: cellView.heightAnchor),
            cellView.widthAnchor.constraint(lessThanOrEqualTo: canvas.widthAnchor, multiplier: 0.8),
            cellView.heightAnchor.constraint(lessThanOrEqualTo: canvas.heightAnchor, multiplier: 0.8),

            // 캔버스는 남은 화면 전체. 칸 밖으로 나간 획도 자르지 않고 기록한다.
            canvas.topAnchor.constraint(equalTo: top.bottomAnchor, constant: 8),
            canvas.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            canvas.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            canvas.bottomAnchor.constraint(equalTo: view.bottomAnchor),

            // 확정 획 색 레이어는 캔버스와 정확히 같은 자리. 이미지도 `canvas.bounds`로 렌더링해 1:1로 맞춘다.
            confirmedOverlay.topAnchor.constraint(equalTo: canvas.topAnchor),
            confirmedOverlay.leadingAnchor.constraint(equalTo: canvas.leadingAnchor),
            confirmedOverlay.trailingAnchor.constraint(equalTo: canvas.trailingAnchor),
            confirmedOverlay.bottomAnchor.constraint(equalTo: canvas.bottomAnchor),
        ])
        applyScale()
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
            thumbsReady = true
            refresh()
            requestRedraw()
        }
    }

    /// 홈 카드의 진행 막대용. 홈이 다시 그려지기(viewWillAppear) 전에 갱신해야 해서 viewDidDisappear가 아니라 여기서 한다.
    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        let written = session.writtenSamples.count
        FontLibrary.shared.update(fontId) { $0.written = written }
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
        session.beginStroke(cellRect: cellRect, toolWidth: toolWidth)
        setEditingEnabled(false)
    }

    func canvasViewDidEndUsingTool(_: PKCanvasView) {
        session.endStroke()
        // 색은 `confirmedOverlay`에만 그리므로(아래 프로퍼티 주석 참고) 확정 전에 불러도 안전하다.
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
            let result = session.contextForCommittedStroke(pk, cellRect: cellRect, toolWidth: toolWidth)
            let committed = session.commit(context: result.context) { id, order in
                StrokeConverter.convert(pk, context: result.context, strokeId: id, order: order)
            }
            // 펜 다운 시점의 도구 색을 쓴다(`result.inkRole`). 지금 시점의 `toolRole`은 확정이 늦게 오는
            // 동안(관측 ~100ms) 다른 획 때문에 이미 바뀌었을 수 있어, 그걸 쓰면 화면 색이 저장 값과 어긋난다.
            drawn.append((committed.stroke.strokeId, result.inkRole))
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
            subLabel.text = "글자를 모두 작성했어요"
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
        // 색이 바뀌지 않으면 showRoles가 오버레이를 다시 그리지 않으므로, 지운 획이 화면에 남지 않게 직접 갱신한다.
        refreshConfirmedOverlay()
    }

    /// 현재 표본의 저장된 획을 다시 그린다. 저장 대기 작업을 먼저 처리하므로 방금 쓴 획도 포함된다.
    /// 원본 디코딩은 저장 큐에서 끝내고 메인 스레드에는 완성된 drawing만 넘긴다.
    private func redrawCurrentSample() {
        let sample = session.currentSample
        drawn = []
        canvas.drawing = PKDrawing()
        confirmedOverlay.image = nil
        showRoles()
        // 아직 쓴 획이 없는 표본은 저장소를 읽을 필요가 없다.
        guard !session.currentStrokeIds.isEmpty else { return setInputEnabled(true) }
        setInputEnabled(false)
        let cell = cellRect
        saveQueue.loadSample(sample.sampleId, transform: { saved in
            saved.compactMap { s -> (String, PKStroke)? in
                // monoline은 필압에 반응하지 않는다. 실제로 그릴 때 쓰는 도구(.pen)와 맞춘다.
                let ink = PKInk(.pen, color: Self.roleColors[s.stroke.role] ?? .label)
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
                setSaveNote("저장을 기다리는 중…", problem: true)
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
        let samples = session.samples
        let writtenIds = Set(session.writtenSamples.map(\.sampleId))
        let written = Set(samples.indices.filter { writtenIds.contains(samples[$0].sampleId) })
        strip.show(chars: samples.map(\.character), written: written, index: session.sampleIndex, animate: isViewLoaded && view.window != nil)
        titleLabel.text = FontLibrary.shared.entry(fontId)?.name ?? "작성"
        updateSub()
        scheduleThumbs()
        cellView.ghost = RoleGuide.hasGhost(sample) ? sample.character : nil
        notice.text = session.rolesFitBar ? nil : "이전 방식으로 쓴 획이라 막대로 고칠 수 없어요. 고치려면 글자 다시 쓰기를 눌러 주세요."
        showRoles()
    }

    private func renameFont() {
        guard let current = FontLibrary.shared.entry(fontId)?.name else { return }
        Theme.presentRename(on: self, current: current, maxLength: FontLibrary.maxName) { [weak self] name in
            guard let self else { return }
            FontLibrary.shared.rename(fontId, to: name)
            titleLabel.text = name
        }
    }

    /// 부제: 지금 글자 위치와 저장 상태.
    private func updateSub() {
        subLabel.text = "\(session.sampleIndex + 1) / \(session.samples.count)자 · \(saveNote)"
        subLabel.textColor = saveProblem ? .systemRed : Theme.sub
    }

    private func setSaveNote(_ note: String, problem: Bool) {
        saveNote = note
        saveProblem = problem
        updateSub()
    }

    /// 칸 크기를 한 단계 바꾼다. 칸이 바뀌면 저장된 획을 새 칸에 맞춰 다시 그린다(그동안 입력은 막힌다).
    private func stepScale(_ delta: Int) {
        let next = min(Self.cellScales.count - 1, max(0, scaleIndex + delta))
        guard next != scaleIndex else { return }
        scaleIndex = next
        UserDefaults.standard.set(next, forKey: Self.scaleKey)
        applyScale()
        view.layoutIfNeeded()
        // 새 칸 굵기로 다음 획이 그려지도록 도구를 다시 정하고, 저장된 획을 새 칸에 맞춰 다시 그린다.
        toolRole = nil
        requestRedraw()
    }

    private func applyScale() {
        cellWidth.constant = GuideCellView.side * Self.cellScales[scaleIndex]
        scaleLabel.text = "\(Int(16 * Self.cellScales[scaleIndex]))mm"
    }

    /// 획이 더해지거나 지워졌다. 이전 안내를 지우고 다시 칠한다.
    private func strokesChanged() {
        notice.text = nil
        showRoles()
        // 이 시점(반복문이 다 끝난 뒤)엔 `drawn`이 `canvas.drawing.strokes`를 정확히 따라잡은 상태라 안전하다.
        // 이 확정으로 큐가 다 비었으면(마지막 획이었으면) 편집 버튼도 바로 다시 켠다 — 타이머(최대 0.3초
        // 지연)까지 기다리지 않는다.
        applyInputState()
    }

    /// 획 확정·되돌리기·경계 변경이 몰려도 저장소를 한 번만 읽도록 잠깐 모은다.
    private func scheduleThumbs() {
        guard !thumbsScheduled, thumbsReady else { return }
        thumbsScheduled = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) { [weak self] in
            self?.thumbsScheduled = false
            self?.refreshThumbs()
        }
    }

    /// 보이는 범위(지금 칸 ±6)의 쓴 칸 썸네일을 저장소에서 읽어 원고지 줄에 넣는다. 지금 칸은 늘 다시 읽고
    /// 나머지는 없을 때(또는 역할 색이던 것)만 읽는다. 저장을 기다리는 획이 있어 읽지 못하면 빈 칸으로 두고 다시 시도한다.
    private func refreshThumbs() {
        let samples = session.samples
        let index = session.sampleIndex
        let writtenIds = Set(session.writtenSamples.map(\.sampleId))
        let currentId = session.currentSample.sampleId
        for i in (index - Self.thumbRange) ... (index + Self.thumbRange) {
            guard samples.indices.contains(i) else { continue }
            let id = samples[i].sampleId
            let current = id == currentId
            guard writtenIds.contains(id) else {
                // 진행 중인 읽기가 있어도 옛 그림이 캐시에 다시 들어가지 않게 무효화한다.
                thumbVersion[id, default: 0] += 1
                thumbLoading.remove(id)
                if thumbs.object(forKey: id as NSString) != nil {
                    thumbs.removeObject(forKey: id as NSString)
                    strip.setThumb(i, nil)
                }
                continue
            }
            let stale = thumbs.object(forKey: id as NSString) == nil || (id == thumbColored && !current)
            if current || (stale && !thumbLoading.contains(id)) { loadThumb(i, id, current: current) }
        }
    }

    private func loadThumb(_ index: Int, _ id: String, current: Bool) {
        let version = (thumbVersion[id] ?? 0) + 1
        thumbVersion[id] = version
        thumbLoading.insert(id)
        let rect = CGRect(x: 0, y: 0, width: Self.thumbPx, height: Self.thumbPx)
        saveQueue.loadSample(id, transform: { saved in
            // 원본 PencilKit 획은 저장 당시 임시 색을 지니므로 지금 역할(또는 잉크색)로 다시 칠한다.
            let strokes = saved.compactMap { s -> PKStroke? in
                let color = current ? (Self.roleColors[s.stroke.role] ?? Theme.ink) : Theme.ink
                let ink = PKInk(.pen, color: color)
                guard var stroke = StrokeRestorer.restore(s, into: rect, ink: ink) else { return nil }
                stroke.ink = ink
                return stroke
            }
            // 칸 사각형만 그리므로 칸 밖으로 나간 획은 잘린다.
            return PKDrawing(strokes: strokes).image(from: rect, scale: 1)
        }, completion: { [weak self] result in
            guard let self else { return }
            if thumbVersion[id] == version { thumbLoading.remove(id) }
            switch result {
            case let .success(image):
                guard thumbVersion[id] == version else { return }
                thumbs.setObject(image, forKey: id as NSString)
                if current { thumbColored = id } else if thumbColored == id { thumbColored = nil }
                strip.setThumb(index, image)
                thumbFailures = 0
                // 읽는 동안 지금 칸이 바뀌었으면 색이 어긋난 썸네일이므로 다시 읽는다.
                if current != (id == session.currentSample.sampleId) { scheduleThumbs() }
            case .failure:
                thumbFailures += 1
                guard thumbFailures <= 5 else { return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in self?.refreshThumbs() }
            }
        })
    }

    /// 확정 획 오버레이와 경계 막대를 세션의 현재 역할로 칠하고, 다음 획의 잉크를 임시 역할 색으로 맞춘다.
    /// 색은 `confirmedOverlay`에만 그리고 `canvas.drawing`은 안 건드린다(위 프로퍼티 주석 참고) — 그래서 펜이
    /// 닿아 있어도 안전하며, 예전처럼 `isStrokeActive`/`isSettled`로 미룰 필요가 없다.
    private func showRoles() {
        scheduleThumbs()
        let roles = session.currentRoles
        let roleOf = Dictionary(uniqueKeysWithValues: zip(session.currentStrokeIds, roles))
        var changed = false
        for i in drawn.indices {
            guard let role = roleOf[drawn[i].id], role != drawn[i].inkRole else { continue }
            drawn[i].inkRole = role
            changed = true
        }
        // 역할이 실제로 바뀐 게 있을 때만 다시 그린다 — 이 함수는 펜 다운/뗄 때마다 자주 불리는데, 매번
        // 이미지를 새로 렌더링하면(변화가 없어도) 메인 스레드 작업이 쌓여 다른 처리(확정 등)가 밀린다.
        if changed { refreshConfirmedOverlay() }
        if toolRole != session.provisionalRole {
            toolRole = session.provisionalRole
            // monoline은 필압에 반응하지 않아 pen을 쓴다(필압 테스트 화면 피드백용, Android pressurePen과 대응).
            canvas.tool = PKInkingTool(.pen, color: Self.roleColors[session.provisionalRole] ?? .label, width: toolWidth)
        }
        boundaryBar.show(roles: roles, hasFinal: session.currentSample.layout.hasFinal, uncertain: session.needsCheck)
        emptyHint.isHidden = !roles.isEmpty
    }

    /// `drawn`에 기록된 지금 역할 색으로 확정 획을 다시 그려 `confirmedOverlay`에 얹는다. `canvas.drawing`은
    /// 읽기만 하고 절대 바꾸지 않으므로 펜이 닿아 있는 동안 불러도 안전하다.
    private func refreshConfirmedOverlay() {
        guard !drawn.isEmpty else { confirmedOverlay.image = nil; return }
        var strokes = canvas.drawing.strokes
        // PencilKit이 아직 다 반영하지 못했으면(드묾) 이번엔 건너뛴다. `drawn`이 늘 때마다 다시 불리므로
        // 다음 기회에 맞는 상태로 다시 그려진다 — 잘못된 스냅샷으로 화면을 갱신하는 것보다 한 프레임 늦는
        // 게 낫다.
        guard drawn.count <= strokes.count else { return }
        for i in drawn.indices {
            guard let color = drawn[i].inkRole.flatMap({ Self.roleColors[$0] }) else { continue }
            strokes[i].ink = PKInk(strokes[i].ink.inkType, color: color)
        }
        let drawing = PKDrawing(strokes: Array(strokes.prefix(drawn.count)))
        confirmedOverlay.image = drawing.image(from: canvas.bounds, scale: canvas.traitCollection.displayScale)
    }

    private func show(_ status: SaveQueue.Status) {
        var text = "자동 저장됨"
        if status.pending > 0 { text = "저장 중 (\(status.pending))" }
        if status.backlogged { text = "저장이 밀려 잠시 쓸 수 없어요" }
        if let error = status.lastError { text = "저장 실패: \(error)" }
        setSaveNote(text, problem: status.lastError != nil || status.backlogged)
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
    /// 캔버스 상호작용과 편집 버튼은 서로 다른 조건으로 켠다 — 함수 전체를 하나의 `guard session.isSettled`로
    /// 막으면(예전 코드), 펜을 뗀 직후엔 거의 항상 아직 확정 전이라 이 함수가 사실상 아무것도 못 하고 매번
    /// 그냥 끝나 버려, 한 번 꺼진 편집 버튼이 다시는 안 켜졌다(재현·로그로 확인). 이 함수는 `strokesChanged()`
    /// (반복문이 끝난 뒤)와 정착 타이머에서만 다시 불리므로, 여기서는 "지금 상태에서 켤 수 있는 것"만 켠다.
    /// 되돌리기·다시 쓰기·다음 글자는 모두 정착 상태를 요구하므로(`CaptureSessionError.strokeInProgress`),
    /// 편집 버튼은 미리 켜 봐야 눌리지 않는다.
    private func applyInputState() {
        let requested = inputRequested && !saveBacklogged
        // 펜이 지금 닿아 있으면 절대 끄지 않는다(쓰던 획이 끊긴다). `touchIsDown`은 델리게이트보다 먼저 안다.
        if !session.isStrokeActive, !touchIsDown {
            canvas.isUserInteractionEnabled = requested
        }
        // 되돌리기·다시 쓰기·다음 글자는 확정 대기 획이 하나도 없어야 한다(`CaptureSessionError.strokeInProgress`).
        // `session.isSettled`만으로는 부족하다 — 펜이 막 닿아 `drawingGestureRecognizer`는 이미 `.began`인데
        // `canvasViewDidBeginUsingTool`(그래서 `session.beginStroke`)이 아직 안 불린 짧은 틈에는 세션이 이
        // 획을 아직 모른다. `touchIsDown`도 같이 봐서 그 틈에 버튼이 잠깐 열리지 않게 한다(코드 리뷰 지적).
        setEditingEnabled(requested && session.isSettled && !touchIsDown)
    }

    /// 펜이 닿아 있거나 복원 중이면 편집 버튼·경계 막대와 함께 만들기도 막는다(펜 접촉 중 생성 유예).
    private func setEditingEnabled(_ enabled: Bool) {
        editButtons.forEach { Theme.setEnabled($0, enabled) }
        boundaryBar.isEnabled = enabled
        Theme.setEnabled(generateButton, enabled && !isGenerating)
    }

    // MARK: 생성

    /// 대기 중인 획을 모두 저장한 뒤 그 리비전으로 폰트를 만들어 미리보기로 넘어간다.
    /// 생성 동안 입력을 막는다. 생성 중 획이 커밋되면 결과가 버려지고(`Superseded`),
    /// 완료 시점에 획을 쓰는 중이면 화면 전환이 획을 끊기 때문이다. 생성은 수십 ms 수준이다.
    private func generate() {
        isGenerating = true
        setInputEnabled(false)
        let interval = Self.signposter.beginInterval("generate")
        saveQueue.generate(family: fontFamily) { [weak self] result in
            Self.signposter.endInterval("generate", interval)
            guard let self else { return }
            isGenerating = false
            setInputEnabled(true)
            switch result {
            case let .success(font):
                // 만든 폰트를 홈 카드에서 그 글씨체로 보여 주려고 보관한다.
                FontLibrary.shared.saveTTF(fontId, data: font.data, glyphs: font.report.mapped.count)
                navigationController?.pushViewController(
                    PreviewViewController(font: font, family: fontFamily, fontId: fontId), animated: true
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
