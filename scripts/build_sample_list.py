"""Generate and verify the planned Hangul sample inventory (standard library only)."""
from collections import Counter
from pathlib import Path

L = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'
V = 'ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ'
T = [''] + list('ㄱㄲ') + ['ㄳ', 'ㄴ', 'ㄵ', 'ㄶ', 'ㄷ', 'ㄹ', 'ㄺ', 'ㄻ', 'ㄼ', 'ㄽ', 'ㄾ', 'ㄿ', 'ㅀ', 'ㅁ', 'ㅂ', 'ㅄ', 'ㅅ', 'ㅆ', 'ㅇ', 'ㅈ', 'ㅊ', 'ㅋ', 'ㅌ', 'ㅍ', 'ㅎ']
ORDER = [L.index(x) for x in 'ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎㄲㄸㅃㅆㅉ']
VERT = [V.index(x) for x in 'ㅏㅑㅓㅕㅣㅐㅔㅒㅖ']
HORIZ = [V.index(x) for x in 'ㅗㅛㅜㅠㅡ']
MIX = [V.index(x) for x in 'ㅘㅙㅚㅝㅞㅟㅢ']
# 초성 재사용 모음 묶음 6개(Rust `jamo::INITIAL_VOWEL_GROUPS`와 같은 순서). 근거: experiments/composition-level/FINDINGS.md
GROUPS = ['ㅏㅐㅑㅒㅓㅔㅕㅖㅣ', 'ㅗㅛ', 'ㅜㅠ', 'ㅡ', 'ㅘㅙㅚㅢ', 'ㅝㅞㅟ']
GROUP_NAMES = ['ㅏㅓㅣ 등', 'ㅗㅛ', 'ㅜㅠ', 'ㅡ', 'ㅘㅙㅚㅢ', 'ㅝㅞㅟ']
ROWS = [(l, v, t) for l in range(19) for v in range(21) for t in range(28)]
KINDS = ['세로', '가로', '섞임']
OUT = Path(__file__).resolve().parents[1] / 'docs' / 'INPUT_SAMPLES.md'


def layout(v):
    return '세로' if v in VERT else '가로' if v in HORIZ else '섞임'


def group_of(v):
    return next(i for i, g in enumerate(GROUPS) if V[v] in g)


def group_layout(g):
    return layout(V.index(GROUPS[g][0]))


def glyph(row):
    l, v, t = row
    return chr(0xAC00 + (l * 21 + v) * 28 + t)


def slots(row, shared_final=False):
    l, v, t = row
    result = {('L', l, group_of(v), bool(t)), ('V', v, bool(t))}
    if t:
        result.add(('T', t) if shared_final else ('T', t, layout(v)))
    return result


def universe(shared_final=False):
    return covered(ROWS, shared_final)


def covered(rows, shared_final=False):
    return set().union(*(slots(r, shared_final) for r in rows))


def lower_bound(need):
    """한 글자는 초성 슬롯 하나와 종성 슬롯 최대 하나를 제공하고, 받침 유무 슬롯은 서로 겹칠 수 없다.
    종성을 배치별로 구분하면 받침 있는 글자의 모음 배치가 종성 배치를 정하므로 배치마다 따로 센다."""
    initials = [s for s in need if s[0] == 'L']
    finals = [s for s in need if s[0] == 'T']
    without_final = sum(not s[3] for s in initials)
    if finals and len(finals[0]) == 2:  # 종성 공유
        return without_final + max(sum(s[3] for s in initials), len(finals))
    total = without_final
    for kind in KINDS:
        need_initial = sum(1 for s in initials if s[3] and group_layout(s[2]) == kind)
        need_final = sum(1 for s in finals if s[2] == kind)
        total += max(need_initial, need_final)
    return total


def common(row):
    """KS X 1001 완성형 2,350자(EUC-KR 2바이트)에 드는 상용 음절인지."""
    return len(glyph(row).encode('euc-kr')) == 2


def greedy_cover(rows, shared_final=False):
    """남은 슬롯을 가장 많이 채우는 음절부터 고른다. 동점이면 `rows` 순서(코드포인트 순)가 앞선 것."""
    provided = {r: slots(r, shared_final) for r in rows}
    left = covered(rows, shared_final)
    picked = []
    while left:
        best = max(rows, key=lambda r: len(provided[r] & left))
        picked.append(best)
        left -= provided[best]
    return picked


def build():
    """초성 묶음 6개 × 받침 유무 12칸(A–L)과, 세로·가로·섞임 배치별로 빠진 종성 보완(M부터, 비어 있으면 생략)."""
    groups = []
    for has_final in (0, 1):
        for k, g in enumerate(GROUPS):
            vowels = [V.index(c) for c in g]
            rows = []
            for i, l in enumerate(ORDER):
                v = vowels[(i + (2 if has_final else 0)) % len(vowels)]
                t = (i + 9 * k) % 27 + 1 if has_final else 0
                rows.append((l, v, t))
            name = f'{chr(65 + len(groups))}. {GROUP_NAMES[k]} 모음 · 받침 {"있음" if has_final else "없음"}'
            groups.append((name, rows))
    base = [row for _, rows in groups for row in rows]
    for kind, vowels in [('세로', VERT), ('가로', HORIZ), ('섞임', MIX)]:
        used = {t for _, v, t in base if t and layout(v) == kind}
        missing = [t for t in range(1, 28) if t not in used]
        if missing:
            rows = [(ORDER[(i + 5) % 19], vowels[i % len(vowels)], t) for i, t in enumerate(missing)]
            groups.append((f'{chr(65 + len(groups))}. {kind} 모음 아래 받침 보완', rows))
    return groups


def main():
    groups = build()
    n_base = 2 * len(GROUPS)
    base = [r for _, rows in groups[:n_base] for r in rows]
    all_rows = [r for _, rows in groups for r in rows]
    n_extra = len(all_rows) - len(base)
    full = set().union(*(slots(r) for r in all_rows))
    base_full = set().union(*(slots(r) for r in base))
    base_shared = set().union(*(slots(r, True) for r in base))
    initial_slots = 19 * n_base
    assert len(base) == initial_slots == 228 and len(all_rows) == 236
    assert len({glyph(r) for r in all_rows}) == len(all_rows)
    assert full == universe() and len(full) == 351
    assert base_shared == universe(True) and len(base_shared) == 297
    assert len(universe() - base_full) == n_extra == 8
    final_counts = Counter((t, layout(v)) for _, v, t in all_rows if t)
    assert len(final_counts) == 81 and min(final_counts.values()) == 1
    assert len([r for r in all_rows if not r[2]]) == 19 * len(GROUPS)
    for row in all_rows:
        s = ord(glyph(row)) - 0xAC00
        assert (s // 588, s % 588 // 28, s % 28) == row
    assert lower_bound(universe()) == len(all_rows) and lower_bound(universe(True)) == len(base)
    commons = [r for r in ROWS if common(r)]
    assert len(commons) == 2350
    full_need, full_reach = universe(), covered(commons)
    full_cover, shared_cover = greedy_cover(commons), greedy_cover(commons, True)
    shared_reach = covered(commons, True)
    full_bound, shared_bound = lower_bound(full_reach), lower_bound(shared_reach)
    unreachable = full_need - full_reach
    shared_unreachable = universe(True) - shared_reach
    # 상용 음절에는 종성 조합과, 드문 초성·모음 조합(ㅃ + ㅘ류·ㅝ류)이 없다. 중성은 모두 나온다.
    assert all(s[0] in 'LT' for s in unreachable) and all(s[0] == 'L' for s in shared_unreachable)
    unreachable_initials = sorted(s for s in unreachable if s[0] == 'L')
    unreachable_finals = [s for s in unreachable if s[0] == 'T']
    assert len(full_cover) >= full_bound and len(shared_cover) >= shared_bound
    last = chr(65 + len(groups) - 1)
    base_last = chr(65 + n_base - 1)
    n_no = 19 * len(GROUPS)
    lines = [f'''# 최소 중복 한글 입력 표본 목록

상태: 2026-09-30(초성 모음 6그룹 반영). [자모 구분·변환 설계](JAMO_PIPELINE.md)의 조건으로 계산한 **규칙 기반 입력 목록**이다. 앱 기본 입력은 참고 36자(AI 생성 + 조각 방식, [ML_PLAN](ML_PLAN.md))로 바뀌었고, 이 목록은 debug 빌드의 비교 경로다. 실제 손글씨 품질 검증 전이며 출시 입력량을 확정한 것이 아니다.

## 사용할 목록

- **현행 설계를 모두 충족: A–{last}, 총 {len(all_rows)}글자.** 초성 {initial_slots}개, 중성 42개, 종성 81개의 위치별 슬롯 {len(full)}개를 확보한다.
- **축소 실험: A–{base_last}, 총 {len(base)}글자.** 초성·중성 조건을 유지하되 종성 27종을 모음 배치와 무관하게 재사용한다는 추가 가정이 필요하다. 서로 다른 배치에서 재사용한 받침의 품질이 검증돼야 이 목록만으로 출시할 수 있다.
- 먼저 A–{base_last}를 받고 나머지({n_extra}글자)를 보완으로 받으면 된다. 현행 설계에서 보완은 선택 사항이 아니다. 재사용이 검증된 받침·배치만 보완 입력에서 제외한다.

**초성 모음 묶음.** 초성의 위치·크기는 뒤따르는 모음에 따라 달라서 같은 묶음의 모음끼리만 초성 조각을 재사용한다. 묶음은 폰트 205종을 잰 결과로 정했다({" | ".join(GROUPS)}, `experiments/composition-level/FINDINGS.md` 「모음 묶음 측정」). 묶음 6개 × 받침 유무 2 × 초성 19 = 228슬롯이다(옛 4그룹은 76슬롯이었다).

사용자의 ‘가, 갸 대신 가, 냐’ 원칙처럼 **같은 초성 형태 그룹 안에서는 초성을 한 번씩 배정하면서 모음을 순환**한다. 받침 있는 글자는 종성도 동시에 확보한다. 의미 있는 단어를 만드는 제약은 넣지 않았다. 낯선 음절도 있으므로 앱에서는 한 글자씩 크게 보여주고 초성·중성·종성을 순서대로 안내한다.

## 최소량의 근거

종성을 배치별로 구분하면 받침 있는 글자의 모음 배치가 종성의 배치를 정한다. 배치마다 받침 있는 초성 슬롯 수와 종성 27종 중 큰 쪽이 필요하다.

| 조건 | 필요한 최소 글자 수 | 이유 |
|---|---:|---|
| 받침 없는 초성 | {n_no} | 초성 19종 × 모음 묶음 6개. 한 글자는 초성 한 개만 제공 |
| 받침 있는 글자, 세로 배치 | 27 | 세로 묶음은 1개(받침 있는 초성 19슬롯)지만 종성이 27종 |
| 받침 있는 글자, 가로 배치 | 57 | 가로 묶음 3개(ㅗㅛ·ㅜㅠ·ㅡ)의 받침 있는 초성 57슬롯이 종성 27종보다 많음 |
| 받침 있는 글자, 섞임 배치 | 38 | 섞임 묶음 2개의 받침 있는 초성 38슬롯이 종성 27종보다 많음 |
| 합계 | **{len(all_rows)}** | 받침 없는 글자와 받침 있는 글자는 같은 표본으로 겸할 수 없음 |

이 하한을 실제 목록이 달성하고 중성 21종 × 받침 유무와 초성 6그룹도 모두 덮으므로, **현재 슬롯 정의와 완성 음절 입력을 전제로 한 글자 수의 최솟값은 {len(all_rows)}**다. 받침 있는 글자에서 받침만 지운 결과를 받침 없는 필체의 직접 표본으로 간주하지 않는다.

종성을 배치별로 구분하지 않는 축소 모델에서는 초성 19종 × 6그룹 × 받침 유무 때문에 적어도 {len(base)}글자가 필요하다. A–{base_last}가 중성 42슬롯과 종성 27종도 덮으므로 그 모델의 최솟값 {len(base)}를 달성한다. {len(full)}개 슬롯을 3으로 나눈 수는 위치 조건을 무시하므로 하한 계산으로 사용할 수 없다.

최적화 대상은 **완성 음절 칸 수**다. 총 획 수·작성 시간·친숙한 단어 비율의 최적해라는 의미는 아니다. 독립 자모만 추가 입력하는 UX로 바꾸면 계산 조건도 달라진다.

## 한눈에 보는 전체 입력 목록
''']
    for name, rows in groups:
        lines += [f'**{name} — {len(rows)}글자**\n', '```text', ' '.join(glyph(r) for r in rows), '```\n']
    lines += [f'''## 글자별 확보 항목

A–{base_last}에서 같은 초성 그룹의 초성 중복은 없다. 초성은 그룹이 다를 때만 다시 받는다. 중성은 가능한 한 분산하되, 필요한 초성 수가 모음 수보다 많아 일부 반복은 불가피하다. 보완 그룹은 빠진 종성·배치 슬롯을 채우며 초성과 중성은 추가 관측 자료로 보관한다.

표의 `—`는 받침 없음이다. 겹받침은 분리한 홑받침 두 개가 아니라 전체 모양을 하나의 종성 표본으로 받는다. 같은 글자 안에서 초성·종성이 같아도 서로 다른 역할이므로 중복 슬롯이 아니다.
''']
    number = 0
    for name, rows in groups:
        lines += [f'### {name}\n', '| 순서 | 입력 | 초성 | 중성 | 종성 | 모음 배치 |', '|---:|:---:|:---:|:---:|:---:|:---:|']
        for row in rows:
            number += 1
            l, v, t = row
            lines.append(f'| {number} | **{glyph(row)}** | {L[l]} | {V[v]} | {T[t] or "—"} | {layout(v)} |')
        lines.append('')
    lines += [f'''## 커버리지 검증 결과

| 항목 | A–{base_last}: {len(base)}글자 | A–{last}: {len(all_rows)}글자 |
|---|---:|---:|''']
    for hf in (False, True):
        for g in range(len(GROUPS)):
            count = len({s for s in base_full if s[0] == 'L' and s[2] == g and s[3] == hf})
            lines.append(f'| 초성 · {GROUP_NAMES[g]} · 받침 {"있음" if hf else "없음"} | {count} / 19 | 19 / 19 |')
    lines += ['''| 중성 · 받침 없음 | 21 / 21 | 21 / 21 |
| 중성 · 받침 있음 | 21 / 21 | 21 / 21 |
| 종성 종류 · 배치 구분 없음 | 27 / 27 | 27 / 27 |''']
    for kind in KINDS:
        count = len({t for _, v, t in base if t and layout(v) == kind})
        lines.append(f'| 종성 · {kind} 배치 | {count} / 27 | 27 / 27 |')
    lines += [f'| 현행 모델 전체 슬롯 | {len(base_full)} / {len(full)} | {len(full)} / {len(full)} |', f'''
전체 {len(all_rows)}글자에서 종성·배치 조합 81개는 모두 한 번 이상 나온다(가로·섞임 배치는 받침 있는 글자가 종성보다 많아 일부 종성이 반복된다). 동일 음절 중복은 0개다. 초성·중성까지 모든 반복을 없애는 것은 역할별 필요 수가 서로 달라 불가능하다. 추가 표본의 반복 자모는 품질 비교·대표 표본 선택에 활용한다.

{len(base)}글자의 역할 입력은 {n_no * 2 + (len(base) - n_no) * 3}회({n_no}×2 + {len(base) - n_no}×3), {len(all_rows)}글자는 {n_no * 2 + (len(all_rows) - n_no) * 3}회({n_no}×2 + {len(all_rows) - n_no}×3)다. 이는 획 수나 버튼 누름 횟수가 아니며, 겹받침·복합모음은 역할 하나에 여러 획을 쓴다.
''']

    def cover_count(cover, bound):
        return f'{len(cover)} ({"최솟값" if len(cover) == bound else "상한"})'

    lines += [f'''## 자주 쓰는 음절로만 덮을 때

자연스러운 문장으로 표본을 받으면 낯선 음절 대신 자주 쓰는 음절만 나온다고 보고, 그 대리 지표로 **KS X 1001 완성형 2,350자**만 후보로 삼아 계산했다. 문장 코퍼스로 계산한 값이 아니며, 2,350자에도 톺·꼲처럼 드물게 쓰는 음절이 들어 있고 실제 문장은 같은 음절을 반복하므로, 문장으로 받을 때 필요한 글자 수는 이보다 많다.

| 항목 | 현행: 종성 × 배치 | 축소: 종성 공유 |
|---|---:|---:|
| 필요한 슬롯 | {len(full_need)} | {len(universe(True))} |
| 상용 음절로 채울 수 있는 슬롯 | {len(full_reach)} | {len(shared_reach)} |
| 탐욕 선택 글자 수 | {cover_count(full_cover, full_bound)} | {cover_count(shared_cover, shared_bound)} |
| 하한 | {full_bound} | {shared_bound} |

탐욕 선택은 남은 슬롯을 가장 많이 채우는 음절부터 고른 결과로, 하한과 같지 않으면 최솟값이 아니라 상한이다. 하한은 채울 수 있는 슬롯에서 구한 값이다. 받침 없는 초성 슬롯 수에, 받침 있는 초성 슬롯 수와 종성 슬롯 수 중 큰 쪽(종성 배치별로 따로)을 더한다.

상용 음절에 한 번도 나오지 않는 슬롯 {len(unreachable)}개(초성 {len(unreachable_initials)}개, 종성·배치 {len(unreachable_finals)}개). 초성은 {", ".join(f"{L[s[1]]}({GROUP_NAMES[s[2]]}·받침 {'있음' if s[3] else '없음'})" for s in unreachable_initials)}이고, 초성 ㅃ은 상용 음절에서 ㅘ류·ㅝ류 앞에 거의 오지 않는다. 6그룹으로 잘게 나누면서 새로 생긴 빈칸이다.

| 모음 배치 | 종성 |
|---|---|''']
    for kind in KINDS:
        finals = [T[t] for t in range(1, 28) if ('T', t, kind) in unreachable]
        lines.append(f'| {kind} | {" ".join(finals) or "—"} |')
    lines += [f'''
이 슬롯은 문장형 입력으로는 얻을 수 없다. 현행 모델에서 낯선 안내 음절로 받으면 전체 하한 {lower_bound(full_need)}글자보다 줄지 않는다(아래 탐욕 선택에 더하면 {len(full_cover) + len(unreachable)}글자 이하). 재사용 규칙([개발 문서](DEVELOPMENT.md)의 「슬롯 경로」)으로 채우면 상용 음절 {full_bound}–{len(full_cover)}글자로 줄일 수 있지만, 그 규칙의 품질이 검증된 뒤에만 가능하다. 종성 공유 모델도 위 초성 {len(shared_unreachable)}개는 상용 음절만으로 채울 수 없다.

현행 모델, 상용 음절 탐욕 선택 {len(full_cover)}글자:

```text
{' '.join(glyph(r) for r in full_cover)}
```

종성 공유 모델, 상용 음절 탐욕 선택 {len(shared_cover)}글자:

```text
{' '.join(glyph(r) for r in shared_cover)}
```

자연스러운 문장과 안내형 낱글자의 작성 시간·역할 분리 성공률 비교는 계산으로 대신할 수 없다. [자모 구분·변환 설계](JAMO_PIPELINE.md) §8의 사용자 비교(5번)에서 측정한다.
''', f'''## 앱 적용 및 검증

1. 각 음절을 별도 칸에 보여준다. 이 목록을 문장처럼 이어 쓰게 하지 않는다.
2. 기본 A–{base_last}부터 입력하고 단계별 미리보기를 제공한다. 보완 그룹의 필요 여부는 해당 종성 재사용 규칙의 검증 상태로 결정한다.
3. 각 획에 표의 역할을 기록하고, 자모 저장 키는 상세 설계의 형태 그룹을 사용한다. 문서의 행 순서를 영구 표본 ID로 삼지 않는다.
4. 작성하지 않은 글자로 재조합 품질을 확인한다. 예: 한글, 손글씨, 안녕하세요, 읽다, 앉다, 삶, 꽃, 밖. 이는 미리보기용이며 별도 작성 요구가 아니다. 실제 미작성 여부는 글자 단위로 확인한다. 자동 평가는 `font_core::evaluate`가 이 단어와 매핑된 모든 음절에서 자모끼리의 겹침을 재 원본 재현(모든 자모가 그 음절의 표본)과 재조합 음절로 나눠 보고한다(기준값은 실제 손글씨로 정한다).
5. {len(base)}글자에서 공유한 받침과 보완 그룹의 직접 표본을 비교해, 모음 배치별 추가 입력을 줄일 수 있는지 평가한다. 실패한 조합은 기본 목록으로 복원한다.

숫자·문장부호·영문은 이 목록에 포함하지 않는다. 별도 문자 지원 계획에 따른 추가 입력량이며, 여기의 {len(base)}/{len(all_rows)}글자는 현대 한글 음절 생성용 표본 수다. 독립 호환 자모 표시도 이 표본의 재사용 품질을 별도로 검증한다.

## 재현

[생성·검증 스크립트](../scripts/build_sample_list.py)는 외부 패키지 없이 목록을 다시 생성한다. 실행 시 이 문서를 덮어쓰므로 목록 변경은 스크립트에서 한다.

```sh
python3 scripts/build_sample_list.py
```

검사 항목: 전체 후보 음절로 정의한 필요 슬롯과의 일치, 초성·중성·종성 커버리지, 종성·배치 누락 0건, 동일 음절 중복 0건, 표본 분해·재조합 일치, 모델별 최솟값 달성, 상용 음절(KS X 1001 2,350자)만으로의 도달·탐욕 커버. 이는 입력 커버리지 검사이며 실제 폰트 품질 검사가 아니다.
''']
    OUT.write_text('\n'.join(lines), encoding='utf-8')
    print(f'Written {OUT.name}: {len(base)} base + {n_extra} additional = {len(all_rows)} syllables; {len(full)}/{len(full)} slots covered.')
    print('Base final layout counts:', dict(Counter(layout(v) for _, v, t in base if t)))


if __name__ == '__main__':
    main()
