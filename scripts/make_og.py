#!/usr/bin/env python3
"""og:image 생성기 — 레포의 실제 플레이 장면과 아이콘으로 1200x630 PNG 를 만든다.

Python 표준 라이브러리로 합성하고 macOS AppKit 으로 영문 이름을 그린다.
쓰는 그림: `assets/og-play-scene.png`(UI 글자 없는 실제 게임 화면 750x470)와
`assets/icon.png`(게임 아이콘). 생성 AI·외부 이미지는 쓰지 않는다.

그림은 `assets/og-pongdang.png` 로 한 번 만들어 커밋하고, build_site.py 가 이것을 `public/assets/` 에
넣고 모든 페이지의 og:image·twitter:image 로 가리킨다. 다시 만들려면:

    python3 scripts/make_og.py

실제 플레이 화면은 세로(750x1334)라 그대로는 1200x630 에 안 맞는다. UI 글자가 없는
가운데 띠를 잘라 오른쪽 카드에 비율을 유지해 놓고, 왼쪽에 원 안의 아이콘과 영문 이름만 둔다.
글자·아이콘·장면의 바깥 여백은 60px 이상이다.
"""
import struct
import subprocess
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHOT = ROOT / "assets/og-play-scene.png"
ICON = ROOT / "assets/icon.png"
OUT = ROOT / "assets/og-pongdang.png"

W, H = 1200, 630

# pongdang.css 의 잎·먹물 색으로 제목 대비를 확보한다.
SHALLOW = (0x40, 0x8C, 0x60)
DEEP = (0x14, 0x3E, 0x3A)
PAPER = (0xFF, 0xF2, 0xD6)

CROP_TOP, CROP_BOTTOM = 0, 470
CARD_X, CARD_Y, CARD_W, CARD_H = 590, 149, 530, 332
CARD_RADIUS = 24
ICON_BADGE = 120

RENDER_TITLE = r"""
ObjC.import("AppKit");

function run(argv) {
  const rect = (x, y, w, h) => $.NSMakeRect(x, y, w, h);
  const color = (value) => $.NSColor.colorWithCalibratedRedGreenBlueAlpha(
    ((value >> 16) & 255) / 255,
    ((value >> 8) & 255) / 255,
    (value & 255) / 255,
    1
  );
  const drawTitle = (text, y) => {
    let size = 74;
    let attributes;
    let metrics;
    do {
      let font = $.NSFont.fontWithNameSize("AvenirNext-DemiBold", size);
      if (!font) font = $.NSFont.boldSystemFontOfSize(size);
      attributes = $.NSMutableDictionary.dictionary;
      attributes.setObjectForKey(font, $.NSFontAttributeName);
      attributes.setObjectForKey(color(0xFFF2D6), $.NSForegroundColorAttributeName);
      metrics = $(text).sizeWithAttributes(attributes);
      if (metrics.width <= 450) break;
      size -= 1;
    } while (size > 40);
    $(text).drawAtPointWithAttributes($.NSMakePoint(60, y), attributes);
  };

  const base = $.NSImage.alloc.initWithContentsOfFile(argv[0]);
  if (!base) throw new Error("합성한 공유 그림을 읽지 못했습니다.");
  const canvas = $.NSImage.alloc.initWithSize($.NSMakeSize(1200, 630));
  canvas.lockFocusFlipped(true);
  base.drawInRect(rect(0, 0, 1200, 630));
  drawTitle("Pongdang", 286);
  drawTitle("Lotus Path", 371);
  color(0xFFE298).setFill;
  $.NSBezierPath.bezierPathWithRoundedRectXRadiusYRadius(rect(60, 486, 96, 10), 5, 5).fill;
  canvas.unlockFocus;

  const bitmap = $.NSBitmapImageRep.imageRepWithData(canvas.TIFFRepresentation);
  const png = bitmap.representationUsingTypeProperties(
    $.NSBitmapImageFileTypePNG,
    $.NSDictionary.dictionary
  );
  if (!png.writeToFileAtomically(argv[0], true)) throw new Error("공유 그림을 저장하지 못했습니다.");
  return "OK";
}
"""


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
    _disc(canvas, cx, cy, size // 2 + 30, PAPER)
    for j in range(size):
        sy = min(ih - 1, j * ih // size)
        for i in range(size):
            sx = min(iw - 1, i * iw // size)
            o = (sy * iw + sx) * 3
            _blend(canvas, cx - size // 2 + i, cy - size // 2 + j, (icon[o], icon[o + 1], icon[o + 2]), 1.0)


def build(shot_path=SHOT, icon_path=ICON, out_path=OUT):
    sw, sh, shot = _read_png_rgb(shot_path)
    iw, ih, icon = _read_png_rgb(icon_path)
    canvas = bytearray(W * H * 3)
    for y in range(H):
        base = _lerp(SHALLOW, DEEP, y / (H - 1))
        o = y * W * 3
        canvas[o:o + W * 3] = bytes(base) * W

    _draw_card(canvas, shot, sw, sh, (CARD_X, CARD_Y, CARD_W, CARD_H), CARD_RADIUS)
    _draw_icon_badge(canvas, icon, iw, ih, 150, 150, ICON_BADGE)
    _write_png_rgb(out_path, W, H, canvas)

    subprocess.run(
        ["osascript", "-l", "JavaScript", "-e", RENDER_TITLE, str(out_path)],
        check=True,
    )
    data = Path(out_path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", data[16:24]) != (W, H):
        raise ValueError("생성 결과가 1200x630 PNG 가 아닙니다: %s" % out_path)
    return out_path


if __name__ == "__main__":
    out = build()
    sys.stdout.write("og:image %s (%dx%d)\n" % (out.relative_to(ROOT), W, H))
