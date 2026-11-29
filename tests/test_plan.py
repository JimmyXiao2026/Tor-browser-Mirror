#!/usr/bin/env python3
"""离线自测：用 tests/fixtures 里从官方页面抽出的 <a> 片段，验证通配符解析。

跑法：python3 tests/test_plan.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from plan import build_plan, extract_links, match_wildcard, stable_versions  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"

EXPECTED_VERSION = "16.0.3"
EXPECTED = {
    "linux-x86_64": f"https://dist.torproject.org/torbrowser/{EXPECTED_VERSION}/tor-browser-linux-x86_64-{EXPECTED_VERSION}.tar.xz",
    "macos": f"https://dist.torproject.org/torbrowser/{EXPECTED_VERSION}/tor-browser-macos-{EXPECTED_VERSION}.dmg",
    "windows-i686": f"https://dist.torproject.org/torbrowser/{EXPECTED_VERSION}/tor-browser-windows-i686-portable-{EXPECTED_VERSION}.exe",
    "android-aarch64": f"https://dist.torproject.org/torbrowser/{EXPECTED_VERSION}/tor-browser-android-aarch64-{EXPECTED_VERSION}.apk",
    "android-armv7": f"https://dist.torproject.org/torbrowser/{EXPECTED_VERSION}/tor-browser-android-armv7-{EXPECTED_VERSION}.apk",
}


def load_links() -> list[str]:
    links: list[str] = []
    for file in sorted(FIXTURES.glob("*.html")):
        links.extend(extract_links(file.read_text(encoding="utf-8", errors="replace")))
    return links


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def test_versions(links: list[str]) -> None:
    versions = stable_versions(links)
    check(versions[0] == EXPECTED_VERSION, f"最新稳定版应为 {EXPECTED_VERSION}，实际 {versions}")
    check("16.0a14" not in versions, "alpha 通道不应出现在稳定版列表里")
    check(any("16.0a14" in link for link in links), "fixture 里应包含 alpha 直链，才能验证排除逻辑")


def test_plan(links: list[str]) -> None:
    plan = build_plan(links)
    check(plan.version == EXPECTED_VERSION, f"plan 版本错误：{plan.version}")
    check(not plan.missing, f"缺少必选包：{plan.missing}")
    check(len(plan.items) == 5, f"默认应镜像 5 个文件，实际 {len(plan.items)}")

    by_key = {item.key: item.url for item in plan.items}
    for key, url in EXPECTED.items():
        check(by_key.get(key) == url, f"{key} 直链不匹配：\n  期望 {url}\n  实际 {by_key.get(key)}")

    for item in plan.items:
        check(item.version == EXPECTED_VERSION, f"{item.name} 版本不一致")
        check(item.name not in item.url.rsplit("/", 1)[0], "目录段不应出现在文件名里")


def test_optional(links: list[str]) -> None:
    plan = build_plan(links, include_optional=True)
    keys = [item.key for item in plan.items]
    check(len(keys) == 7, f"include_optional 应镜像 7 个文件，实际 {len(keys)}")
    check("windows-x86_64" in keys and "linux-aarch64" in keys, f"缺可选目标：{keys}")
    check(keys[0] == "linux-x86_64", "输出顺序应与 TARGETS 一致")


def test_alpha_not_selected(links: list[str]) -> None:
    pattern = "https://dist.torproject.org/torbrowser/*/tor-browser-android-aarch64-*.apk"
    url = match_wildcard(links, pattern, EXPECTED_VERSION)
    check(
        url == EXPECTED["android-aarch64"],
        f"通配符应命中稳定版而不是 alpha：{url}",
    )
    # 目录段和文件名段版本不一致的伪造链接，不应命中
    fake = "https://dist.torproject.org/torbrowser/16.0.3/tor-browser-android-aarch64-16.0a14.apk"
    check(match_wildcard([fake], pattern, EXPECTED_VERSION) is None, "跨版本拼接的链接不应命中")


def test_missing_raises(links: list[str]) -> None:
    only_linux = [l for l in links if "linux-x86_64" in l and EXPECTED_VERSION in l]
    try:
        build_plan(only_linux)
    except ValueError as error:
        check("缺少必选包" in str(error), f"报错文案不对：{error}")
    else:
        raise AssertionError("只给 Linux 包时应当报缺项")


def main() -> int:
    links = load_links()
    check(links, "fixture 没有解析出任何直链")
    print(f"fixture 解析到 {len(links)} 条直链，版本 {stable_versions(links)}")

    for case in (
        test_versions,
        test_plan,
        test_optional,
        test_alpha_not_selected,
        test_missing_raises,
    ):
        case(links)
        print(f"✓ {case.__name__}")

    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
