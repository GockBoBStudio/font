"""M0 실험: DM-Font 내장 자모 분류기(`AuxClf`)가 공개 가중치의 성분 인코더 특징 위에서도 되는지 잰다.

`slot_ocr.AuxClf`의 성분 인코더를 바꿔 끼워 `slot_ocr.py --ocr auxclf`, `slot_recompose.py --ocr auxclf`와 같은 평가를 그대로 돈다.

환경변수(모두 선택)
  AUXCLF_ENC   ours(기본, 우리 체크포인트 비-EMA 생성기 = 기존 기준선) | ours_ema | public(`korean-handwriting.pth`의 generator_ema)
  AUXCLF_HEAD  분류기 머리 가중치 .pt(기본은 우리 체크포인트의 aux_clf). finetune 결과를 넣을 때 쓴다.

사용
  cp -r ml/runs/handwriting/verify_mine ml/runs/handwriting/verify_m0_public   # scores.csv·selection.csv 재사용
  AUXCLF_ENC=public PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' \
    --with scipy --with scikit-image --with freetype-py --with 'transformers<5' --with torch --with torchvision \
    --with fonttools --with sconf --with tqdm --with h5py --with fire --with ruamel.yaml \
    python ml/handwriting/slot_auxclf_public.py ocr target/handwriting/ai36.ttf --name m0_public --labels ml/handwriting/slot_labels_mine.json --ocr auxclf [--select]
  ... python ml/handwriting/slot_auxclf_public.py recompose target/handwriting/ai36.ttf target/handwriting/ai36_composed.ttf --name m0_public --labels ... --ocr auxclf
  ... python ml/handwriting/slot_auxclf_public.py acc target/handwriting/ai36.ttf     # 사용자 36자 자리별 정확도
"""

import os
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import slot_ocr as so  # noqa: E402

PUBLIC = ROOT / "ml/runs/pretrained/korean-handwriting.pth"


def patched_init(self):
    import dmfont_try as dm
    from models import AuxClassifier
    from sconf import Config
    cfg = Config(str(dm.VENDOR / "cfgs/kor.yaml"))
    mode = os.environ.get("AUXCLF_ENC", "ours")
    ours = torch.load(self.CKPT)
    gen = dm.MACore(1, cfg["C"], 1, **cfg.get("g_args", {}), n_comps=dm.kor.N_COMPONENTS, n_comp_types=3, language="kor")
    if mode == "public":
        gen.load_state_dict(torch.load(PUBLIC)["generator_ema"])
    else:
        gen.load_state_dict(ours["generator_ema" if mode == "ours_ema" else "generator"])
    self.encoder = gen.component_encoder.to(dm.DEVICE).eval()
    self.clf = AuxClassifier(gen.mem_shape[0], dm.kor.N_COMPONENTS, **cfg["ac_args"])
    head = os.environ.get("AUXCLF_HEAD")
    self.clf.load_state_dict(torch.load(head) if head else ours["aux_clf"])
    self.clf = self.clf.to(dm.DEVICE).eval()
    self.device = dm.DEVICE
    self.offset = [0, dm.kor.N_CHO, dm.kor.N_CHO + dm.kor.N_JUNG]
    print(f"[M0] encoder={mode} head={head or 'ours aux_clf'}")


so.AuxClf.__init__ = patched_init


def accuracy(ttf: Path) -> None:
    """사용자 36자(쓴 그대로 128×128 렌더)의 자리별 분류 정확도. 종성은 28종(없음 포함) 중 고른다."""
    import slot_split as ss
    refs = "".join(__import__("json").loads((ROOT / "ml/splits/chars.json").read_text())["ref"])
    written = ss.dm.render(ss.subset_ttf(ttf, refs))
    clf = so.AuxClf()
    n = [19, 21, 28]
    hit = [0, 0, 0]
    for ch in refs:
        z = clf.logits(np.asarray(written[ch]))
        parts = ss.decompose(ch)[:3]  # 초·중·종 번호(종 0 = 없음)
        for r in range(3):
            pred = int(np.argmax(z[r, clf.offset[r]:clf.offset[r] + n[r]]))
            hit[r] += pred == parts[r]
    print(f"[M0] 자리별 정확도({len(refs)}자): 초 {hit[0]/len(refs):.0%} 중 {hit[1]/len(refs):.0%} 종 {hit[2]/len(refs):.0%}  ({hit})")


if __name__ == "__main__":
    cmd = sys.argv.pop(1)
    if cmd == "ocr":
        so.main()
    elif cmd == "recompose":
        import slot_recompose as sr
        sr.main()
    elif cmd == "acc":
        accuracy(Path(sys.argv[1]))
