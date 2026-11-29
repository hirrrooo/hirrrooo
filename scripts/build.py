#!/usr/bin/env python3
"""Generate dual-theme SVGs and sync README.md for github.com/hirrrooo."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import pathlib
import re
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

USERNAME = "hirrrooo"
SKIP_REPOS = {"hirrrooo", "takethelead"}
ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
README = ROOT / "README.md"

TRANSIENT_HTTP_CODES = {500, 502, 503, 504}
MAX_ATTEMPTS = 4
MAX_RETRY_AFTER_SECS = 60.0
MAX_REPO_NAME_LEN = 24

# Minimal paginated GraphQL query: public non-fork repos + profile contribution calendar.
QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    contributionsCollection {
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
      after: $cursor
      ownerAffiliations: OWNER
      isFork: false
      privacy: PUBLIC
      orderBy: { field: PUSHED_AT, direction: DESC }
    ) {
      totalCount
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        name
        pushedAt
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
        "border": "#262c36",
        "sep": "#21262d",
        "fg": "#f0efe9",
        "mute": "#9399a3",
        "faint": "#8b949e",
        "accent": "#eda338",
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
        "border": "#e0ddd4",
        "sep": "#e8e5dc",
        "fg": "#191715",
        "mute": "#5e5a54",
        "faint": "#6b665f",
        "accent": "#c47a12",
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

PROJECTS: list[dict[str, Any]] = [
    {
        "slug": "project-pangolin",
        "title": "pangolin-blueprint-controller",
        "lines": [
            "Go controller that automatically exposes",
            "Kubernetes services through Pangolin tunnels.",
        ],
        "tags": ["Go", "Kubernetes"],
        "url": "https://github.com/hirrrooo/pangolin-blueprint-controller",
        "status": None,
    },
    {
        "slug": "project-kioku",
        "title": "Kioku",
        "lines": [
            "Offline-first, Anki-compatible flashcard app",
            "built in SvelteKit for self-hosted studying.",
        ],
        "tags": ["SvelteKit", "Dexie", "PostgreSQL"],
        "url": "https://git.hiro.rip/hiro/kioku",
        "status": None,
    },
    {
        "slug": "project-lem",
        "title": "LEM",
        "lines": [
            "Outbound Go agent and dashboard for Linux",
            "patching, remote shells, and fleet telemetry.",
        ],
        "tags": ["Go", "SvelteKit", "Kubernetes"],
        "url": None,
        "status": "private",
    },
    {
        "slug": "project-homelab",
        "title": "Kubernetes Homelab",
        "lines": [
            "Self-hosted 3-node cluster for my apps,",
            "backed by redundant storage and remote access.",
        ],
        "tags": ["Proxmox", "RKE2", "ZFS"],
        "url": None,
        "status": "homelab",
    },
]

SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Helvetica Neue', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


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


def _parse_retry_after(headers: Any) -> float | None:
    if headers is None:
        return None
    raw = headers.get("Retry-After")
    if raw is None:
        return None
    raw_str = str(raw).strip()
    try:
        val = float(raw_str)
    except ValueError:
        return None
    return val if val >= 0 else None


def _is_http_rate_limit(code: int, headers: Any, body_text: str) -> bool:
    if code == 429:
        return True
    if code == 403:
        if headers is not None:
            if headers.get("Retry-After") is not None:
                return True
            if str(headers.get("X-RateLimit-Remaining", "")).strip() == "0":
                return True
        if "rate limit" in body_text.lower():
            return True
    return False


def _graphql_request(
    query: str, variables: dict[str, Any], token: str
) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    rate_limit_slept = False

    attempt = 0
    while True:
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
                resp_headers = resp.headers
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", errors="replace")
            if _is_http_rate_limit(err.code, err.headers, detail):
                retry_after = _parse_retry_after(err.headers)
                if (
                    not rate_limit_slept
                    and retry_after is not None
                    and retry_after <= MAX_RETRY_AFTER_SECS
                ):
                    rate_limit_slept = True
                    time.sleep(retry_after)
                    continue
                raise RuntimeError(
                    f"GitHub GraphQL rate limited (HTTP {err.code}, Retry-After={err.headers.get('Retry-After') if err.headers else None}): {detail}"
                ) from err
            if err.code in TRANSIENT_HTTP_CODES and attempt + 1 < MAX_ATTEMPTS:
                time.sleep(2**attempt)
                attempt += 1
                continue
            raise RuntimeError(f"GitHub GraphQL error {err.code}: {detail}") from err
        except (urllib.error.URLError, TimeoutError) as err:
            if attempt + 1 < MAX_ATTEMPTS:
                time.sleep(2**attempt)
                attempt += 1
                continue
            raise RuntimeError(f"GitHub GraphQL network error: {err}") from err

        errors = body.get("errors") or []
        if errors:
            is_rate_limited = any(
                isinstance(e, dict) and e.get("type") == "RATE_LIMITED" for e in errors
            )
            if is_rate_limited:
                retry_after = _parse_retry_after(resp_headers)
                if (
                    not rate_limit_slept
                    and retry_after is not None
                    and retry_after <= MAX_RETRY_AFTER_SECS
                ):
                    rate_limit_slept = True
                    time.sleep(retry_after)
                    continue
                raise RuntimeError(
                    f"GitHub GraphQL rate limited (Retry-After={resp_headers.get('Retry-After') if resp_headers else None}): {errors}"
                )
            raise RuntimeError(f"GraphQL returned errors: {errors}")

        data = body.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("user"), dict):
            raise RuntimeError(f"GraphQL response missing data.user: {body}")
        return data["user"]


def fetch_github_data() -> dict[str, Any]:
    token = get_token()
    cursor: str | None = None
    seen_cursors: set[str] = set()
    merged_user: dict[str, Any] | None = None
    all_nodes: list[dict[str, Any]] = []
    total_count = 0

    while True:
        user = _graphql_request(QUERY, {"login": USERNAME, "cursor": cursor}, token)
        repos_conn = user.get("repositories") or {}
        nodes = repos_conn.get("nodes") or []
        all_nodes.extend(n for n in nodes if isinstance(n, dict))
        total_count = int(repos_conn.get("totalCount") or len(all_nodes))

        if merged_user is None:
            merged_user = {
                "contributionsCollection": user.get("contributionsCollection") or {},
                "repositories": {"totalCount": total_count, "nodes": all_nodes},
            }
        else:
            merged_user["repositories"]["totalCount"] = total_count

        page_info = repos_conn.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            break
        next_cursor = page_info.get("endCursor")
        if not isinstance(next_cursor, str) or not next_cursor:
            raise RuntimeError("GraphQL pagination error: hasNextPage is true but endCursor is missing")
        if next_cursor in seen_cursors:
            raise RuntimeError(f"GraphQL pagination error: repeating endCursor {next_cursor!r}")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    assert merged_user is not None
    return merged_user


def format_pushed_date(iso_ts: str | None) -> str:
    if not iso_ts:
        return "—"
    then = dt.datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    return f"{then.strftime('%b')} {then.day}"


def compute_metrics(user: dict[str, Any]) -> dict[str, Any]:
    contrib_coll = user.get("contributionsCollection") or {}
    cal = contrib_coll.get("contributionCalendar") or {}
    weeks = [w for w in (cal.get("weeks") or []) if isinstance(w, dict)]
    days = [
        d
        for w in weeks
        for d in (w.get("contributionDays") or [])
        if isinstance(d, dict)
    ]
    total_contribs = int(cal.get("totalContributions") or 0)
    active_days = sum(1 for d in days if int(d.get("contributionCount") or 0) > 0)
    weekly_avg = round(total_contribs / max(1.0, len(days) / 7.0))

    # Current streak (forgive today if 0 so morning rebuilds don't reset streak)
    current_streak = 0
    for idx, d in enumerate(reversed(days)):
        if int(d.get("contributionCount") or 0) > 0:
            current_streak += 1
        elif idx == 0:
            continue
        else:
            break

    longest_streak = 0
    run = 0
    for d in days:
        if int(d.get("contributionCount") or 0) > 0:
            run += 1
            if run > longest_streak:
                longest_streak = run
        else:
            run = 0

    repos_conn = user.get("repositories") or {}
    repos = [r for r in (repos_conn.get("nodes") or []) if isinstance(r, dict)]

    eligible_repos = [
        r for r in repos if str(r.get("name") or "").lower() not in SKIP_REPOS
    ]
    latest_repo = eligible_repos[0] if eligible_repos else None

    lang_bytes: dict[str, int] = {}
    for r in eligible_repos:
        edges = (r.get("languages") or {}).get("edges") or []
        for edge in edges:
            if not isinstance(edge, dict):
                continue
            node = edge.get("node")
            if not isinstance(node, dict) or not node.get("name"):
                continue
            name = str(node["name"])
            lang_bytes[name] = lang_bytes.get(name, 0) + int(edge.get("size") or 0)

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

    # Aggregate contributions by weekday (Mon..Sun; GitHub weekday 0=Sun..6=Sat)
    weekday_order = [
        (1, "mon", "mondays"),
        (2, "tue", "tuesdays"),
        (3, "wed", "wednesdays"),
        (4, "thu", "thursdays"),
        (5, "fri", "fridays"),
        (6, "sat", "saturdays"),
        (0, "sun", "sundays"),
    ]
    totals_by_wd: dict[int, int] = {wd: 0 for wd, _, _ in weekday_order}
    for d in days:
        wd = d.get("weekday")
        if wd is not None and int(wd) in totals_by_wd:
            totals_by_wd[int(wd)] += int(d.get("contributionCount") or 0)

    max_wd_val = max(totals_by_wd.values()) if totals_by_wd else 0
    if max_wd_val > 0:
        peak_day_label = max(weekday_order, key=lambda item: totals_by_wd[item[0]])[2]
    else:
        peak_day_label = "—"

    raw_latest = str(latest_repo.get("name") or "") if latest_repo else ""
    latest_repo_name = truncate(raw_latest, MAX_REPO_NAME_LEN) if raw_latest else "—"
    latest_pushed = (
        format_pushed_date(latest_repo.get("pushedAt")) if latest_repo else "—"
    )

    return {
        "total_contribs": total_contribs,
        "active_days": active_days,
        "weekly_avg": weekly_avg,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "public_repos": int(repos_conn.get("totalCount") or len(repos)),
        "latest_repo_name": latest_repo_name,
        "latest_pushed": latest_pushed,
        "top_langs": top_langs,
        "weekday_order": weekday_order,
        "totals_by_wd": totals_by_wd,
        "max_wd_val": max_wd_val,
        "peak_day_label": peak_day_label,
    }


def mono_pill_width(label: str, font_px: float = 11.0, pad_x: float = 9.0) -> float:
    return round(len(label) * (font_px * 0.61) + pad_x * 2, 1)


def render_header(theme_name: str, m: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 840, 188
    rows = [
        ("latest", m["latest_repo_name"]),
        ("pushed", m["latest_pushed"]),
        ("streak", f"{m['current_streak']}d  (best {m['longest_streak']}d)"),
        ("public repos", str(m["public_repos"])),
    ]
    telemetry_rows = []
    for idx, (k, v) in enumerate(rows):
        y = 76 + idx * 24
        telemetry_rows.append(
            f"<g>"
            f'<text x="524" y="{y}" class="faint" font-size="11.5">{esc(k)}</text>'
            f'<text x="820" y="{y}" class="fg mono" font-size="11.5" text-anchor="end">{esc(v)}</text>'
            f"</g>"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Jermaine — Systems and Security">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .sep {{ stroke: {t["sep"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .mute {{ fill: {t["mute"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  .mono {{ font-family: {MONO}; }}
  .accent-txt {{ fill: {t["accent"]}; font-family: {SANS}; }}
</style>

<!-- Left hero copy -->
<g>
  <text x="2" y="46" class="mute" font-size="18">hey, i&apos;m</text>
  <text x="0" y="112" class="fg" font-size="68" font-weight="700" letter-spacing="-1.8">Jermaine</text>
  <text x="2" y="154" class="mute" font-size="21">i build <tspan class="accent-txt" font-weight="600">linux, k8s &amp; security tooling</tspan></text>
</g>

<!-- Right GitHub snapshot card -->
<g>
  <rect class="card" x="504.5" y="14.5" width="335" height="156" rx="10"/>
  <text x="524" y="41" class="faint" font-size="11" letter-spacing="1.1">SNAPSHOT</text>
  <line class="sep" x1="524" y1="53" x2="820" y2="53"/>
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
    if proj.get("url"):
        top_right = (
            f'<path d="M380 35 l7 -7 M381 28 h6 v6" fill="none" stroke="{t["accent"]}" '
            f'stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    elif proj.get("status"):
        top_right = (
            f'<text x="390" y="34" class="faint" font-size="10.5" '
            f'text-anchor="end">{esc(str(proj["status"]))}</text>'
        )
    else:
        top_right = ""

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(proj["title"])}">
<style>
  .card {{ fill: {t["card"]}; stroke: {t["border"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .mute {{ fill: {t["mute"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
</style>

<rect class="card" x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10"/>

<!-- Top row: title + link arrow or status -->
<g>
  <text x="22" y="35" class="fg" font-size="{title_size}" font-weight="600" letter-spacing="-0.2">{esc(proj["title"])}</text>
  {top_right}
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


def render_activity(theme_name: str, m: dict[str, Any]) -> str:
    t = THEMES[theme_name]
    w, h = 840, 240

    kpis = [
        (f"{m['total_contribs']:,}", "contributions", True, 0),
        (str(m["active_days"]), "active days", False, 158),
        (f"{m['weekly_avg']}/wk", "weekly avg", False, 298),
    ]
    kpi_els = []
    for val, label, highlight, x in kpis:
        val_cls = "accent-val" if highlight else "fg"
        kpi_els.append(
            f"<g>"
            f'<text x="{x}" y="70" class="{val_cls} mono" font-size="27" font-weight="600">{esc(val)}</text>'
            f'<text x="{x}" y="91" class="mute" font-size="11.5">{esc(label)}</text>'
            f"</g>"
        )

    # 7 floating vertical bars (Mon..Sun) on a clean baseline
    bar_x0 = 486.0
    bar_w = 28.0
    bar_gap = 26.0
    bar_max_h = 56.0
    bar_base_y = 98.0
    muted_op = "0.34" if theme_name == "dark" else "0.40"
    totals_by_wd = m["totals_by_wd"]
    max_wd_val = m["max_wd_val"]
    scale_max = max(max_wd_val, 1)
    bars_svg = []

    for idx, (wd, short_lbl, _) in enumerate(m["weekday_order"]):
        bx = bar_x0 + idx * (bar_w + bar_gap)
        val = totals_by_wd[wd]
        is_peak = max_wd_val > 0 and val == max_wd_val
        fill_h = max(5.0, (val / scale_max) * bar_max_h) if val > 0 else 0.0
        fill_y = bar_base_y - fill_h
        lbl_cls = "fg mono" if is_peak else "faint"
        bar_cls = ' class="peak-bar"' if is_peak else ""
        fill_op = "1" if is_peak else muted_op

        fill_rect = (
            f'<rect{bar_cls} x="{bx:.1f}" y="{fill_y:.1f}" width="{bar_w:.1f}" '
            f'height="{fill_h:.1f}" rx="3.5" fill="{t["accent"]}" fill-opacity="{fill_op}"/>'
            if fill_h > 0
            else ""
        )
        bars_svg.append(
            f"<g>"
            f"{fill_rect}"
            f'<text x="{bx + bar_w / 2:.1f}" y="116" class="{lbl_cls}" font-size="10" '
            f'text-anchor="middle">{esc(short_lbl)}</text>'
            f"</g>"
        )

    # Bottom band: top languages bar + fixed 3x2 grid legend
    langs = m["top_langs"]
    palette = t["lang_palette"]
    bar_x = 0.0
    bar_w_lang = 840.0
    gap = 2.5
    n = len(langs)
    usable_w = bar_w_lang - gap * max(0, n - 1)

    segs = []
    cur_x = bar_x
    for idx, (name, pct) in enumerate(langs):
        seg_w = max(4.0, usable_w * (pct / 100.0))
        if idx == n - 1:
            seg_w = max(4.0, bar_x + bar_w_lang - cur_x)
        col = palette[idx % len(palette)]
        segs.append(
            f'<rect x="{cur_x:.2f}" y="170" width="{seg_w:.2f}" height="7" rx="2" fill="{col}"/>'
        )
        cur_x += seg_w + gap

    col_xs = (0, 290, 580)
    row_ys = (199, 223)
    legend_els = []
    for idx, (name, pct) in enumerate(langs[:6]):
        col = palette[idx % len(palette)]
        lx = col_xs[idx % 3]
        ly = row_ys[idx // 3]
        pct_str = f"{pct:.1f}%"
        display_name = truncate(name, 22)
        legend_els.append(
            f"<g>"
            f'<circle cx="{lx + 4}" cy="{ly - 4}" r="3.5" fill="{col}"/>'
            f'<text x="{lx + 14}" y="{ly}" class="fg mono" font-size="11.5">'
            f'{esc(display_name)}<tspan class="faint" dx="8">{esc(pct_str)}</tspan>'
            f"</text>"
            f"</g>"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="GitHub activity, weekday rhythm, and top languages">
<style>
  .sep {{ stroke: {t["sep"]}; stroke-width: 1; }}
  .fg {{ fill: {t["fg"]}; font-family: {SANS}; }}
  .accent-val {{ fill: {t["accent"]}; font-family: {MONO}; }}
  .mute {{ fill: {t["mute"]}; font-family: {SANS}; }}
  .faint {{ fill: {t["faint"]}; font-family: {MONO}; }}
  .mono {{ font-family: {MONO}; }}
  .peak-bar {{ animation: breathe 4.2s ease-in-out infinite; }}
  @keyframes breathe {{ 0%, 100% {{ fill-opacity: 1; }} 50% {{ fill-opacity: 0.76; }} }}
  @media (prefers-reduced-motion: reduce) {{ .peak-bar {{ animation: none; }} }}
</style>

<line class="sep" x1="0" y1="0.5" x2="{w}" y2="0.5"/>

<!-- Top left: 12-month headline KPIs -->
<text x="0" y="25" class="faint" font-size="10" letter-spacing="1.2">12 MONTHS</text>
{"".join(kpi_els)}
<text x="0" y="116" class="faint" font-size="10">most active: {esc(m["peak_day_label"])}</text>

<line class="sep" x1="454" y1="16" x2="454" y2="118"/>

<!-- Top right: floating Mon-Sun rhythm bars on baseline -->
<text x="486" y="25" class="faint" font-size="10" letter-spacing="1.2">WEEKDAY RHYTHM</text>
<line class="sep" x1="486" y1="98.5" x2="{w}" y2="98.5"/>
{"".join(bars_svg)}

<line class="sep" x1="0" y1="136.5" x2="{w}" y2="136.5"/>

<!-- Bottom: top languages -->
<text x="0" y="157" class="faint" font-size="10" letter-spacing="1.2">TOP LANGUAGES</text>
<text x="{w}" y="157" class="faint" font-size="10" text-anchor="end">public source repos</text>

<clipPath id="lang-clip"><rect x="0" y="170" width="{w}" height="7" rx="3.5"/></clipPath>
<g clip-path="url(#lang-clip)">{"".join(segs)}</g>

{"".join(legend_els)}

<line class="sep" x1="0" y1="{h - 0.5:.1f}" x2="{w}" y2="{h - 0.5:.1f}"/>
</svg>
"""


def replace_chunk(content: str, marker: str, body: str) -> str:
    pattern = re.compile(
        rf"(<!-- {re.escape(marker)} starts -->).*?(<!-- {re.escape(marker)} ends -->)",
        re.DOTALL,
    )
    if not pattern.search(content):
        raise RuntimeError(f"Missing README marker pair for '{marker}'")
    return pattern.sub(lambda m: f"{m.group(1)}\n{body}\n{m.group(2)}", content, count=1)


def build_selected_work_md() -> str:
    cards: list[str] = []
    for proj in PROJECTS:
        desc = " ".join(proj["lines"])
        tags = ", ".join(proj["tags"])
        status_note = f" [{proj['status']}]" if proj.get("status") else ""
        alt = esc(f"{proj['title']}{status_note}: {desc} ({tags})")
        slug = proj["slug"]
        pic = (
            f'<picture><source media="(prefers-color-scheme: dark)" '
            f'srcset="assets/{slug}-dark.svg">'
            f'<img alt="{alt}" src="assets/{slug}-light.svg" width="49%"></picture>'
        )
        url = proj.get("url")
        if url:
            cards.append(f'<a href="{esc(str(url))}">{pic}</a>')
        else:
            cards.append(pic)

    rows: list[str] = []
    for i in range(0, len(cards), 2):
        rows.append("&nbsp;".join(cards[i : i + 2]))
    return "\n\n".join(rows)


def build_activity_md(m: dict[str, Any]) -> str:
    langs_summary = ", ".join(f"{name} {pct:.1f}%" for name, pct in m["top_langs"])
    alt = esc(
        f"GitHub activity: {m['total_contribs']:,} contributions over the last 12 months, "
        f"{m['active_days']} active days, {m['weekly_avg']}/wk average, "
        f"most active: {m['peak_day_label']}; "
        f"top public languages: {langs_summary or 'none'}."
    )
    return (
        f'<picture><source media="(prefers-color-scheme: dark)" '
        f'srcset="assets/activity-dark.svg">'
        f'<img alt="{alt}" src="assets/activity-light.svg" width="100%"></picture>'
    )


def sync_readme(m: dict[str, Any]) -> None:
    content = README.read_text(encoding="utf-8")
    content = replace_chunk(content, "selected-work", build_selected_work_md())
    content = replace_chunk(content, "activity", build_activity_md(m))
    README.write_text(content, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build dual-theme profile SVGs and sync README.md."
    )
    parser.add_argument(
        "--fixture",
        type=pathlib.Path,
        help="Read saved GitHub user JSON fixture instead of calling the GitHub API.",
    )
    parser.add_argument(
        "--save-fixture",
        type=pathlib.Path,
        help="Save fetched GitHub user JSON to this path for offline iteration.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ASSETS.mkdir(parents=True, exist_ok=True)

    if args.fixture:
        user = json.loads(args.fixture.read_text(encoding="utf-8"))
    else:
        user = fetch_github_data()
        if args.save_fixture:
            args.save_fixture.parent.mkdir(parents=True, exist_ok=True)
            args.save_fixture.write_text(
                json.dumps(user, indent=2) + "\n", encoding="utf-8"
            )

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
        (ASSETS / f"activity-{theme_name}.svg").write_text(
            render_activity(theme_name, metrics), encoding="utf-8"
        )

    sync_readme(metrics)

    print(
        f"Generated SVGs and synced README.md "
        f"(contribs={metrics['total_contribs']}, active_days={metrics['active_days']}, "
        f"weekly_avg={metrics['weekly_avg']}/wk, streak={metrics['current_streak']}d, "
        f"best={metrics['longest_streak']}d, latest={metrics['latest_repo_name']} {metrics['latest_pushed']})"
    )


if __name__ == "__main__":
    main()
