"""P0 위생 수정: 이미 만든 자료의 라벨 이름을 바로잡는다(이미지는 건드리지 않는다).

- D2(AI 생성 음절)의 `is_clean=1`은 "생성이 목표 글자와 같다"는 뜻이 아니다. 품질 정답처럼 읽히지 않게
  `generated_target=1`로 바꾼다(목표 음절의 자모를 정답 라벨로 쓰되 생성이 맞았는지는 모른다는 뜻).
- 다시 돌려도 결과가 같다(이미 바꿨으면 건너뜀).

실행: python3 ml/handwriting/data_hygiene.py [--aux-dir ml/runs/aux_data]
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def rename_d2(aux_dir: Path) -> int:
    path = aux_dir / "d2_labels.json"
    labels = json.loads(path.read_text(encoding="utf-8"))
    changed = 0
    for lab in labels:
        if "is_clean" in lab:
            lab["generated_target"] = lab.pop("is_clean")
            changed += 1
    if changed:
        path.write_text(json.dumps(labels, ensure_ascii=False), encoding="utf-8")
    return changed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--aux-dir", type=Path, default=ROOT / "ml/runs/aux_data")
    args = ap.parse_args()
    print("d2 라벨 이름 바꿈:", rename_d2(args.aux_dir))


if __name__ == "__main__":
    main()
