"""분할 모델 조각을 사람이 라벨할 표본(M)을 만든다. pq_labeler.py가 읽는 형식(v1_items와 같음).

S 표본(규칙이 깔끔하다고 하지 않은 AI 초성 256개)과 같은 음절·같은 슬롯에 모델이 낸 조각을 입힌다. 빼기 조각 라벨(S)과
같은 음절을 비교할 수 있다. 모델 조각이 비어도 빼지 않는다(표본을 고르는 데 모델 결과를 쓰면 치우친다).
화면에는 폰트 이름·모델 판단이 없다.

실행: python ml/handwriting/pq_pool_m.py [모델 폴더=ml/runs/piece_quality/seg/model2]
      python ml/handwriting/pq_labeler.py m      → labeler_m.html (내려받는 파일 labels_m.json)
"""
import json
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_seg_eval as ev  # noqa: E402
import pq_seg_train as st  # noqa: E402
import slot_split as ss  # noqa: E402

V1 = st.ROOT / "ml/runs/piece_quality/v1"
ROLE = {"L": 0, "V": 1, "T": 2}


def main() -> None:
    mdir = Path(sys.argv[1]) if len(sys.argv) > 1 else st.SEG / "model2"
    model = st.UNet().to(st.DEV)
    model.load_state_dict(torch.load(mdir / "best.pt", map_location=st.DEV))
    model.eval()
    meta = json.loads((V1 / "s_items.json").read_text(encoding="utf-8"))["items"]
    z = np.load(V1 / "s_items.npz")
    items, syl, pieces, skipped = [], [], [], []
    for i, m in enumerate(meta):
        img, ch = z["syllables"][i], m["char"]
        reg = ss.noto_regions([ch])
        masks = ss.role_masks(*reg[ch], img) if ch in reg else None
        if masks is None:
            skipped.append(m["id"])
            continue
        rg = np.zeros((3, 128, 128), np.float32)
        for k, mk in enumerate(masks):
            rg[k] = mk
        ink = torch.from_numpy((img < 128).astype(np.float32))[None, None]
        pred = ev.run(model, ink, torch.from_numpy(rg)[None])[0, ROLE[m["role"]]].numpy()
        items.append({"id": "m-" + m["id"][2:], "set": "m", "font": m["font"], "char": ch, "role": m["role"],
                      "slot": m["slot"], "auto_clean": False, "s_id": m["id"], "model_px": int(pred.sum())})
        syl.append(img)
        pieces.append(pred)
    np.savez_compressed(V1 / "m_items.npz", syllables=np.stack(syl), pieces=np.stack(pieces))
    (V1 / "m_items.json").write_text(json.dumps({"items": items, "skipped": skipped, "pool": len(meta)},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    empty = sum(1 for it in items if it["model_px"] == 0)
    print(f"표본 {len(items)}개(구역을 못 구해 뺀 {len(skipped)}개), 모델 조각이 빈 것 {empty}개 → {V1 / 'm_items.json'}")


if __name__ == "__main__":
    main()
