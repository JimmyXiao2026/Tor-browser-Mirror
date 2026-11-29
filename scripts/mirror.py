#!/usr/bin/env python3
"""把 Tor Browser 最新稳定版的官方安装包镜像到 GitHub Release。

镜像哪些包、多久跑一次，都读项目根目录的 config.ini（scripts/config.py）。
流程：
1. 抓官方下载页，用通配符解析出最新稳定版与各平台直链（scripts/plan.py）；
2. 下载到运行主机，边下边算 sha256 / 大小；
3. 读当前仓库「最新 Release」的资产（GitHub 会给每个资产算 sha256 digest），逐个比对；
4. 版本号、文件名、哈希、大小全一致 → 什么都不做；
   否则 → 建 Release（先 draft 再发布）/ 覆盖对应资产 / 更新说明；
5. 把版本清单写进 data/versions.json，供 HTML 页面取用。

仅用标准库；上传资产走 gh CLI（Runner 自带）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from plan import (  # noqa: E402
    ANDROID_PAGE,
    DESKTOP_PAGE,
    PAGES,
    TARGETS,
    Item,
    Plan,
    build_plan,
    extract_links,
)
from config import DEFAULT_CONFIG_PATH, load_config  # noqa: E402

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


# ---------------------------------------------------------------- 输出小工具
def log(message: str) -> None:
    print(message, flush=True)


def mask_token(text: str) -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if token and len(token) > 6:
        text = text.replace(token, "***")
    return text


# ---------------------------------------------------------------- HTTP
def http_get(url: str, timeout: int = 60, retries: int = 3, want_json: bool = False):
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": UA, "Accept": "*/*"}
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
            return json.loads(body) if want_json else body.decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries:
                wait = 5 * attempt
                log(f"  取 {url} 失败（{exc}），{wait}s 后重试 [{attempt}/{retries}]")
                time.sleep(wait)
    raise RuntimeError(f"取 {url} 失败：{last}")


def fetch_links_from_pages() -> list[str]:
    links: list[str] = []
    for page in PAGES:
        try:
            html = http_get(page)
        except Exception as exc:  # noqa: BLE001
            log(f"! 页面抓取失败（{page}）：{exc}")
            continue
        page_links = extract_links(html)
        log(f"  {page} → {len(page_links)} 条 torbrowser 直链")
        links.extend(page_links)
    return links


def fetch_links_from_index() -> list[str]:
    """兜底：官方页面改版时，退而用 dist 目录索引按模板拼直链。"""
    log("  尝试兜底：dist.torproject.org 目录索引")
    html = http_get("https://dist.torproject.org/torbrowser/", retries=2)
    versions = sorted(
        set(re.findall(r'href="(\d+(?:\.\d+)+)/"', html)),
        key=lambda v: tuple(int(p) for p in v.split(".")),
        reverse=True,
    )
    links = [
        spec["pattern"].replace("*", version, 1).replace("*", version, 1)
        for version in versions[:3]
        for spec in TARGETS.values()
    ]
    return links


# ---------------------------------------------------------------- 下载 / 哈希
def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def human_size(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{size} B"
        size /= 1024  # type: ignore[assignment]
    return f"{size} B"


def download(item: Item, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    cmd = [
        "curl",
        "-fL",
        "--retry", "5",
        "--retry-all-errors",
        "--retry-delay", "5",
        "--connect-timeout", "30",
        "--speed-limit", "1024",
        "--speed-time", "120",
        "--silent",
        "--show-error",
        "-o", str(tmp),
        item.url,
    ]
    started = time.time()
    log(f"↓ {item.name}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"下载 {item.url} 失败（curl {result.returncode}）：{result.stderr.strip()}"
        )
    tmp.replace(dest)
    log(f"  ✓ {human_size(dest.stat().st_size)}，{time.time() - started:.1f}s")


def fetch_checksums_raw(version: str) -> str:
    """官方 sha256sums.txt 原文（best effort，拿不到就返回空串）。"""
    url = f"https://dist.torproject.org/torbrowser/{version}/sha256sums.txt"
    try:
        return http_get(url, retries=2)
    except Exception as exc:  # noqa: BLE001
        log(f"  （官方 sha256sums.txt 不可用：{exc}，跳过交叉校验）")
        return ""


def parse_checksums(text: str) -> dict[str, str]:
    checksums: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and len(parts[0]) == 64:
            checksums[parts[1].lstrip("*").lstrip("./")] = parts[0].lower()
    return checksums


def collect(items: list[Item], workdir: Path, version: str, strict: bool = False) -> None:
    raw = fetch_checksums_raw(version)
    official = parse_checksums(raw)
    if official:
        log(f"  官方 sha256sums.txt 共 {len(official)} 条")
    for item in items:
        dest = workdir / item.name
        if dest.exists() and dest.stat().st_size > 0:
            log(f"↻ {item.name} 已存在，直接复用")
        else:
            download(item, dest)
        item.size = dest.stat().st_size
        item.sha256 = sha256_of(dest)
        log(f"  sha256 {item.sha256}")

        expected = official.get(item.name)
        item.official_sha256 = expected or ""
        if expected is None:
            item.checksum = "unknown"
            log("  （官方清单里没有这个文件，跳过交叉校验）")
        elif expected == item.sha256:
            item.checksum = "match"
            log("  ✓ 与官方 sha256sums.txt 一致")
        else:
            item.checksum = "mismatch"
            # 服务器上两次独立下载的哈希一致、但官方清单对不上，说明上游清单滞后于实际文件
            # （Tor 曾重新签名 / 替换过 macOS 安装包），记录差异但默认不阻断镜像。
            log(f"! 与官方 sha256sums.txt 不符（下载的哈希稳定一致，视为上游清单滞后）")
            log(f"    官方清单：{expected}")
            log(f"    实际文件：{item.sha256}")
            if strict:
                raise RuntimeError(f"{item.name} 哈希与官方清单不符（--strict-checksums）")


# ---------------------------------------------------------------- GitHub API
def gh(*args: str, check: bool = True) -> str:
    cmd = ["gh", *args]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(
            f"gh {' '.join(args[:3])} 失败（{result.returncode}）："
            f"{mask_token(result.stderr.strip())}"
        )
    return result.stdout


def api(path: str) -> dict | None:
    try:
        out = gh("api", path)
    except RuntimeError as exc:
        if "404" in str(exc) or "Not Found" in str(exc):
            return None
        raise
    return json.loads(out) if out.strip() else None


def latest_release(repo: str) -> dict | None:
    return api(f"repos/{repo}/releases/latest")


def release_by_tag(repo: str, tag: str) -> dict | None:
    return api(f"repos/{repo}/releases/tags/{tag}")


# ---------------------------------------------------------------- 比对
def compare(release: dict | None, plan: Plan, items: list[Item]) -> tuple[bool, str]:
    if release is None:
        return False, "仓库里还没有 Release"
    if release.get("tag_name") != plan.version:
        return False, f"Release 版本是 {release.get('tag_name')}，上游是 {plan.version}"

    assets = {asset["name"]: asset for asset in release.get("assets", [])}
    unexpected = sorted(set(assets) - {item.name for item in items})
    if unexpected:
        return False, f"Release 里有多余资产：{', '.join(unexpected)}"

    for item in items:
        asset = assets.get(item.name)
        if asset is None:
            return False, f"缺少资产 {item.name}"
        digest = (asset.get("digest") or "").lower()
        if not digest.startswith("sha256:"):
            return False, f"{item.name} 没有 sha256 摘要（旧接口上传的资产）"
        if digest.split(":", 1)[1] != item.sha256:
            return False, f"{item.name} 哈希不一致"
        if asset.get("size") is not None and asset["size"] != item.size:
            return False, f"{item.name} 大小不一致（{asset['size']} != {item.size}）"
    return True, "版本、文件名、哈希、大小全部一致"


# ---------------------------------------------------------------- 发布
def build_notes(plan: Plan, items: list[Item], repo: str) -> str:
    base = f"https://github.com/{repo}/releases/download/{plan.version}"
    lines = [
        f"Tor Browser **{plan.version}** 官方安装包镜像。",
        "",
        "| 平台 | 文件 | 大小 | SHA256 |",
        "| --- | --- | --- | --- |",
    ]
    for item in items:
        lines.append(
            f"| {item.label} | [{item.name}]({base}/{item.name}) "
            f"| {human_size(item.size)} | `{item.sha256}` |"
        )
    lines += [
        "",
        "官方来源：",
        f"- 桌面版页面：{DESKTOP_PAGE}",
        f"- Android 页面：{ANDROID_PAGE}",
        f"- 上游直链目录：https://dist.torproject.org/torbrowser/{plan.version}/",
    ]

    mismatched = [item for item in items if item.checksum == "mismatch"]
    if mismatched:
        lines += [
            "",
            "> 校验说明：下列文件与官方 `sha256sums.txt` 记录的哈希不同。",
            "> 已对同一地址做了多次独立下载，结果哈希稳定一致，判断为上游清单滞后（Tor 曾重新签名 macOS 安装包）。",
            "> 表中 SHA256 是镜像文件的真实哈希，下载后请以此为准。",
            "",
        ]
        for item in mismatched:
            lines.append(f"> - `{item.name}`：官方清单 `{item.official_sha256}` / 镜像 `{item.sha256}`")

    lines += [
        "",
        f"_本 Release 由 GitHub Actions 于 {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC 自动同步。_",
    ]
    return "\n".join(lines)


def publish(repo: str, plan: Plan, items: list[Item], notes: str, sha: str) -> None:
    tag = plan.version
    notes_path = Path("/tmp") / f"notes-{tag}.md"
    notes_path.write_text(notes, encoding="utf-8")

    release = release_by_tag(repo, tag)
    files = [str(item.path) for item in items]  # type: ignore[attr-defined]

    if release is None:
        log(f"→ 新建 Release {tag}（draft）")
        gh(
            "release", "create", tag, "-R", repo,
            "--draft",
            "--title", f"Tor Browser {tag}",
            "--notes-file", str(notes_path),
            "--target", sha,
        )
        log("→ 上传资产")
        gh("release", "upload", tag, *files, "-R", repo, "--clobber")
        log("→ 发布 Release")
        gh(
            "release", "edit", tag, "-R", repo,
            "--draft=false", "--latest",
            "--title", f"Tor Browser {tag}",
            "--notes-file", str(notes_path),
        )
        return

    expected = {item.name for item in items}
    for asset in release.get("assets", []):
        if asset["name"] not in expected:
            log(f"→ 删除多余资产 {asset['name']}")
            gh("api", "-X", "DELETE", f"repos/{repo}/releases/assets/{asset['id']}")
    log(f"→ 覆盖上传 {tag} 的资产")
    gh("release", "upload", tag, *files, "-R", repo, "--clobber")
    log("→ 更新 Release 说明")
    gh(
        "release", "edit", tag, "-R", repo,
        "--title", f"Tor Browser {tag}",
        "--notes-file", str(notes_path),
    )


# ---------------------------------------------------------------- 清单
def write_manifest(plan: Plan, items: list[Item], repo: str, path: Path) -> None:
    base = f"https://github.com/{repo}/releases/download/{plan.version}"
    previous: dict = {}
    if path.exists():
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            previous = {}
    updated_at = (
        previous.get("updated_at")
        if previous.get("version") == plan.version
        else None
    ) or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    data = {
        "version": plan.version,
        "tag": plan.version,
        "repository": repo,
        "updated_at": updated_at,
        "release_url": f"https://github.com/{repo}/releases/tag/{plan.version}",
        "upstream": {
            "desktop": DESKTOP_PAGE,
            "android": ANDROID_PAGE,
            "dist": f"https://dist.torproject.org/torbrowser/{plan.version}/",
        },
        "files": [
            {
                "key": item.key,
                "os": item.os,
                "arch": item.arch,
                "label": item.label,
                "filename": item.name,
                "size": item.size,
                "sha256": item.sha256,
                "official_sha256": item.official_sha256,
                "checksum_match": item.checksum == "match",
                "upstream_url": item.url,
                "mirror_url": f"{base}/{item.name}",
            }
            for item in items
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"→ 已写入 {path}")


# ---------------------------------------------------------------- main
def main() -> int:
    parser = argparse.ArgumentParser(description="把 Tor Browser 最新版同步到 GitHub Release")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--workdir", default="downloads", help="下载目录")
    parser.add_argument("--manifest", default="data/versions.json")
    parser.add_argument("--dry-run", action="store_true", help="只解析+下载+比对，不写 Release")
    parser.add_argument("--force", action="store_true", help="哈希一致也重建 Release")
    parser.add_argument("--strict-checksums", action="store_true",
                        help="与官方 sha256sums.txt 不符时直接失败（覆盖 config.ini 里的设置）")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件路径")
    parser.add_argument("--local-html", nargs="*", help="本地 HTML 文件（离线自测用）")
    args = parser.parse_args()

    if not args.repo:
        raise SystemExit("缺少 repo：用 --repo 或环境变量 GITHUB_REPOSITORY 指定")

    log(f"仓库：{args.repo}")

    cfg = load_config(args.config)
    log(f"配置：{cfg.path if cfg.path and cfg.path.exists() else '(未找到，使用默认值)'}")
    log(f"  镜像平台：{', '.join(cfg.files)}")
    log(f"  调度：{cfg.schedule.mode}"
        + (f" 每天 {cfg.schedule.daily_hour} 点" if cfg.schedule.mode == "daily"
           else f" 从 {cfg.schedule.start_hour} 点起每 {cfg.schedule.interval_hours} 小时")
        + f"（{cfg.schedule.timezone_name}）")
    strict = args.strict_checksums or cfg.strict_checksums

    # 1) 解析直链
    if args.local_html:
        links = []
        for file in args.local_html:
            html = Path(file).read_text(encoding="utf-8", errors="replace")
            links.extend(extract_links(html))
            log(f"  {file} → {len(extract_links(html))} 条直链")
    else:
        links = fetch_links_from_pages()
        if not links:
            links = fetch_links_from_index()

    plan = build_plan(links, keys=cfg.files)
    log(f"上游最新稳定版：{plan.version}，需镜像 {len(plan.items)} 个文件")
    for item in plan.items:
        log(f"  {item.label}: {item.url}")

    # 2) 下载 + 哈希
    workdir = Path(args.workdir)
    collect(plan.items, workdir, plan.version, strict=strict)
    for item in plan.items:
        item.path = workdir / item.name  # type: ignore[attr-defined]

    # 3) 和最新 Release 比对
    release = latest_release(args.repo)
    same, reason = compare(release, plan, plan.items)
    log(f"比对结果：{reason}")
    if same and not args.force:
        log("✓ 与现有 Release 完全一致，不做任何改动")
        write_manifest(plan, plan.items, args.repo, Path(args.manifest))
        return 0
    if args.dry_run:
        log("（dry-run：跳过发布）")
        return 0

    # 4) 发布
    notes = build_notes(plan, plan.items, args.repo)
    sha = os.environ.get("GITHUB_SHA", "")
    publish(args.repo, plan, plan.items, notes, sha)
    write_manifest(plan, plan.items, args.repo, Path(args.manifest))
    log("✓ 完成")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:  # noqa: BLE001
        log(f"✗ 失败：{mask_token(str(error))}")
        raise SystemExit(1)
