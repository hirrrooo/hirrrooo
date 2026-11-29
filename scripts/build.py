#!/usr/bin/env python3
"""Generate dual-theme animated SVGs for github.com/hirrrooo."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import subprocess
import urllib.error
import urllib.request
from typing import Any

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
        pushedAt
        primaryLanguage {
          name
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
        "accent": "#eda338",
        "accent_soft": "rgba(237, 163, 56, 0.16)",
        "chip_bg": "#161b23",
        "chip_border": "#2b323d",
        "lang_palette": [
            "#eda338",
            "#5893d4",
            "#9b7bd4",
            "#4da6a0",
            "#e06c60",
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
        "accent": "#c47a12",
        "accent_soft": "rgba(196, 122, 18, 0.12)",
        "chip_bg": "#f1efe8",
        "chip_border": "#dcd8cd",
        "lang_palette": [
            "#c47a12",
            "#3a76c0",
            "#8462ba",
            "#2f857e",
            "#cf5b50",
            "#8c877f",
        ],
    },
}

PROJECTS = [
    {
        "slug": "project-lem",
        "title": "LEM",
        "lines": [
            "Web dashboard and Go agent for monitoring",
            "and managing Linux workstations remotely.",
        ],
        "tags": ["Go", "SvelteKit", "K8s"],
    },
    {
        "slug": "project-homelab",
        "title": "Kubernetes Homelab",
        "lines": [
            "Self-hosted 3-node cluster for my apps,",
            "backed by redundant storage and remote access.",
        ],
        "tags": ["Proxmox", "RKE2", "ZFS"],
    },
    {
        "slug": "project-craftpane",
        "title": "CraftPane",
        "lines": [
            "Self-hosted web panel built with Go and",
            "SvelteKit for running Docker Minecraft servers.",
        ],
        "tags": ["Go", "SvelteKit", "Docker"],
        "linked": False,
    },
    {
        "slug": "project-kioku",
        "title": "Kioku",
        "lines": [
            "Offline-first, Anki-compatible flashcard app",
            "built in SvelteKit for self-hosted studying.",
        ],
        "tags": ["SvelteKit", "Dexie", "PostgreSQL"],
    },
    {
        "slug": "project-pangolin",
        "title": "pangolin-blueprint-controller",
        "lines": [
            "Go controller that automatically exposes",
            "Kubernetes services through Pangolin tunnels.",
        ],
        "tags": ["Go", "Kubernetes"],
    },
]

STACK_ROWS = [
    ("LANGUAGES", ["Go", "Python", "TypeScript", "Bash", "PowerShell"]),
    (
        "INFRASTRUCTURE",
        [
            "Linux",
            "RKE2 K8s",
            "Proxmox VE",
            "TrueNAS ZFS",
            "Ansible",
            "Docker",
            "GitLab CI",
            "Helm",
        ],
    ),
    (
        "IDENTITY & SEC",
        [
            "Keycloak (OIDC/LDAP)",
            "Active Directory",
            "Zero-Trust",
            "Palo Alto NGFW",
            "CrowdStrike",
        ],
    ),
    (
        "WEB & HARDWARE",
        ["SvelteKit", "Tailwind", "PostgreSQL", "Prisma", "Custom PCBs", "3D CAD"],
    ),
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
    total_contribs = int(cal["totalContributions"])
    active_days = sum(1 for d in days if d["contributionCount"] > 0)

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
        "updated_label": now.strftime("%b %d, %Y").lower().replace(" 0", " "),
        "total_contribs": total_contribs,
        "active_days": active_days,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "public_repos": user["repositories"]["totalCount"],
        "latest_repo_name": latest_repo["name"] if latest_repo else "—",
        "latest_pushed": relative_time(latest_repo["pushedAt"], now) if latest_repo else "—",
        "top_langs": top_langs,
        "top_lang_label": f"{top_langs[0][0]} · {top_langs[0][1]:.0f}%" if top_langs else "Go",
        "weeks": weeks,
    }


def mono_pill_width(label: str, font_px: float = 11.0, pad_x: float = 9.0) -> float:
    return round(len(label) * (font_px * 0.61) + pad_x * 2, 1)


def render_header(theme_name: str, m: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 840, 196
    rows = [
        ("role", "sysadmin @ odu"),
        ("latest", m["latest_repo_name"]),
        ("pushed", m["latest_pushed"]),
        ("streak", f"{m['current_streak']}d  (best {m['longest_streak']}d)"),
        ("top lang", m["top_lang_label"]),
    ]
    telemetry_rows = []
    for idx, (k, v) in enumerate(rows):
        y = 73 + idx * 23
        telemetry_rows.append(
            f"<g>"
            f'<text x="524" y="{y}" class="faint" font-size="11.5">{esc(k)}</text>'
            f'<text x="820" y="{y}" class="fg mono" font-size="11.5" text-anchor="end">{esc(v)}</text>'
            f"</g>"
        )

    taglines = [
        "linux &amp; k8s infrastructure",
        "endpoint security tooling",
        "fault-tolerant homelabs",
        "custom vr hardware &amp; pcbs",
    ]
    tagline_delays = [-0.5, -12.5, -8.5, -4.5]
    tagline_els = []
    for idx, (phrase, delay) in enumerate(zip(taglines, tagline_delays)):
        cls = "cycle cycle-first" if idx == 0 else "cycle"
        tagline_els.append(
            f'<text x="2" y="156" class="{cls}" style="animation-delay:{delay:.1f}s">'
            f'<tspan fill="transparent">i build </tspan>'
            f'<tspan class="accent-txt" font-weight="600">{phrase}</tspan>'
            f"</text>"
        )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="hiro — Systems and Security">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .sep {{ stroke: {t["sep"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .mute {{ fill: {t["mute"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  .mono {{ font-family: {MONO}; }}
  .accent-txt {{ fill: {t["accent"]}; font-family: {SANS}; }}
  .cycle {{ font-family: {SANS}; font-size: 22px; opacity: 0; animation: cycle 16s ease-in-out infinite; }}
  .cycle-first {{ opacity: 1; }}
  @keyframes cycle {{
    0% {{ opacity: 0; }}
    2.5% {{ opacity: 1; }}
    21% {{ opacity: 1; }}
    23.5% {{ opacity: 0; }}
    100% {{ opacity: 0; }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    .cycle {{ animation: none; opacity: 0; }}
    .cycle-first {{ opacity: 1; }}
  }}
</style>

<!-- Left hero copy -->
<g>
  <text x="2" y="48" class="mute" font-size="18">hey, i&apos;m</text>

  <text x="0" y="114" class="fg" font-size="72" font-weight="700" letter-spacing="-2.0">hiro</text>

  <text x="2" y="156" class="mute" font-size="22">i build</text>
  {"".join(tagline_els)}
</g>

<!-- Right about card -->
<g>
  <rect class="card" x="504.5" y="10.5" width="335" height="175" rx="10"/>
  <text x="524" y="37" class="mute" font-size="12">a bit about me!</text>
  <line class="sep" x1="524" y1="49" x2="820" y2="49"/>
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


def render_project_card(theme_name: str, proj: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 412, 144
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

    title_size = "15.5" if len(proj["title"]) > 22 else "16.5"
    arrow_el = (
        f'<path d="M380 35 l7 -7 M381 28 h6 v6" fill="none" stroke="{t["accent"]}" '
        f'stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>'
        if proj.get("linked", True)
        else ""
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(proj["title"])}">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .mute {{ fill: {t["mute"]}; font-family: {SANS}; }}
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>

<!-- Top row: title + arrow -->
<g>
  <text x="22" y="35" class="fg" font-size="{title_size}" font-weight="600" letter-spacing="-0.2">{esc(proj["title"])}</text>
  {arrow_el}
</g>
<!-- Description -->
<g>
  <text x="22" y="64" class="mute" font-size="12.5">{esc(proj["lines"][0])}</text>
  <text x="22" y="83" class="mute" font-size="12.5">{esc(proj["lines"][1])}</text>
</g>

<!-- Bottom tags -->
<g>
  {"".join(tag_els)}
</g>
</svg>
"""


def render_stats(theme_name: str, m: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 840, 198

    kpis = [
        (f"{m['total_contribs']:,}", "contributions (12mo)", True),
        (str(m["active_days"]), "active days", False),
        (f"{m['current_streak']}d", "current streak", False),
        (f"{m['longest_streak']}d", "longest streak", False),
    ]
    kpi_els = []
    for idx, (val, label, highlight) in enumerate(kpis):
        x = 24 + idx * 204
        val_cls = "accent-val" if highlight else "fg"
        kpi_els.append(
            f"<g>"
            f'<text x="{x}" y="48" class="{val_cls} mono" font-size="26" font-weight="600">{esc(val)}</text>'
            f'<text x="{x}" y="68" class="mute" font-size="11.5">{esc(label)}</text>'
            f"</g>"
        )

    # Smooth weekly contribution cadence sparkline (replaces redundant 12-month square grid)
    weeks = m["weeks"][-53:]
    totals = [sum(int(d["contributionCount"]) for d in wk["contributionDays"]) for wk in weeks]
    max_wk = max(totals) if totals else 1
    scale_max = max(max_wk, 1)
    n = len(totals)

    x_left, x_right = 24.0, 816.0
    y_top, y_bot = 114.0, 164.0
    step_x = (x_right - x_left) / max(1, n - 1)
    xs = [x_left + i * step_x for i in range(n)]
    ys = [y_bot - (v / scale_max) * (y_bot - y_top) for v in totals]

    # Monotonic cubic Hermite spline (Fritsch-Carlson) for smooth, overshoot-free curve
    if n >= 2:
        slopes = [(ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) for i in range(n - 1)]
        tangents = [0.0] * n
        tangents[0] = slopes[0]
        tangents[-1] = slopes[-1]
        for i in range(1, n - 1):
            if slopes[i - 1] * slopes[i] <= 0:
                tangents[i] = 0.0
            else:
                avg = (slopes[i - 1] + slopes[i]) * 0.5
                limit = 2.0 * min(abs(slopes[i - 1]), abs(slopes[i]))
                tangents[i] = max(-limit, min(limit, avg))

        line_parts = [f"M{xs[0]:.1f},{ys[0]:.1f}"]
        for i in range(n - 1):
            dx = xs[i + 1] - xs[i]
            c1x = xs[i] + dx / 3.0
            c1y = max(y_top, min(y_bot, ys[i] + tangents[i] * dx / 3.0))
            c2x = xs[i + 1] - dx / 3.0
            c2y = max(y_top, min(y_bot, ys[i + 1] - tangents[i + 1] * dx / 3.0))
            line_parts.append(
                f"C{c1x:.1f},{c1y:.1f} {c2x:.1f},{c2y:.1f} {xs[i + 1]:.1f},{ys[i + 1]:.1f}"
            )
        line_d = " ".join(line_parts)
        area_d = f"{line_d} L{xs[-1]:.1f},{y_bot:.1f} L{xs[0]:.1f},{y_bot:.1f} Z"
    else:
        line_d = f"M{x_left:.1f},{y_bot:.1f} L{x_right:.1f},{y_bot:.1f}"
        area_d = f"{line_d} Z"

    # Month ticks aligned to actual week boundaries
    month_labels = []
    seen_month = ""
    last_lbl_x = -999.0
    for i, wk in enumerate(weeks):
        days = wk["contributionDays"]
        if not days:
            continue
        d_obj = dt.date.fromisoformat(days[0]["date"])
        if i == 0 and d_obj.day > 15:
            seen_month = d_obj.strftime("%Y-%m")
            continue
        ym = d_obj.strftime("%Y-%m")
        if ym != seen_month:
            seen_month = ym
            if xs[i] - last_lbl_x >= 46.0 and xs[i] <= x_right - 26.0:
                month_labels.append(
                    f'<text x="{xs[i]:.1f}" y="182" class="faint" font-size="9.5">{d_obj.strftime("%b").lower()}</text>'
                )
                last_lbl_x = xs[i]

    # Latest point marker
    end_x, end_y = (xs[-1], ys[-1]) if n else (x_right, y_bot)
    fill_top_op = "0.26" if theme_name == "dark" else "0.20"
    y_mid = (y_top + y_bot) * 0.5
    grad_id = f"cadence-grad-{theme_name}"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="GitHub contribution activity">
<defs>
  <linearGradient id="{grad_id}" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="{t["accent"]}" stop-opacity="{fill_top_op}"/>
    <stop offset="100%" stop-color="{t["accent"]}" stop-opacity="0"/>
  </linearGradient>
</defs>
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .sep {{ stroke: {t["sep"]}; stroke-width: 1; }}
  .grid {{ stroke: {t["sep"]}; stroke-width: 1; stroke-dasharray: 2 4; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .accent-val {{ fill: {t["accent"]}; font-family: {MONO}; }}
  .mute {{ fill: {t["mute"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  .mono {{ font-family: {MONO}; }}
  .halo {{ animation: ping 3s ease-in-out infinite; }}
  @keyframes ping {{ 0%, 100% {{ opacity: 0.45; }} 50% {{ opacity: 0.10; }} }}
  @media (prefers-reduced-motion: reduce) {{ .halo {{ animation: none; }} }}
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>

{"".join(kpi_els)}
<line class="sep" x1="24" y1="82" x2="816" y2="82"/>

<text x="24" y="101" class="faint" font-size="10" letter-spacing="1.2">WEEKLY CADENCE</text>
<text x="816" y="101" class="faint" font-size="10" text-anchor="end">peak {max_wk}/wk  ·  updated {esc(m["updated_label"])}</text>

<line class="grid" x1="24" y1="{y_mid:.1f}" x2="816" y2="{y_mid:.1f}"/>
<line class="sep" x1="24" y1="{y_bot:.1f}" x2="816" y2="{y_bot:.1f}"/>

<path d="{area_d}" fill="url(#{grad_id})"/>
<path d="{line_d}" fill="none" stroke="{t["accent"]}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>

<circle class="halo" cx="{end_x:.1f}" cy="{end_y:.1f}" r="6" fill="{t["accent"]}"/>
<circle cx="{end_x:.1f}" cy="{end_y:.1f}" r="2.8" fill="{t["accent"]}"/>

{"".join(month_labels)}
</svg>
"""


def render_langs(theme_name: str, m: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 840, 108
    langs = m["top_langs"]
    palette = t["lang_palette"]

    bar_x = 24.0
    bar_w = 792.0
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
            f'<rect x="{cur_x:.2f}" y="44" width="{seg_w:.2f}" height="8" rx="2" fill="{col}"/>'
        )
        cur_x += seg_w + gap

    # Distribute legend items proportionally by measured width across bar_w
    item_widths = []
    for name, pct in langs:
        pct_str = f"{pct:.1f}%"
        name_w = len(name) * 7.0
        pct_w = len(pct_str) * 6.7
        item_widths.append(14.0 + name_w + 6.0 + pct_w)
    total_items_w = sum(item_widths)
    extra_gap = max(14.0, (bar_w - total_items_w) / max(1, n - 1)) if n > 1 else 0.0

    legend_els = []
    lx = bar_x
    for idx, (name, pct) in enumerate(langs):
        col = palette[idx % len(palette)]
        pct_str = f"{pct:.1f}%"
        name_w = len(name) * 7.0
        legend_els.append(
            f"<g>"
            f'<circle cx="{lx + 4:.1f}" cy="79" r="3.5" fill="{col}"/>'
            f'<text x="{lx + 14:.1f}" y="83" class="fg mono" font-size="11.5">{esc(name)}</text>'
            f'<text x="{lx + 14 + name_w + 6:.1f}" y="83" class="faint" font-size="11">{pct_str}</text>'
            f"</g>"
        )
        lx += item_widths[idx] + extra_gap

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Top languages">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  .mono {{ font-family: {MONO}; }}
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>

<text x="24" y="28" class="faint" font-size="10.5" letter-spacing="1.2">TOP LANGUAGES</text>
<text x="816" y="28" class="faint" font-size="10" text-anchor="end">public source repos</text>

<clipPath id="bar-clip"><rect x="24" y="44" width="792" height="8" rx="4"/></clipPath>
<g clip-path="url(#bar-clip)">{"".join(segs)}</g>

{"".join(legend_els)}
</svg>
"""


def render_stack(theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 840, 174

    rows_svg = []
    for r_idx, (group_label, items) in enumerate(STACK_ROWS):
        y = 30 + r_idx * 36
        chips = []
        cx = 166.0
        for item in items:
            pw = mono_pill_width(item, font_px=11.0, pad_x=9.5)
            chips.append(
                f'<rect x="{cx:.1f}" y="{y - 14}" width="{pw:.1f}" height="23" rx="5.5" '
                f'fill="{t["chip_bg"]}" stroke="{t["chip_border"]}" stroke-width="1"/>'
                f'<text x="{cx + pw / 2:.1f}" y="{y + 1.5}" fill="{t["fg"]}" font-family="{MONO}" '
                f'font-size="11" text-anchor="middle">{esc(item)}</text>'
            )
            cx += pw + 7.0

        sep = (
            f'<line class="sep" x1="24" y1="{y + 18}" x2="816" y2="{y + 18}"/>'
            if r_idx < len(STACK_ROWS) - 1
            else ""
        )
        rows_svg.append(
            f"<g>"
            f'<text x="24" y="{y + 1.5}" class="faint" font-size="10" letter-spacing="1.2">{esc(group_label)}</text>'
            f'{"".join(chips)}'
            f"</g>{sep}"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Technical stack">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .sep {{ stroke: {t["sep"]}; stroke-width: 1; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  /* static crisp architectural spec card */
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>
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
                render_project_card(theme_name, proj), encoding="utf-8"
            )
        (ASSETS / f"stats-{theme_name}.svg").write_text(
            render_stats(theme_name, metrics), encoding="utf-8"
        )
        (ASSETS / f"langs-{theme_name}.svg").write_text(
            render_langs(theme_name, metrics), encoding="utf-8"
        )
        (ASSETS / f"stack-{theme_name}.svg").write_text(
            render_stack(theme_name), encoding="utf-8"
        )

    print(
        f"Generated SVGs in {ASSETS} "
        f"(contribs={metrics['total_contribs']}, active_days={metrics['active_days']}, "
        f"streak={metrics['current_streak']}d, best={metrics['longest_streak']}d, "
        f"latest={metrics['latest_repo_name']} {metrics['latest_pushed']})"
    )


if __name__ == "__main__":
    main()
