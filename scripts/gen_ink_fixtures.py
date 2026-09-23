"""Emit synthetic ink contract fixtures (standard library only).

These are hand-shaped strokes in cell coordinates, not real handwriting. They exercise the
contract: 6 layouts with role-tagged strokes, missing pressure, undo and role rewrite.
Cancelled strokes never become commands, so they have no fixture; adapters drop them.

    python3 scripts/gen_ink_fixtures.py
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'fixtures' / 'ink'
SCHEMA_VERSION = 1
PROJECT = 'fixture-project'
VERT = set('ㅏㅐㅑㅒㅓㅔㅕㅖㅣ')
HORIZ = set('ㅗㅛㅜㅠㅡ')
V = 'ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ'
TOOL = {'brush_id': 'mono-pen', 'brush_version': 1, 'nominal_width': 0.04}

# 역할별 획(음절 칸 [0,1]², y 아래). 형태는 대략적이며 배치 영역만 맞춘다.
SHAPES = {
    '가': {'L': [[(.10, .25), (.40, .25), (.35, .70)]],
           'V': [[(.65, .10), (.65, .90)], [(.65, .50), (.85, .50)]]},
    '고': {'L': [[(.25, .15), (.75, .15), (.70, .40)]],
           'V': [[(.50, .45), (.50, .65)], [(.15, .70), (.85, .70)]]},
    '과': {'L': [[(.10, .15), (.45, .15), (.40, .40)]],
           'V': [[(.30, .45), (.30, .62)], [(.10, .65), (.55, .65)], [(.70, .10), (.70, .90)], [(.70, .45), (.88, .45)]]},
    '각': {'L': [[(.10, .12), (.40, .12), (.35, .45)]],
           'V': [[(.65, .05), (.65, .55)], [(.65, .30), (.85, .30)]],
           'T': [[(.25, .65), (.75, .65), (.70, .92)]]},
    '국': {'L': [[(.25, .08), (.75, .08), (.70, .28)]],
           'V': [[(.12, .40), (.88, .40)], [(.50, .40), (.50, .55)]],
           'T': [[(.25, .65), (.75, .65), (.70, .92)]]},
    '곽': {'L': [[(.10, .08), (.40, .08), (.36, .28)]],
           'V': [[(.28, .30), (.28, .42)], [(.10, .45), (.50, .45)], [(.70, .05), (.70, .55)], [(.70, .28), (.88, .28)]],
           'T': [[(.25, .66), (.75, .66), (.70, .92)]]},
    '값': {'L': [[(.10, .12), (.40, .12), (.35, .45)]],
           'V': [[(.65, .05), (.65, .55)], [(.65, .30), (.85, .30)]],
           'T': [[(.10, .65), (.10, .92), (.40, .92), (.40, .65)], [(.10, .78), (.40, .78)],
                 [(.70, .62), (.55, .92)], [(.70, .62), (.88, .92)]]},
}


def layout(ch):
    s = ord(ch) - 0xAC00
    v, t = V[s % 588 // 28], s % 28
    vowel = 'vertical' if v in VERT else 'horizontal' if v in HORIZ else 'mixed'
    return {'vowel': vowel, 'has_final': t != 0}


def samples(points, with_pressure):
    out = []
    for i, (x, y) in enumerate(points):
        s = {'x': x, 'y': y, 't_ms': i * 16.0}
        if with_pressure:
            s['pressure'] = 0.5
        out.append(s)
    return out


def envelope(revision, command):
    return {'schema_version': SCHEMA_VERSION, 'project_id': PROJECT, 'revision': revision,
            'request_id': f'req-{revision:04d}', 'command': command}


def commit(ch, role, order, points, with_pressure=True):
    sample_id = f'sample-{ord(ch):04X}'
    return {'type': 'commit_stroke', 'stroke': {
        'schema_version': SCHEMA_VERSION,
        'stroke_id': f'{sample_id}-{role}-{order}',
        'sample_id': sample_id,
        'role': role,
        'syllable': ord(ch),
        'layout': layout(ch),
        'order': order,
        'coord_space': 'cell',
        'canvas_to_cell': {'a': 1.0, 'b': 0.0, 'c': 0.0, 'd': 1.0, 'tx': 0.0, 'ty': 0.0},
        'time_base': 'stroke_relative_ms',
        'samples': samples(points, with_pressure),
        'tool': TOOL,
        'input_source': 'synthetic',
    }}


def syllable_commands(ch, with_pressure=True):
    cmds, order = [], 0
    for role in 'LVT':
        for pts in SHAPES[ch].get(role, []):
            cmds.append(commit(ch, role, order, pts, with_pressure))
            order += 1
    return cmds


def write(name, commands):
    data = [envelope(i, c) for i, c in enumerate(commands)]
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # 6배치: 가(세로), 고(가로), 과(섞임), 각·국·곽(각 배치 + 받침), 값(겹받침)
    write('layouts_6.json', [c for ch in SHAPES for c in syllable_commands(ch)])
    write('no_pressure.json', syllable_commands('가', with_pressure=False))
    history = syllable_commands('각')
    history.append({'type': 'undo_stroke', 'stroke_id': history[-1]['stroke']['stroke_id']})
    history.append({'type': 'rewrite_role', 'sample_id': 'sample-AC01', 'role': 'V'})
    write('undo_rewrite.json', history)
    print(f'Written {len(list(OUT.glob("*.json")))} fixtures to {OUT.relative_to(OUT.parents[1])}')


if __name__ == '__main__':
    main()
