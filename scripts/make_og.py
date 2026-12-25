#!/usr/bin/env python3
"""og:image 생성기 — 레포에 이미 있는 게임 그림만으로 1200x630 PNG 를 만든다(Python 표준 라이브러리만).

쓰는 그림: `assets/lotus-path-ios-menu.webp`(실제 게임 화면 · sips 로 PNG 로 바꿔 읽는다)와
`assets/icon.png`(게임 아이콘). 생성 AI·외부 이미지는 쓰지 않는다.

그림은 `assets/og-pongdang.png` 로 한 번 만들어 커밋하고, build_site.py 가 이것을 `public/assets/` 에
넣고 모든 페이지의 og:image·twitter:image 로 가리킨다. 다시 만들려면:

    python3 scripts/make_og.py

게임 화면은 세로(900x1601)라 그대로는 1200x630 에 안 맞는다. 연못과 흰 카드가 함께 보이는
가운데 띠를 잘라 오른쪽에 세운 카드로 놓고, 왼쪽에 연못 그라데이션 배경과 아이콘 배지를 둔다.
"""
import struct
import subprocess
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHOT = ROOT / "assets/lotus-path-ios-menu.webp"
ICON = ROOT / "assets/icon.png"
OUT = ROOT / "assets/og-pongdang.png"

W, H = 1200, 630

# pongdang.css 의 연못 색(그대로 옮겨 둔 값 — CSS 색을 바꾸면 여기도 고친다).
SHALLOW = (0x7D, 0xC3, 0xAC)
DEEP = (0x24, 0x65, 0x5F)
REFLECTION = (0xD5, 0xEB, 0xD1)
PAPER = (0xFF, 0xF2, 0xD6)

# 게임 화면에서 잘라 쓸 세로 띠(픽셀) — 연못(초록)과 흰 카드가 함께 보이는 구간.
CROP_TOP, CROP_BOTTOM = 250, 1010          # 900x760 짜리 띠
CARD_X, CARD_Y, CARD_W, CARD_H = 690, 55, 430, 520   # 오른쪽 카드 자리
CARD_RADIUS = 26
ICON_BADGE = 128


def _read_png_rgb(path):
    """8비트 트루컬러 · 비인터레이스 PNG → (width, height, bytearray RGB)."""
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("PNG 가 아님: %s" % path)
    i, idat, ihdr = 8, b"", None
    while i + 8 <= len(data):
        length = struct.unpack(">I", data[i:i + 4])[0]
        kind = data[i + 4:i + 8]
        chunk = data[i + 8:i + 8 + length]
        i += 12 + length
        if kind == b"IHDR":
            ihdr = chunk
        elif kind == b"IDAT":
            idat += chunk
        elif kind == b"IEND":
            break
    if ihdr is None:
        raise ValueError("IHDR 없음: %s" % path)
    w, h, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", ihdr)
    if depth != 8 or color != 2 or interlace != 0:
        raise ValueError("8비트 트루컬러 · 비인터레이스만 읽는다: %s (depth=%s color=%s interlace=%s)"
                         % (path, depth, color, interlace))
    raw = zlib.decompress(idat)
    stride, bpp = w * 3, 3
    out = bytearray(w * h * 3)
    prev = None
    pos = 0
    for y in range(h):
        f = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + stride])
        pos += stride
        if f in (1, 2, 3, 4):
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                b = prev[x] if prev is not None else 0
                c = prev[x - bpp] if (prev is not None and x >= bpp) else 0
                if f == 1:
                    line[x] = (line[x] + a) & 255
                elif f == 2:
                    line[x] = (line[x] + b) & 255
                elif f == 3:
                    line[x] = (line[x] + ((a + b) >> 1)) & 255
                else:
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    line[x] = (line[x] + pred) & 255
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return w, h, out


def _webp_to_rgb(path):
    """webp 를 sips 로 임시 PNG 로 바꿔 읽는다(샌드박스에 PIL 이 없어 시스템 도구를 쓴다)."""
    tmp = Path(path).with_suffix(".ogtmp.png")
    try:
        r = subprocess.run(["sips", "-s", "format", "png", str(path), "--out", str(tmp)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise ValueError("sips 변환 실패: %s" % (r.stderr.strip() or r.stdout.strip()))
        return _read_png_rgb(tmp)
    finally:
        tmp.unlink(missing_ok=True)


def _lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def _write_png_rgb(path, w, h, pixels):
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += pixels[y * stride:(y + 1) * stride]

    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))

    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def _blend(canvas, x, y, color, alpha):
    if not (0 <= x < W and 0 <= y < H) or alpha <= 0:
        return
    o = (y * W + x) * 3
    for k in range(3):
        canvas[o + k] = int(round(canvas[o + k] * (1 - alpha) + color[k] * alpha))


def _disc(canvas, cx, cy, radius, color):
    for y in range(max(0, cy - radius - 2), min(H, cy + radius + 3)):
        for x in range(max(0, cx - radius - 2), min(W, cx + radius + 3)):
            d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            if d <= radius - 1:
                _blend(canvas, x, y, color, 1.0)
            elif d <= radius + 1:
                _blend(canvas, x, y, color, max(0.0, radius + 1 - d) / 2)


def _rounded_mask(w, h, radius):
    """모서리가 둥근 사각형의 알파(0~1) 마스크."""
    m = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            dx = min(x, w - 1 - x)
            dy = min(y, h - 1 - y)
            if dx >= radius or dy >= radius:
                m[y * w + x] = 255
                continue
            cx, cy = radius - dx, radius - dy
            d = (cx * cx + cy * cy) ** 0.5
            m[y * w + x] = 255 if d <= radius - 1 else (0 if d >= radius + 1 else int((radius + 1 - d) * 127.5))
    return m


def _sample_bilinear(src, sw, sh, u, v):
    x0, y0 = int(u), int(v)
    fx, fy = u - x0, v - y0
    x1, y1 = min(x0 + 1, sw - 1), min(y0 + 1, sh - 1)
    x0, y0 = max(0, min(x0, sw - 1)), max(0, min(y0, sh - 1))
    out = []
    for k in range(3):
        c00 = src[(y0 * sw + x0) * 3 + k]
        c10 = src[(y0 * sw + x1) * 3 + k]
        c01 = src[(y1 * sw + x0) * 3 + k]
        c11 = src[(y1 * sw + x1) * 3 + k]
        top = c00 + (c10 - c00) * fx
        bot = c01 + (c11 - c01) * fx
        out.append(int(round(top + (bot - top) * fy)))
    return out


def _draw_card(canvas, shot, sw, sh, box, radius):
    """게임 화면 띠를 box 안에 꽉 채워(비율 유지 · 가운데) 둥근 모서리로 그린다."""
    bx, by, bw, bh = box
    mask = _rounded_mask(bw, bh, radius)
    crop_w = sw
    crop_h = CROP_BOTTOM - CROP_TOP
    # box 비율에 맞춰 띠에서 가운데를 잘라 낸다.
    target_ratio = bw / bh
    if crop_w / crop_h > target_ratio:
        cw = int(crop_h * target_ratio)
        cx0 = (crop_w - cw) // 2
        sx0, sy0, sw2, sh2 = cx0, CROP_TOP, cw, crop_h
    else:
        ch = int(crop_w / target_ratio)
        cy0 = CROP_TOP + (crop_h - ch) // 2
        sx0, sy0, sw2, sh2 = 0, cy0, crop_w, ch
    for j in range(bh):
        for i in range(bw):
            a = mask[j * bw + i]
            if not a:
                continue
            u = sx0 + (i + 0.5) / bw * sw2
            v = sy0 + (j + 0.5) / bh * sh2
            _blend(canvas, bx + i, by + j, _sample_bilinear(shot, sw, sh, u, v), a / 255)


def _draw_icon_badge(canvas, icon, iw, ih, cx, cy, size):
    _disc(canvas, cx, cy, size // 2 + 10, PAPER)
    for j in range(size):
        sy = min(ih - 1, j * ih // size)
        for i in range(size):
            sx = min(iw - 1, i * iw // size)
            o = (sy * iw + sx) * 3
            _blend(canvas, cx - size // 2 + i, cy - size // 2 + j, (icon[o], icon[o + 1], icon[o + 2]), 1.0)


def build(shot_path=SHOT, icon_path=ICON, out_path=OUT):
    sw, sh, shot = _webp_to_rgb(shot_path)
    iw, ih, icon = _read_png_rgb(icon_path)
    canvas = bytearray(W * H * 3)
    for y in range(H):
        base = _lerp(SHALLOW, DEEP, y / (H - 1))
        o = y * W * 3
        canvas[o:o + W * 3] = bytes(base) * W
    _disc(canvas, int(W * 0.16), int(H * 0.20), int(W * 0.30), REFLECTION)
    _disc(canvas, -40, H + 30, 240, (0xE9, 0xF6, 0xEF))

    _draw_card(canvas, shot, sw, sh, (CARD_X, CARD_Y, CARD_W, CARD_H), CARD_RADIUS)
    _draw_icon_badge(canvas, icon, iw, ih, CARD_X - ICON_BADGE, H // 2, ICON_BADGE)

    _write_png_rgb(out_path, W, H, canvas)
    return out_path


if __name__ == "__main__":
    out = build()
    sys.stdout.write("og:image %s (%dx%d)\n" % (out.relative_to(ROOT), W, H))
