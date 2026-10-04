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
    /// 고치는 중에는 이 글자를 다시 쓰면 함께 바뀌는 글자 수를 알려 준다(AI는 다시 돌리지 않는다).
    private let fixInfo = Theme.label("", size: 14, color: Theme.ink)
    private var moveButtons: [UIButton] = []
    /// 생성과 광고를 맞물리는 게이트와, 이미 보상을 받아 광고 없이 다시 만들 수 있는지(생성 실패 뒤 다시 만들기).
    private var aiGate: GenerationGate<Result<GeneratedFont, Error>>?
    private var rewardCredit = false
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
    private lazy var generateButton = Theme.primaryButton("AI로 만들기") { [weak self] in
        guard let self else { return }
        if project.isFixing { finishFix(force: false) } else { confirmGenerateAi() }
    }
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
        let back = Theme.squareButton("‹") { [weak self] in self?.goBack() }
        let titleBox = UIStackView(arrangedSubviews: [titleLabel, subLabel])
        titleBox.axis = .vertical
        titleBox.spacing = 2
        let undoButton = edit(Theme.outlineButton("되돌리기") { [weak self] in self?.undo() })
        let rewriteButton = edit(Theme.outlineButton("글자 지우기") { [weak self] in self?.rewrite() })
        // 제목을 누르면 이름을 바꾼다.
        titleBox.addGestureRecognizer(TapGesture { [weak self] in if self?.project.isFixing == false { self?.renameFont() } })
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
        moveButtons = [previous, next]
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
        fixInfo.numberOfLines = 0
        fixInfo.isHidden = true
        let top = UIStackView(arrangedSubviews: [fixInfo, notice, infoRow, barWrap, stripRow, guideText])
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
            // 버튼이 모두 위쪽 줄에 있으므로 칸은 가운데가 아니라 글자 줄 바로 아래에 붙인다(큰 화면에서 손이 덜 오가게).
            cellView.topAnchor.constraint(equalTo: canvas.topAnchor, constant: 16),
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
        // 광고를 미리 불러 둔다. 생성을 누른 뒤 불러오면 기다려야 해서 광고와 생성을 나란히 하는 의미가 없어진다.
        AppDelegate.ads.preload()
    }

    /// 뒤로 가기. 다시 쓰는 중이면 나갈 방법을 묻는다: 계속 쓰기 / 나중에 이어서(목록이 남는다) / 다시 쓰기 취소(폰트는 그대로).
    private func goBack() {
        guard project.isFixing else { return leave() }
        let sheet = UIAlertController(title: "다시 쓰기", message: "나중에 이어서 쓸 수 있어요. 그만두면 지금까지 쓴 글자는 남고, 폰트는 이전 그대로예요.", preferredStyle: .alert)
        sheet.addAction(UIAlertAction(title: "계속 쓰기", style: .cancel))
        sheet.addAction(UIAlertAction(title: "나중에 이어서", style: .default) { [weak self] _ in self?.leave() })
        sheet.addAction(UIAlertAction(title: "다시 쓰기 취소", style: .destructive) { [weak self] _ in self?.cancelFix() })
        present(sheet, animated: true)
    }

    private func leave() { navigationController?.popViewController(animated: true) }

    /// 다시 쓰기를 그만둔다. 이미 만든 폰트가 있으면 완성 상태로, 없으면 작성 상태로 돌아간다.
    private func cancelFix() {
        project.cancelFix(built: FontLibrary.shared.entry(fontId)?.isDone == true)
        leave()
    }

    /// 앱이 종료되기 전에 하던 일을 이어 한다. 생성 중이었으면 다시 생성하고(광고를 끝까지 봤으면 광고 없이), 고치기 조합 중이었으면
    /// 조합을 다시 한다. 한 번만 하려고 시작 전에 저장된 단계를 되돌려 놓는다.
    private func resumeInterruptedWork() {
        // 앱을 다시 켠 뒤 한 번만 이어 한다: 화면만 다시 만들어질 때는 저장된 단계가 같아도 생성·조합을 또 돌리지 않는다.
        guard let saved = project.takeResumable() else { return }
        if saved.stage == .writing && saved.adEarned { rewardCredit = true }
        guard !isGenerating else { return }
        switch saved.stage {
        case .generating:
            // 광고가 준비되지 않아 시작하지 못해도 다음에 또 자동으로 시작하지 않도록 먼저 되돌려 둔다.
            rewardCredit = saved.adEarned
            project.setProgress(Progress(stage: .writing, adEarned: saved.adEarned))
            startAiWithAd()
        case .finishing:
            if project.isFixing { rebuildAfterFix() }
        default: break
        }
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
            resumeInterruptedWork()
        }
    }

    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        // 다시 쓰는 중에는 스와이프 뒤로 가기를 막는다: 나가기 선택(계속·나중에·취소)을 거치는 ‹ 버튼으로만 나간다.
        navigationController?.interactivePopGestureRecognizer?.isEnabled = !project.isFixing
    }

    /// 홈 카드의 진행 막대용. 홈이 다시 그려지기(viewWillAppear) 전에 갱신해야 해서 viewDidDisappear가 아니라 여기서 한다.
    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        navigationController?.interactivePopGestureRecognizer?.isEnabled = true
        if isMovingFromParent { aiGate?.onDestroy() }
        // 고치는 중에는 세지 않는다. 다시 쓰던 글자는 화면을 떠나도 남긴다: 목록은 저장소에 있어서 홈 카드로 다시 들어오면 이어 쓴다.
        if !project.isFixing {
            let written = session.writtenSamples.count
            FontLibrary.shared.update(fontId) { $0.written = written }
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
        applyMode()
        updateSub()
        // 고치는 중에는 이 글자를 다시 쓰면 함께 바뀌는 글자 수를 알려 준다.
        if project.isFixing {
            let count = affectedGlyphs(codepoint: sample.syllable)?.count
            fixInfo.text = "‘\(sample.character)’을 다시 쓰면 함께 바뀌는 글자" + (count.map { " \($0)자" } ?? "") + " · AI는 다시 돌리지 않고 조합만 해요"
            fixInfo.isHidden = false
        } else {
            fixInfo.isHidden = true
        }
        scheduleThumbs()
        cellView.ghost = RoleGuide.hasGhost(sample) ? sample.character : nil
        notice.text = session.rolesFitBar ? nil : "이전 방식으로 쓴 획이라 막대로 고칠 수 없어요. 고치려면 글자 다시 쓰기를 눌러 주세요."
        showRoles()
    }

    /// 고치는 동안은 AI 버튼을 「고치기 완료」로 바꾼다. 글자 하나만 쓰면 표본 이동도 막고, 「써 주세요」처럼 여러 글자면 둔다.
    private func applyMode() {
        let fixing = project.isFixing
        generateButton.setTitle(fixing ? "고치기 완료" : "AI로 만들기", for: .normal)
        titleLabel.text = fixing ? "다시 쓰기" : fontFamily
        let moves = !fixing || session.samples.count > 1
        moveButtons.forEach { $0.isHidden = !moves }
        // 다시 쓰는 중에는 스와이프 뒤로 가기를 막는다(복원으로 화면이 뜬 뒤에 모드가 바뀌는 경우도 맞춘다).
        navigationController?.interactivePopGestureRecognizer?.isEnabled = !fixing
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
        // 고치는 중에는 어느 글씨체를 고치는지 보여 준다(저장 문제가 있을 때는 그것이 먼저).
        let note = saveProblem || !project.isFixing ? saveNote : fontFamily
        subLabel.text = "\(session.sampleIndex + 1) / \(session.samples.count)자 · \(note)"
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

    /// 확인 창의 단계 카드(시안 1d): 번호 원 + 제목 + 설명.
    private func stepCard(_ number: Int, _ title: String, _ sub: String) -> UIView {
        let circle = Theme.label("\(number)", size: 14, color: .white, bold: true)
        circle.textAlignment = .center
        circle.backgroundColor = Theme.ink
        circle.layer.cornerRadius = 14
        circle.layer.masksToBounds = true
        circle.widthAnchor.constraint(equalToConstant: 28).isActive = true
        circle.heightAnchor.constraint(equalToConstant: 28).isActive = true
        let circleRow = UIStackView(arrangedSubviews: [circle, UIView()])
        let t = Theme.label(title, size: 17, bold: true)
        t.numberOfLines = 0
        let d = Theme.label(sub, size: 14, color: Theme.sub)
        d.numberOfLines = 0
        let stack = UIStackView(arrangedSubviews: [circleRow, t, d])
        stack.axis = .vertical
        stack.spacing = 8
        stack.isLayoutMarginsRelativeArrangement = true
        stack.layoutMargins = UIEdgeInsets(top: 18, left: 18, bottom: 18, right: 18)
        let card = UIView()
        card.backgroundColor = Theme.bg
        card.layer.cornerRadius = 16
        card.layer.borderWidth = 1
        card.layer.borderColor = Theme.line.cgColor
        stack.translatesAutoresizingMaskIntoConstraints = false
        card.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: card.topAnchor), stack.bottomAnchor.constraint(equalTo: card.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: card.leadingAnchor), stack.trailingAnchor.constraint(equalTo: card.trailingAnchor),
        ])
        return card
    }

    /// AI 만들기 확인(시안 1d). 쓴 글자가 없으면 만들 수 없으니 먼저 알린다.
    private func confirmGenerateAi() {
        let written = session.writtenSamples.count
        guard written > 0 else {
            Theme.presentTopDialog(on: self, message: "먼저 글자를 써 주세요. 쓴 글자를 바탕으로 나머지를 만들어요.")
            return
        }
        let cards = UIStackView(arrangedSubviews: [
            stepCard(1, "AI가 생성하기", "iPad 안에서 글자를 만들어요"),
            stepCard(2, "생성하는 동안 광고 보기", "광고가 끝나도 남은 진행 상황을 보여 드려요"),
        ])
        cards.distribution = .fillEqually
        cards.spacing = 12
        Theme.presentTopDialog(
            on: self, title: "AI로 나머지 글자 만들기", message: "쓰신 \(written)자를 바탕으로 나머지 글자를 만들어요. 1분쯤 걸려요.",
            extra: cards, negative: "나중에", positive: "광고 보고 만들기"
        ) { [weak self] in self?.startAiWithAd() }
    }

    /// 광고가 준비됐을 때만 AI 생성을 시작하고 곧바로 광고를 보여 준다. 준비가 안 됐으면 생성은 시작하지 않고 알린다.
    /// 앞서 보상을 받았다면(생성 실패 뒤 다시 만들기) 광고 없이 바로 만든다.
    private func startAiWithAd() {
        // 모델이 없는 빌드(scripts/bundle_ios_models.sh를 안 돌린 빌드)는 광고를 끝까지 본 뒤에야 실패하지 않게 먼저 알린다.
        guard DmFontGenerator.modelsAvailable else {
            Theme.presentTopDialog(on: self, message: "이 빌드에는 AI 모델이 들어 있지 않아 만들 수 없어요.")
            return
        }
        let ads = AppDelegate.ads
        if !rewardCredit, !ads.isReady {
            let loading = ads.isLoading
            ads.preload()
            Theme.presentTopDialog(
                on: self,
                message: loading ? "광고를 준비하고 있어요. 잠시 뒤에 다시 눌러 주세요." : "광고를 불러오지 못해 지금은 AI로 만들 수 없어요. 인터넷 연결을 확인하고 다시 눌러 주세요."
            )
            return
        }
        generate()
    }

    static let aiSteps = ["쓰신 글자 읽기", "글자 모양 만들기", "조각 맞추기", "검수할 글자 고르기"]

    /// AI 생성: 대기 중인 획을 모두 저장한 뒤 기기 안 AI(Core ML)로 나머지 글자를 만들고, 검수·미리보기로 넘어간다.
    /// 생성 동안 입력을 막고 진행 화면을 덮는다. 생성 중 획이 커밋되면 결과가 버려진다(`Superseded`).
    /// 보상을 아직 못 받았으면 생성과 나란히 보상형 광고를 보여 준다. 결과는 보상을 받은 뒤에만 쓰고(`GenerationGate`), 보상 없이 닫으면 생성을 멈춘다.
    private func generate() {
        // 앞서 보상을 받았다면(생성 실패 뒤 다시 만들기) 광고 없이 바로 만든다.
        let showAd = !rewardCredit
        isGenerating = true
        setInputEnabled(false)
        // 앱이 종료돼도 이어서 만들 수 있게 적어 둔다. 광고를 이미 끝까지 봤으면 이어서 만들 때 광고를 다시 보지 않는다.
        project.setProgress(Progress(stage: .generating, adEarned: !showAd))
        let screen = GeneratingViewController(
            title: fontFamily, heading: "AI가 글자를 만들고 있어요", steps: Self.aiSteps,
            note: "화면을 켜 둔 채 조금만 기다려 주세요. 다른 앱으로 나가면 멈출 수 있어요."
        )
        // 취소 정리는 생성이 끝난 뒤(완료 콜백) 한 번만 한다: 도는 중이면 그 콜백이, 이미 끝났으면 게이트가 바로 부른다.
        // 보상 없이 닫혔을 때의 안내. 진행 화면이 완전히 내려간 뒤에 띄워야 그 위에서 같이 사라지지 않는다.
        var earned = false
        var closeNotice: (() -> Void)?
        func stopGenerating() {
            aiGate = nil
            setInputEnabled(true)
            project.setProgress(Progress(stage: .writing, adEarned: rewardCredit))
            screen.dismiss(animated: true) {
                closeNotice?()
                closeNotice = nil
            }
        }
        let gate = GenerationGate<Result<GeneratedFont, Error>>(
            deliver: { [weak self] result in self?.onAiResult(result, screen: screen) },
            cancel: { [weak self] in if self?.isGenerating == false { stopGenerating() } }
        )
        aiGate = gate
        let interval = Self.signposter.beginInterval("generateAi")
        // 진행은 생성 스레드에서 오므로 메인으로 넘긴다. 단계가 이미 바뀐 뒤 늦게 온 값은 무시한다.
        // 취소는 다음 진행 보고 때 예외로 알려 모델이 멈추게 한다.
        // 분할 단계는 글자마다 진행을 보고하므로(약 만 번) 퍼센트가 바뀔 때만 메인으로 넘긴다.
        func progress(_ stage: Int) -> (Int, Int) -> Void {
            var lastPercent = -1
            return { done, total in
                let percent = total > 0 ? done * 100 / total : 0
                guard percent != lastPercent else { return }
                lastPercent = percent
                DispatchQueue.main.async { if screen.stage == stage { screen.setProgress(done, total) } }
            }
        }
        // 원고지에는 처음 만든 글자만 채운다(칸 수만큼). 세는 것은 생성 스레드 하나만 한다.
        var shown = 0
        let dm = DmFontGenerator()
        dm.onProgress = progress(1)
        dm.checkCancelled = { try gate.throwIfCancelled() }
        dm.onGlyph = { gray in
            guard shown < GeneratingViewController.cellCount else { return }
            shown += 1
            DispatchQueue.main.async { screen.addGlyph(gray) }
        }
        let seg = SegModel()
        seg.onProgress = progress(2)
        seg.checkCancelled = { try gate.throwIfCancelled() }
        // 모델 호출 직전이 실제 단계 경계다.
        saveQueue.generateComposedSeg(
            family: fontFamily,
            render: InkBitmaps.render,
            request: { input in
                try gate.throwIfCancelled()
                DispatchQueue.main.async { screen.setStage(1) }
                return try dm.generate(input: input)
            },
            segment: { response, codepoints in
                try gate.throwIfCancelled()
                DispatchQueue.main.async { screen.setStage(2) }
                return try seg.run(response: response, codepoints: codepoints)
            }
        ) { [weak self, project] result in
            Self.signposter.endInterval("generateAi", interval)
            // 화면이 먼저 닫혀도 단계가 「생성 중」으로 남지 않게 한다(결과는 쓰지 못하니 다시 만들어야 한다. 보상은 이미 받았으면 유지).
            guard let self else { return project.setProgress(Progress(stage: .writing, adEarned: earned)) }
            isGenerating = false
            if gate.isCancelled { stopGenerating() } else { gate.onResult(result) }
        }
        guard showAd else { return present(screen, animated: true) { gate.onEarned() } }
        // 광고는 진행 화면 위에 떠야 한다(이미 모달이 떠 있는 화면 아래에서 부르면 보여 주지 못한다).
        present(screen, animated: true) { [weak self] in
            AppDelegate.ads.show(
                from: screen,
                // 보상은 광고가 닫히기 전에 온다. 이때 결과를 넘기면 아직 떠 있는 광고 화면을 내려 버리므로 닫힌 뒤(`onClosed`)에 넘긴다.
                onEarned: {
                    earned = true
                    self?.rewardCredit = true
                    self?.project.setProgress(Progress(stage: .generating, adEarned: true))
                    screen.setNote("광고는 끝났어요. 화면을 켜 둔 채 조금만 기다려 주세요.")
                },
                onClosed: { failed in
                    if earned { return gate.onEarned() }
                    // 안내는 취소 정리(진행 화면 내리기)가 끝난 뒤에 보인다. 정리가 생성이 끝날 때까지 미뤄질 수 있어 먼저 걸어 둔다.
                    if !earned {
                        closeNotice = { [weak self] in
                            guard let self else { return }
                            if failed {
                                Theme.presentTopDialog(on: self, message: "광고를 보여 주지 못해 만들지 못했어요. 잠시 뒤에 다시 눌러 주세요.")
                            } else {
                                notice.text = "광고를 끝까지 봐야 AI로 만들 수 있어요."
                            }
                        }
                    }
                    gate.onAdClosed()
                }
            )
        }
    }

    /// 보상을 받은 뒤 도착한(또는 붙들어 둔) 생성 결과를 쓴다.
    private func onAiResult(_ result: Result<GeneratedFont, Error>, screen: GeneratingViewController) {
        aiGate = nil
        setInputEnabled(true)
        switch result {
        case let .success(font):
            rewardCredit = false
            screen.setStage(3)
            if let ai = font.ai { NSLog("AI 폰트 %d자, %.1f초(모델 %.1f초, 조합 %.1f초)", ai.mapped, ai.totalSeconds, ai.modelSeconds, ai.composeSeconds) }
            if !font.askSlots.isEmpty { NSLog("조각을 떼지 못한 슬롯 %d개", font.askSlots.count) }
            // 만든 폰트와 요약을 보관한다(홈 카드가 그 글씨체로 보이고, 열 때 다시 조합하지 않는다).
            let info = FontLibrary.shared.saveBuilt(fontId, font, firstBuild: true)
            // 조각을 새로 맞춘 검수 글자를 보여 준다. 글자를 못 구하면 바로 미리보기로 간다.
            saveQueue.reviewChars { [weak self] chars in
                guard let self else { return }
                let review = (try? chars.get()).flatMap { $0.isEmpty ? nil : $0 }
                project.setProgress(Progress(stage: review != nil ? .review : .done))
                screen.dismiss(animated: true) {
                    let next: UIViewController = review.map { ReviewViewController(font: info, chars: $0, family: self.fontFamily, fontId: self.fontId) }
                        ?? PreviewViewController(font: info, family: self.fontFamily, fontId: self.fontId)
                    self.navigationController?.pushViewController(next, animated: true)
                }
            }
        case let .failure(error):
            // 보상은 받았으니 다시 만들 때 광고를 또 보게 하지 않는다(`rewardCredit` 유지).
            project.setProgress(Progress(stage: .writing, adEarned: rewardCredit))
            screen.dismiss(animated: true) { self.showGenerationError(error) { self.startAiWithAd() } }
        }
    }

    // MARK: 글자 고치기

    private static let maxChangedShown = 8

    /// 글자 고치기 완료: 다시 쓴 글자의 역할을 확인한 뒤 조합만 다시 해(AI 모델은 돌리지 않는다) 미리보기로 돌아간다.
    /// 확인이 필요하면 `nextSample`처럼 색·막대를 보여 주고 머문다. 한 번 더 누르면 넘어간다.
    private func finishFix(force: Bool) {
        do {
            if !force {
                if let review = try session.completeSample() {
                    if let reassign = review.reassign { saveQueue.enqueue(reassign) }
                    showRoles()
                    notice.text = "역할을 확인하고 고치기 완료를 다시 눌러 주세요."
                    return
                }
                // 「써 주세요」처럼 여러 글자를 받을 때 지금 글자를 안 썼으면 건너뛰는 것이다. 하나도 안 썼으면 다시 만들 이유가 없다.
                if session.currentRoles.isEmpty, session.samples.count > 1 {
                    if session.writtenSamples.isEmpty {
                        notice.text = "써 주세요 목록에서 한 글자 이상 써 주세요."
                        return
                    }
                    return confirm("‘\(session.currentSample.character)’은 쓰지 않았어요. 건너뛰고 완료할까요?") { [weak self] in self?.finishFix(force: true) }
                }
                if let empty = session.currentSample.roles.first(where: { !session.currentRoles.contains($0) }) {
                    if session.currentRoles.isEmpty {
                        notice.text = "고칠 글자를 써 주세요."
                        return
                    }
                    return confirm("\(Self.roleNames[empty] ?? "")으로 나눈 획이 없습니다. 이 역할은 그대로 두고 고칠까요?") { [weak self] in self?.finishFix(force: true) }
                }
            }
            // 「이전 글자」로 옮겨 다니며 쓴 글자도 역할을 다시 나눠 저장한 뒤 조합한다(건너뛰기 확인으로 force가 와도 거친다).
            saveQueue.enqueue(try session.completeOthers())
        } catch {
            // 획을 쓰는 중이면 아직 마칠 수 없다.
            return
        }
        rebuildAfterFix()
    }

    private func rebuildAfterFix() {
        // 쓴 글자만 바뀐다(여러 글자를 받았어도 건너뛴 글자는 그대로 비어 있다). 안 썼으면 지금 글자로 본다.
        let fixed = session.writtenSamples.isEmpty ? [session.currentSample] : session.writtenSamples
        // 검수에서 시작했으면 진행 상태에 그때 고른 조각이 남아 있다(touched). 끝나면 검수로 돌아간다.
        let fromReview = project.progress.touched
        // 조합은 다시 해도 같은 결과라, 이 동안 앱이 종료되면 이어서 다시 한다.
        var finishing = project.progress
        finishing.stage = .finishing
        project.setProgress(finishing)
        isGenerating = true
        setInputEnabled(false)
        let screen = GeneratingViewController(
            title: "다시 쓰기", heading: "글자를 다시 맞추고 있어요", steps: ["조각 다시 맞추기"],
            note: "화면을 켜 둔 채 조금만 기다려 주세요. 다른 앱으로 나가면 멈출 수 있어요.", showGlyphs: false
        )
        present(screen, animated: true)
        saveQueue.rebuildComposed(family: fontFamily, render: InkBitmaps.render) { [weak self] result in
            guard let self else { return }
            isGenerating = false
            setInputEnabled(true)
            switch result {
            case let .success(font):
                // 처음 생성에 걸린 시간은 저장해 둔 값을 보여 준다(다시 맞춘 시간이 아니라).
                let info = FontLibrary.shared.saveBuilt(fontId, font, firstBuild: false)
                // 바뀐 글자 중 대표만 미리보기에서 따로 보여 준다(고친 글자 + 슬롯을 함께 쓰는 글자).
                let affected = fixed.flatMap { affectedGlyphs(codepoint: $0.syllable)?.samples ?? [] }.reduce(into: [UInt32]()) { if !$0.contains($1) { $0.append($1) } }.prefix(Self.maxChangedShown)
                let changed = fixed.map(\.character).joined() + affected.compactMap(Unicode.Scalar.init).map { String($0) }.joined()
                project.endFix()
                let toPreview = {
                    self.project.setProgress(Progress(stage: .done))
                    screen.dismiss(animated: true) {
                        guard let nav = self.navigationController else { return }
                        nav.setViewControllers([nav.viewControllers[0], PreviewViewController(font: info, family: self.fontFamily, fontId: self.fontId, changed: changed)], animated: true)
                    }
                }
                guard fromReview else { return toPreview() }
                // 검수에서 시작한 다시 쓰기는 검수 화면으로 돌아가 다시 맞춘 글자를 최종 검수한다. 고른 조각은 다시 썼으니 비운다.
                saveQueue.reviewChars { [weak self] chars in
                    guard let self else { return }
                    guard let review = (try? chars.get()).flatMap({ $0.isEmpty ? nil : $0 }) else { return toPreview() }
                    project.setProgress(Progress(stage: .review, touched: true))
                    screen.dismiss(animated: true) {
                        guard let nav = self.navigationController else { return }
                        nav.setViewControllers([nav.viewControllers[0], ReviewViewController(font: info, chars: review, family: self.fontFamily, fontId: self.fontId)], animated: true)
                    }
                }
            case let .failure(error):
                screen.dismiss(animated: true) { self.showGenerationError(error) { self.rebuildAfterFix() } }
            }
        }
    }

    /// 생성·고치기 실패를 알린다. 다시 시도할 수 있으면 「다시 만들기」(`retry`)를 함께 둔다.
    private func showGenerationError(_ error: Error, retry: @escaping () -> Void) {
        let (message, canRetry) = Self.failureMessage(error)
        Theme.presentDialog(on: self, message: message, cancel: canRetry ? "취소" : nil, confirm: canRetry ? "다시 만들기" : "확인") { if canRetry { retry() } }
    }

    private static func failureMessage(_ error: Error) -> (String, retry: Bool) {
        switch error {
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
            ("폰트를 만들지 못했어요. (\(type(of: error))) 이전 폰트는 그대로예요.", true)
        }
    }

    private func confirm(_ message: String, onConfirm: @escaping () -> Void) {
        Theme.presentDialog(on: self, message: message, cancel: "취소", confirm: "넘어가기", onConfirm: onConfirm)
    }
}
