"""Emit golden jamo/coverage data for Rust font_core tests (standard library only).

`build_sample_list.py` is the oracle. Re-running must produce no diff.

    python3 scripts/gen_jamo_fixtures.py
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_sample_list as oracle  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / 'fixtures' / 'jamo' / 'golden.json'
LAYOUT = {'세로': 'vertical', '가로': 'horizontal', '섞임': 'mixed'}


def slot_key(slot):
    if slot[0] == 'L':
        _, l, vertical, has_final = slot
        return f'L:{l}:{"vertical" if vertical else "other"}:{int(has_final)}'
    if slot[0] == 'V':
        _, v, has_final = slot
        return f'V:{v}:{int(has_final)}'
    if len(slot) == 2:
        return f'T:{slot[1]}:shared'
    return f'T:{slot[1]}:{LAYOUT[slot[2]]}'


def main():
    lines = []
    for l in range(19):
        for v in range(21):
            for t in range(28):
                cp = 0xAC00 + (l * 21 + v) * 28 + t
                lines.append(f'{cp:04X}:{l},{v},{t}\n')
    groups = oracle.build()
    data = {
        'source': 'scripts/build_sample_list.py',
        'l_chars': oracle.L,
        'v_chars': oracle.V,
        't_chars': oracle.T,
        'vowel_layout': [LAYOUT[oracle.layout(v)] for v in range(21)],
        'decomposition_sha256': hashlib.sha256(''.join(lines).encode()).hexdigest(),
        'sample_groups': [
            {'id': name[0], 'syllables': ''.join(oracle.glyph(r) for r in rows)} for name, rows in groups
        ],
        'universe_per_layout': sorted(slot_key(s) for s in oracle.universe()),
        'universe_shared': sorted(slot_key(s) for s in oracle.universe(True)),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(f'Written {OUT.relative_to(OUT.parents[2])}: '
          f'{len(data["universe_per_layout"])} / {len(data["universe_shared"])} slots')


if __name__ == '__main__':
    main()
