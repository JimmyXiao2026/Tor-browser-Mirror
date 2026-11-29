#!/usr/bin/env python3
"""离线自测：用造假数据验证站点生成器，不联网、不需要真实 Release。

跑法：python3 tests/test_site.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_site_module():
    """scripts/site.py 与标准库 site 同名，必须按路径加载。"""
    spec = importlib.util.spec_from_file_location("site_builder", ROOT / "scripts" / "site.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


site = load_site_module()

VERSION = "9.9.9"
REPO = "someone/forked-mirror"

FILES = [
    ("linux-x86_64", "linux", "x86_64", "tor-browser-linux-x86_64-9.9.9.tar.xz", True, 100),
    ("linux-aarch64", "linux", "aarch64", "tor-browser-linux-aarch64-9.9.9.tar.xz", True, 100),
    ("macos", "macos", "universal", "tor-browser-macos-9.9.9.dmg", False, 200),
    ("windows-i686", "windows", "i686", "tor-browser-windows-i686-portable-9.9.9.exe", None, 300),
    ("windows-x86_64", "windows", "x86_64", "tor-browser-windows-x86_64-portable-9.9.9.exe", True, 400),
    ("android-aarch64", "android", "aarch64", "tor-browser-android-aarch64-9.9.9.apk", True, 500),
    ("android-armv7", "android", "armv7", "tor-browser-android-armv7-9.9.9.apk", True, 600),
    ("android-x86_64", "android", "x86_64", "tor-browser-android-x86_64-9.9.9.apk", True, 700),
]


def make_manifest(with_repository: bool) -> dict:
    files = []
    for key, os_key, arch, name, match, size in FILES:
        official = "" if match is None else f"{'0' * 63}{size % 10}"
        files.append(
            {
                "key": key,
                "os": os_key,
                "arch": arch,
                "filename": name,
                "size": size,
                "sha256": f"{'a' * 63}{size % 10}",
                "official_sha256": official,
                "checksum_match": match,
                "mirror_url": f"https://github.com/{REPO}/releases/download/{VERSION}/{name}",
                "upstream_url": f"https://dist.torproject.org/torbrowser/{VERSION}/{name}",
            }
        )
    data = {
        "version": VERSION,
        "tag": VERSION,
        "release_url": f"https://github.com/{REPO}/releases/tag/{VERSION}",
        "updated_at": "2026-11-29T13:21:05Z",
        "upstream": {"dist": f"https://dist.torproject.org/torbrowser/{VERSION}/"},
        "files": files,
    }
    if with_repository:
        data["repository"] = REPO
    return data


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def build(manifest: dict) -> tuple[str, dict]:
    tmp = Path(tempfile.mkdtemp())
    manifest_path = tmp / "versions.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    out = tmp / "dist"
    info = site.build(manifest_path, out)
    page = (out / "index.html").read_text(encoding="utf-8")
    return page, {"info": info, "out": out}


def test_no_placeholder_left() -> None:
    page, _ = build(make_manifest(True))
    check("{{" not in page, "生成结果里还有未替换的占位符")


def test_cards_and_links() -> None:
    page, _ = build(make_manifest(True))
    check(page.count('class="card "'.strip()) >= 8 or page.count("<article class=\"card\"") == 8,
          f"卡片数量应为 8，实际 {page.count('<article class=\"card\"')}")
    for _, _, _, name, _, _ in FILES:
        check(name in page, f"页面里缺少文件名 {name}")
        check(f"https://github.com/{REPO}/releases/download/{VERSION}/{name}" in page,
              f"页面里缺少 Release 直链 {name}")


def test_mismatch_counts() -> None:
    page, _ = build(make_manifest(True))
    # 只有一个文件既有官方值又不一致
    check("有 1 个文件与官方 sha256sums.txt 不一致" in page, "不一致提示的计数不对")
    check("另有 1 个文件不在官方" in page, "未收录官方清单的文件应单独提示")
    check('class="tag tag-warn"' in page, "表格里应有清单滞后标签")
    check('class="tag tag-ok"' in page, "表格里应有一致标签")
    check('class="tag tag-mute"' in page, "表格里应有未收录标签")


def test_repository_resolution() -> None:
    page, _ = build(make_manifest(True))
    check(f"https://github.com/{REPO}" in page, "应使用 manifest 里的 repository")
    # 老 manifest 没有 repository，只能从 release_url 反推
    page, _ = build(make_manifest(False))
    check(f"https://github.com/{REPO}/releases/tag/{VERSION}" in page, "应从 release_url 反推出仓库")
    check("JimmyXiao2026/Tor-browser-Mirror" not in page, "fork 后不应写死原作者仓库")


def test_outputs() -> None:
    _, extra = build(make_manifest(True))
    out: Path = extra["out"]
    for rel in ("index.html", ".nojekyll", "assets/style.css", "assets/app.js", "data/versions.json"):
        check((out / rel).exists(), f"缺少输出文件 {rel}")
    check(not (out / "assets" / "template.html").exists(), "assets 目录不应混入模板")


def main() -> int:
    for case in (
        test_no_placeholder_left,
        test_cards_and_links,
        test_mismatch_counts,
        test_repository_resolution,
        test_outputs,
    ):
        case()
        print(f"✓ {case.__name__}")
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
