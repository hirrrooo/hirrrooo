#!/usr/bin/env python3
"""Generate dual-theme animated SVGs for github.com/hirrrooo."""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import pathlib
import subprocess
import urllib.error
import urllib.request
from typing import Any

from icons import STACK_ICONS
USERNAME = "hirrrooo"
PROFILE_REPO = "hirrrooo"
ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

# GraphQL query: public repos + full profile contribution calendar (includes private
# contributions automatically when enabled in GitHub profile settings).
QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    name
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            contributionCount
            date
            weekday
          }
        }
      }
    }
    repositories(
      first: 100
      ownerAffiliations: OWNER
      isFork: false
      privacy: PUBLIC
      orderBy: { field: PUSHED_AT, direction: DESC }
    ) {
      totalCount
      nodes {
        name
        description
        url
        stargazerCount
        pushedAt
        primaryLanguage {
          name
        }
        latestRelease {
          tagName
        }
        languages(first: 10, orderBy: { field: SIZE, direction: DESC }) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
  }
}
"""

THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "card": "#11151c",
        "card_inner": "#0d1117",
        "border": "#262c36",
        "sep": "#21262d",
        "fg": "#f0efe9",
        "mute": "#9399a3",
        "faint": "#6b727d",
        "accent": "#e05344",
        "accent_soft": "rgba(224, 83, 68, 0.16)",
        "tick": "#282e38",
        "tick_major": "#4a5362",
        "dot": "#6e7787",
        "chip_bg": "#161b23",
        "chip_border": "#2b323d",
        "lang_palette": [
            "#e05344",
            "#5893d4",
            "#9b7bd4",
            "#4da6a0",
            "#d19a52",
            "#76808f",
        ],
    },
    "light": {
        "card": "#faf9f6",
        "card_inner": "#f4f2ec",
        "border": "#e0ddd4",
        "sep": "#e8e5dc",
        "fg": "#191715",
        "mute": "#5e5a54",
        "faint": "#8c877f",
        "accent": "#cf4436",
        "accent_soft": "rgba(207, 68, 54, 0.12)",
        "tick": "#dbd7ce",
        "tick_major": "#b5afa3",
        "dot": "#9a9488",
        "chip_bg": "#f1efe8",
        "chip_border": "#dcd8cd",
        "lang_palette": [
            "#cf4436",
            "#3a76c0",
            "#8462ba",
            "#2f857e",
            "#b57b2f",
            "#8c877f",
        ],
    },
}

PROJECTS = [
    {
        "slug": "project-lem",
        "index": "01",
        "title": "LEM",
        "lines": [
            "Outbound Go agent & SvelteKit control plane",
            "for Linux workstation fleets without inbound SSH.",
        ],
        "tags": ["Go", "SvelteKit", "K8s"],
        "repo": None,
        "meta_static": "fleet tool",
        "accent_dot": False,
    },
    {
        "slug": "project-homelab",
        "index": "02",
        "title": "3-Node HA Homelab",
        "lines": [
            "Hardened RKE2 Kubernetes on Proxmox VE with",
            "Ansible, TrueNAS ZFS (RAIDZ2), and Pangolin.",
        ],
        "tags": ["Proxmox", "RKE2", "ZFS"],
        "repo": None,
        "meta_static": "write-up soon",
        "accent_dot": True,
    },
    {
        "slug": "project-pangolin",
        "index": "03",
        "title": "pangolin-blueprint-controller",
        "lines": [
            "Kubernetes sidecar syncing annotated Services",
            "into Pangolin Blueprints for Newt ingress.",
        ],
        "tags": ["Go", "Kubernetes"],
        "repo": "pangolin-blueprint-controller",
        "meta_static": None,
        "accent_dot": False,
    },
    {
        "slug": "project-trackers",
        "index": "04",
        "title": "Better-Extension-Trackers",
        "lines": [
            "Open-source carrier PCBs, 3D-printable cases,",
            "and JST wiring specs for DIY SlimeVR trackers.",
        ],
        "tags": ["PCB", "3D CAD", "Hardware"],
        "repo": "Better-Extension-Trackers",
        "meta_static": None,
        "accent_dot": False,
    },
]

STACK_ROWS = [
    ("LANGUAGES", ["go", "typescript", "python", "javascript", "gnubash"]),
    ("FRAMEWORKS", ["svelte", "nextdotjs", "tailwindcss", "prisma", "postgresql"]),
    ("INFRA", ["linux", "kubernetes", "docker", "proxmox", "ansible"]),
]

SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Helvetica Neue', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def get_token() -> str:
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        val = os.environ.get(key, "").strip()
        if val:
            return val
    try:
        out = subprocess.check_output(["gh", "auth", "token"], text=True).strip()
        if out:
            return out
    except (FileNotFoundError, subprocess.CalledProcessError):
        pass
    raise RuntimeError("No GitHub token found (set GH_TOKEN or authenticate with gh).")


def fetch_github_data() -> dict[str, Any]:
    token = get_token()
    payload = json.dumps({"query": QUERY, "variables": {"login": USERNAME}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{USERNAME}-profile-builder",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL error {err.code}: {detail}") from err

    if "errors" in body:
        raise RuntimeError(f"GraphQL returned errors: {body['errors']}")
    return body["data"]["user"]


def relative_time(iso_ts: str | None, now: dt.datetime) -> str:
    if not iso_ts:
        return "recently"
    then = dt.datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    delta = max(0, int((now - then).total_seconds()))
    if delta < 3600:
        mins = max(1, delta // 60)
        return f"{mins}m ago"
    if delta < 86400:
        return f"{delta // 3600}h ago"
    days = delta // 86400
    if days < 30:
        return f"{days}d ago"
    return f"{days // 30}mo ago"


def compute_metrics(user: dict[str, Any]) -> dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc)
    cal = user["contributionsCollection"]["contributionCalendar"]
    weeks = cal["weeks"]
    days = [d for w in weeks for d in w["contributionDays"]]
    # Contribution streaks for the header telemetry card

    # Current streak (forgive today if 0 so morning rebuilds don't reset streak)
    current_streak = 0
    for idx, d in enumerate(reversed(days)):
        if d["contributionCount"] > 0:
            current_streak += 1
        elif idx == 0:
            continue
        else:
            break

    longest_streak = 0
    run = 0
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            if run > longest_streak:
                longest_streak = run
        else:
            run = 0

    repos = user["repositories"]["nodes"]
    repos_by_name = {r["name"]: r for r in repos}

    # Latest pushed public source repo (excluding the profile README repo itself)
    non_profile_repos = [r for r in repos if r["name"].lower() != PROFILE_REPO.lower()]
    latest_repo = non_profile_repos[0] if non_profile_repos else (repos[0] if repos else None)

    # Aggregate language bytes across public non-fork repos (excluding profile repo)
    lang_bytes: dict[str, int] = {}
    for r in non_profile_repos:
        for edge in r["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + int(edge["size"])

    total_bytes = sum(lang_bytes.values()) or 1
    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: -kv[1])
    top_langs: list[tuple[str, float]] = []
    if len(sorted_langs) <= 6:
        top_langs = [(k, v * 100.0 / total_bytes) for k, v in sorted_langs]
    else:
        head = sorted_langs[:5]
        other_bytes = sum(v for _, v in sorted_langs[5:])
        top_langs = [(k, v * 100.0 / total_bytes) for k, v in head]
        top_langs.append(("Other", other_bytes * 100.0 / total_bytes))

    return {
        "now": now,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "public_repos": user["repositories"]["totalCount"],
        "latest_repo_name": latest_repo["name"] if latest_repo else "—",
        "latest_pushed": relative_time(latest_repo["pushedAt"], now) if latest_repo else "—",
        "top_langs": top_langs,
        "top_lang_label": f"{top_langs[0][0]} · {top_langs[0][1]:.0f}%" if top_langs else "Go",
        "repos_by_name": repos_by_name,
    }


def mono_pill_width(label: str, font_px: float = 11.0, pad_x: float = 9.0) -> float:
    return round(len(label) * (font_px * 0.61) + pad_x * 2, 1)


def render_header(theme_name: str, m: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 840, 214

    # Left architectural ruler ticks (matching jermainelockett.com's margin ruler)
    ticks = []
    for i in range(19):
        y = 20 + i * 9.5
        if i % 6 == 0:
            tw, col = 15, t["tick_major"]
        elif i % 3 == 0:
            tw, col = 10, t["tick"]
        else:
            tw, col = 6, t["tick"]
        ticks.append(
            f'<line x1="12" y1="{y:.1f}" x2="{12 + tw}" y2="{y:.1f}" stroke="{col}" stroke-width="1"/>'
        )

    # Subtle Fibonacci/lattice stipple cluster (callback to ParticleSculpture.svelte)
    dots = []
    cx, cy = 442.0, 108.0
    golden = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(38):
        r = 12.0 + math.sqrt(i / 38.0) * 56.0
        theta = i * golden
        dx = cx + math.cos(theta) * r * 1.15
        dy = cy + math.sin(theta) * r * 0.92
        radius = 1.15 + (i % 3) * 0.35
        delay = (i * 0.19) % 4.8
        is_accent = i in (3, 14, 27)
        fill = t["accent"] if is_accent else t["dot"]
        cls = "p-accent" if is_accent else "p-dot"
        dots.append(
            f'<circle class="{cls}" cx="{dx:.1f}" cy="{dy:.1f}" r="{radius:.2f}" '
            f'fill="{fill}" style="animation-delay:{delay:.2f}s"/>'
        )

    rows = [
        ("role", "sysadmin @ odu"),
        ("latest", m["latest_repo_name"]),
        ("pushed", m["latest_pushed"]),
        ("streak", f"{m['current_streak']}d  (best {m['longest_streak']}d)"),
        ("top lang", m["top_lang_label"]),
    ]
    telemetry_rows = []
    for idx, (k, v) in enumerate(rows):
        y = 82 + idx * 22
        telemetry_rows.append(
            f"<g>"
            f'<text x="532" y="{y}" class="faint" font-size="11.5">{esc(k)}</text>'
            f'<text x="798" y="{y}" class="fg mono" font-size="11.5" text-anchor="end">{esc(v)}</text>'
            f"</g>"
        )

    taglines = [
        "linux &amp; k8s infrastructure",
        "endpoint security tooling",
        "fault-tolerant infrastructure",
        "custom vr hardware &amp; pcbs",
    ]
    tagline_delays = [0.0, -12.0, -8.0, -4.0]
    tagline_els = []
    for idx, (phrase, delay) in enumerate(zip(taglines, tagline_delays)):
        cls = "cycle cycle-first" if idx == 0 else "cycle"
        tagline_els.append(
            f'<text x="44" y="135" class="{cls}" style="animation-delay:{delay:.1f}s">'
            f'<tspan fill="transparent">i build </tspan>'
            f'<tspan class="accent-txt" font-weight="600">{phrase}</tspan>'
            f"</text>"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Jermaine Lockett — Systems and Security">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .inner {{ fill: {t["card_inner"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .sep {{ stroke: {t["sep"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .mute {{ fill: {t["mute"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  .mono {{ font-family: {MONO}; }}
  .accent-txt {{ fill: {t["accent"]}; font-family: {SANS}; }}
  .cycle {{ font-family: {SANS}; font-size: 19px; opacity: 0; animation: cycle 16s ease-in-out infinite; }}
  .cycle-first {{ opacity: 1; }}
  .pip {{ animation: pip-slide 11s ease-in-out infinite; }}
  .pulse {{ animation: pulse 2.8s ease-in-out infinite; }}
  .p-dot {{ opacity: 0.30; animation: dot-breathe 5.2s ease-in-out infinite; }}
  .p-accent {{ opacity: 0.62; animation: dot-breathe-a 4.4s ease-in-out infinite; }}
  @keyframes cycle {{
    0% {{ opacity: 1; transform: translateY(0); }}
    21% {{ opacity: 1; transform: translateY(0); }}
    25% {{ opacity: 0; transform: translateY(-4px); }}
    96% {{ opacity: 0; transform: translateY(4px); }}
    100% {{ opacity: 1; transform: translateY(0); }}
  }}
  @keyframes pip-slide {{
    0%, 100% {{ transform: translateY(0px); }}
    50% {{ transform: translateY(152px); }}
  }}
  @keyframes pulse {{
    0%, 100% {{ opacity: 1; }}
    50% {{ opacity: 0.35; }}
  }}
  @keyframes dot-breathe {{
    0%, 100% {{ opacity: 0.22; }}
    50% {{ opacity: 0.60; }}
  }}
  @keyframes dot-breathe-a {{
    0%, 100% {{ opacity: 0.45; }}
    50% {{ opacity: 0.95; }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    .pip, .pulse, .p-dot, .p-accent {{ animation: none; }}
    .cycle {{ animation: none; opacity: 0; }}
    .cycle-first {{ opacity: 1; }}
  }}
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>

<!-- Architectural margin ruler -->
<g aria-hidden="true">
  {"".join(ticks)}
  <rect class="pip" x="12" y="20" width="4" height="3" rx="1" fill="{t["accent"]}"/>
</g>

<!-- Subtle stipple lattice -->
<g aria-hidden="true">
  {"".join(dots)}
</g>

<!-- Left hero copy -->
<g>
  <g>
    <circle class="pulse" cx="48" cy="41" r="3" fill="{t["accent"]}"/>
    <text x="58" y="45" class="faint" font-size="10.5" letter-spacing="1.4">SYSTEMS &amp; SECURITY  //  NORFOLK, VA</text>
  </g>

  <text x="44" y="96" class="fg" font-size="40" font-weight="700" letter-spacing="-0.8">Jermaine Lockett</text>

  <text x="44" y="135" class="mute" font-size="19">i build</text>
  {"".join(tagline_els)}

  <text x="44" y="167" class="mute" font-size="12.5">sysadmin @ ODU  ·  founder @ SimpleFBT  ·  cars, drones &amp; tea</text>
  <text x="44" y="191" class="faint" font-size="10" letter-spacing="1.2">FROM BARE METAL TO PRODUCTION</text>
</g>

<!-- Right live telemetry card -->
<g>
  <rect class="inner" x="514.5" y="22.5" width="303" height="169" rx="8"/>
  <text x="532" y="46" class="faint" font-size="10.5" letter-spacing="1.2">NODE // HIRRROOO</text>
  <circle class="pulse" cx="761" cy="42.5" r="2.7" fill="{t["accent"]}"/>
  <text x="798" y="46" class="faint" font-size="10" text-anchor="end" letter-spacing="1">LIVE</text>
  <line class="sep" x1="532" y1="58" x2="798" y2="58"/>
</g>
{"".join(telemetry_rows)}
</svg>
"""


def render_link_pill(theme_name: str, label: str, kind: str) -> str:
    t = THEMES[theme_name]
    w = int(round(len(label) * 6.9 + 54))
    h = 32
    if kind == "site":
        icon = (
            f'<circle cx="17" cy="16" r="5.5" fill="none" stroke="{t["accent"]}" stroke-width="1.35"/>'
            f'<path d="M11.7 16h10.6M17 10.5c1.7 1.6 1.7 9.4 0 11M17 10.5c-1.7 1.6-1.7 9.4 0 11" '
            f'fill="none" stroke="{t["accent"]}" stroke-width="1.15"/>'
        )
    else:
        icon = (
            f'<rect x="12.5" y="10.5" width="9" height="11" rx="1.5" fill="none" stroke="{t["accent"]}" stroke-width="1.35"/>'
            f'<path d="M14.8 14h4.4M14.8 16.7h4.4M14.8 19.2h2.8" fill="none" stroke="{t["accent"]}" stroke-width="1.2" stroke-linecap="round"/>'
        )

    arrow_x = w - 16
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(label)}">
<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="7" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1"/>
{icon}
<text x="30" y="20" fill="{t["fg"]}" font-family="{MONO}" font-size="11.5">{esc(label)}</text>
<path d="M{arrow_x - 3} 19 l6 -6 M{arrow_x - 2} 13 h5 v5" fill="none" stroke="{t["faint"]}" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""


def render_project_card(theme_name: str, proj: dict[str, Any], m: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 412, 144

    # Live right-hand metadata
    meta_text = proj["meta_static"] or ""
    if proj["repo"]:
        repo_info = m["repos_by_name"].get(proj["repo"])
        parts: list[str] = []
        if repo_info:
            rel = repo_info.get("latestRelease")
            if rel and rel.get("tagName"):
                parts.append(rel["tagName"])
            stars = int(repo_info.get("stargazerCount", 0))
            if stars > 0:
                parts.append(f"★ {stars}")
        meta_text = " · ".join(parts) if parts else "open source"

    # Stack tags along bottom left
    tag_els = []
    tx = 22.0
    for tag in proj["tags"]:
        tw = mono_pill_width(tag, font_px=10.5, pad_x=8.0)
        tag_els.append(
            f'<rect x="{tx:.1f}" y="106" width="{tw:.1f}" height="21" rx="5" '
            f'fill="{t["chip_bg"]}" stroke="{t["chip_border"]}" stroke-width="1"/>'
            f'<text x="{tx + tw / 2:.1f}" y="120" fill="{t["mute"]}" font-family="{MONO}" '
            f'font-size="10.5" text-anchor="middle">{esc(tag)}</text>'
        )
        tx += tw + 6.0

    # Meta on bottom right
    meta_el = ""
    if meta_text:
        dot_svg = ""
        if proj["accent_dot"]:
            est_w = len(meta_text) * 6.5
            dot_x = 390 - est_w - 9
            dot_svg = f'<circle class="pulse" cx="{dot_x:.1f}" cy="116.5" r="2.5" fill="{t["accent"]}"/>'
        meta_el = (
            f"{dot_svg}"
            f'<text x="390" y="120" fill="{t["faint"]}" font-family="{MONO}" '
            f'font-size="10.8" text-anchor="end">{esc(meta_text)}</text>'
        )

    title_size = "15.5" if len(proj["title"]) > 22 else "16.5"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(proj["title"])}">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .mute {{ fill: {t["mute"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  .pulse {{ animation: pulse 2.8s ease-in-out infinite; }}
  @keyframes pulse {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.35; }} }}
  @media (prefers-reduced-motion: reduce) {{ .pulse {{ animation: none; }} }}
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>

<!-- Top row: index + title + arrow -->
<g>
  <text x="22" y="34" class="faint" font-size="10.5">{esc(proj["index"])}</text>
  <text x="44" y="35" class="fg" font-size="{title_size}" font-weight="600" letter-spacing="-0.2">{esc(proj["title"])}</text>
  <path d="M380 35 l7 -7 M381 28 h6 v6" fill="none" stroke="{t["accent"]}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
</g>

<!-- Description -->
<g>
  <text x="22" y="64" class="mute" font-size="12.5">{esc(proj["lines"][0])}</text>
  <text x="22" y="83" class="mute" font-size="12.5">{esc(proj["lines"][1])}</text>
</g>

<!-- Bottom tags & metadata -->
<g>
  {"".join(tag_els)}
  {meta_el}
</g>
</svg>
"""


def render_langs(theme_name: str, m: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 412, 204
    langs = m["top_langs"]
    palette = t["lang_palette"]

    bar_x = 22.0
    bar_w = 368.0
    gap = 2.0
    n = len(langs)
    usable_w = bar_w - gap * max(0, n - 1)

    segs = []
    cur_x = bar_x
    for idx, (name, pct) in enumerate(langs):
        seg_w = max(4.0, usable_w * (pct / 100.0))
        if idx == n - 1:
            seg_w = max(4.0, bar_x + bar_w - cur_x)
        col = palette[idx % len(palette)]
        segs.append(
            f'<rect x="{cur_x:.2f}" y="44" width="{seg_w:.2f}" height="9" rx="2" fill="{col}"/>'
        )
        cur_x += seg_w + gap

    # 2-column x 3-row language breakdown matching the stack card's vertical rhythm
    col_xs = (22.0, 216.0)
    col_w = 174.0
    row_ys = (89.0, 131.0, 173.0)
    legend_els = []
    for idx, (name, pct) in enumerate(langs[:6]):
        col = palette[idx % len(palette)]
        cx = col_xs[idx % 2]
        ry = row_ys[idx // 2]
        pct_str = f"{pct:.1f}%"
        legend_els.append(
            f"<g>"
            f'<circle cx="{cx + 4.5:.1f}" cy="{ry - 3.5:.1f}" r="3.5" fill="{col}"/>'
            f'<text x="{cx + 15.5:.1f}" y="{ry:.1f}" class="fg mono" font-size="11.5">{esc(name)}</text>'
            f'<text x="{cx + col_w:.1f}" y="{ry:.1f}" class="faint" font-size="11" text-anchor="end">{pct_str}</text>'
            f"</g>"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Top languages">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .sep {{ stroke: {t["sep"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  .mono {{ font-family: {MONO}; }}
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>

<text x="22" y="28" class="faint" font-size="10" letter-spacing="1.2">TOP LANGUAGES</text>
<text x="390" y="28" class="faint" font-size="10" text-anchor="end">public repos</text>

<clipPath id="bar-clip"><rect x="22" y="44" width="368" height="9" rx="4.5"/></clipPath>
<g clip-path="url(#bar-clip)">{"".join(segs)}</g>

<line class="sep" x1="22" y1="65" x2="390" y2="65"/>
<line class="sep" x1="22" y1="107" x2="390" y2="107"/>
<line class="sep" x1="22" y1="149" x2="390" y2="149"/>
<line class="sep" x1="206" y1="73" x2="206" y2="186"/>

{"".join(legend_els)}
</svg>
"""


def render_stack(theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 412, 204
    tile_size = 36.0
    icon_size = 19.0
    icon_scale = icon_size / 24.0
    icon_pad = (tile_size - icon_size) / 2.0
    tile_gap = 16.0
    start_x = 146.0

    row_centers = (68.0, 120.0, 172.0)
    sep_ys = (94.0, 146.0)
    rows_svg = []
    for r_idx, (group_label, slugs) in enumerate(STACK_ROWS):
        cy = row_centers[r_idx]
        ty = cy - tile_size / 2.0
        tiles = []
        for c_idx, slug in enumerate(slugs):
            spec = STACK_ICONS[slug]
            tx = start_x + c_idx * (tile_size + tile_gap)
            fill = spec[theme_name]
            ix = tx + icon_pad
            iy = ty + icon_pad
            tiles.append(
                f"<g>"
                f"<title>{esc(spec['label'])}</title>"
                f'<rect x="{tx:.1f}" y="{ty:.1f}" width="{tile_size:.0f}" height="{tile_size:.0f}" rx="8" '
                f'fill="{t["chip_bg"]}" stroke="{t["chip_border"]}" stroke-width="1"/>'
                f'<g transform="translate({ix:.2f},{iy:.2f}) scale({icon_scale:.4f})">'
                f'<path d="{spec["d"]}" fill="{fill}"/>'
                f"</g>"
                f"</g>"
            )

        sep = (
            f'<line class="sep" x1="22" y1="{sep_ys[r_idx]:.0f}" x2="390" y2="{sep_ys[r_idx]:.0f}"/>'
            if r_idx < len(sep_ys)
            else ""
        )
        rows_svg.append(
            f"<g>"
            f'<text x="22" y="{cy + 3.5:.1f}" class="faint" font-size="9.5" letter-spacing="1.1">{esc(group_label)}</text>'
            f'{"".join(tiles)}'
            f"</g>{sep}"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Technical stack">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .sep {{ stroke: {t["sep"]}; stroke-width: 1; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>

<text x="22" y="28" class="faint" font-size="10" letter-spacing="1.2">STACK</text>
<text x="390" y="28" class="faint" font-size="10" text-anchor="end">languages · frameworks · infra</text>
<line class="sep" x1="22" y1="40" x2="390" y2="40"/>

{"".join(rows_svg)}
</svg>
"""


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    user = fetch_github_data()
    metrics = compute_metrics(user)

    for theme_name in ("light", "dark"):
        (ASSETS / f"header-{theme_name}.svg").write_text(
            render_header(theme_name, metrics), encoding="utf-8"
        )
        (ASSETS / f"link-site-{theme_name}.svg").write_text(
            render_link_pill(theme_name, "jermainelockett.com", "site"), encoding="utf-8"
        )
        (ASSETS / f"link-resume-{theme_name}.svg").write_text(
            render_link_pill(theme_name, "resume", "resume"), encoding="utf-8"
        )
        for proj in PROJECTS:
            (ASSETS / f"{proj['slug']}-{theme_name}.svg").write_text(
                render_project_card(theme_name, proj, metrics), encoding="utf-8"
            )
        (ASSETS / f"langs-{theme_name}.svg").write_text(
            render_langs(theme_name, metrics), encoding="utf-8"
        )
        (ASSETS / f"stack-{theme_name}.svg").write_text(
            render_stack(theme_name), encoding="utf-8"
        )

    print(
        f"Generated SVGs in {ASSETS} "
        f"(streak={metrics['current_streak']}d, best={metrics['longest_streak']}d, "
        f"top={metrics['top_lang_label']}, latest={metrics['latest_repo_name']} {metrics['latest_pushed']})"
    )


if __name__ == "__main__":
    main()
