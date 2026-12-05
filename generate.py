"""
MyAnimeList auto-updating profile card.

Reads your public MAL anime/manga list and draws a "galaxy" profile banner
(profile.png) with four sections:
    Watching this season | Last completed anime
    Publishing manga     | Last completed manga

Run locally:   python generate.py            (uses config.json)
               python generate.py SomeUser   (override the username)

Data source:
  * If the env var MAL_CLIENT_ID is set -> official MAL API v2.
  * Otherwise -> the public list JSON that the MAL list page itself uses.
"""

import io
import json
import os
import random
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
FONT_DIR = ROOT / "fonts"
UA = "Mozilla/5.0 (compatible; mal-profile-card/1.0)"

FONTS = {
    "title": ("Courgette-Regular.ttf",
              "https://github.com/google/fonts/raw/main/ofl/courgette/Courgette-Regular.ttf"),
    "marker": ("PermanentMarker-Regular.ttf",
               "https://github.com/google/fonts/raw/main/apache/permanentmarker/PermanentMarker-Regular.ttf"),
    "typewriter": ("SpecialElite-Regular.ttf",
                   "https://github.com/google/fonts/raw/main/apache/specialelite/SpecialElite-Regular.ttf"),
    "body": ("Poppins-Medium.ttf",
             "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-Medium.ttf"),
}

S = 2           # supersampling factor: draw at 2x, shrink at the end for smooth edges
W = 800         # final width in px (fits the MAL "About me" column)


# --------------------------------------------------------------------------- utils

def http_get(url, headers=None, retries=3):
    hdrs = {"User-Agent": UA}
    hdrs.update(headers or {})
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET failed: {url} ({last})")


def font(kind, size):
    name, url = FONTS[kind]
    path = FONT_DIR / name
    if not path.exists():
        FONT_DIR.mkdir(exist_ok=True)
        path.write_bytes(http_get(url))
    return ImageFont.truetype(str(path), size)


def full_size_image(url):
    # MAL list JSON gives thumbnails like .../r/192x272/images/anime/1/2.jpg?s=...
    if "/r/" in url:
        pre, post = url.split("/r/", 1)
        post = post.split("/", 1)[1]
        url = f"{pre}/{post}"
    return url.split("?")[0]


# --------------------------------------------------------------------------- data

def load_public(user, kind, status):
    """kind = anime|manga, status: 1 watching/reading, 2 completed. Sorted by last updated."""
    url = (f"https://myanimelist.net/{kind}list/{urllib.parse.quote(user)}/load.json"
           f"?status={status}&order=5&offset=0")
    data = json.loads(http_get(url))
    out = []
    for e in data:
        out.append({
            "title": e.get(f"{kind}_title"),
            "image": full_size_image(e.get(f"{kind}_image_path", "")),
            "ongoing": (e.get("anime_airing_status") == 1) if kind == "anime"
                       else (e.get("manga_publishing_status") == 1),
        })
    return out


def load_api(user, kind, status, client_id):
    st = {("anime", 1): "watching", ("anime", 2): "completed",
          ("manga", 1): "reading", ("manga", 2): "completed"}[(kind, status)]
    url = (f"https://api.myanimelist.net/v2/users/{urllib.parse.quote(user)}/{kind}list"
           f"?status={st}&sort=list_updated_at&limit=100&fields=status,main_picture&nsfw=true")
    data = json.loads(http_get(url, {"X-MAL-CLIENT-ID": client_id}))
    out = []
    for item in data.get("data", []):
        n = item["node"]
        pic = n.get("main_picture") or {}
        out.append({
            "title": n.get("title"),
            "image": pic.get("large") or pic.get("medium") or "",
            "ongoing": n.get("status") in ("currently_airing", "currently_publishing"),
        })
    return out


def get_sections(cfg):
    user = cfg["username"]
    cid = os.environ.get("MAL_CLIENT_ID", "").strip()
    load = (lambda k, s: load_api(user, k, s, cid)) if cid else (lambda k, s: load_public(user, k, s))
    n = cfg["covers_per_section"]

    watching = load("anime", 1)
    if cfg.get("only_airing_in_watching", True):
        watching = [e for e in watching if e["ongoing"]]
    reading = load("manga", 1)
    if cfg.get("only_publishing_in_reading", True):
        reading = [e for e in reading if e["ongoing"]]

    L = cfg["labels"]
    return [
        [(L["watching"], watching[:n]), (L["completed_anime"], load("anime", 2)[:n])],
        [(L["reading"], reading[:n]), (L["completed_manga"], load("manga", 2)[:n])],
    ]


# --------------------------------------------------------------------------- drawing

def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def galaxy_background(w, h, seed):
    """Watercolor-ish night sky: indigo -> blue -> teal, soft clouds, stars."""
    rnd = random.Random(seed)
    stops = [(0.0, (14, 8, 82)), (0.35, (34, 40, 150)), (0.7, (28, 110, 175)), (1.0, (18, 175, 185))]
    grad = Image.new("RGB", (1, 256))
    for y in range(256):
        t = y / 255
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t0 <= t <= t1:
                grad.putpixel((0, y), lerp(c0, c1, (t - t0) / (t1 - t0)))
                break
    bg = grad.resize((w, h), Image.BICUBIC).convert("RGBA")

    # soft cloud layers (low-res noise blown up = watercolor blotches)
    def noise(cells_x, cells_y):
        n = Image.new("L", (cells_x, cells_y))
        n.putdata([rnd.randint(0, 255) for _ in range(cells_x * cells_y)])
        return n.resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(w / cells_x / 3))

    for cells, color, strength in [(6, (120, 150, 255), 0.35), (14, (10, 10, 60), 0.35),
                                   (30, (150, 220, 255), 0.18), (60, (20, 20, 90), 0.15)]:
        m = noise(cells, max(2, int(cells * h / w)))
        m = m.point(lambda v, s=strength: int(max(0, v - 128) * 2 * s))
        bg.paste(Image.new("RGBA", (w, h), color + (255,)), (0, 0), m)

    # fine grain, like paper
    grain = Image.effect_noise((w // 2, h // 2), 40).resize((w, h)).point(lambda v: int(v * 0.10))
    bg.paste(Image.new("RGBA", (w, h), (255, 255, 255, 255)), (0, 0), grain)

    # stars
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    stars = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stars)
    for _ in range(int(w * h / 9000)):
        x, y = rnd.uniform(0, w), rnd.uniform(0, h)
        r = rnd.choice([0.8, 1, 1, 1.4, 2, 2.6]) * S / 2
        a = rnd.randint(120, 255)
        sd.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, a))
        if r > 1.6 * S / 2:
            gr = r * 3.5
            gd.ellipse([x - gr, y - gr, x + gr, y + gr], fill=(200, 230, 255, 90))
    bg.alpha_composite(glow.filter(ImageFilter.GaussianBlur(3 * S)))
    bg.alpha_composite(stars)
    return bg


# ---- manga-style backgrounds (all drawn from code, no copyrighted art) ----

PAPER = (246, 243, 236)
INK = (18, 18, 22)


def halftone(w, h, spacing, radius_fn, color=INK, angle_offset=True):
    """Screentone dots. radius_fn(x, y) -> dot radius in px."""
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    row = 0
    y = 0
    while y < h + spacing:
        off = (spacing / 2) if (angle_offset and row % 2) else 0
        x = off
        while x < w + spacing:
            r = radius_fn(x, y)
            if r > 0.4:
                d.ellipse([x - r, y - r, x + r, y + r], fill=color + (255,))
            x += spacing
        y += spacing * 0.866
        row += 1
    return layer


def speed_lines(w, h, cx, cy, rnd, count, color=INK, inner=0.18, alpha=255, width_max=7):
    """Radial 'focus' lines converging on (cx, cy)."""
    import math
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    far = math.hypot(w, h)
    for _ in range(count):
        a = rnd.uniform(0, 2 * math.pi)
        start = far * rnd.uniform(inner, inner + 0.25)
        spread = rnd.uniform(0.002, 0.012) * width_max / 7
        p1 = (cx + math.cos(a) * start, cy + math.sin(a) * start)
        p2 = (cx + math.cos(a - spread) * far, cy + math.sin(a - spread) * far)
        p3 = (cx + math.cos(a + spread) * far, cy + math.sin(a + spread) * far)
        d.polygon([p1, p2, p3], fill=color + (alpha,))
    return layer


def bg_speedlines(w, h, rnd):
    bg = Image.new("RGBA", (w, h), PAPER + (255,))
    cy = 120 * S
    bg.alpha_composite(speed_lines(w, h, w / 2, cy, rnd, 420, inner=0.14))
    # soft white glow in the centre so text/covers stay readable
    glow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(glow).ellipse([w * 0.12, -h * 0.15, w * 0.88, h * 1.05], fill=170)
    bg.paste(Image.new("RGBA", (w, h), PAPER + (255,)), (0, 0), glow.filter(ImageFilter.GaussianBlur(60 * S)))
    return bg


def bg_screentone(w, h, rnd):
    bg = Image.new("RGBA", (w, h), PAPER + (255,))
    # blue tone gradient (dots grow towards the bottom-right)
    tone = halftone(w, h, 9 * S, lambda x, y: 4.2 * S * max(0, (0.55 * y / h + 0.45 * x / w) - 0.15),
                    color=(40, 70, 160))
    bg.alpha_composite(tone)
    # diagonal panel cuts
    d = ImageDraw.Draw(bg)
    for frac, tilt in [(0.33, 70), (0.68, -50)]:
        y0 = h * frac
        d.line([(-10, y0 + tilt * S), (w + 10, y0 - tilt * S)], fill=PAPER + (255,), width=14 * S)
        d.line([(-10, y0 + tilt * S - 9 * S), (w + 10, y0 - tilt * S - 9 * S)], fill=INK + (255,), width=3 * S)
        d.line([(-10, y0 + tilt * S + 9 * S), (w + 10, y0 - tilt * S + 9 * S)], fill=INK + (255,), width=3 * S)
    d.rectangle([0, 0, w - 1, h - 1], outline=INK + (255,), width=6 * S)
    return bg


def bg_panels(w, h, rnd):
    import math
    bg = Image.new("RGBA", (w, h), INK + (255,))
    gut = 10 * S
    # irregular comic-page grid: rows of slanted panels
    rows = max(3, round(h / (230 * S)))
    ys = [0] + sorted(rnd.uniform(0.85, 1.15) * h * i / rows for i in range(1, rows)) + [h]
    for i in range(rows):
        top, bot = ys[i], ys[i + 1]
        n = rnd.choice([2, 2, 3])
        xs = [0] + sorted(rnd.uniform(0.75, 1.25) * w * k / n for k in range(1, n)) + [w]
        for k in range(n):
            slant = rnd.uniform(-30, 30) * S
            poly = [(xs[k] + gut / 2 + (slant if k else 0), top + gut / 2),
                    (xs[k + 1] - gut / 2 + (slant if k < n - 1 else 0), top + gut / 2),
                    (xs[k + 1] - gut / 2 - (slant if k < n - 1 else 0), bot - gut / 2),
                    (xs[k] + gut / 2 - (slant if k else 0), bot - gut / 2)]
            panel = Image.new("RGBA", (w, h), PAPER + (255,))
            kind = rnd.choice(["dots", "lines", "radial", "plain", "dots"])
            px0, py0 = min(p[0] for p in poly), min(p[1] for p in poly)
            px1, py1 = max(p[0] for p in poly), max(p[1] for p in poly)
            if kind == "dots":
                s = rnd.choice([7, 9, 11]) * S
                panel.alpha_composite(halftone(w, h, s, lambda x, y, s=s: s * 0.32))
            elif kind == "lines":
                pd = ImageDraw.Draw(panel)
                step = rnd.choice([6, 8]) * S
                for yy in range(int(py0), int(py1), step):
                    pd.line([(px0, yy), (px1, yy)], fill=INK + (255,), width=max(1, S))
            elif kind == "radial":
                panel.alpha_composite(speed_lines(w, h, (px0 + px1) / 2, (py0 + py1) / 2, rnd, 160,
                                                  inner=0.03, width_max=4))
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).polygon(poly, fill=255)
            bg.paste(panel, (0, 0), mask)
    # wash it out a bit so covers pop
    bg.alpha_composite(Image.new("RGBA", (w, h), PAPER + (95,)))
    return bg


def bg_ink_red(w, h, rnd):
    import math
    bg = Image.new("RGBA", (w, h), (14, 12, 16, 255))
    # big red sun behind the name
    sun = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    r = 260 * S
    ImageDraw.Draw(sun).ellipse([w / 2 - r, 70 * S - r, w / 2 + r, 70 * S + r], fill=(196, 30, 42, 255))
    bg.alpha_composite(sun)
    bg.alpha_composite(halftone(w, h, 10 * S,
                                lambda x, y: 3.6 * S * max(0, 1 - math.hypot(x - w / 2, y - 70 * S) / (r * 1.9)),
                                color=(150, 20, 30)))
    bg.alpha_composite(speed_lines(w, h, w / 2, 70 * S, rnd, 260, color=(245, 240, 232),
                                   inner=0.22, alpha=200, width_max=5))
    # ink splatters
    d = ImageDraw.Draw(bg)
    for _ in range(40):
        x, y = rnd.uniform(0, w), rnd.uniform(h * 0.3, h)
        rr = rnd.uniform(1, 6) * S
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=(196, 30, 42, 255))
    return bg


def bg_blue_manga(w, h, rnd):
    """The original blue look, but drawn like a manga page: blue screentone + white speed lines."""
    import math
    bg = Image.new("RGBA", (w, h), (232, 240, 252, 255))
    stops = [(0.0, (22, 26, 110)), (0.5, (38, 82, 190)), (1.0, (40, 170, 200))]
    grad = Image.new("RGB", (1, 256))
    for y in range(256):
        t = y / 255
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t0 <= t <= t1:
                grad.putpixel((0, y), lerp(c0, c1, (t - t0) / (t1 - t0)))
    bg = grad.resize((w, h), Image.BICUBIC).convert("RGBA")
    bg.alpha_composite(halftone(w, h, 8 * S, lambda x, y: 2.2 * S * (0.5 + 0.5 * math.sin(x / (90 * S) + y / (140 * S))),
                                color=(10, 14, 60)))
    bg.alpha_composite(speed_lines(w, h, w / 2, 90 * S, rnd, 300, color=(255, 255, 255),
                                   inner=0.2, alpha=150, width_max=4))
    return bg


# ---- dark horror-manga look: black ink, blood-red splatter, scratches, dry brush ----

BLOOD = (178, 14, 26)


def brush_stroke(d, rnd, p0, p1, width, color, bristles=60, bend=0.0):
    """Dry-brush stroke: many thin broken bristle lines along a slightly curved path."""
    import math
    (x0, y0), (x1, y1) = p0, p1
    length = math.hypot(x1 - x0, y1 - y0)
    nx, ny = -(y1 - y0) / length, (x1 - x0) / length
    steps = max(8, int(length / (6 * S)))
    for _ in range(bristles):
        off = rnd.gauss(0, width / 3)
        a = rnd.randint(140, 255)
        start = rnd.uniform(0, 0.12)
        end = rnd.uniform(0.75, 1.0)
        bw = max(1, int(rnd.uniform(0.8, 2.6) * S))
        pts = []
        for i in range(steps + 1):
            t = start + (end - start) * i / steps
            curve = math.sin(t * math.pi) * bend * length
            taper = 1 - 0.6 * t  # thinner at the tail
            px = x0 + (x1 - x0) * t + nx * (off * taper + curve)
            py = y0 + (y1 - y0) * t + ny * (off * taper + curve)
            pts.append((px, py))
        # break the bristle into dashes so it looks dry
        i = 0
        while i < len(pts) - 1:
            run = rnd.randint(3, 14)
            seg = pts[i:i + run]
            if len(seg) > 1 and rnd.random() > 0.12:
                d.line(seg, fill=color + (a,), width=bw)
            i += run + rnd.randint(0, 2)


def splatter(d, rnd, cx, cy, size, color, drips=True):
    import math
    for _ in range(rnd.randint(4, 8)):  # core blob
        r = size * rnd.uniform(0.35, 0.7)
        ox, oy = rnd.gauss(0, size * 0.3), rnd.gauss(0, size * 0.3)
        d.ellipse([cx + ox - r, cy + oy - r, cx + ox + r, cy + oy + r], fill=color + (255,))
    for _ in range(rnd.randint(25, 60)):  # droplets flung outwards
        a = rnd.uniform(0, 2 * math.pi)
        dist = size * rnd.uniform(0.8, 3.2)
        r = max(1.0 * S, size * rnd.uniform(0.02, 0.14) * (1.6 - dist / (size * 3.2)))
        x, y = cx + math.cos(a) * dist, cy + math.sin(a) * dist
        d.ellipse([x - r, y - r, x + r, y + r], fill=color + (255,))
        if rnd.random() < 0.25:  # streak
            x2, y2 = x + math.cos(a) * r * 4, y + math.sin(a) * r * 4
            d.line([(x, y), (x2, y2)], fill=color + (255,), width=max(1, int(r)))
    if drips:
        for _ in range(rnd.randint(1, 4)):
            x = cx + rnd.uniform(-size * 0.5, size * 0.5)
            ln = size * rnd.uniform(1.0, 3.5)
            wdt = rnd.uniform(1.5, 4) * S
            d.line([(x, cy), (x, cy + ln)], fill=color + (255,), width=int(wdt))
            d.ellipse([x - wdt, cy + ln - wdt, x + wdt, cy + ln + wdt * 1.4], fill=color + (255,))


def scratches(d, rnd, w, h, color, count, alpha=70):
    import math
    for _ in range(count):
        x, y = rnd.uniform(0, w), rnd.uniform(0, h)
        a = rnd.uniform(-0.5, 0.5) + rnd.choice([0, math.pi / 2, 0.8])
        ln = rnd.uniform(20, 140) * S
        d.line([(x, y), (x + math.cos(a) * ln, y + math.sin(a) * ln)],
               fill=color + (rnd.randint(alpha // 2, alpha),), width=max(1, S // 2 + rnd.randint(0, 1)))


def cracks(d, rnd, w, h, color, count):
    import math
    for _ in range(count):
        stack = [(rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(0, 2 * math.pi), 3.0 * S, 0)]
        while stack:
            x, y, a, wd, depth = stack.pop()
            for _ in range(rnd.randint(6, 16)):
                a += rnd.gauss(0, 0.35)
                nx, ny = x + math.cos(a) * 9 * S, y + math.sin(a) * 9 * S
                d.line([(x, y), (nx, ny)], fill=color + (230,), width=max(1, int(wd)))
                x, y = nx, ny
                wd *= 0.93
                if depth < 3 and rnd.random() < 0.12:
                    stack.append((x, y, a + rnd.choice([-1, 1]) * rnd.uniform(0.5, 1.1), wd * 0.8, depth + 1))


def vignette(bg, strength=200):
    w, h = bg.size
    m = Image.new("L", (w, h), strength)
    ImageDraw.Draw(m).ellipse([-w * 0.1, -h * 0.05, w * 1.1, h * 1.05], fill=0)
    bg.paste(Image.new("RGBA", (w, h), (0, 0, 0, 255)), (0, 0), m.filter(ImageFilter.GaussianBlur(w / 10)))


def grain(bg, amount=0.12):
    w, h = bg.size
    g = Image.effect_noise((w // 2, h // 2), 60).resize((w, h)).point(lambda v: int(v * amount))
    bg.paste(Image.new("RGBA", (w, h), (255, 255, 255, 255)), (0, 0), g)


def bg_ghoul_dark(w, h, rnd):
    bg = Image.new("RGBA", (w, h), (13, 11, 13, 255))
    grain(bg, 0.10)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cracks(d, rnd, w, h, (40, 34, 38), 7)
    # big red dry-brush slashes
    brush_stroke(d, rnd, (-40 * S, h * 0.20), (w * 0.62, -30 * S), 70 * S, BLOOD, 140, bend=0.05)
    brush_stroke(d, rnd, (w * 0.35, h + 40 * S), (w + 60 * S, h * 0.48), 90 * S, BLOOD, 170, bend=-0.06)
    brush_stroke(d, rnd, (-60 * S, h * 0.72), (w * 0.45, h * 0.50), 40 * S, (120, 8, 18), 90, bend=0.08)
    for _ in range(5):
        splatter(d, rnd, rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(10, 26) * S, BLOOD)
    scratches(d, rnd, w, h, (235, 225, 225), 120, alpha=55)
    bg.alpha_composite(layer)
    # dark halftone fading in from the bottom
    bg.alpha_composite(halftone(w, h, 9 * S, lambda x, y: 3.6 * S * max(0, y / h - 0.55) * 2.2, color=(0, 0, 0)))
    vignette(bg, 170)
    return bg


def bg_ghoul_paper(w, h, rnd):
    bg = Image.new("RGBA", (w, h), (238, 233, 224, 255))
    grain(bg, 0.06)
    # grey screentone in the corners
    import math
    bg.alpha_composite(halftone(w, h, 8 * S, lambda x, y: 2.8 * S * max(0, math.hypot(x / w - 0.5, y / h - 0.45) * 2.2 - 0.6),
                                color=(30, 28, 30)))
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    brush_stroke(d, rnd, (-40 * S, h * 0.28), (w * 0.55, -30 * S), 80 * S, INK, 170, bend=0.05)
    brush_stroke(d, rnd, (w * 0.40, h + 40 * S), (w + 60 * S, h * 0.45), 100 * S, INK, 190, bend=-0.06)
    brush_stroke(d, rnd, (w * 0.05, h * 0.86), (w * 0.38, h * 0.62), 26 * S, BLOOD, 60, bend=0.1)
    brush_stroke(d, rnd, (w * 0.70, h * 0.10), (w * 0.98, h * 0.30), 22 * S, BLOOD, 50, bend=-0.1)
    for _ in range(3):
        splatter(d, rnd, rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(10, 22) * S, INK)
    for _ in range(4):
        splatter(d, rnd, rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(8, 20) * S, BLOOD)
    scratches(d, rnd, w, h, INK, 90, alpha=80)
    bg.alpha_composite(layer)
    return bg


# ---- psychological look: hypnotic spiral, shattered glass, glitch, frantic scribbles ----

def scribble(d, rnd, x, y, steps, color, spread=6, width=1):
    import math
    a = rnd.uniform(0, 2 * math.pi)
    pts = [(x, y)]
    for _ in range(steps):
        a += rnd.gauss(0, 0.9)
        x += math.cos(a) * spread * S
        y += math.sin(a) * spread * S
        pts.append((x, y))
    d.line(pts, fill=color, width=max(1, int(width * S)), joint="curve")


def glitch(bg, rnd, bands=14, shift=26, aberration=5):
    """Horizontal slice offsets + RGB split + scanlines, like a broken VHS frame."""
    w, h = bg.size
    rgb = bg.convert("RGB")
    for _ in range(bands):
        y0 = int(rnd.uniform(0, h))
        bh = int(rnd.uniform(3, 26) * S)
        dx = int(rnd.gauss(0, shift) * S)
        band = rgb.crop((0, y0, w, min(h, y0 + bh)))
        rgb.paste(band, (dx, y0))
    r, g, b = rgb.split()
    a = aberration * S
    r = r.transform(r.size, Image.AFFINE, (1, 0, -a, 0, 1, 0))
    b = b.transform(b.size, Image.AFFINE, (1, 0, a, 0, 1, 0))
    out = Image.merge("RGB", (r, g, b)).convert("RGBA")
    lines = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lines)
    for y in range(0, h, 3 * S):
        ld.line([(0, y), (w, y)], fill=(0, 0, 0, 55), width=S)
    out.alpha_composite(lines)
    return out


def bg_psycho_spiral(w, h, rnd):
    import math
    bg = Image.new("RGBA", (w, h), (12, 10, 18, 255))
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = w / 2, h * 0.42
    far = math.hypot(w, h) * 0.6
    # two interleaved, slightly wobbly spiral arms
    for arm in (0, math.pi):
        pts, t = [], 0.0
        while True:
            r = 9 * S * t
            if r > far:
                break
            wob = 1 + 0.06 * math.sin(t * 3.1)
            pts.append((cx + math.cos(t + arm) * r * wob, cy + math.sin(t + arm) * r * wob * 0.92))
            t += 0.03
        for i in range(0, len(pts) - 1, 4):
            seg = pts[i:i + 5]
            fade = 1 - i / len(pts)
            d.line(seg, fill=(232, 226, 240, int(40 + 170 * fade)), width=int((2 + 22 * (i / len(pts))) * S / 2))
    bg.alpha_composite(layer.filter(ImageFilter.GaussianBlur(0.6 * S)))
    # frantic scribbles in the corners
    sc = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sc)
    for corner in [(0, 0), (w, 0), (0, h), (w, h)]:
        for _ in range(5):
            scribble(sd, rnd, corner[0] + rnd.uniform(-80, 80) * S, corner[1] + rnd.uniform(-80, 80) * S,
                     260, (150, 40, 60, 150), spread=7, width=0.9)
    bg.alpha_composite(sc)
    grain(bg, 0.14)
    bg = glitch(bg, rnd)
    # purple/teal mood tint
    tint = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    td = ImageDraw.Draw(tint)
    for y in range(h):
        t = y / h
        td.line([(0, y), (w, y)], fill=(int(90 - 70 * t), int(20 + 60 * t), int(120 - 10 * t), 70))
    bg.alpha_composite(tint)
    vignette(bg, 210)
    return bg


def bg_psycho_shatter(w, h, rnd):
    import math
    bg = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    grad = Image.new("RGB", (1, 256))
    for y in range(256):
        grad.putpixel((0, y), lerp((28, 34, 44), (8, 10, 14), y / 255))
    bg = grad.resize((w, h), Image.BICUBIC).convert("RGBA")

    # broken-mirror: rays from an impact point + rings joining them
    ix, iy = w * rnd.uniform(0.55, 0.7), h * rnd.uniform(0.28, 0.4)
    n = 22
    angles = sorted(rnd.uniform(0, 2 * math.pi) for _ in range(n))
    radii = [0]
    while radii[-1] < math.hypot(w, h):
        radii.append(radii[-1] + rnd.uniform(40, 120) * S * (1 + len(radii) * 0.35))
    pt = {}
    for i, a in enumerate(angles):
        for j, r in enumerate(radii):
            rr = r * rnd.uniform(0.85, 1.15)
            pt[i, j] = (ix + math.cos(a) * rr, iy + math.sin(a) * rr)
    shards = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shards)
    for i in range(n):
        k = (i + 1) % n
        for j in range(len(radii) - 1):
            poly = [pt[i, j], pt[k, j], pt[k, j + 1], pt[i, j + 1]]
            v = rnd.randint(0, 255)
            if v < 110:  # some shards catch the light, some go dark
                sd.polygon(poly, fill=(180, 210, 230, rnd.randint(8, 40)))
            elif v > 225:
                sd.polygon(poly, fill=(0, 0, 0, 120))
    for i in range(n):
        sd.line([pt[i, j] for j in range(len(radii))], fill=(225, 238, 245, 190), width=max(1, int(1.2 * S)))
    for j in range(1, len(radii)):
        for i in range(n):
            if rnd.random() < 0.8:
                sd.line([pt[i, j], pt[(i + 1) % n, j]], fill=(225, 238, 245, 150), width=max(1, S))
    bg.alpha_composite(shards)
    # red scribbled words-like marks
    sc = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    scd = ImageDraw.Draw(sc)
    for _ in range(10):
        x, y = rnd.uniform(0, w), rnd.uniform(h * 0.2, h)
        scribble(scd, rnd, x, y, 120, (175, 20, 35, 140), spread=4, width=0.8)
    bg.alpha_composite(sc)
    grain(bg, 0.12)
    bg = glitch(bg, rnd, bands=10, shift=20, aberration=4)
    vignette(bg, 190)
    return bg


BACKGROUNDS = {
    "galaxy": None,
    "speedlines": bg_speedlines,
    "screentone": bg_screentone,
    "panels": bg_panels,
    "ink_red": bg_ink_red,
    "blue_manga": bg_blue_manga,
    "ghoul_dark": bg_ghoul_dark,
    "ghoul_paper": bg_ghoul_paper,
    "psycho_spiral": bg_psycho_spiral,
    "psycho_shatter": bg_psycho_shatter,
}

# colours / fonts of the name + section labels for each look
THEMES = {
    "default": dict(font="title", fill=(6, 12, 64, 220), outline=None, text=(232, 236, 255),
                    cover=(235, 240, 255, 210), radius=4),
    "ghoul": dict(font="marker", fill=(8, 6, 8, 240), outline=(190, 16, 30, 255), text=(242, 236, 236),
                  cover=(190, 16, 30, 235), radius=0),
    "psycho": dict(font="typewriter", fill=(6, 6, 8, 235), outline=(230, 230, 235, 230), text=(238, 236, 240),
                   cover=(230, 230, 235, 200), radius=0),
}
STYLE_THEME = {"ghoul_dark": "ghoul", "ghoul_paper": "ghoul",
               "psycho_spiral": "psycho", "psycho_shatter": "psycho"}


def custom_background(path, w, h):
    img = Image.open(path).convert("RGBA")
    return cover_fit(img, w, h)


def cover_fit(img, w, h):
    sw, sh = img.size
    scale = max(w / sw, h / sh)
    img = img.resize((max(w, int(sw * scale + 0.5)), max(h, int(sh * scale + 0.5))), Image.LANCZOS)
    l, t = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((l, t, l + w, t + h))


def pill(canvas, cx, y, text, fnt, pad_x, h, fill=(6, 14, 72, 225), outline=None, radius=None,
         text_color=(232, 236, 255)):
    d = ImageDraw.Draw(canvas)
    tw = d.textlength(text, font=fnt)
    w = tw + 2 * pad_x
    box = [cx - w / 2, y, cx + w / 2, y + h]
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle(box, radius=radius if radius is not None else 4 * S, fill=fill,
                         outline=outline, width=int(1.2 * S) if outline else 0)
    canvas.alpha_composite(layer)
    d.text((cx, y + h / 2), text, font=fnt, fill=text_color, anchor="mm")
    return box


def draw_cover(canvas, img, x, y, cw, ch, outline=(235, 240, 255, 210), radius=4):
    radius = radius * S
    img = cover_fit(img.convert("RGBA"), cw, ch)
    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, fill=255)

    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([x + 2 * S, y + 3 * S, x + cw + 2 * S, y + ch + 3 * S],
                                             radius=radius, fill=(0, 0, 20, 150))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(4 * S)))
    canvas.paste(img, (x, y), mask)
    ImageDraw.Draw(canvas).rounded_rectangle([x, y, x + cw - 1, y + ch - 1], radius=radius,
                                             outline=outline, width=max(1, int(0.8 * S)))


def render(cfg, sections, images):
    style = cfg.get("background_style", "galaxy")
    th = THEMES[STYLE_THEME.get(style, "default")]
    tagline = (cfg.get("tagline") or "").strip()
    title_f = font(th["font"], 22 * S)
    head_f = font(th["font"], 17 * S)
    body_f = font("body", 10 * S)
    empty_f = font("body", 10 * S)

    per_row = cfg["covers_per_row"]
    cw, ch, gap = 64 * S, 92 * S, 10 * S
    col_w = per_row * cw + (per_row - 1) * gap
    gutter = 40 * S
    left = (W * S - (2 * col_w + gutter)) // 2
    col_x = [left, left + col_w + gutter]

    pad_top, name_h = 26 * S, 40 * S
    tag_h = 48 * S if tagline else -14 * S   # no tagline -> no box and no gap
    head_h, head_gap, row_gap, block_gap, pad_bottom = 32 * S, 16 * S, 10 * S, 38 * S, 34 * S

    def rows_for(items):
        return max(1, -(-len(items) // per_row))

    block_heights = []
    for block in sections:
        r = max(rows_for(items) for _, items in block)
        block_heights.append(head_h + head_gap + r * ch + (r - 1) * row_gap)

    H = pad_top + name_h + 14 * S + tag_h + 46 * S + sum(block_heights) \
        + block_gap * (len(sections) - 1) + pad_bottom

    seed = cfg["username"].lower()
    bg_path = cfg.get("background_image") or ""
    if bg_path and (ROOT / bg_path).exists():
        canvas = custom_background(ROOT / bg_path, W * S, H)
    else:
        fn = BACKGROUNDS.get(cfg.get("background_style", "galaxy"))
        canvas = fn(W * S, H, random.Random(seed)) if fn else galaxy_background(W * S, H, seed)

    cx = W * S // 2
    y = pad_top
    look = dict(fill=th["fill"], outline=th["outline"], radius=th["radius"] * S, text_color=th["text"])
    pill(canvas, cx, y, cfg.get("display_name") or cfg["username"], title_f, 20 * S, name_h, **look)
    y += name_h + 14 * S
    if tagline:
        pill(canvas, cx, y, tagline.upper(), body_f, 18 * S, tag_h, fill=th["fill"],
             outline=th["outline"] or (225, 232, 255, 235), radius=5 * S, text_color=th["text"])
    y += tag_h + 46 * S

    for block, bh in zip(sections, block_heights):
        for (label, items), x0 in zip(block, col_x):
            pill(canvas, x0 + col_w / 2, y, label, head_f, 18 * S, head_h, **look)
            top = y + head_h + head_gap
            if not items:
                if cfg["labels"].get("empty"):
                    pill(canvas, x0 + col_w / 2, top + ch / 2 - 13 * S, cfg["labels"]["empty"],
                         empty_f, 12 * S, 26 * S, fill=th["fill"][:3] + (170,), radius=th["radius"] * S,
                         text_color=th["text"])
                continue
            # centre a short last row like the rest
            for i, it in enumerate(items):
                r, c = divmod(i, per_row)
                in_row = min(per_row, len(items) - r * per_row)
                row_w = in_row * cw + (in_row - 1) * gap
                x = int(x0 + (col_w - row_w) / 2 + c * (cw + gap))
                img = images.get(it["image"])
                if img is None:
                    img = Image.new("RGBA", (cw, ch), (30, 40, 110, 255))
                draw_cover(canvas, img, x, int(top + r * (ch + row_gap)), cw, ch,
                           outline=th["cover"], radius=th["radius"] if th["radius"] else 1)
        y += bh + block_gap

    out = canvas.resize((W, H // S), Image.LANCZOS).convert("RGB")
    return out


# --------------------------------------------------------------------------- list covers

def write_covers_css(cfg):
    """covers.css: one rule per show so the classic MAL list can show cover art.
    The MAL list CSS @imports this file, so new shows get covers automatically."""
    user = urllib.parse.quote(cfg["username"])
    rules = []
    for kind in ("anime", "manga"):
        off = 0
        while True:
            url = f"https://myanimelist.net/{kind}list/{user}/load.json?status=7&offset={off}"
            data = json.loads(http_get(url))
            for e in data:
                img = e.get(f"{kind}_image_path", "")
                if img:
                    # MAL list CSS only allows url()s that end in .jpg/.png/.gif -> no "?s=" query
                    rules.append(f'a.animetitle[href*="/{kind}/{e[kind + "_id"]}/"]::before'
                                 f'{{background-image:url({full_size_image(img)})}}')
            if len(data) < 300:
                break
            off += 300
    rules.sort()
    covers = "\n".join(rules) + "\n"
    (ROOT / "covers.css").write_text("/* auto-generated - do not edit */\n" + covers, encoding="utf-8")
    print("covers.css:", len(rules), "rules")

    # Full CSS to paste into MAL (List Style Design -> Advanced CSS). Visitors don't get
    # @import, so the covers are written inline as well.
    theme_name = cfg.get("list_theme")
    if theme_name:
        for p in (ROOT / "list-themes" / theme_name, ROOT / theme_name):
            if p.exists():
                theme = p.read_text(encoding="utf-8-sig")
                break
        else:
            return
        owner_repo = os.environ.get("GITHUB_REPOSITORY", "")
        if owner_repo:
            owner, repo = owner_repo.split("/")
            imp = f"@import url(https://{owner.lower()}.github.io/{repo}/covers.css);\n"
            lines = theme.split("\n")
            last_import = max(i for i, l in enumerate(lines) if l.startswith("@import")) if any(
                l.startswith("@import") for l in lines) else -1
            lines.insert(last_import + 1, imp.rstrip("\n"))
            theme = "\n".join(lines)
        (ROOT / "mal-list-css.txt").write_text(theme.rstrip() + "\n\n/* covers */\n" + covers, encoding="utf-8")
        print("mal-list-css.txt written")


# --------------------------------------------------------------------------- main

def main():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    if len(sys.argv) > 1:
        cfg["username"] = sys.argv[1]
    if os.environ.get("MAL_USERNAME"):
        cfg["username"] = os.environ["MAL_USERNAME"]
    if not cfg["username"] or cfg["username"] == "YOUR_MAL_USERNAME":
        sys.exit("Set your MAL username in config.json first.")

    sections = get_sections(cfg)

    images = {}
    for block in sections:
        for _, items in block:
            for it in items:
                if it["image"] and it["image"] not in images:
                    try:
                        images[it["image"]] = Image.open(io.BytesIO(http_get(it["image"])))
                    except Exception as e:  # noqa: BLE001
                        print("cover failed:", it["title"], e)

    img = render(cfg, sections, images)
    out = ROOT / cfg.get("output", "profile.png")
    img.save(out, optimize=True)
    for block in sections:
        for label, items in block:
            print(f"{label}: {len(items)}")
    print("saved", out, img.size)

    try:
        write_covers_css(cfg)
    except Exception as e:  # noqa: BLE001  (never let covers break the card)
        print("covers.css skipped:", e)


if __name__ == "__main__":
    main()
