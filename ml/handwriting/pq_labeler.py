"""P1: 사람이 조각을 라벨하는 로컬 HTML 하나를 만든다(서버·설치 없이 브라우저로 연다).

입력은 pq_pool.py 결과(v1·v2 items). 화면에는 (1) 음절 원본 (2) 조각을 빨갛게 강조한 음절 (3) 조각만을 보여 주고
"빨간 부분이 목표 자모로 온전한가"를 묻는다. 폰트 이름·자동판정은 화면에 없다(치우침 방지). 라벨은 브라우저에 자동 저장돼
닫았다 열어도 이어진다. 끝나면 「라벨 내려받기」로 labels.json을 받는다.

라벨: 1 정상 / 2 생성 오류(AI가 목표 자모를 잘못 그림) / 3 분할 오류(떼기가 빠뜨리거나 다른 자모를 섞음)
      / 4 배치·크기 오류(모양은 맞으나 위치·크기가 조합에 못 씀) / 5 판정 불가

실행: python ml/handwriting/pq_labeler.py                → labeler.html (V2+V1, 평가용 라벨)
      python ml/handwriting/pq_labeler.py t              → labeler_t.html (학습용 T, 저장 키·내려받는 파일 이름이 따로다)
"""
import base64
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
V1 = ROOT / "ml/runs/piece_quality/v1"
SCALE = 3  # 128 → 384px. 획이 얇은 폰트도 보이게 키운다.


def png_b64(arr: np.ndarray) -> str:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def render(syl: np.ndarray, piece: np.ndarray) -> dict:
    gray = syl.astype(np.uint8)
    up = lambda a: np.asarray(Image.fromarray(a).resize((128 * SCALE, 128 * SCALE), Image.NEAREST))  # noqa: E731
    plain = up(gray)
    rgb = np.stack([gray] * 3, -1)
    over = rgb.copy()
    # 조각 픽셀은 빨강, 나머지 잉크는 회색으로 눌러 대비를 준다.
    ink = gray < 128
    over[ink] = (150, 150, 150)
    over[piece] = (220, 0, 0)
    over = np.asarray(Image.fromarray(over).resize((128 * SCALE, 128 * SCALE), Image.NEAREST))
    alone = np.where(piece, 0, 255).astype(np.uint8)
    return {"plain": png_b64(plain), "over": png_b64(over), "alone": png_b64(up(alone))}


def build(sets: tuple = ("v2", "v1"), name: str = "labeler", key: str = "pq_labels_v1") -> Path:
    items = []
    for which in sets:  # 평가용은 사용자 손글씨(V2)를 먼저: 양이 적고 도메인이 다르다
        meta_path = V1 / f"{which}_items.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))["items"]
        data = np.load(V1 / f"{which}_items.npz")
        for i, m in enumerate(meta):
            items.append({
                "id": m["id"], "set": which, "char": m["char"],
                # 목표: 슬롯 이름에서 그룹 표기를 뗀 것. 예: "초성 ㅅ(ㅏㅓㅣ 등·받침)" → "초성 ㅅ"
                "target": m["slot"].split("(")[0], "slot": m["slot"],
                **render(data["syllables"][i], data["pieces"][i]),
            })
    html = TEMPLATE.replace("__ITEMS__", json.dumps(items, ensure_ascii=False)).replace("__KEY__", key) \
        .replace("__FILE__", "labels.json" if name == "labeler" else f"labels_{sets[0]}.json")
    out = V1 / f"{name}.html"
    out.write_text(html, encoding="utf-8")
    print(f"라벨러 {len(items)}개 → {out} ({out.stat().st_size / 1e6:.1f}MB)")
    return out


TEMPLATE = r"""<!doctype html><html lang="ko"><meta charset="utf-8"><title>조각 라벨러</title>
<style>
body{font-family:-apple-system,sans-serif;margin:0;background:#f4f4f2;color:#222}
#top{padding:10px 18px;background:#222;color:#fff;display:flex;gap:18px;align-items:center}
#bar{flex:1;height:10px;background:#555;border-radius:5px}#fill{height:10px;background:#5c5;border-radius:5px;width:0}
#q{font-size:22px;padding:14px 18px}#q b{font-size:34px;color:#c00}
#imgs{display:flex;gap:18px;padding:0 18px;align-items:flex-start}
#imgs figure{margin:0;text-align:center;font-size:13px;color:#666}
#imgs img{border:1px solid #bbb;background:#fff;image-rendering:pixelated}
#btns{padding:16px 18px;display:flex;gap:10px;flex-wrap:wrap}
button{font-size:17px;padding:12px 16px;border:1px solid #888;border-radius:8px;background:#fff;cursor:pointer}
button:hover{background:#eef}.hint{color:#666;font-size:13px;padding:0 18px}
#done{display:none;padding:30px 18px;font-size:20px}
</style>
<div id="top"><span id="prog"></span><div id="bar"><div id="fill"></div></div>
<button id="dl">라벨 내려받기</button><button id="back">← 되돌리기 (Backspace)</button></div>
<div id="main"><div id="q"></div>
<div id="imgs"><figure><img id="i1"><br>음절 원본</figure><figure><img id="i2"><br>조각(빨강)</figure><figure><img id="i3"><br>조각만</figure></div>
<div id="btns"></div>
<div class="hint">키보드 1~5 = 라벨, Backspace = 되돌리기. 자동 저장됩니다(브라우저를 닫았다 열어도 이어집니다).<br>
기준: 빨간 부분에 목표 자모의 획이 빠짐없이 있고 다른 자모의 획이 섞이지 않았으면 「정상」. 판단이 안 서면 「판정 불가」.</div></div>
<div id="done">모두 끝났습니다. 위의 「라벨 내려받기」로 labels.json을 저장해 알려 주세요. 수고하셨습니다.</div>
<script>
const ITEMS=__ITEMS__;
const LABELS=[["1","정상"],["2","생성 오류(AI가 목표 자모를 잘못 그림)"],["3","분할 오류(획이 빠지거나 다른 자모가 섞임)"],["4","배치·크기 오류(모양은 맞으나 위치·크기가 안 맞음)"],["5","판정 불가"]];
const KEY="__KEY__";let saved=JSON.parse(localStorage.getItem(KEY)||"{}");let i=0;
const $=id=>document.getElementById(id);
function first(){while(i<ITEMS.length&&saved[ITEMS[i].id]!==undefined)i++}
function show(){first();const done=Object.keys(saved).length;
 $("prog").textContent=done+" / "+ITEMS.length;$("fill").style.width=(100*done/ITEMS.length)+"%";
 if(i>=ITEMS.length){$("main").style.display="none";$("done").style.display="block";return}
 const it=ITEMS[i];$("q").innerHTML="빨간 부분이 <b>"+it.target+"</b>으로 온전한가요? <span style='color:#888;font-size:15px'>(음절 「"+it.char+"」)</span>";
 $("i1").src="data:image/png;base64,"+it.plain;$("i2").src="data:image/png;base64,"+it.over;$("i3").src="data:image/png;base64,"+it.alone}
function put(code){if(i>=ITEMS.length)return;saved[ITEMS[i].id]=code;localStorage.setItem(KEY,JSON.stringify(saved));i++;show()}
function undo(){let j=ITEMS.length-1;while(j>=0&&saved[ITEMS[j].id]===undefined)j--;if(j<0)return;delete saved[ITEMS[j].id];localStorage.setItem(KEY,JSON.stringify(saved));i=j;show()}
LABELS.forEach(([k,t])=>{const b=document.createElement("button");b.textContent=k+" "+t;b.onclick=()=>put(t.split("(")[0]);$("btns").appendChild(b)});
document.addEventListener("keydown",e=>{if(e.key==="Backspace"){e.preventDefault();undo();return}const k=LABELS.find(l=>l[0]===e.key);if(k)put(k[1].split("(")[0])});
$("back").onclick=undo;
$("dl").onclick=()=>{const out=ITEMS.filter(it=>saved[it.id]!==undefined).map(it=>({id:it.id,set:it.set,char:it.char,slot:it.slot,label:saved[it.id]}));
 const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([JSON.stringify(out,null,1)],{type:"application/json"}));a.download="__FILE__";a.click()};
show();
</script></html>
"""

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "t":
        build(("t",), "labeler_t", "pq_labels_t")
    elif len(sys.argv) > 1 and sys.argv[1] == "s":
        build(("s",), "labeler_s", "pq_labels_s")
    elif len(sys.argv) > 1 and sys.argv[1] == "h":
        build(("h",), "labeler_h", "pq_labels_h")
    elif len(sys.argv) > 1 and sys.argv[1] == "g":
        build(("g",), "labeler_g", "pq_labels_g")
    elif len(sys.argv) > 1 and sys.argv[1] == "m":
        build(("m",), "labeler_m", "pq_labels_m")
    else:
        build()
