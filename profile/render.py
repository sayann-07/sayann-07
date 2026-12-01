#!/usr/bin/env python3
"""Generate all animated GitHub profile SVG cards into profile/cards/."""

from __future__ import annotations

import base64
import datetime as dt
import html
import io
import json
import math
import os
import random
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
PROFILE_DIR = ROOT / "profile"
FONTS_DIR = PROFILE_DIR / "fonts"
CARDS_DIR = PROFILE_DIR / "cards"
CONFIG_PATH = PROFILE_DIR / "config.json"
ICONS_PATH = PROFILE_DIR / "icons.json"

STATIC = os.environ.get("STATIC", "0") == "1" or "--static" in sys.argv

# Palette — strictly warm charcoal, cream, and sunlit accents (no purple/cyan neon)
BG = "#0F1012"
SURFACE = "#17191D"
BORDER = "#26292E"
TEXT = "#F3EEE6"
DATA = "#A2C9C4"
MUTED = "#8B919B"
TANGERINE = "#FF8A3D"
BUTTER = "#FFD45C"
SAGE = "#8FD694"
BLUSH = "#FF9EB1"
HEAT = ["#1C1E22", "#2E4429", "#4C7A38", "#8FD694", "#FFD45C", "#FF8A3D"]

FONT_FILES = {
    "b500": FONTS_DIR / "bricolage-grotesque-500.woff",
    "b700": FONTS_DIR / "bricolage-grotesque-700.woff",
    "b800": FONTS_DIR / "bricolage-grotesque-800.woff",
    "mono": FONTS_DIR / "fragment-mono-400.woff",
}

FONT_META = {
    "b500": ("Bricolage Grotesque", 500),
    "b700": ("Bricolage Grotesque", 700),
    "b800": ("Bricolage Grotesque", 800),
    "mono": ("Fragment Mono", 400),
}


def esc(text: Any) -> str:
    """Escape XML special characters including &."""
    return html.escape(str(text), quote=True)


class FontManager:
    """Loads fonts, measures text via hmtx, and subsets WOFFs to exact used glyphs."""

    def __init__(self) -> None:
        self._metrics: dict[str, tuple[dict[int, str], Any, int]] = {}
        for key, path in FONT_FILES.items():
            tt = TTFont(path)
            cmap = tt.getBestCmap() or {}
            hmtx = tt["hmtx"]
            upm = tt["head"].unitsPerEm
            self._metrics[key] = (cmap, hmtx, upm)

    def measure(self, text: str, font_key: str, size: float) -> float:
        cmap, hmtx, upm = self._metrics[font_key]
        total = 0
        for ch in text:
            gname = cmap.get(ord(ch)) or cmap.get(32) or ".notdef"
            if gname in hmtx.metrics:
                total += hmtx[gname][0]
            else:
                total += int(upm * 0.55)
        return total * (size / upm)

    def wrap_text(self, text: str, font_key: str, size: float, max_width: float, max_lines: int = 2) -> list[str]:
        words = text.split()
        lines: list[str] = []
        cur = ""
        for w in words:
            cand = f"{cur} {w}".strip()
            if self.measure(cand, font_key, size) <= max_width or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = w
                if len(lines) == max_lines - 1:
                    break
        if cur:
            lines.append(cur)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
        if len(lines) == max_lines and self.measure(lines[-1], font_key, size) > max_width:
            s = lines[-1]
            while len(s) > 3 and self.measure(s + "…", font_key, size) > max_width:
                s = s[:-1]
            lines[-1] = s.rstrip() + "…"
        return lines

    def subset_css(self, used_chars: dict[str, set[str]]) -> str:
        rules: list[str] = []
        for key, chars in used_chars.items():
            if not chars:
                continue
            chars_str = "".join(sorted(chars | {" "}))
            tt = TTFont(FONT_FILES[key])
            opts = Options()
            opts.flavor = "woff"
            opts.layout_features = ["*"]
            opts.drop_tables = []
            subsetter = Subsetter(opts)
            subsetter.populate(text=chars_str)
            subsetter.subset(tt)
            buf = io.BytesIO()
            tt.save(buf)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            family, weight = FONT_META[key]
            rules.append(
                f"@font-face{{font-family:'{family}';font-weight:{weight};"
                f"font-style:normal;font-display:swap;"
                f"src:url(data:font/woff;base64,{b64}) format('woff');}}"
            )
        return "\n".join(rules)


class SvgBuilder:
    """Tracks used characters per font and wraps cards in sandbox-safe SVG."""

    def __init__(self, fm: FontManager, width: int, height: int, bg: str = BG) -> None:
        self.fm = fm
        self.width = width
        self.height = height
        self.bg = bg
        self.used: dict[str, set[str]] = {k: set() for k in FONT_FILES}
        self.defs: list[str] = []
        self.styles: list[str] = []
        self.body: list[str] = []

    def track(self, text: str, font_key: str) -> str:
        self.used[font_key].update(text)
        return esc(text)

    def text(
        self,
        x: float,
        y: float,
        content: str,
        font_key: str = "b500",
        size: float = 16,
        fill: str = TEXT,
        anchor: str = "start",
        cls: str = "",
        extra: str = "",
    ) -> str:
        escaped = self.track(content, font_key)
        family, weight = FONT_META[font_key]
        cls_attr = f' class="{cls}"' if cls else ""
        return (
            f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" '
            f'font-family="\'{family}\', sans-serif" font-weight="{weight}" '
            f'font-size="{size}" text-anchor="{anchor}"{cls_attr} {extra}>{escaped}</text>'
        )

    def mono(
        self,
        x: float,
        y: float,
        content: str,
        size: float = 13,
        fill: str = DATA,
        anchor: str = "start",
        cls: str = "",
        extra: str = "",
    ) -> str:
        escaped = self.track(content, "mono")
        cls_attr = f' class="{cls}"' if cls else ""
        return (
            f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" '
            f'font-family="\'Fragment Mono\', monospace" font-weight="400" '
            f'font-size="{size}" text-anchor="{anchor}"{cls_attr} {extra}>{escaped}</text>'
        )

    def render(self, card_border: bool = True) -> str:
        font_css = self.fm.subset_css(self.used)
        reduced_css = (
            "@media (prefers-reduced-motion: reduce){"
            "*,*::before,*::after{animation:none !important;transition:none !important;}}"
        )
        if STATIC:
            reduced_css += " *,*::before,*::after{animation:none !important;transition:none !important;}"
        style_block = f"<style>\n{font_css}\n{reduced_css}\n" + "\n".join(self.styles) + "\n</style>"
        defs_block = "<defs>\n" + "\n".join(self.defs) + "\n</defs>" if self.defs else ""
        frame = (
            f'<rect x="0.75" y="0.75" width="{self.width - 1.5:.2f}" height="{self.height - 1.5:.2f}" '
            f'rx="18" fill="{self.bg}" stroke="{BORDER}" stroke-width="1.5"/>'
            if card_border
            else ""
        )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{self.height}" '
            f'viewBox="0 0 {self.width} {self.height}" fill="none">\n'
            f"{style_block}\n{defs_block}\n{frame}\n"
            + "\n".join(self.body)
            + "\n</svg>\n"
        )


def darken_hex(hex_color: str, factor: float = 0.55) -> str:
    """Darken very light brand colours so they remain legible on cream 3D spheres."""
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return "#2A2D34"
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if lum > 175:
        r, g, b = int(r * factor), int(g * factor), int(b * factor)
    return f"#{r:02X}{g:02X}{b:02X}"


def heat_color(count: int, max_count: int) -> str:
    if count <= 0:
        return HEAT[0]
    ratio = count / max(1, max_count)
    if ratio < 0.18:
        return HEAT[1]
    if ratio < 0.38:
        return HEAT[2]
    if ratio < 0.62:
        return HEAT[3]
    if ratio < 0.85:
        return HEAT[4]
    return HEAT[5]


def generate_sample_avatar() -> Image.Image:
    """Generate a warm geometric portrait-style avatar when offline or using sample data."""
    size = 240
    img = Image.new("RGB", (size, size), (24, 25, 29))
    draw = ImageDraw.Draw(img)
    for y in range(size):
        t = y / size
        r = int(28 + 38 * math.sin(t * math.pi))
        g = int(24 + 22 * (1 - t))
        b = int(26 + 18 * t)
        draw.line([(0, y), (size, y)], fill=(r, g, b))
    draw.ellipse([26, 20, 214, 208], fill=(255, 138, 61))
    draw.ellipse([44, 38, 196, 190], fill=(255, 212, 92))
    draw.ellipse([76, 54, 164, 142], fill=(243, 238, 230))
    draw.pieslice([48, 140, 192, 260], 180, 360, fill=(143, 214, 148))
    draw.ellipse([98, 86, 110, 98], fill=(15, 16, 18))
    draw.ellipse([130, 86, 142, 98], fill=(15, 16, 18))
    draw.arc([102, 102, 138, 126], 15, 165, fill=(15, 16, 18), width=4)
    return img


def fetch_avatar(username: str) -> Image.Image:
    if username and username != "USERNAME":
        url = f"https://avatars.githubusercontent.com/{username}?s=240"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "profile-card-builder"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return Image.open(io.BytesIO(resp.read())).convert("RGB")
        except Exception:
            pass
    return generate_sample_avatar()


def fetch_achievements(username: str) -> list[dict[str, Any]]:
    default_badges = [
        {"name": "Pull Shark", "tier": "x3", "desc": "Merged pull requests"},
        {"name": "Quickdraw", "tier": "", "desc": "Closed issue/PR within 5m"},
        {"name": "YOLO", "tier": "", "desc": "Merged PR without review"},
        {"name": "Galaxy Brain", "tier": "x2", "desc": "Accepted answers"},
        {"name": "Starstruck", "tier": "x2", "desc": "Repository stars earned"},
        {"name": "Pair Extraordinaire", "tier": "", "desc": "Co-authored commits"},
    ]
    if not username or username == "USERNAME":
        return default_badges
    url = f"https://github.com/{username}?tab=achievements"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            page = resp.read().decode("utf-8", errors="ignore")
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        for m in re.finditer(r'alt="Achievement:\s*([^"]+)"', page):
            name = m.group(1).strip()
            if name in seen:
                continue
            seen.add(name)
            snippet = page[m.end(): m.end() + 450]
            tier_m = re.search(r">x(\d+)<", snippet)
            tier = f"x{tier_m.group(1)}" if tier_m else ""
            found.append({"name": name, "tier": tier, "desc": "GitHub Achievement"})
        return found[:6] if found else default_badges
    except Exception:
        return default_badges


def build_sample_data(config: dict[str, Any]) -> dict[str, Any]:
    rng = random.Random(42)
    today = dt.date.today()
    start = today - dt.timedelta(days=370)
    # Align to Sunday
    start -= dt.timedelta(days=(start.weekday() + 1) % 7)
    weeks: list[list[dict[str, Any]]] = []
    cur = start
    total = 0
    for w in range(53):
        days = []
        for d in range(7):
            if cur > today:
                cnt = 0
            else:
                base = 2 + int(4 * math.sin(w * 0.35 + d * 0.4) ** 2)
                cnt = max(0, base + rng.choice([0, 1, 2, 3, 5, 8]) - (2 if d in (0, 6) else 0))
                if w == 38 and d == 3:
                    cnt = 18
                if cur == today:
                    cnt = max(cnt, 4)
            total += cnt
            days.append({"date": cur.isoformat(), "count": cnt, "weekday": d})
            cur += dt.timedelta(days=1)
        weeks.append(days)
    return {
        "is_sample": True,
        "followers": 342,
        "stars": 430,
        "repos": 38,
        "contributed_to": 14,
        "commits": 1248,
        "prs": 164,
        "issues": 89,
        "years": 4,
        "total_contributions": total,
        "weeks": weeks,
        "languages": [
            {"name": "TypeScript", "pct": 34.2, "color": TANGERINE},
            {"name": "Python", "pct": 28.6, "color": BUTTER},
            {"name": "Rust", "pct": 16.4, "color": SAGE},
            {"name": "Go", "pct": 12.1, "color": BLUSH},
            {"name": "SQL & Shell", "pct": 8.7, "color": DATA},
        ],
    }


def fetch_github_data(config: dict[str, Any]) -> dict[str, Any]:
    username = os.environ.get("GITHUB_USERNAME") or config.get("username", "USERNAME")
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token or not username or username == "USERNAME":
        return build_sample_data(config)

    query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        followers { totalCount }
        repositoriesContributedTo(first: 1, contributionTypes: [COMMIT, PULL_REQUEST]) { totalCount }
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false, orderBy: {field: STARGAZERS, direction: DESC}) {
          totalCount
          nodes {
            stargazerCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges { size node { name color } }
            }
          }
        }
        contributionsCollection {
          totalCommitContributions
          totalPullRequestContributions
          totalIssueContributions
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays { date contributionCount weekday }
            }
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-card-builder",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        user = raw["data"]["user"]
        if not user:
            return build_sample_data(config)

        created = dt.datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00")).date()
        years = max(1, (dt.date.today() - created).days // 365)
        repos_nodes = user["repositories"]["nodes"]
        stars = sum(n["stargazerCount"] for n in repos_nodes)
        lang_bytes: dict[str, int] = {}
        for n in repos_nodes:
            for edge in n["languages"]["edges"]:
                name = edge["node"]["name"]
                lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]
        total_bytes = max(1, sum(lang_bytes.values()))
        palette = [TANGERINE, BUTTER, SAGE, BLUSH, DATA]
        top_langs = sorted(lang_bytes.items(), key=lambda x: x[1], reverse=True)[:5]
        languages = [
            {"name": name, "pct": round(sz * 100.0 / total_bytes, 1), "color": palette[i % len(palette)]}
            for i, (name, sz) in enumerate(top_langs)
        ]
        cal = user["contributionsCollection"]["contributionCalendar"]
        weeks = [
            [
                {"date": d["date"], "count": d["contributionCount"], "weekday": d["weekday"]}
                for d in w["contributionDays"]
            ]
            for w in cal["weeks"][-53:]
        ]
        return {
            "is_sample": False,
            "followers": user["followers"]["totalCount"],
            "stars": stars,
            "repos": user["repositories"]["totalCount"],
            "contributed_to": user["repositoriesContributedTo"]["totalCount"],
            "commits": user["contributionsCollection"]["totalCommitContributions"],
            "prs": user["contributionsCollection"]["totalPullRequestContributions"],
            "issues": user["contributionsCollection"]["totalIssueContributions"],
            "years": years,
            "total_contributions": cal["totalContributions"],
            "weeks": weeks,
            "languages": languages or build_sample_data(config)["languages"],
        }
    except Exception:
        return build_sample_data(config)


def compute_streaks(weeks: list[list[dict[str, Any]]]) -> dict[str, Any]:
    days = [d for w in weeks for d in w]
    today_str = dt.date.today().isoformat()
    active_days = [d for d in days if d["date"] <= today_str] or days

    longest = 0
    longest_range = ("", "")
    cur_len = 0
    cur_start = ""
    for d in active_days:
        if d["count"] > 0:
            if cur_len == 0:
                cur_start = d["date"]
            cur_len += 1
            if cur_len >= longest:
                longest = cur_len
                longest_range = (cur_start, d["date"])
        else:
            cur_len = 0

    current = 0
    current_range = ("", "")
    idx = len(active_days) - 1
    if idx >= 0 and active_days[idx]["count"] == 0:
        idx -= 1
    end_date = active_days[idx]["date"] if idx >= 0 else ""
    start_date = end_date
    while idx >= 0 and active_days[idx]["count"] > 0:
        current += 1
        start_date = active_days[idx]["date"]
        idx -= 1
    current_range = (start_date, end_date)
    first_date = active_days[0]["date"] if active_days else ""
    last_date = active_days[-1]["date"] if active_days else ""
    return {
        "total": sum(d["count"] for d in active_days),
        "total_range": f"{first_date} -> {last_date}",
        "current": current,
        "current_range": f"{current_range[0]} -> {current_range[1]}" if current else "No active streak",
        "longest": longest,
        "longest_range": f"{longest_range[0]} -> {longest_range[1]}" if longest else "—",
    }


def icon_path_svg(
    icons: dict[str, Any],
    slug: str,
    x: float,
    y: float,
    size: float,
    fill: str | None = None,
    opacity: float = 1.0,
) -> str:
    ic = icons.get(slug)
    if not ic:
        return ""
    color = fill or ic.get("hex", TEXT)
    scale = size / 24.0
    op_attr = f' opacity="{opacity:.2f}"' if opacity < 1.0 else ""
    return (
        f'<g transform="translate({x:.2f},{y:.2f}) scale({scale:.4f})"{op_attr}>'
        f'<path d="{ic["path"]}" fill="{color}"/></g>'
    )


def sample_pill(svg: SvgBuilder, x: float, y: float, is_sample: bool) -> str:
    if not is_sample:
        return ""
    label = "SAMPLE DATA"
    w = svg.fm.measure(label, "mono", 10) + 16
    return (
        f'<g><rect x="{x - w:.1f}" y="{y:.1f}" width="{w:.1f}" height="20" rx="10" '
        f'fill="#1C1E22" stroke="{BORDER}" stroke-width="1"/>'
        + svg.mono(x - w / 2, y + 13.5, label, size=10, fill=MUTED, anchor="middle")
        + "</g>"
    )


# ---------------------------------------------------------------------------
# Card 1: Header (1280 x 380)
# ---------------------------------------------------------------------------
def render_header(fm: FontManager, cfg: dict[str, Any], data: dict[str, Any], icons: dict[str, Any], avatar: Image.Image) -> str:
    W, H = 1280, 380
    svg = SvgBuilder(fm, W, H)
    cx, cy = 195.0, 190.0

    # Avatar PNG base64
    av_resized = avatar.resize((200, 200), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    av_resized.save(buf, format="PNG")
    av_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    # Sample ~450 tiles inside circle
    grid_n = 24
    tile_img = avatar.resize((grid_n, grid_n), Image.Resampling.BILINEAR)
    tile_size = 180.0 / grid_n
    rng = random.Random(7)
    tiles_svg: list[str] = []
    for row in range(grid_n):
        for col in range(grid_n):
            tx = cx - 90 + col * tile_size
            ty = cy - 90 + row * tile_size
            dist = math.hypot((tx + tile_size / 2) - cx, (ty + tile_size / 2) - cy)
            if dist <= 88:
                r, g, b = tile_img.getpixel((col, row))
                dx = rng.randint(-120, 120)
                dy = rng.randint(-120, 120)
                rot = rng.randint(-180, 180)
                delay = round((row * 0.03 + col * 0.02) % 1.2, 2)
                tiles_svg.append(
                    f'<rect class="av-tile" x="{tx:.1f}" y="{ty:.1f}" width="{tile_size - 0.6:.1f}" '
                    f'height="{tile_size - 0.6:.1f}" rx="1.5" fill="#{r:02X}{g:02X}{b:02X}" '
                    f'style="--dx:{dx}px;--dy:{dy}px;--r:{rot}deg;animation-delay:{delay}s"/>'
                )

    svg.defs.append(
        f'<clipPath id="avClip"><circle cx="{cx}" cy="{cy}" r="88"/></clipPath>'
        f'<linearGradient id="ringGrad" x1="0%" y1="0%" x2="100%" y2="100%">'
        f'<stop offset="0%" stop-color="{TANGERINE}"/>'
        f'<stop offset="50%" stop-color="{BUTTER}"/>'
        f'<stop offset="100%" stop-color="{SAGE}"/></linearGradient>'
        f'<linearGradient id="scanGrad" x1="0%" y1="0%" x2="100%" y2="0%">'
        f'<stop offset="0%" stop-color="{TEXT}" stop-opacity="0"/>'
        f'<stop offset="50%" stop-color="{TEXT}" stop-opacity="0.45"/>'
        f'<stop offset="100%" stop-color="{TEXT}" stop-opacity="0"/></linearGradient>'
    )

    svg.styles.append(
        """
        .ring-spin{transform-origin:195px 190px;animation:spin 12s linear infinite}
        .orbit-spin{transform-origin:195px 190px;animation:spin 24s linear infinite}
        .orbit-counter{animation:spinRev 24s linear infinite}
        @keyframes spin{to{transform:rotate(360deg)}}
        @keyframes spinRev{to{transform:rotate(-360deg)}}
        .av-tile{transform-box:fill-box;transform-origin:center;animation:tileCycle 14s ease-in-out infinite}
        @keyframes tileCycle{
          0%,8%{opacity:0;transform:translate(var(--dx),var(--dy)) rotate(var(--r)) scale(0.3)}
          22%,76%{opacity:1;transform:translate(0,0) rotate(0deg) scale(1)}
          88%,100%{opacity:0;transform:translate(var(--dx),var(--dy)) rotate(var(--r)) scale(0.3)}
        }
        .av-photo{animation:photoFade 14s ease-in-out infinite}
        @keyframes photoFade{
          0%,26%{opacity:0}
          36%,72%{opacity:1}
          82%,100%{opacity:0}
        }
        .av-scan{animation:scanSweep 14s ease-in-out infinite}
        @keyframes scanSweep{
          0%,38%{opacity:0;transform:translateX(-190px)}
          44%{opacity:1}
          56%{opacity:1;transform:translateX(190px)}
          60%,100%{opacity:0;transform:translateX(190px)}
        }
        .cursor-blink{animation:blink 1s steps(1) infinite}
        @keyframes blink{0%,49%{opacity:1}50%,100%{opacity:0}}
        .role-0{animation:role0 16s infinite}
        .role-1{animation:role1 16s infinite}
        .role-2{animation:role2 16s infinite}
        .role-3{animation:role3 16s infinite}
        @keyframes role0{0%,22%{opacity:1}25%,97%{opacity:0}100%{opacity:1}}
        @keyframes role1{0%,24%{opacity:0}26%,47%{opacity:1}50%,100%{opacity:0}}
        @keyframes role2{0%,49%{opacity:0}51%,72%{opacity:1}75%,100%{opacity:0}}
        @keyframes role3{0%,74%{opacity:0}76%,97%{opacity:1}100%{opacity:0}}
        """
    )

    if STATIC:
        svg.styles.append(".av-tile{opacity:0 !important} .av-photo{opacity:1 !important} .role-0{opacity:1 !important} .role-1,.role-2,.role-3{opacity:0 !important}")

    # 52 radial bars showing weekly contributions
    weekly_totals = [sum(d["count"] for d in w) for w in data["weeks"][-52:]]
    max_w = max(1, max(weekly_totals))
    bars_svg: list[str] = []
    for i, wt in enumerate(weekly_totals):
        angle = (i / 52.0) * 2 * math.pi - math.pi / 2
        r0 = 104.0
        r1 = r0 + 6 + 22 * (wt / max_w)
        x1, y1 = cx + r0 * math.cos(angle), cy + r0 * math.sin(angle)
        x2, y2 = cx + r1 * math.cos(angle), cy + r1 * math.sin(angle)
        col = heat_color(wt, max_w)
        bars_svg.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{col}" stroke-width="3.2" stroke-linecap="round"/>'
        )
    svg.body.append("<g>" + "\n".join(bars_svg) + "</g>")

    # Spinning gradient ring + dashed orbit circle
    svg.body.append(
        f'<circle class="ring-spin" cx="{cx}" cy="{cy}" r="95" stroke="url(#ringGrad)" stroke-width="3.5" stroke-dasharray="140 24 80 24"/>'
        f'<circle cx="{cx}" cy="{cy}" r="145" stroke="{BORDER}" stroke-width="1.2" stroke-dasharray="5 6"/>'
    )

    # 8 orbiting tech logos
    orbit_skills = cfg.get("orbit_skills", [])[:8]
    orbit_items: list[str] = []
    for i, slug in enumerate(orbit_skills):
        ang = (i / max(1, len(orbit_skills))) * 2 * math.pi
        ox = cx + 145 * math.cos(ang)
        oy = cy + 145 * math.sin(ang)
        orbit_items.append(
            f'<g transform="translate({ox:.1f},{oy:.1f})">'
            f'<g class="orbit-counter" style="transform-origin:0 0">'
            f'<circle cx="0" cy="0" r="15" fill="{SURFACE}" stroke="{BORDER}" stroke-width="1.2"/>'
            + icon_path_svg(icons, slug, -8, -8, 16)
            + "</g></g>"
        )
    svg.body.append('<g class="orbit-spin">' + "\n".join(orbit_items) + "</g>")

    # Avatar mosaic + photo + scan sweep
    svg.body.append(
        f'<g clip-path="url(#avClip)">'
        f'<circle cx="{cx}" cy="{cy}" r="88" fill="{SURFACE}"/>'
        + "\n".join(tiles_svg)
        + f'<image class="av-photo" href="data:image/png;base64,{av_b64}" x="{cx - 88}" y="{cy - 88}" width="176" height="176"/>'
        + f'<rect class="av-scan" x="{cx - 95}" y="{cy - 95}" width="44" height="190" fill="url(#scanGrad)" transform="rotate(18 {cx} {cy})"/>'
        + "</g>"
    )

    # Status bubble
    status = cfg.get("status", "Building")
    st_w = fm.measure(status, "mono", 11) + 28
    sbx, sby = cx + 32, cy + 70
    svg.body.append(
        f'<rect x="{sbx:.1f}" y="{sby:.1f}" width="{st_w:.1f}" height="24" rx="12" fill="{SURFACE}" stroke="{BORDER}" stroke-width="1.2"/>'
        f'<circle cx="{sbx + 12:.1f}" cy="{sby + 12:.1f}" r="4" fill="{SAGE}"/>'
        + svg.mono(sbx + 21, sby + 15.5, status, size=11, fill=TEXT)
    )

    # Right side: whoami, Name (Bricolage 800 @ 70px), cycling 4 roles, info lines, stats
    rx = 395.0
    svg.body.append(svg.mono(rx, 58, "github $ whoami", size=14, fill=DATA))
    svg.body.append(sample_pill(svg, W - 26, 38, data["is_sample"]))
    svg.body.append(svg.text(rx, 128, cfg["name"], font_key="b800", size=70, fill=TEXT))

    # 4 cycling roles with tangerine block cursor
    roles = (cfg.get("roles") or ["Software Engineer"])[:4]
    while len(roles) < 4:
        roles.append(roles[0])
    svg.body.append(svg.mono(rx, 166, ">", size=18, fill=TANGERINE))
    for i, role in enumerate(roles):
        rw = fm.measure(role, "mono", 18)
        svg.body.append(
            f'<g class="role-{i}">'
            + svg.mono(rx + 20, 166, role, size=18, fill=BUTTER)
            + f'<rect class="cursor-blink" x="{rx + 26 + rw:.1f}" y="150" width="10" height="20" rx="2" fill="{TANGERINE}"/>'
            + "</g>"
        )

    # Info lines with small drawn icons
    info_items = [
        ("pin", cfg["location"], TANGERINE),
        ("cap", cfg["college"], BUTTER),
        ("spark", f'Learning: {cfg["learning"]}', SAGE),
    ]
    iy = 206.0
    for kind, label, col in info_items:
        if kind == "pin":
            ic = f'<path d="M{rx+8} {iy-11}a5 5 0 0 1 5 5c0 4-5 8-5 8s-5-4-5-8a5 5 0 0 1 5-5zm0 3a2 2 0 1 0 0 4 2 2 0 0 0 0-4z" fill="{col}"/>'
        elif kind == "cap":
            ic = f'<path d="M{rx+1} {iy-7}l7-3.5 7 3.5-7 3.5-7-3.5zm2 3v3.5c0 1.5 2.2 2.5 5 2.5s5-1 5-2.5V{iy-4}l-5 2.5-5-2.5z" fill="{col}"/>'
        else:
            ic = f'<path d="M{rx+8} {iy-12}l1.8 4.2 4.2 1.8-4.2 1.8-1.8 4.2-1.8-4.2-4.2-1.8 4.2-1.8z" fill="{col}"/>'
        svg.body.append(ic + svg.text(rx + 26, iy, label, font_key="b500", size=15, fill=TEXT))
        iy += 28

    # Bottom 4 stat pills
    stats = [
        ("Followers", str(data["followers"]), TANGERINE),
        ("Total Stars", str(data["stars"]), BUTTER),
        ("Repositories", str(data["repos"]), SAGE),
        ("Yearly Contribs", str(data["total_contributions"]), BLUSH),
    ]
    sx = rx
    for label, val, col in stats:
        pw = 198.0
        svg.body.append(
            f'<rect x="{sx:.1f}" y="294" width="{pw}" height="56" rx="12" fill="{SURFACE}" stroke="{BORDER}" stroke-width="1.2"/>'
            f'<circle cx="{sx + 18:.1f}" cy="314" r="4" fill="{col}"/>'
            + svg.mono(sx + 28, 318, label, size=11.5, fill=MUTED)
            + svg.text(sx + 18, 340, val, font_key="b700", size=20, fill=TEXT)
        )
        sx += pw + 16

    return svg.render()


# ---------------------------------------------------------------------------
# Card 2: About as a Chat App (1280 x 520)
# ---------------------------------------------------------------------------
def render_about(fm: FontManager, cfg: dict[str, Any], avatar: Image.Image) -> str:
    W, H = 1280, 520
    svg = SvgBuilder(fm, W, H)

    av_mini = avatar.resize((44, 44), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    av_mini.save(buf, format="PNG")
    av_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    svg.defs.append('<clipPath id="miniAv"><circle cx="48" cy="40" r="20"/></clipPath>')
    svg.styles.append(
        """
        .dot-pulse{animation:dotPulse 2s ease-in-out infinite}
        @keyframes dotPulse{0%,100%{opacity:1}50%{opacity:0.4}}
        .tdot{animation:tdot 1s infinite}
        .tdot2{animation:tdot 1s .18s infinite}
        .tdot3{animation:tdot 1s .36s infinite}
        @keyframes tdot{0%,60%,100%{transform:translateY(0)}30%{transform:translateY(-4px)}}
        """
    )

    # Top bar
    svg.body.append(
        f'<rect x="1.5" y="1.5" width="{W-3}" height="74" rx="16" fill="{SURFACE}"/>'
        f'<line x1="1" y1="76" x2="{W-1}" y2="76" stroke="{BORDER}" stroke-width="1.2"/>'
        f'<image clip-path="url(#miniAv)" href="data:image/png;base64,{av_b64}" x="28" y="20" width="40" height="40"/>'
        f'<circle cx="62" cy="54" r="5.5" fill="{SAGE}" stroke="{SURFACE}" stroke-width="2" class="dot-pulse"/>'
        + svg.text(84, 37, cfg["name"], font_key="b700", size=17, fill=TEXT)
        + svg.mono(84, 57, "online · usually replies in a commit", size=12, fill=SAGE)
        + svg.mono(W - 30, 46, "ABOUT // CHAT", size=12, fill=MUTED, anchor="end")
    )

    msgs = cfg.get("chat", [])[:8]
    y = 96.0
    for idx, m in enumerate(msgs):
        is_me = m["from"] == "me"
        txt = m["text"]
        tw = fm.measure(txt, "b500", 14.5)
        bw = min(660.0, tw + 36)
        bh = 40.0
        bx = (W - 36 - bw) if is_me else 36.0
        fill = TANGERINE if is_me else "#1D2026"
        tfill = BG if is_me else TEXT

        # Typing indicator & bubble timing on 22s loop
        t_start = idx * 2.1
        t_show = t_start + 0.9
        p0 = (t_start / 22.0) * 100
        p1 = ((t_start + 0.2) / 22.0) * 100
        p2 = (t_show / 22.0) * 100
        p3 = ((t_show + 0.3) / 22.0) * 100
        svg.styles.append(
            f"@keyframes typ{idx}{{0%,{p0:.1f}%{{opacity:0}}{p1:.1f}%,{p2:.1f}%{{opacity:1}}{p3:.1f}%,100%{{opacity:0}}}}"
            f"@keyframes msg{idx}{{0%,{p2:.1f}%{{opacity:0;transform:translateY(6px)}}{p3:.1f}%,92%{{opacity:1;transform:translateY(0)}}96%,100%{{opacity:0}}}}"
            f".typ-{idx}{{animation:typ{idx} 22s infinite}}"
            f".msg-{idx}{{animation:msg{idx} 22s infinite}}"
        )
        if STATIC:
            svg.styles.append(f".typ-{idx}{{opacity:0 !important}} .msg-{idx}{{opacity:1 !important;transform:none !important}}")

        tx_dot = (W - 36 - 62) if is_me else 36.0
        svg.body.append(
            f'<g class="typ-{idx}">'
            f'<rect x="{tx_dot:.1f}" y="{y:.1f}" width="62" height="34" rx="17" fill="#1D2026" stroke="{BORDER}" stroke-width="1"/>'
            f'<circle class="tdot" cx="{tx_dot+19:.1f}" cy="{y+17:.1f}" r="3.5" fill="{MUTED}"/>'
            f'<circle class="tdot2" cx="{tx_dot+31:.1f}" cy="{y+17:.1f}" r="3.5" fill="{MUTED}"/>'
            f'<circle class="tdot3" cx="{tx_dot+43:.1f}" cy="{y+17:.1f}" r="3.5" fill="{MUTED}"/>'
            "</g>"
        )
        svg.body.append(
            f'<g class="msg-{idx}">'
            f'<rect x="{bx:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh}" rx="16" fill="{fill}"/>'
            + svg.text(bx + 18, y + 25, txt, font_key="b500", size=14.5, fill=tfill)
            + "</g>"
        )
        y += 51.0

    return svg.render()


# ---------------------------------------------------------------------------
# Card 3: Tech Stack — 36 tools on 3 tilted 3D rings (1280 x 430)
# ---------------------------------------------------------------------------
def render_tech_stack(fm: FontManager, cfg: dict[str, Any], icons: dict[str, Any]) -> str:
    W, H = 1280, 430
    svg = SvgBuilder(fm, W, H)

    svg.defs.append(
        f'<radialGradient id="creamBall" cx="35%" cy="30%" r="70%">'
        f'<stop offset="0%" stop-color="#FFFFFF"/>'
        f'<stop offset="55%" stop-color="#EFE8DC"/>'
        f'<stop offset="100%" stop-color="#B7AD9E"/></radialGradient>'
        f'<filter id="ballShadow" x="-25%" y="-25%" width="150%" height="150%">'
        f'<feDropShadow dx="0" dy="6" stdDeviation="4" flood-color="#000000" flood-opacity="0.55"/></filter>'
    )

    svg.body.append(svg.mono(28, 34, "TECH STACK // 36 TOOLS IN ORBIT", size=13, fill=DATA))

    rings = cfg.get("tech_rings", [])[:3]
    centers = [(230.0, 238.0, -14.0, 1), (640.0, 238.0, 12.0, -1), (1050.0, 238.0, -14.0, 1)]
    rx, ry = 165.0, 62.0

    for r_idx, (ring, (cx, cy, tilt, direction)) in enumerate(zip(rings, centers)):
        col = ring["color"]
        svg.body.append(svg.mono(cx, 72, ring["title"], size=12.5, fill=col, anchor="middle"))

        # Ring track
        svg.body.append(
            f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" '
            f'transform="rotate({tilt} {cx} {cy})" stroke="{col}" stroke-opacity="0.32" stroke-width="1.5" stroke-dasharray="6 5"/>'
        )
        # Center core badge
        core_svg = (
            f'<circle cx="{cx}" cy="{cy}" r="30" fill="{SURFACE}" stroke="{col}" stroke-width="1.6"/>'
            + svg.mono(cx, cy + 4, f"0{r_idx+1}", size=14, fill=col, anchor="middle")
        )

        items = ring["items"][:12]
        n = len(items)
        back_layer: list[str] = []
        front_layer: list[str] = []
        steps = 24
        dur = 18

        for i, slug in enumerate(items):
            phase0 = (i / max(1, n)) * 2 * math.pi
            rad_tilt = math.radians(tilt)
            cos_t, sin_t = math.cos(rad_tilt), math.sin(rad_tilt)

            vals_pos: list[str] = []
            vals_scale: list[str] = []
            vals_op_back: list[str] = []
            vals_op_front: list[str] = []

            for s in range(steps + 1):
                frac = s / steps
                ang = phase0 + direction * frac * 2 * math.pi
                lx = rx * math.cos(ang)
                ly = ry * math.sin(ang)
                px = cx + lx * cos_t - ly * sin_t
                py = cy + lx * sin_t + ly * cos_t
                depth = math.sin(ang)  # -1 back, +1 front
                sc = 0.72 + 0.36 * ((depth + 1) / 2)
                op = 0.45 + 0.55 * ((depth + 1) / 2)
                vals_pos.append(f"{px:.1f},{py:.1f}")
                vals_scale.append(f"{sc:.3f}")
                vals_op_back.append(f"{op:.2f}" if depth < 0 else "0")
                vals_op_front.append(f"{op:.2f}" if depth >= 0 else "0")

            ic = icons.get(slug, {"hex": "#18181B", "path": ""})
            brand_col = darken_hex(ic.get("hex", "#18181B"))
            ball_inner = (
                f'<circle cx="0" cy="0" r="20" fill="url(#creamBall)" stroke="#FFFFFF" stroke-opacity="0.5" stroke-width="1" filter="url(#ballShadow)"/>'
                f'<ellipse cx="-6" cy="-8" rx="7" ry="4" fill="#FFFFFF" opacity="0.65" transform="rotate(-25 -6 -8)"/>'
                + icon_path_svg(icons, slug, -10, -10, 20, fill=brand_col)
            )

            if STATIC:
                x0, y0 = vals_pos[0].split(",")
                sc0 = vals_scale[0]
                is_front = float(vals_op_front[0]) > 0
                node = f'<g transform="translate({x0},{y0}) scale({sc0})" opacity="{vals_op_front[0] if is_front else vals_op_back[0]}">{ball_inner}</g>'
                (front_layer if is_front else back_layer).append(node)
            else:
                anim_tr = f'<animateTransform attributeName="transform" type="translate" values="{";".join(vals_pos)}" dur="{dur}s" repeatCount="indefinite"/>'
                anim_sc = f'<animateTransform attributeName="transform" type="scale" additive="sum" values="{";".join(vals_scale)}" dur="{dur}s" repeatCount="indefinite"/>'
                back_layer.append(
                    f'<g>{anim_tr}{anim_sc}'
                    f'<animate attributeName="opacity" values="{";".join(vals_op_back)}" dur="{dur}s" repeatCount="indefinite"/>'
                    f'{ball_inner}</g>'
                )
                front_layer.append(
                    f'<g>{anim_tr}{anim_sc}'
                    f'<animate attributeName="opacity" values="{";".join(vals_op_front)}" dur="{dur}s" repeatCount="indefinite"/>'
                    f'{ball_inner}</g>'
                )

        svg.body.append("<g>" + "\n".join(back_layer) + "</g>")
        svg.body.append(core_svg)
        svg.body.append("<g>" + "\n".join(front_layer) + "</g>")

    return svg.render()


# ---------------------------------------------------------------------------
# Card 4a: GitHub Stats Isometric 3D Bars + Gold Rank Coin (630 x 340)
# ---------------------------------------------------------------------------
def render_stats_half(fm: FontManager, data: dict[str, Any]) -> str:
    W, H = 630, 340
    svg = SvgBuilder(fm, W, H)
    svg.body.append(svg.mono(24, 34, "GITHUB STATS // ISOMETRIC", size=12.5, fill=DATA))

    metrics = [
        ("Commits", data["commits"], TANGERINE),
        ("PRs", data["prs"], BUTTER),
        ("Issues", data["issues"], SAGE),
        ("Stars", data["stars"], BLUSH),
        ("Repos", data["repos"], DATA),
    ]
    max_log = max(1.0, max(math.log10(m[1] + 1) for m in metrics))
    floor_y = 266.0

    svg.styles.append(
        """
        .iso-bar{transform-box:fill-box;transform-origin:bottom center;animation:barGrow 1.2s ease-out both}
        @keyframes barGrow{from{transform:scaleY(0.05);opacity:0}to{transform:scaleY(1);opacity:1}}
        .coin-flip{transform-box:fill-box;transform-origin:center;animation:coinFlip 6s ease-in-out infinite}
        @keyframes coinFlip{0%,72%{transform:scaleX(1)}84%{transform:scaleX(0.08)}96%,100%{transform:scaleX(1)}}
        """
    )

    for i, (label, val, col) in enumerate(metrics):
        bx = 52.0 + i * 74.0
        bh = 26.0 + 145.0 * (math.log10(val + 1) / max_log)
        top_y = floor_y - bh
        w, d = 30.0, 14.0
        # Front, Right, Top isometric faces
        front = f"M{bx},{top_y} h{w} v{bh} h-{w} Z"
        side = f"M{bx+w},{top_y} l{d},-{d*0.6} v{bh} l-{d},{d*0.6} Z"
        top = f"M{bx},{top_y} l{d},-{d*0.6} h{w} l-{d},{d*0.6} Z"
        svg.body.append(
            f'<g class="iso-bar" style="animation-delay:{i*0.12:.2f}s">'
            f'<path d="{front}" fill="{col}" fill-opacity="0.88"/>'
            f'<path d="{side}" fill="{col}" fill-opacity="0.58"/>'
            f'<path d="{top}" fill="{col}"/>'
            + svg.mono(bx + w / 2 + 4, top_y - 14, str(val), size=12, fill=TEXT, anchor="middle")
            + "</g>"
            + svg.mono(bx + w / 2, floor_y + 22, label, size=11, fill=MUTED, anchor="middle")
        )

    # Gold 3D Rank Coin
    score = data["commits"] * 0.4 + data["prs"] * 4 + data["stars"] * 2 + data["followers"] * 1.5
    rank = "S" if score > 1500 else "A+" if score > 900 else "A" if score > 550 else "A-" if score > 300 else "B+" if score > 150 else "B"
    svg.defs.append(
        f'<radialGradient id="goldCoin" cx="35%" cy="30%" r="70%">'
        f'<stop offset="0%" stop-color="#FFF4C2"/>'
        f'<stop offset="50%" stop-color="{BUTTER}"/>'
        f'<stop offset="100%" stop-color="#B87A14"/></radialGradient>'
    )
    cx, cy = 516.0, 168.0
    svg.body.append(
        f'<g class="coin-flip">'
        f'<circle cx="{cx+5}" cy="{cy+4}" r="60" fill="#8A5A0B"/>'
        f'<circle cx="{cx}" cy="{cy}" r="60" fill="url(#goldCoin)" stroke="#FFF2B2" stroke-width="2.5"/>'
        f'<circle cx="{cx}" cy="{cy}" r="49" fill="none" stroke="#8A5A0B" stroke-width="1.5" stroke-dasharray="4 3"/>'
        + svg.text(cx, cy + 16, rank, font_key="b800", size=46, fill=BG, anchor="middle")
        + "</g>"
        + svg.mono(cx, cy + 84, "OVERALL RANK", size=11, fill=MUTED, anchor="middle")
    )
    return svg.render()


# ---------------------------------------------------------------------------
# Card 4b: Most Used Languages 3D Donut (630 x 340)
# ---------------------------------------------------------------------------
def render_languages_half(fm: FontManager, data: dict[str, Any]) -> str:
    W, H = 630, 340
    svg = SvgBuilder(fm, W, H)
    svg.body.append(svg.mono(24, 34, "MOST USED LANGUAGES // 3D DONUT", size=12.5, fill=DATA))

    svg.styles.append(
        """
        .top-slice{animation:liftSlice 4s ease-in-out infinite}
        @keyframes liftSlice{0%,100%{transform:translateY(0)}50%{transform:translateY(-10px)}}
        """
    )

    langs = data["languages"][:5]
    cx, cy = 185.0, 180.0
    rx, ry = 112.0, 68.0
    irx, iry = 56.0, 34.0
    depth = 22.0

    start_deg = -90.0
    for idx, lang in enumerate(langs):
        sweep = max(4.0, (lang["pct"] / 100.0) * 360.0)
        end_deg = start_deg + sweep
        a1, a2 = math.radians(start_deg), math.radians(end_deg)
        large = 1 if sweep > 180 else 0

        ox1, oy1 = cx + rx * math.cos(a1), cy + ry * math.sin(a1)
        ox2, oy2 = cx + rx * math.cos(a2), cy + ry * math.sin(a2)
        ix1, iy1 = cx + irx * math.cos(a1), cy + iry * math.sin(a1)
        ix2, iy2 = cx + irx * math.cos(a2), cy + iry * math.sin(a2)

        top_path = (
            f"M{ox1:.1f},{oy1:.1f} A{rx},{ry} 0 {large} 1 {ox2:.1f},{oy2:.1f} "
            f"L{ix2:.1f},{iy2:.1f} A{irx},{iry} 0 {large} 0 {ix1:.1f},{iy1:.1f} Z"
        )
        # Extruded outer front wall
        wall_path = (
            f"M{ox1:.1f},{oy1:.1f} A{rx},{ry} 0 {large} 1 {ox2:.1f},{oy2:.1f} "
            f"L{ox2:.1f},{oy2+depth:.1f} A{rx},{ry} 0 {large} 0 {ox1:.1f},{oy1+depth:.1f} Z"
        )
        cls = ' class="top-slice"' if idx == 0 else ""
        svg.body.append(
            f"<g{cls}>"
            f'<path d="{wall_path}" fill="{lang["color"]}" fill-opacity="0.55"/>'
            f'<path d="{top_path}" fill="{lang["color"]}" stroke="{BG}" stroke-width="1.5"/>'
            "</g>"
        )
        start_deg = end_deg

    # Legend on the right
    ly = 104.0
    for lang in langs:
        svg.body.append(
            f'<rect x="348" y="{ly-10:.1f}" width="12" height="12" rx="3" fill="{lang["color"]}"/>'
            + svg.text(370, ly, lang["name"], font_key="b700", size=15, fill=TEXT)
            + svg.mono(596, ly, f'{lang["pct"]:.1f}%', size=14, fill=DATA, anchor="end")
            + f'<rect x="370" y="{ly+8:.1f}" width="226" height="5" rx="2.5" fill="{SURFACE}"/>'
            + f'<rect x="370" y="{ly+8:.1f}" width="{226 * lang["pct"]/100:.1f}" height="5" rx="2.5" fill="{lang["color"]}"/>'
        )
        ly += 44.0

    return svg.render()


# ---------------------------------------------------------------------------
# Card 5: Streak Card (1280 x 230)
# ---------------------------------------------------------------------------
def render_streak(fm: FontManager, data: dict[str, Any]) -> str:
    W, H = 1280, 230
    svg = SvgBuilder(fm, W, H)
    st = compute_streaks(data["weeks"])

    svg.styles.append(
        """
        .flame{transform-box:fill-box;transform-origin:bottom center;animation:flicker 1.4s ease-in-out infinite}
        @keyframes flicker{0%,100%{transform:scale(1) rotate(-2deg)}50%{transform:scale(1.08) rotate(3deg)}}
        """
    )

    cols = [213.0, 640.0, 1066.0]
    svg.body.append(
        f'<line x1="426" y1="34" x2="426" y2="196" stroke="{BORDER}" stroke-width="1.5"/>'
        f'<line x1="853" y1="34" x2="853" y2="196" stroke="{BORDER}" stroke-width="1.5"/>'
    )

    # Left: Total
    svg.body.append(
        svg.mono(cols[0], 54, "TOTAL CONTRIBUTIONS", size=12.5, fill=DATA, anchor="middle")
        + svg.text(cols[0], 130, f'{st["total"]:,}', font_key="b800", size=54, fill=TEXT, anchor="middle")
        + svg.mono(cols[0], 172, st["total_range"], size=12, fill=MUTED, anchor="middle")
    )

    # Center: Current streak + progress ring + flame
    cx, cy = cols[1], 112.0
    r = 58.0
    circ = 2 * math.pi * r
    pct = min(1.0, st["current"] / max(1, st["longest"]))
    dash = circ * pct
    svg.body.append(
        f'<circle cx="{cx}" cy="{cy}" r="{r}" stroke="{SURFACE}" stroke-width="7"/>'
        f'<circle cx="{cx}" cy="{cy}" r="{r}" stroke="{TANGERINE}" stroke-width="7" '
        f'stroke-dasharray="{dash:.1f} {circ:.1f}" stroke-linecap="round" transform="rotate(-90 {cx} {cy})"/>'
        f'<g transform="translate({cx-11},{cy-76})"><g class="flame">'
        f'<path d="M11 0 C15 7, 22 11, 22 18 A11 11 0 1 1 0 18 C0 12, 6 9, 8 4 C9 8, 12 9, 11 0 Z" fill="{TANGERINE}"/>'
        f'<path d="M11 9 C13 13, 16 15, 16 19 A5 5 0 1 1 6 19 C6 15, 9 14, 11 9 Z" fill="{BUTTER}"/>'
        f'</g></g>'
        + svg.text(cx, cy + 16, str(st["current"]), font_key="b800", size=44, fill=BUTTER, anchor="middle")
        + svg.mono(cx, 192, "CURRENT STREAK", size=12, fill=TANGERINE, anchor="middle")
        + svg.mono(cx, 212, st["current_range"], size=11.5, fill=MUTED, anchor="middle")
    )

    # Right: Longest
    svg.body.append(
        svg.mono(cols[2], 54, "LONGEST STREAK", size=12.5, fill=DATA, anchor="middle")
        + svg.text(cols[2], 130, f'{st["longest"]} days', font_key="b800", size=48, fill=SAGE, anchor="middle")
        + svg.mono(cols[2], 172, st["longest_range"], size=12, fill=MUTED, anchor="middle")
    )
    return svg.render()


# ---------------------------------------------------------------------------
# Card 6: Contribution Tetris (1280 x 320)
# ---------------------------------------------------------------------------
def render_tetris(fm: FontManager, data: dict[str, Any]) -> str:
    W, H = 1280, 320
    svg = SvgBuilder(fm, W, H)
    weeks = data["weeks"][-53:]
    all_counts = [d["count"] for w in weeks for d in w]
    max_c = max(1, max(all_counts))

    ox, oy = 96.0, 96.0
    cell, gap = 17.0, 4.0
    step = cell + gap
    grid_w = len(weeks) * step

    svg.defs.append(
        f'<linearGradient id="sweepGrad" x1="0%" y1="0%" x2="100%" y2="0%">'
        f'<stop offset="0%" stop-color="#FFFFFF" stop-opacity="0"/>'
        f'<stop offset="50%" stop-color="#FFFFFF" stop-opacity="0.35"/>'
        f'<stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/></linearGradient>'
        f'<mask id="gridMask"><rect x="{ox}" y="{oy}" width="{grid_w}" height="{7*step}" fill="white"/></mask>'
    )

    svg.styles.append(
        f"""
        .crane-x{{animation:craneRide 16s linear infinite}}
        @keyframes craneRide{{
          0%{{transform:translateX(0px)}}
          58%{{transform:translateX({grid_w - step:.1f}px)}}
          78%,100%{{transform:translateX(0px)}}
        }}
        .sweep-bar{{animation:tetrisSweep 16s ease-in-out infinite}}
        @keyframes tetrisSweep{{0%,58%{{transform:translateX(-180px);opacity:0}}64%{{opacity:1}}74%{{transform:translateX({grid_w+120:.1f}px);opacity:1}}76%,100%{{opacity:0}}}}
        .today-pulse{{animation:todayPulse 1.6s ease-in-out infinite}}
        @keyframes todayPulse{{0%,100%{{stroke:{TEXT};stroke-width:2}}50%{{stroke:{TANGERINE};stroke-width:3}}}}
        """
    )

    svg.body.append(
        svg.mono(28, 34, "CONTRIBUTION TETRIS // 53x7 YEAR GRID", size=13, fill=DATA)
        + sample_pill(svg, W - 28, 18, data["is_sample"])
    )

    # Gantry rail
    svg.body.append(
        f'<line x1="{ox-12}" y1="54" x2="{ox+grid_w+12}" y2="54" stroke="{BORDER}" stroke-width="4" stroke-linecap="round"/>'
        f'<g class="crane-x">'
        f'<rect x="{ox-6}" y="46" width="28" height="14" rx="4" fill="{BUTTER}"/>'
        f'<line x1="{ox+8}" y1="60" x2="{ox+8}" y2="78" stroke="{MUTED}" stroke-width="2"/>'
        f'<path d="M{ox+2} 78 h12 l3 6 M{ox+2} 78 l-3 6" stroke="{TEXT}" stroke-width="2" fill="none"/>'
        f'<rect x="{ox+2}" y="80" width="12" height="12" rx="2" fill="{TANGERINE}"/>'
        f'</g>'
    )

    # Weekday labels
    for wd, lbl in [(1, "Mon"), (3, "Wed"), (5, "Fri")]:
        svg.body.append(svg.mono(ox - 14, oy + wd * step + 13, lbl, size=11, fill=MUTED, anchor="end"))

    # Month labels + busiest day
    last_m = ""
    busiest = (0, 0, -1, "")
    today_str = dt.date.today().isoformat()
    cells_svg: list[str] = []

    for wi, w in enumerate(weeks):
        if w:
            m_lbl = dt.date.fromisoformat(w[0]["date"]).strftime("%b")
            if m_lbl != last_m:
                svg.body.append(svg.mono(ox + wi * step, oy - 8, m_lbl, size=10.5, fill=MUTED))
                last_m = m_lbl
        p_drop = (wi / max(1, len(weeks))) * 56.0
        p_land = p_drop + 4.0
        if wi in (0, 13, 26, 39, 52):
            pass
        svg.styles.append(
            f"@keyframes col{wi}{{0%,{p_drop:.1f}%{{opacity:0;transform:translateY(-28px)}}"
            f"{p_land:.1f}%,78%{{opacity:1;transform:translateY(0)}}"
            f"85%{{opacity:1;transform:scale(1.18)}}92%,100%{{opacity:0;transform:scale(0.1)}}}}"
            f".tcol-{wi}{{transform-box:fill-box;transform-origin:center;animation:col{wi} 16s ease-out infinite}}"
        )
        if STATIC:
            svg.styles.append(f".tcol-{wi}{{opacity:1 !important;transform:none !important}}")

        for di, d in enumerate(w):
            cx_r = ox + wi * step
            cy_r = oy + di * step
            col = heat_color(d["count"], max_c)
            is_today = d["date"] == today_str
            cls = f"tcol-{wi}" + (" today-pulse" if is_today else "")
            cells_svg.append(
                f'<rect class="{cls}" x="{cx_r:.1f}" y="{cy_r:.1f}" width="{cell}" height="{cell}" rx="3.5" fill="{col}"/>'
            )
            if d["count"] > busiest[2]:
                busiest = (wi, di, d["count"], d["date"])

    svg.body.append("<g>" + "\n".join(cells_svg) + "</g>")
    svg.body.append(
        f'<g mask="url(#gridMask)"><rect class="sweep-bar" x="{ox}" y="{oy}" width="110" height="{7*step}" fill="url(#sweepGrad)" transform="skewX(-18)"/></g>'
    )

    # Busiest day tooltip
    b_x = ox + busiest[0] * step + cell / 2
    b_y = oy + busiest[1] * step
    tip = f'Peak: {busiest[2]} on {busiest[3]}'
    tw = fm.measure(tip, "mono", 10.5) + 18
    tx = min(W - tw - 24, max(24.0, b_x - tw / 2))
    ty = max(64.0, b_y - 30)
    svg.body.append(
        f'<rect x="{tx:.1f}" y="{ty:.1f}" width="{tw:.1f}" height="22" rx="6" fill="{SURFACE}" stroke="{TANGERINE}" stroke-width="1.2"/>'
        + svg.mono(tx + tw / 2, ty + 14.5, tip, size=10.5, fill=TEXT, anchor="middle")
    )

    # Less -> More legend
    lx = W - 210.0
    svg.body.append(svg.mono(lx - 10, 286, "Less", size=11, fill=MUTED, anchor="end"))
    for i, hc in enumerate(HEAT):
        svg.body.append(f'<rect x="{lx + i*20:.1f}" y="274" width="14" height="14" rx="3" fill="{hc}"/>')
    svg.body.append(svg.mono(lx + len(HEAT) * 20 + 6, 286, "More", size=11, fill=MUTED))
    return svg.render()


# ---------------------------------------------------------------------------
# Card 7: 60-Day Activity 3D Extruded Ribbon (1280 x 320)
# ---------------------------------------------------------------------------
def render_activity_ribbon(fm: FontManager, data: dict[str, Any]) -> str:
    W, H = 1280, 320
    svg = SvgBuilder(fm, W, H)
    days = [d for w in data["weeks"] for d in w if d["date"] <= dt.date.today().isoformat()][-60:]
    max_c = max(1, max(d["count"] for d in days))

    svg.defs.append(
        f'<linearGradient id="ribbonFront" x1="0%" y1="0%" x2="0%" y2="100%">'
        f'<stop offset="0%" stop-color="{TANGERINE}" stop-opacity="0.9"/>'
        f'<stop offset="100%" stop-color="{SURFACE}" stop-opacity="0.2"/></linearGradient>'
    )
    svg.body.append(svg.mono(28, 34, "CONTRIBUTION ACTIVITY // LAST 60 DAYS (3D RIBBON)", size=13, fill=DATA))

    # Isometric floor grid
    gx0, gy0 = 70.0, 252.0
    dx_step = 18.2
    dy_depth = 34.0
    for r in range(4):
        yy = gy0 - r * (dy_depth / 3)
        xx = gx0 + r * 14
        svg.body.append(f'<line x1="{xx}" y1="{yy:.1f}" x2="{xx + 59*dx_step:.1f}" y2="{yy:.1f}" stroke="{BORDER}" stroke-width="1"/>')

    pts_front: list[tuple[float, float]] = []
    pts_back: list[tuple[float, float]] = []
    peak = (0.0, 0.0, -1, "")
    for i, d in enumerate(days):
        h = 10.0 + (d["count"] / max_c) * 140.0
        fx = gx0 + i * dx_step
        fy = gy0 - h
        bx = fx + 26.0
        by = fy - 24.0
        pts_front.append((fx, fy))
        pts_back.append((bx, by))
        if d["count"] > peak[2]:
            peak = (fx, fy, d["count"], d["date"])

    # Roof quads shaded butter -> tangerine by height
    for i in range(len(days) - 1):
        avg_h = (days[i]["count"] + days[i + 1]["count"]) / (2.0 * max_c)
        col = TANGERINE if avg_h > 0.55 else BUTTER if avg_h > 0.25 else SAGE
        f0, f1 = pts_front[i], pts_front[i + 1]
        b0, b1 = pts_back[i], pts_back[i + 1]
        svg.body.append(
            f'<polygon points="{f0[0]:.1f},{f0[1]:.1f} {f1[0]:.1f},{f1[1]:.1f} {b1[0]:.1f},{b1[1]:.1f} {b0[0]:.1f},{b0[1]:.1f}" '
            f'fill="{col}" fill-opacity="0.88" stroke="{BG}" stroke-width="0.6"/>'
        )

    # Front face polygon
    front_poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts_front) + f" {pts_front[-1][0]:.1f},{gy0} {pts_front[0][0]:.1f},{gy0}"
    svg.body.append(f'<polygon points="{front_poly}" fill="url(#ribbonFront)"/>')

    # Ridge path + animateMotion dot
    ridge_d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts_front)
    svg.body.append(f'<path id="ridgePath" d="{ridge_d}" stroke="{TEXT}" stroke-width="2" fill="none"/>')
    if not STATIC:
        svg.body.append(
            f'<circle r="5.5" fill="{BUTTER}" stroke="{BG}" stroke-width="1.5">'
            f'<animateMotion dur="7s" repeatCount="indefinite"><mpath href="#ridgePath"/></animateMotion></circle>'
        )

    # Peak tag
    px, py, pc, pd = peak
    ptag = f"Peak: {pc} ({pd})"
    pw = fm.measure(ptag, "mono", 11) + 18
    svg.body.append(
        f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.5" fill="{TANGERINE}" stroke="{TEXT}" stroke-width="1.5"/>'
        f'<rect x="{min(W-pw-24, max(24, px-pw/2)):.1f}" y="{max(44, py-36):.1f}" width="{pw:.1f}" height="22" rx="6" fill="{SURFACE}" stroke="{TANGERINE}"/>'
        + svg.mono(min(W - pw / 2 - 24, max(24 + pw / 2, px)), max(44, py - 36) + 14.5, ptag, size=11, fill=TEXT, anchor="middle")
    )
    svg.body.append(svg.mono(gx0, 286, days[0]["date"], size=11, fill=MUTED))
    svg.body.append(svg.mono(gx0 + 59 * dx_step, 286, days[-1]["date"], size=11, fill=MUTED, anchor="end"))
    return svg.render()


# ---------------------------------------------------------------------------
# Card 8: Trophy Cabinet (1280 x 300)
# ---------------------------------------------------------------------------
def render_trophies(fm: FontManager, data: dict[str, Any]) -> str:
    W, H = 1280, 300
    svg = SvgBuilder(fm, W, H)
    svg.body.append(svg.mono(28, 34, "TROPHY CABINET // AUTO-RANKED 3D", size=13, fill=DATA))

    specs = [
        ("Commits", data["commits"], [200, 600, 1200]),
        ("Stars", data["stars"], [50, 200, 500]),
        ("PRs", data["prs"], [25, 100, 200]),
        ("Repos", data["repos"], [10, 25, 45]),
        ("Followers", data["followers"], [50, 200, 500]),
        ("Issues", data["issues"], [20, 60, 150]),
        ("Years", data["years"], [1, 3, 5]),
    ]

    for m, c1, c2, c3 in [("gold", "#B87A14", "#FFF0A6", "#FFD45C"), ("silver", "#6F7680", "#F3F5F7", "#B8C0CC"), ("bronze", "#7A4421", "#F2B082", "#C97A4B")]:
        svg.defs.append(
            f'<linearGradient id="metal-{m}" x1="-100%" y1="0%" x2="100%" y2="0%">'
            f'<stop offset="0%" stop-color="{c1}"/><stop offset="35%" stop-color="{c2}"/>'
            f'<stop offset="65%" stop-color="{c3}"/><stop offset="100%" stop-color="{c1}"/>'
            + ("" if STATIC else '<animate attributeName="x1" values="-100%;100%" dur="5s" repeatCount="indefinite"/><animate attributeName="x2" values="0%;200%" dur="5s" repeatCount="indefinite"/>')
            + "</linearGradient>"
        )

    svg.styles.append(
        """
        .trophy-float{animation:tFloat 3.4s ease-in-out infinite}
        @keyframes tFloat{0%,100%{transform:translateY(0)}50%{transform:translateY(-6px)}}
        """
    )

    for i, (label, val, th) in enumerate(specs):
        cx = 108.0 + i * 176.0
        if val >= th[2]:
            tier, rank_txt, col = "gold", "S", BUTTER
        elif val >= th[1]:
            tier, rank_txt, col = "silver", "A", TEXT
        else:
            tier, rank_txt, col = "bronze", "B", TANGERINE

        # Spotlight cone + 3D pedestal + floating cup + progress bar
        svg.body.append(
            f'<polygon points="{cx-26},48 {cx+26},48 {cx+54},210 {cx-54},210" fill="{col}" fill-opacity="0.06"/>'
            f'<g class="trophy-float" style="animation-delay:{i*0.2:.2f}s">'
            f'<path d="M{cx-26} 88 h52 v26 c0 18-12 28-26 28s-26-10-26-28 z" fill="url(#metal-{tier})"/>'
            f'<path d="M{cx-26} 94 c-12 0-12 20 0 22 M{cx+26} 94 c12 0 12 20 0 22" stroke="url(#metal-{tier})" stroke-width="4" fill="none"/>'
            f'<rect x="{cx-6}" y="142" width="12" height="18" fill="url(#metal-{tier})"/>'
            f'<rect x="{cx-20}" y="160" width="40" height="8" rx="3" fill="url(#metal-{tier})"/>'
            + svg.text(cx, 120, rank_txt, font_key="b800", size=22, fill=BG, anchor="middle")
            + "</g>"
            + f'<rect x="{cx-44}" y="184" width="88" height="24" rx="5" fill="{SURFACE}" stroke="{BORDER}"/>'
            + svg.text(cx, 232, label, font_key="b700", size=14, fill=TEXT, anchor="middle")
            + svg.mono(cx, 250, str(val), size=12, fill=col, anchor="middle")
            + f'<rect x="{cx-48}" y="262" width="96" height="6" rx="3" fill="{SURFACE}"/>'
            + f'<rect x="{cx-48}" y="262" width="{96 * min(1.0, val / max(1, th[2])):.1f}" height="6" rx="3" fill="{col}"/>'
        )
    return svg.render()


# ---------------------------------------------------------------------------
# Card 9: GitHub Achievements Hexagon Badges (1280 x 260)
# ---------------------------------------------------------------------------
def render_achievements(fm: FontManager, badges: list[dict[str, Any]]) -> str:
    W, H = 1280, 260
    svg = SvgBuilder(fm, W, H)
    svg.body.append(svg.mono(28, 34, "GITHUB ACHIEVEMENTS // HEX BADGES", size=13, fill=DATA))

    svg.styles.append(
        """
        .hex-flip{transform-box:fill-box;transform-origin:center;animation:hexFlip 9s ease-in-out infinite}
        @keyframes hexFlip{0%,75%{transform:scaleX(1)}85%{transform:scaleX(0.1)}95%,100%{transform:scaleX(1)}}
        """
    )

    accents = [TANGERINE, BUTTER, SAGE, BLUSH, TANGERINE, BUTTER]
    n = min(6, len(badges))
    for i, b in enumerate(badges[:6]):
        cx = 125.0 + i * 206.0
        cy = 132.0
        col = accents[i % len(accents)]
        r = 56.0
        pts = " ".join(
            f"{cx + r * math.cos(math.radians(60 * k - 30)):.1f},{cy + r * math.sin(math.radians(60 * k - 30)):.1f}"
            for k in range(6)
        )
        # Original drawn glyph per badge
        bname = b["name"].lower()
        if "shark" in bname:
            glyph = (
                f'<circle cx="{cx-9}" cy="{cy-10}" r="4.5" fill="none" stroke="{col}" stroke-width="2.5"/>'
                f'<circle cx="{cx-9}" cy="{cy+12}" r="4.5" fill="none" stroke="{col}" stroke-width="2.5"/>'
                f'<circle cx="{cx+10}" cy="{cy+12}" r="4.5" fill="none" stroke="{TEXT}" stroke-width="2.5"/>'
                f'<path d="M{cx-9} {cy-5} v12 M{cx-9} {cy-5} c0 8 19 4 19 12" stroke="{col}" stroke-width="2.5" fill="none"/>'
            )
        elif "quick" in bname:
            glyph = f'<path d="M{cx+3} {cy-18} l-14 19 h11 l-3 15 14-19 h-11 z" fill="{col}"/>'
        elif "yolo" in bname:
            glyph = (
                f'<path d="M{cx} {cy-18} c9 8 10 20 0 32 c-10-12-9-24 0-32 z" fill="none" stroke="{col}" stroke-width="2.5"/>'
                f'<circle cx="{cx}" cy="{cy-2}" r="4" fill="{TEXT}"/>'
            )
        elif "galaxy" in bname or "brain" in bname:
            glyph = (
                f'<ellipse cx="{cx}" cy="{cy}" rx="18" ry="8" transform="rotate(30 {cx} {cy})" fill="none" stroke="{col}" stroke-width="2"/>'
                f'<ellipse cx="{cx}" cy="{cy}" rx="18" ry="8" transform="rotate(-30 {cx} {cy})" fill="none" stroke="{col}" stroke-width="2"/>'
                f'<circle cx="{cx}" cy="{cy}" r="5" fill="{TEXT}"/>'
            )
        elif "star" in bname:
            glyph = f'<path d="M{cx} {cy-18} l5 11 12 1.5-9 8.5 2.5 12-11.5-6-11.5 6 2.5-12-9-8.5 12-1.5z" fill="{col}"/>'
        else:
            glyph = (
                f'<circle cx="{cx-9}" cy="{cy}" r="7" fill="none" stroke="{col}" stroke-width="2.5"/>'
                f'<circle cx="{cx+9}" cy="{cy}" r="7" fill="none" stroke="{TEXT}" stroke-width="2.5"/>'
            )
        chip = ""
        if b.get("tier"):
            chip = (
                f'<rect x="{cx+20}" y="{cy+26}" width="32" height="20" rx="10" fill="{col}"/>'
                + svg.mono(cx + 36, cy + 39.5, b["tier"], size=11, fill=BG, anchor="middle")
            )
        svg.body.append(
            f'<g class="hex-flip" style="animation-delay:{i*0.6:.1f}s">'
            f'<polygon points="{pts}" fill="{SURFACE}" stroke="{col}" stroke-width="2.5"/>'
            f'{glyph}{chip}</g>'
            + svg.text(cx, 214, b["name"], font_key="b700", size=14.5, fill=TEXT, anchor="middle")
            + svg.mono(cx, 234, b.get("desc", "Earned"), size=11, fill=MUTED, anchor="middle")
        )
    return svg.render()


# ---------------------------------------------------------------------------
# Card 10: Competitive Programming 4 Solid-Colour Cards (1280 x 240)
# ---------------------------------------------------------------------------
def render_cp(fm: FontManager, cfg: dict[str, Any], icons: dict[str, Any]) -> str:
    W, H = 1280, 240
    svg = SvgBuilder(fm, W, H, bg=BG)
    svg.body.append(svg.mono(28, 32, "COMPETITIVE PROGRAMMING // PLATFORMS", size=13, fill=DATA))

    svg.styles.append(
        """
        .cp-float{animation:cpFloat 4s ease-in-out infinite}
        @keyframes cpFloat{0%,100%{transform:translateY(0)}50%{transform:translateY(-4px)}}
        """
    )

    items = cfg.get("competitive_programming", [])[:4]
    cw = 292.0
    for i, item in enumerate(items):
        x = 28.0 + i * (cw + 18.0)
        y = 48.0
        col = item["color"]
        pct = min(1.0, item["solved"] / max(1, item["target"]))
        svg.body.append(
            f'<g class="cp-float" style="animation-delay:{i*0.3:.1f}s">'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw}" height="172" rx="16" fill="{col}"/>'
            + icon_path_svg(icons, item["slug"], x + cw - 92, y + 66, 84, fill=BG, opacity=0.14)
            + svg.text(x + 20, y + 34, item["platform"], font_key="b800", size=20, fill=BG)
            + svg.mono(x + 20, y + 54, item["rank_label"], size=11.5, fill=BG)
            + svg.text(x + 20, y + 104, f'{item["solved"]}', font_key="b800", size=40, fill=BG)
            + svg.mono(x + 20 + fm.measure(str(item["solved"]), "b800", 40) + 8, y + 104, "solved", size=12, fill=BG)
            + svg.mono(x + 20, y + 128, f'Rating {item["rating"]}', size=12, fill=BG)
            + f'<rect x="{x+20}" y="{y+142}" width="{cw-40}" height="7" rx="3.5" fill="{BG}" fill-opacity="0.22"/>'
            + f'<rect x="{x+20}" y="{y+142}" width="{(cw-40)*pct:.1f}" height="7" rx="3.5" fill="{BG}"/>'
            + "</g>"
        )
    return svg.render()


# ---------------------------------------------------------------------------
# Card 11: Project Half Card (630 x 210)
# ---------------------------------------------------------------------------
def render_project_card(fm: FontManager, proj: dict[str, Any], icons: dict[str, Any]) -> str:
    W, H = 630, 210
    col = proj["color"]
    svg = SvgBuilder(fm, W, H, bg=col)

    # Solid card background
    svg.body.append(f'<rect x="0" y="0" width="{W}" height="{H}" rx="18" fill="{col}"/>')

    # Repo name + Public chip
    svg.body.append(svg.text(28, 46, proj["name"], font_key="b800", size=26, fill=BG))
    nw = fm.measure(proj["name"], "b800", 26)
    pw = fm.measure("Public", "mono", 11) + 18
    svg.body.append(
        f'<rect x="{38 + nw:.1f}" y="25" width="{pw:.1f}" height="22" rx="11" fill="none" stroke="{BG}" stroke-width="1.4" stroke-opacity="0.55"/>'
        + svg.mono(38 + nw + pw / 2, 39.5, "Public", size=11, fill=BG, anchor="middle")
        + svg.mono(W - 28, 42, f'★ {proj.get("stars", 0)}', size=14, fill=BG, anchor="end")
    )

    # 2-line wrapped description
    lines = fm.wrap_text(proj["description"], "b500", 15.5, W - 56, max_lines=2)
    dy = 84.0
    for line in lines:
        svg.body.append(svg.text(28, dy, line, font_key="b500", size=15.5, fill=BG))
        dy += 23.0

    # Language pill + tech logo chips
    lx = 28.0
    lw = fm.measure(proj["language"], "mono", 12) + 28
    svg.body.append(
        f'<rect x="{lx}" y="152" width="{lw:.1f}" height="28" rx="14" fill="{BG}"/>'
        f'<circle cx="{lx+14}" cy="166" r="4" fill="{col}"/>'
        + svg.mono(lx + 24, 170, proj["language"], size=12, fill=TEXT)
    )
    tx = lx + lw + 12
    for slug in proj.get("tech", [])[:3]:
        svg.body.append(
            f'<rect x="{tx:.1f}" y="152" width="32" height="28" rx="10" fill="{BG}" fill-opacity="0.16"/>'
            + icon_path_svg(icons, slug, tx + 8, 158, 16, fill=BG)
        )
        tx += 40

    return svg.render(card_border=False)


# ---------------------------------------------------------------------------
# Card 12a: Link Button (170 x 56) & 12b: Footer (1280 x 72)
# ---------------------------------------------------------------------------
def render_link_button(fm: FontManager, link: dict[str, Any], icons: dict[str, Any]) -> str:
    W, H = 170, 56
    svg = SvgBuilder(fm, W, H)
    col = link["color"]
    svg.styles.append(
        ".glow-line{animation:glowPulse 2.4s ease-in-out infinite}@keyframes glowPulse{0%,100%{opacity:0.45}50%{opacity:1}}"
    )
    svg.body.append(
        icon_path_svg(icons, link["slug"], 16, 17, 20, fill=col)
        + svg.text(44, 33, link["label"], font_key="b700", size=14, fill=TEXT)
        + f'<rect class="glow-line" x="16" y="46" width="{W-32}" height="3" rx="1.5" fill="{col}"/>'
    )
    return svg.render()


def render_footer(fm: FontManager) -> str:
    W, H = 1280, 72
    svg = SvgBuilder(fm, W, H)
    msg = "Thanks for stopping by — let's build something that scales."
    tw = fm.measure(msg, "mono", 16)
    sx = (W - tw) / 2.0
    svg.defs.append(f'<clipPath id="typeClip"><rect x="{sx}" y="16" width="{tw + 12}" height="40"><animate attributeName="width" values="0;{tw+12:.1f};{tw+12:.1f};0" keyTimes="0;0.45;0.9;1" dur="9s" repeatCount="indefinite"/></rect></clipPath>')
    if STATIC:
        svg.defs.pop()
        svg.body.append(svg.mono(W / 2, 42, msg, size=16, fill=DATA, anchor="middle"))
    else:
        svg.body.append(
            f'<g clip-path="url(#typeClip)">'
            + svg.mono(sx, 42, msg, size=16, fill=DATA)
            + "</g>"
            + f'<rect x="{sx + tw + 6:.1f}" y="26" width="9" height="20" rx="2" fill="{TANGERINE}"/>'
        )
    return svg.render()


def main() -> None:
    CARDS_DIR.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    icons = json.loads(ICONS_PATH.read_text(encoding="utf-8"))
    fm = FontManager()

    username = os.environ.get("GITHUB_USERNAME") or cfg.get("username", "USERNAME")
    data = fetch_github_data(cfg)
    badges = fetch_achievements(username)
    avatar = fetch_avatar(username)

    outputs: dict[str, str] = {
        "01-header.svg": render_header(fm, cfg, data, icons, avatar),
        "02-about.svg": render_about(fm, cfg, avatar),
        "03-tech-stack.svg": render_tech_stack(fm, cfg, icons),
        "04a-stats.svg": render_stats_half(fm, data),
        "04b-languages.svg": render_languages_half(fm, data),
        "05-streak.svg": render_streak(fm, data),
        "06-tetris.svg": render_tetris(fm, data),
        "07-activity.svg": render_activity_ribbon(fm, data),
        "08-trophies.svg": render_trophies(fm, data),
        "09-achievements.svg": render_achievements(fm, badges),
        "12-footer.svg": render_footer(fm),
    }

    if cfg.get("competitive_programming"):
        outputs["10-cp.svg"] = render_cp(fm, cfg, icons)

    for idx, proj in enumerate(cfg.get("projects", [])[:4], start=1):
        outputs[f"11-project-{idx}.svg"] = render_project_card(fm, proj, icons)

    for idx, link in enumerate(cfg.get("links", [])[:7], start=1):
        outputs[f"12-btn-{idx}.svg"] = render_link_button(fm, link, icons)

    for fname, content in outputs.items():
        (CARDS_DIR / fname).write_text(content, encoding="utf-8")
        print(f"Wrote {fname} ({len(content)//1024} KB)")


if __name__ == "__main__":
    main()
