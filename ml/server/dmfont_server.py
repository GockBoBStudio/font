"""앱의 AI 생성 요청을 받는 DM-Font 서버(TODO 0단계, ML_PLAN 「앱 먼저」). 검증용이며 이 Mac(MPS)에서 돌린다.

    PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' \
        --with torch --with torchvision --with fonttools --with sconf --with tqdm --with h5py --with fire \
        python ml/server/dmfont_server.py [--port 8765]
    adb reverse tcp:8765 tcp:8765   # 폰의 127.0.0.1:8765 → 이 Mac. adb가 다시 연결되면 다시 해야 한다.

- `POST /generate`: 본문은 쓴 참고 글자 TTF(`font_core::ai_font::written_font`). 참고 글자가 덮는 자모로 만들 수 있는
  KS X 1001 음절을 모두 만들어 돌려준다(36자를 다 쓰면 2,350자). 응답 형식은 `font_core::ai_font::parse_images`:
  `DMF1`, 한 변(u16), 이미지→폰트 변환(f32 4개, `geometry`), 글자 수(u32), 글자마다 코드 포인트(u32)와 128×128 회색조. 요청에 gzip을 받는다고 하면 gzip으로 준다.
- 렌더링과 생성은 `ml/handwriting/dmfont_try.py`와 같은 함수를 쓴다(공개 코드의 학습 데이터 렌더링).
- 손글씨는 디스크에 남기지 않는다. 로그에는 글자 수·시간만 쓴다.
"""

import argparse
import gzip
import io
import json
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "handwriting"))
import dmfont_try as dm  # noqa: E402

MAGIC = b"DMF1"
SIZE = 128
MAX_BODY = 20 * 1024 * 1024
KS = dm.ks_x_1001()


def geometry(ttf: bytes, chars: list[str]) -> tuple[float, float, float, float]:
    """생성 이미지 좌표 → 폰트 단위(y 위)의 변환 `(x0, y0, sx, sy)`: 폰트 x = x0 + 픽셀 x·sx, y = y0 − 픽셀 y·sy.

    `render_center_no_offset`은 잉크 상자를 잘라 `fontmaxsize` 정사각형에 붙이는데, 여백을 잉크 폭이 아니라
    `getsize − getoffset`(가로는 대개 글자 너비에 가깝다)로 계산해 붙인 뒤 128×128로 줄인다. 그래서 가로는 글자마다
    다르게 늘어난다. 참고 글자마다 같은 계산을 되짚어 이미지→폰트 변환을 구하고, 참고 글자 평균을 생성 글자에 쓴다.
    """
    proc = dm.FontProcessor("kor")
    font = ImageFont.truetype(io.BytesIO(ttf), proc.font_size)
    upm = TTFont(io.BytesIO(ttf))["head"].unitsPerEm
    ascent = font.getmetrics()[0]
    canvas = max(max(proc.get_charsize(ch, font)) for ch in chars)
    per = []
    for ch in chars:
        (size_x, size_y), (off_x, off_y) = font.getsize(ch), font.getoffset(ch)
        roi_w, roi_h = size_x - off_x, size_y - off_y
        img = Image.new("L", (roi_w, roi_h), 255)
        ImageDraw.Draw(img).text((-off_x, -off_y), ch, font=font)
        ink = 255 - np.array(img)
        cols, rows = ink.sum(0).nonzero()[0], ink.sum(1).nonzero()[0]
        ink_w, ink_h = cols.max() - cols.min() + 1, rows.max() - rows.min() + 1
        left, top = (canvas - roi_w) // 2, (canvas - roi_h) // 2
        # 이미지 픽셀 u → 붙인 그림 u·(W/128) → 글꼴 픽셀(글자 원점 기준) − 여백 + 잉크 시작 + 오프셋
        wp, hp = ink_w + canvas - roi_w, ink_h + canvas - roi_h
        per.append((wp / SIZE, cols.min() + off_x - left, hp / SIZE, rows.min() + off_y - top))
    ax, bx, ay, by = np.mean(per, axis=0)
    k = upm / proc.font_size
    return float(bx * k), float((ascent - by) * k), float(ax * k), float(ay * k)


def generate(ttf: bytes, gen, lock: threading.Lock) -> tuple[bytes, dict]:
    t0 = time.perf_counter()
    refs = dm.render(ttf)
    if not refs:
        raise ValueError("한글 음절 없음")
    covered = set().union(*(dm.comps(c) for c in refs))
    targets = [c for c in KS if dm.comps(c) <= covered]
    t1 = time.perf_counter()
    with lock:  # 모델은 하나라 요청을 한 번에 하나씩 처리한다.
        out = dm.generate(gen, refs, targets)
    x0, y0, sx, sy = geometry(ttf, sorted(refs))
    t2 = time.perf_counter()
    body = bytearray(MAGIC + struct.pack("<H4fI", SIZE, x0, y0, sx, sy, len(targets)))
    for ch in targets:
        body += struct.pack("<I", ord(ch)) + np.asarray(out[ch], dtype=np.uint8).tobytes()
    t3 = time.perf_counter()
    stats = {
        "refs": len(refs),
        "glyphs": len(targets),
        "render_s": round(t1 - t0, 3),
        "generate_s": round(t2 - t1, 3),
        "pack_s": round(t3 - t2, 3),
        "bytes": len(body),
    }
    return bytes(body), stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()

    t = time.perf_counter()
    gen = dm.load_gen()
    print(f"모델 {dm.CKPT.name} → {dm.DEVICE}, {time.perf_counter() - t:.1f}초", flush=True)
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/health":
                return self.send_error(404)
            self._send(200, json.dumps({"ok": True, "device": dm.DEVICE.type}).encode(), "application/json")

        def do_POST(self):
            if self.path != "/generate":
                return self.send_error(404)
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                return self.send_error(413 if length else 411)
            ttf = self.rfile.read(length)
            try:
                body, stats = generate(ttf, gen, lock)
            except Exception as e:  # noqa: BLE001 — 형식 오류는 요청 문제로 돌려준다
                print(f"실패: {type(e).__name__}", flush=True)
                return self._send(400, json.dumps({"error": type(e).__name__}).encode(), "application/json")
            t = time.perf_counter()
            gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
            if gz:
                body = gzip.compress(body, compresslevel=6)
            stats["gzip_s"] = round(time.perf_counter() - t, 3) if gz else 0
            stats["sent_bytes"] = len(body)
            print(json.dumps(stats), flush=True)
            self._send(200, body, "application/octet-stream", gzip_body=gz, stats=stats)

        def _send(self, code, body, ctype, gzip_body=False, stats=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if gzip_body:
                self.send_header("Content-Encoding", "gzip")
            if stats:
                self.send_header("X-Generation-Stats", json.dumps(stats))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *a):  # 요청 줄만 남긴다(본문·손글씨 없음)
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % a))

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"http://{args.host}:{args.port} 대기", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
