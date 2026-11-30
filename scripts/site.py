#!/usr/bin/env python3
"""用 data/versions.json 生成镜像下载站（Tor 风格的静态页），产物推到 page 分支给 GitHub Pages 用。

输入：data/versions.json（Action 每次同步后写入）+ site/template.html + site/assets/*
输出：<out>/index.html、<out>/assets/*、<out>/data/versions.json、<out>/.nojekyll
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "site" / "template.html"
ASSETS = ROOT / "site" / "assets"

# 卡片展示顺序（按用户习惯把桌面端排前面）
ORDER = [
    "windows-x86_64",
    "windows-i686",
    "macos",
    "linux-x86_64",
    "linux-aarch64",
    "android-aarch64",
    "android-armv7",
    "android-x86_64",
]

OS_NAME = {"windows": "Windows", "macos": "macOS", "linux": "Linux", "android": "Android"}

ICONS = {
    "windows": (
        '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">'
        '<path d="M3 5.6l7.2-1v6.9H3V5.6zm8.4-1.1L21 3.2v8.3h-9.6V4.5zM3 13.1h7.2v6.9L3 19.1v-6z'
        'm8.4 0H21v8.3l-9.6-1.3v-7z" fill="currentColor"/></svg>'
    ),
    "macos": (
        '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">'
        '<defs><mask id="apple-bite"><rect width="24" height="24" fill="#fff"/>'
        '<circle cx="18.4" cy="9.2" r="3.9" fill="#000"/></mask></defs>'
        '<circle cx="11.2" cy="14" r="7.5" fill="currentColor" mask="url(#apple-bite)"/>'
        '<path d="M12.1 6.3c.2-1.7 1.5-2.9 3.2-3-.2 1.6-1.5 2.9-3.2 3z" fill="currentColor"/></svg>'
    ),
    "linux": (
        '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">'
        '<ellipse cx="9.2" cy="21.2" rx="2" ry="1" fill="currentColor"/>'
        '<ellipse cx="14.8" cy="21.2" rx="2" ry="1" fill="currentColor"/>'
        '<ellipse cx="12" cy="14" rx="5.7" ry="7.3" fill="currentColor"/>'
        '<ellipse cx="12" cy="14.9" rx="3" ry="4.4" fill="#fff" fill-opacity=".82"/>'
        '<ellipse cx="9.9" cy="8.8" rx="1" ry="1.05" fill="#fff"/>'
        '<ellipse cx="14.1" cy="8.8" rx="1" ry="1.05" fill="#fff"/>'
        '<circle cx="9.9" cy="8.9" r=".45" fill="currentColor"/>'
        '<circle cx="14.1" cy="8.9" r=".45" fill="currentColor"/>'
        '<path d="M12 10.4l1.5 1.3-1.5 1.3-1.5-1.3z" fill="#f2b544"/></svg>'
    ),
    "android": (
        '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">'
        '<path d="M7.3 6.2 5.9 3.8a.3.3 0 0 1 .5-.3l1.4 2.4c1.3-.6 2.7-.9 4.2-.9s2.9.3 4.2.9l1.4-2.4a.3.3 0 0 1 .5.3'
        'l-1.4 2.4C19.7 7.8 21 10.3 21 13.2v.6H3v-.6c0-2.9 1.3-5.4 4.3-7zM7 10.6a.8.8 0 1 0 0 1.6.8.8 0 0 0 0-1.6zm10 0'
        'a.8.8 0 1 0 0 1.6.8.8 0 0 0 0-1.6zM3 14.6h18v3.6c0 1.5-1.2 2.6-2.6 2.6H5.6C4.2 20.8 3 19.7 3 18.2v-3.6z'
        '" fill="currentColor"/></svg>'
    ),
}

ARCH_NOTE = {
    ("windows", "x86_64"): "64 位 · 便携版",
    ("windows", "i686"): "32 位 · 便携版",
    ("linux", "x86_64"): "64 位",
    ("linux", "aarch64"): "ARM64",
    ("android", "aarch64"): "ARM64",
    ("android", "armv7"): "ARMv7 32 位",
    ("android", "x86_64"): "模拟器 / x86 平板",
    ("macos", "universal"): "Universal 通用包",
}


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def total_size(files: list[dict]) -> str:
    return human_size(sum(int(item.get("size") or 0) for item in files))


def local_time(iso: str) -> tuple[str, str, str]:
    """UTC ISO → (北京时间可读串, 日期, ISO 原文)。解析失败时退回原文字符串。"""
    try:
        moment = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return iso, iso, iso
    local = moment.astimezone(timezone(timedelta(hours=8)))
    return local.strftime("%Y-%m-%d %H:%M"), local.strftime("%Y-%m-%d"), iso


def favicon_data_uri() -> str:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40">'
        '<rect width="40" height="40" rx="9" fill="#7D4698"/>'
        '<circle cx="20" cy="20" r="11.5" fill="none" stroke="#fff" stroke-opacity=".5" stroke-width="1.6"/>'
        '<circle cx="20" cy="20" r="5.5" fill="#fff"/></svg>'
    )
    return quote(svg, safe="")


def sort_files(files: list[dict]) -> list[dict]:
    def rank(item: dict) -> int:
        key = item.get("key", "")
        return ORDER.index(key) if key in ORDER else len(ORDER)

    return sorted(files, key=rank)


def render_cards(files: list[dict]) -> str:
    blocks: list[str] = []
    for item in files:
        os_key = item.get("os", "")
        arch = item.get("arch", "")
        name = html.escape(item.get("filename", ""))
        size = human_size(int(item.get("size") or 0))
        digest = item.get("sha256", "")
        href = html.escape(item.get("mirror_url", ""))
        upstream = html.escape(item.get("upstream_url", ""))
        note = ARCH_NOTE.get((os_key, arch), arch)
        title = OS_NAME.get(os_key, os_key.title())
        blocks.append(
            f"""    <article class="card" data-os="{os_key}" data-arch="{arch}">
      <span class="badge">推荐</span>
      <div class="card-head">
        <span class="card-ico">{ICONS.get(os_key, "")}</span>
        <div>
          <h3>{title}</h3>
          <p class="arch">{html.escape(note)}</p>
        </div>
      </div>
      <p class="file">{name}</p>
      <div class="meta">
        <span>{size}</span>
        <button class="copy" type="button" data-copy="{digest}" title="复制 SHA256">SHA256 ⧉</button>
      </div>
      <a class="btn" href="{href}" rel="noopener"
         data-download data-name="{name}" data-size="{size}" data-hash="{digest}"
         data-url="{href}" data-upstream="{upstream}">下载 <span class="arrow" aria-hidden="true">↓</span></a>
      <div class="links">
        <a href="{href}" rel="noopener">Release 直链</a><span aria-hidden="true">·</span>
        <a href="{upstream}" rel="noopener">上游原文件 ↗</a>
      </div>
    </article>"""
        )
    return "\n".join(blocks)


def render_hash_rows(files: list[dict]) -> str:
    rows: list[str] = []
    for item in files:
        name = html.escape(item.get("filename", ""))
        size = human_size(int(item.get("size") or 0))
        digest = item.get("sha256", "")
        if not item.get("official_sha256"):
            status = '<span class="tag tag-mute" title="官方清单未收录该文件">未收录</span>'
        elif item.get("checksum_match") is False:
            status = '<span class="tag tag-warn" title="官方清单哈希与文件不一致">清单滞后</span>'
        else:
            status = '<span class="tag tag-ok" title="与官方清单一致">一致</span>'
        rows.append(
            f"""          <tr>
            <td class="f-name">{name}</td>
            <td class="f-size">{size}</td>
            <td><span class="f-hash">{digest}</span>
              <button class="copy" type="button" data-copy="{digest}" title="复制 SHA256">复制</button></td>
            <td class="f-tag">{status}</td>
          </tr>"""
        )
    return "\n".join(rows)


def render_mismatch(files: list[dict]) -> str:
    uncovered = [item for item in files if not item.get("official_sha256")]
    bad = [
        item
        for item in files
        if item.get("official_sha256") and item.get("checksum_match") is False
    ]
    tail = ""
    if uncovered:
        names = "、".join(html.escape(item.get("filename", "")) for item in uncovered)
        tail = (
            f"\n      <p class=\"sub\">另有 {len(uncovered)} 个文件不在官方 "
            f"<code>sha256sums.txt</code> 里，无法交叉核对（{names}）；"
            "哈希取自镜像文件本身，同样可以用于校验。</p>"
        )
    if not bad:
        return (
            '    <p class="note note-ok">官方清单覆盖的 %d 个安装包，SHA256 全部一致。%s</p>'
            % (len(files) - len(uncovered), tail.strip().replace("\n", " "))
        )
    items = "".join(
        f"<li><code>{html.escape(item.get('filename', ''))}</code><br>"
        f"官方清单 <code>{item.get('official_sha256', '')}</code><br>"
        f"实际文件 <code>{item.get('sha256', '')}</code></li>"
        for item in bad
    )
    return f"""    <div class="note">
      <h3>有 {len(bad)} 个文件与官方 sha256sums.txt 不一致</h3>
      <p>
        这些文件从官方同一个地址多次独立下载，哈希稳定一致；判断是上游发布后替换了安装包、清单没跟着更新。
        下表里的 SHA256 是镜像文件的真实哈希，下载后请按它校验。
      </p>
      <ol>{items}</ol>{tail}
    </div>"""


def fetch_stats(repo: str) -> dict:
    """取仓库的 star / fork 数，构建时烤进页面，免得全靠浏览器现拉。

    只在 SITE_STATS=1 时联网（Action 里会开），本地跑测试不联网。
    token 从 GITHUB_TOKEN / GH_TOKEN 读，没有也能查，只是可能被限流。
    """
    if os.environ.get("SITE_STATS") != "1":
        return {}
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "tor-browser-mirror-site",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"https://api.github.com/repos/{repo}", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            info = json.load(response)
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError):
        return {}
    stats = {}
    if isinstance(info.get("stargazers_count"), int):
        stats["stars"] = info["stargazers_count"]
    if isinstance(info.get("forks_count"), int):
        stats["forks"] = info["forks_count"]
    return stats


def build(manifest_path: Path, out: Path) -> dict:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = sort_files(data.get("files", []))
    if not files:
        raise ValueError("versions.json 里没有 files，无法生成页面")

    version = data.get("version", "")
    repo = data.get("repository") or ""
    release_url = data.get("release_url") or ""
    if not repo:
        # 老版本 versions.json 没有 repository 字段，就从 release_url 里反推
        match = re.match(r"https://github\.com/([^/]+/[^/]+)/releases/", release_url)
        repo = match.group(1) if match else "JimmyXiao2026/Tor-browser-Mirror"
    if not release_url:
        release_url = f"https://github.com/{repo}/releases/tag/{version}"
    synced_at, synced_date, synced_iso = local_time(data.get("updated_at", ""))
    upstream_sha = data.get("upstream", {}).get("dist") or ""
    if upstream_sha:
        upstream_sha = upstream_sha.rstrip("/") + "/sha256sums.txt"

    template = TEMPLATE.read_text(encoding="utf-8")
    fields = {
        "VERSION": html.escape(version),
        "REPO": html.escape(repo),
        "REPO_URL": f"https://github.com/{repo}",
        "RELEASE_URL": html.escape(release_url),
        "UPSTREAM_SHA_URL": html.escape(upstream_sha),
        "CARD_COUNT": str(len(files)),
        "TOTAL_SIZE": total_size(files),
        "SYNCED_AT": synced_at,
        "SYNCED_DATE": synced_date,
        "UPDATED_ISO": synced_iso,
        "FAVICON": favicon_data_uri(),
        "CARDS": render_cards(files),
        "HASH_ROWS": render_hash_rows(files),
        "MISMATCH_BLOCK": render_mismatch(files),
        "STATS_JSON": json.dumps(fetch_stats(repo), ensure_ascii=False),
        "RELEASE_JSON": json.dumps(release_url, ensure_ascii=False),
    }
    for key, value in fields.items():
        template = template.replace("{{" + key + "}}", value)

    leftover = [token for token in template.split("{{")[1:]]
    if leftover:
        raise ValueError(f"模板里还有没替换的占位符：{leftover[0][:40]!r}")

    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(template, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")

    target_assets = out / "assets"
    target_assets.mkdir(exist_ok=True)
    for asset in ASSETS.iterdir():
        if asset.is_file():
            (target_assets / asset.name).write_bytes(asset.read_bytes())

    (out / "data").mkdir(exist_ok=True)
    (out / "data" / "versions.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    return {
        "version": version,
        "cards": len(files),
        "bytes": sum(int(item.get("size") or 0) for item in files),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成镜像下载站")
    parser.add_argument("--manifest", default="data/versions.json")
    parser.add_argument("--out", default="site-dist")
    args = parser.parse_args()

    out = Path(args.out)
    summary = build(Path(args.manifest), out)
    print(
        f"✓ 已生成 {out}/index.html：Tor Browser {summary['version']}，"
        f"{summary['cards']} 个安装包，共 {human_size(summary['bytes'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
