"""从 Tor Project 官方下载页的 HTML 里，用通配符解析出「最新稳定版 + 各平台直链」。

纯离线逻辑，不做任何网络请求，方便用 tests/ 里的 HTML 片段做回归测试。

官方页面结构（2026 版）：
    <a href="https://dist.torproject.org/torbrowser/16.0.3/tor-browser-linux-x86_64-16.0.3.tar.xz">
    <a href="https://dist.torproject.org/torbrowser/16.0a14/tor-browser-linux-x86_64-16.0a14.tar.xz">

直链规律：
    https://dist.torproject.org/torbrowser/{版本}/{包名}-{版本}.{扩展名}
其中版本号在目录段和文件名里各出现一次，所以用「通配符 + 捕获组一致性」即可锁定一条直链，
既拿到 URL 又能校验它确实是当前最新版本，不会误抓到 16.0a14 这种 alpha 通道。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

BASE = "https://dist.torproject.org/torbrowser"

DESKTOP_PAGE = "https://download.torproject.org/tor-browser-for-desktop/"
ANDROID_PAGE = "https://download.torproject.org/tor-browser-for-android/"
PAGES = (DESKTOP_PAGE, ANDROID_PAGE)

# 从页面里抽 href 的粗匹配（只认 dist.torproject.org 的 torbrowser 目录）
_ANCHOR_RE = re.compile(r'href="(https://dist\.torproject\.org/torbrowser/[^"?#]+)"')
_VERSION_DIR_RE = re.compile(r"^https://dist\.torproject\.org/torbrowser/([^/]+)/")
_STABLE_RE = re.compile(r"\d+(?:\.\d+)+")

# 通配符模板：* 会被替换成捕获组，所有捕获组必须等于同一个版本号
TARGETS: dict[str, dict[str, str]] = {
    "linux-x86_64": {
        "os": "linux",
        "arch": "x86_64",
        "label": "Linux x86_64 (tar.xz)",
        "pattern": "https://dist.torproject.org/torbrowser/*/tor-browser-linux-x86_64-*.tar.xz",
        "ext": ".tar.xz",
    },
    "macos": {
        "os": "macos",
        "arch": "universal",
        "label": "macOS (dmg)",
        "pattern": "https://dist.torproject.org/torbrowser/*/tor-browser-macos-*.dmg",
        "ext": ".dmg",
    },
    "windows-i686": {
        "os": "windows",
        "arch": "i686",
        "label": "Windows i686 portable (exe)",
        "pattern": "https://dist.torproject.org/torbrowser/*/tor-browser-windows-i686-portable-*.exe",
        "ext": ".exe",
    },
    "android-aarch64": {
        "os": "android",
        "arch": "aarch64",
        "label": "Android aarch64 (apk)",
        "pattern": "https://dist.torproject.org/torbrowser/*/tor-browser-android-aarch64-*.apk",
        "ext": ".apk",
    },
    "android-armv7": {
        "os": "android",
        "arch": "armv7",
        "label": "Android armv7 (apk)",
        "pattern": "https://dist.torproject.org/torbrowser/*/tor-browser-android-armv7-*.apk",
        "ext": ".apk",
    },
    "windows-x86_64": {
        "os": "windows",
        "arch": "x86_64",
        "label": "Windows x86_64 portable (exe)",
        "pattern": "https://dist.torproject.org/torbrowser/*/tor-browser-windows-x86_64-portable-*.exe",
        "ext": ".exe",
        "optional": "true",
    },
    "linux-aarch64": {
        "os": "linux",
        "arch": "aarch64",
        "label": "Linux aarch64 (tar.xz)",
        "pattern": "https://dist.torproject.org/torbrowser/*/tor-browser-linux-aarch64-*.tar.xz",
        "ext": ".tar.xz",
        "optional": "true",
    },
}


@dataclass
class Item:
    key: str
    label: str
    os: str
    arch: str
    name: str
    url: str
    version: str
    sha256: str = ""
    size: int = 0
    path: Path | None = None
    official_sha256: str = ""
    checksum: str = "unknown"  # match / mismatch / unknown


@dataclass
class Plan:
    version: str
    items: list[Item] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def extract_links(html: str) -> list[str]:
    """抽页面里所有 torbrowser 直链（去重、排序）。"""
    return sorted(set(_ANCHOR_RE.findall(html)))


def stable_versions(links: list[str]) -> list[str]:
    """按数值从大到小排出稳定版（排除 16.0a14 这类 alpha/beta 通道）。"""
    found: set[str] = set()
    for link in links:
        match = _VERSION_DIR_RE.match(link)
        if not match:
            continue
        version = match.group(1)
        if _STABLE_RE.fullmatch(version):
            found.add(version)
    return sorted(found, key=_version_key, reverse=True)


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _wildcard_to_regex(pattern: str) -> re.Pattern[str]:
    """把 `*` 通配符编译成带捕获组的正则（每个 * 一个组）。"""
    parts = [re.escape(p) for p in pattern.split("*")]
    return re.compile("^" + "(.+)".join(parts) + "$")


def match_wildcard(links: list[str], pattern: str, version: str) -> str | None:
    """在 links 里找符合通配符模板、且所有 * 都等于 version 的那条直链。

    这样 16.0a14 的同名包不会被误命中：目录段和文件名段的版本必须一致。
    """
    regex = _wildcard_to_regex(pattern)
    for link in links:
        match = regex.match(link)
        if not match:
            continue
        captures = set(match.groups())
        if captures == {version}:
            return link
    return None


def build_plan(links: list[str], include_optional: bool = False) -> Plan:
    """选出能凑齐必选包的最高稳定版本；否则返回缺项，供上层报错。"""
    candidates = stable_versions(links)
    if not candidates:
        raise ValueError("页面里没有找到任何稳定版直链，页面结构可能变了")

    wanted = {
        key: spec
        for key, spec in TARGETS.items()
        if include_optional or spec.get("optional") != "true"
    }

    last: Plan | None = None
    for version in candidates:
        plan = Plan(version=version)
        for key, spec in wanted.items():
            url = match_wildcard(links, spec["pattern"], version)
            if not url:
                if spec.get("optional") != "true":
                    plan.missing.append(key)
                continue
            plan.items.append(
                Item(
                    key=key,
                    label=spec["label"],
                    os=spec["os"],
                    arch=spec["arch"],
                    name=url.rsplit("/", 1)[-1],
                    url=url,
                    version=version,
                )
            )
        if not plan.missing:
            plan.items.sort(key=lambda item: list(wanted).index(item.key))
            return plan
        last = plan

    assert last is not None
    raise ValueError(
        f"{last.version} 缺少必选包：{', '.join(last.missing)}（官方页面可能只更新了部分平台）"
    )
