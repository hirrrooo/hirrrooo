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
        "heat": ["#161b22", "#4d231f", "#803028", "#b53f33", "#e05344"],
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
        "heat": ["#ece9e1", "#f0c2bc", "#e38f85", "#d86053", "#cf4436"],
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
    for key in ("PROFILE_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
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

    # Quantile thresholds for heatmap levels 1..4 based on non-zero days
    nonzero = sorted(d["contributionCount"] for d in days if d["contributionCount"] > 0)
    if nonzero:
        q1 = nonzero[max(0, int(len(nonzero) * 0.25) - 1)]
        q2 = nonzero[max(0, int(len(nonzero) * 0.55) - 1)]
        q3 = nonzero[max(0, int(len(nonzero) * 0.82) - 1)]
    else:
        q1, q2, q3 = 1, 3, 6

    def heat_level(count: int) -> int:
        if count <= 0:
            return 0
        if count <= q1:
            return 1
        if count <= q2:
            return 2
        if count <= q3:
            return 3
        return 4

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
        "heat_level": heat_level,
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
        "fault-tolerant homelabs",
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


def render_stats(theme_name: str, m: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 840, 240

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
            f'<text x="{x}" y="54" class="{val_cls} mono" font-size="27" font-weight="600">{esc(val)}</text>'
            f'<text x="{x}" y="75" class="mute" font-size="11.5">{esc(label)}</text>'
            f"</g>"
        )

    # Heatmap grid (up to 53 weeks x 7 days)
    weeks = m["weeks"][-53:]
    cell = 11
    gap = 3
    step = cell + gap
    grid_w = len(weeks) * step - gap
    grid_x = 816 - grid_w  # right-align cleanly with right padding 24px
    grid_y = 110

    day_labels = [
        (1, "mon"),
        (3, "wed"),
        (5, "fri"),
    ]
    day_label_els = [
        f'<text x="24" y="{grid_y + row * step + 9}" class="faint" font-size="9.5">{lbl}</text>'
        for row, lbl in day_labels
    ]

    heat_fn = m["heat_level"]
    cells = []
    for wi, week in enumerate(weeks):
        x = grid_x + wi * step
        col_delay = (wi * 0.14) % 5.6
        for day in week["contributionDays"]:
            row = int(day["weekday"])
            y = grid_y + row * step
            lvl = heat_fn(int(day["contributionCount"]))
            fill = t["heat"][lvl]
            if lvl == 4:
                cells.append(
                    f'<rect class="hi" x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" '
                    f'fill="{fill}" style="animation-delay:{col_delay:.2f}s"/>'
                )
            else:
                cells.append(
                    f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" fill="{fill}"/>'
                )

    # Legend on bottom right
    legend = []
    lx = 708
    for lvl, col in enumerate(t["heat"]):
        legend.append(
            f'<rect x="{lx + lvl * 14}" y="213" width="10" height="10" rx="2" fill="{col}"/>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="GitHub contribution activity">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .sep {{ stroke: {t["sep"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .accent-val {{ fill: {t["accent"]}; font-family: {MONO}; }}
  .mute {{ fill: {t["mute"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  .mono {{ font-family: {MONO}; }}
  .hi {{ animation: ember 5.6s ease-in-out infinite; }}
  @keyframes ember {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.68; }} }}
  @media (prefers-reduced-motion: reduce) {{ .hi {{ animation: none; }} }}
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>

{"".join(kpi_els)}
<line class="sep" x1="24" y1="92" x2="816" y2="92"/>

{"".join(day_label_els)}
<g>{"".join(cells)}</g>

<text x="24" y="222" class="faint" font-size="10">last 12 months  ·  updated {esc(m["updated_label"])}</text>
<text x="699" y="222" class="faint" font-size="10" text-anchor="end">less</text>
{"".join(legend)}
<text x="782" y="222" class="faint" font-size="10">more</text>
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
                render_project_card(theme_name, proj, metrics), encoding="utf-8"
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
