#!/bin/zsh
# 2단계 학습을 RunPod Pod에서 돌린다. rsync는 Homebrew rsync 3(brew install rsync)을 쓴다(macOS 기본 openrsync는 옵션이 모자란다).
# Pod은 MCP(create-pod)로 만들고, 여기에는 직접 SSH 주소를 넘긴다.
#
#   ml/stage2/pod.sh up     <ip> <port>   코드·데이터(·받아 둔 체크포인트)를 올리고, 의존성을 깔고, 학습을 시작한다
#   ml/stage2/pod.sh status <ip> <port>   진행(로그 끝, 검증 SSIM, GPU)을 본다
#   ml/stage2/pod.sh pull   <ip> <port>   로그와 체크포인트를 ml/runs/pod_stage2/로 받아 온다
#
# - ip·port는 Pod의 직접 SSH(22/tcp 공개 포트)다. ssh.runpod.io 중계는 명령 실행·파일 전송을 못 한다(2026-09-27 확인).
# - Pod 쪽 경로는 /workspace/font(영구 볼륨). 이 볼륨은 소유자 변경을 막아 rsync는 -a 대신 -rt로 보낸다. 이 Mac과 같은 상대 경로라 스크립트를 그대로 쓴다.
# - 템플릿의 시스템 Python이 pip 설치를 막아(PEP 668) 일회용 컨테이너라 --break-system-packages로 깐다.
# - Pod이 죽으면 새 Pod에 `up`을 다시 하면 된다. pull로 받아 둔 last.pth를 함께 올려 거기서 이어 간다.
set -euo pipefail

ROOT=${0:A:h:h:h}
KEY=~/.ssh/id_ed25519_runpod
LOCAL=$ROOT/ml/runs/pod_stage2
REMOTE=/workspace/font
cmd=$1 ip=$2 port=$3
SSH=(ssh -i $KEY -p $port -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ServerAliveInterval=30 root@$ip)
# 연결이 조용히 끊기면 rsync가 몇 시간씩 멈춰 있어(2026-09-27), keepalive로 끊김을 알아채고 --timeout으로 멈춘 전송을 끝낸다
RSYNC=(/opt/homebrew/bin/rsync -rtz --timeout=120 -e "ssh -i $KEY -p $port -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ServerAliveInterval=30 -o ServerAliveCountMax=4")

case $cmd in
up)
  # GPU부터 본다. nvidia-smi는 보여도 CUDA 초기화(cuInit)가 실패하는 불량 호스트가 있어(2026-09-27, cuInit=999), 데이터를 올리기 전에 거른다
  if ! $SSH "python -c 'import torch; assert torch.cuda.is_available(); torch.zeros(1).cuda()' 2>&1 | tail -2; exit \${PIPESTATUS[0]}"; then
    echo "GPU 불량 호스트: CUDA를 쓸 수 없다. 이 Pod를 지우고 다른 호스트를 받는다" >&2; exit 3
  fi
  $SSH 'command -v rsync >/dev/null || (apt-get update -qq && apt-get install -y -qq rsync >/dev/null)'
  $SSH "mkdir -p $REMOTE/ml/runs/stage0 $REMOTE/ml/runs/stage2"
  cd $ROOT
  # 코드: 공개 코드(폰트·그림 제외)와 이 단계 스크립트
  $RSYNC -R --exclude '__pycache__' --exclude '*.ttf' --exclude '*.png' --exclude '*.jpg' \
    ml/vendor/dmfont ml/stage2/train_night.py root@$ip:$REMOTE/
  # 데이터: 0단계 hdf5 76개(2.8GB, 전송 중 압축)와 분할
  $RSYNC -R --info=stats1 ml/runs/stage0/hdf5 ml/runs/stage0/kor_split_75.json root@$ip:$REMOTE/
  # 받아 둔 체크포인트가 있으면 올린다(새 Pod에서 이어 가기)
  if [[ -d $LOCAL/checkpoints ]]; then
    $RSYNC $LOCAL/checkpoints root@$ip:$REMOTE/ml/runs/stage2/
  fi
  # 올린 데이터가 이 Mac과 같은지 파일마다 해시로 확인한다
  (cd ml/runs/stage0/hdf5 && md5 -r *.hdf5 | awk '{print $1}' | sort) > /tmp/claude-hdf5.local
  $SSH "cd $REMOTE/ml/runs/stage0/hdf5 && md5sum *.hdf5 | awk '{print \$1}' | sort" > /tmp/claude-hdf5.remote
  if ! cmp -s /tmp/claude-hdf5.local /tmp/claude-hdf5.remote; then
    echo "데이터 해시가 다르다. 전송을 다시 한다" >&2; exit 1
  fi
  echo "데이터 확인: hdf5 $(wc -l < /tmp/claude-hdf5.remote)개 해시 일치"
  $SSH "pip install -q --break-system-packages h5py sconf tensorboardX fire tqdm > $REMOTE/pip.log 2>&1 && python -c 'import torch,h5py,sconf; assert torch.cuda.is_available(); print(\"의존성 확인:\", torch.__version__, torch.cuda.get_device_name())'"
  # 학습 시작: SSH가 끊겨도 돌도록 세션에서 떼어 낸다
  # 실행 여부는 pid 파일로 본다(pgrep -f는 이 SSH 명령 줄 자체도 잡는다)
  $SSH "cd $REMOTE/ml/runs/stage2 && if [ -f train.pid ] && kill -0 \$(cat train.pid) 2>/dev/null; then echo '이미 학습 중'; \
    else setsid nohup env EVERY=${EVERY:-1000} python ../../stage2/train_night.py none >> train.log 2>&1 < /dev/null & echo \$! > train.pid; sleep 90; tail -3 train.log; fi"
  ;;
status)
  $SSH "cd $REMOTE/ml/runs/stage2 && (kill -0 \$(cat train.pid) 2>/dev/null && echo 학습 중 || echo '학습 멈춤'); \
    grep -h -E 'Valid.*_EMA' logs/*.log | tail -3; grep -h -E '  Step +[0-9]+:' logs/*.log | tail -1 | cut -c1-120; \
    nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader; df -h /workspace | tail -1"
  ;;
pull)
  mkdir -p $LOCAL
  # 학습이 1000회마다 last.pth를 지우고 다시 써서, 받는 도중 원본이 바뀌지 않게 하드 링크로 떠 둔 사본을 받는다
  $SSH "cd $REMOTE/ml/runs/stage2 && rm -rf pull_snap && cp -al checkpoints pull_snap"
  # 전송이 끊겨도 받아 둔 체크포인트를 반쪽 파일로 덮지 않게 조각은 --partial-dir에 둔다(2026-09-27 반쪽 last.pth로 덮인 적 있음)
  $RSYNC --info=stats1 --partial-dir=.rsync-partial root@$ip:$REMOTE/ml/runs/stage2/{logs,train.log} $LOCAL/
  # 이 Mac과 Pod(EU-SE-1) 사이 연결이 100MB대에서 자주 끊겨(2026-09-28) 받던 조각에서 이어 받기를 되풀이한다
  for try in {1..20}; do
    $RSYNC --info=stats1 --partial-dir=.rsync-partial root@$ip:$REMOTE/ml/runs/stage2/pull_snap/ $LOCAL/checkpoints/ && break
    echo "전송 끊김($try/20), 이어 받는다" >&2; sleep 10
  done
  # 저장 중인 파일을 받았을 수 있어(공개 코드는 last.pth를 지우고 다시 쓴다) 읽히는지 확인한다
  for f in $LOCAL/checkpoints/*/last.pth(N); do
    uv run --no-project -p 3.11 --with torch --with sconf python -c "import sys,torch; c=torch.load(sys.argv[1],map_location='cpu',weights_only=False); print('확인:', sys.argv[1], 'step', c['epoch'])" $f \
      || { echo "읽을 수 없다(저장 중이었을 수 있다). pull을 다시 한다: $f" >&2; exit 1; }
  done
  ;;
*)
  echo "usage: pod.sh up|status|pull <ip> <port>" >&2; exit 2
  ;;
esac
