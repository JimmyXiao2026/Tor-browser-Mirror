#!/usr/bin/env python3
"""离线自测：config.ini 解析 + 调度判定。

跑法：python3 tests/test_config.py
"""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from config import FILES, Schedule, load_config, should_run  # noqa: E402


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def write_config(text: str) -> Path:
    handle = tempfile.NamedTemporaryFile("w", suffix=".ini", delete=False, encoding="utf-8")
    handle.write(text)
    handle.close()
    return Path(handle.name)


def test_repo_config_defaults() -> None:
    """仓库里的 config.ini 必须能被正常解析。"""
    config = load_config(ROOT / "config.ini")
    check(set(config.files) == set(FILES.values()), f"默认应全开 8 个平台，实际 {config.files}")
    check(config.schedule.mode in {"daily", "interval"}, f"mode 异常：{config.schedule.mode}")
    check(config.schedule.timezone_name == "Asia/Shanghai", f"默认时区异常：{config.schedule.timezone_name}")


def test_files_switch() -> None:
    path = write_config(
        "[files]\n"
        "linux_x86_64 = yes\n"
        "linux_aarch64 = no\n"
        "macos = yes\n"
        "windows_i686 = no\n"
        "windows_x86_64 = yes\n"
        "android_aarch64 = no\n"
        "android_armv7 = yes\n"
    )
    config = load_config(path)
    check(
        config.files == ["linux-x86_64", "macos", "windows-x86_64", "android-armv7"],
        f"过滤结果不对：{config.files}",
    )


def test_bad_key() -> None:
    path = write_config("[files]\nlinux_x86_64 = yes\naarch64 = yes\n")
    try:
        load_config(path)
    except ValueError as error:
        check("不认识的键" in str(error), f"报错文案不对：{error}")
    else:
        raise AssertionError("[files] 里的错键应当报错")


def test_no_file_enabled() -> None:
    path = write_config("[files]\nlinux_x86_64 = no\n")
    try:
        load_config(path)
    except ValueError as error:
        check("至少" in str(error), f"报错文案不对：{error}")
    else:
        raise AssertionError("一个都不开时应当报错")


def test_daily() -> None:
    schedule = Schedule(mode="daily", timezone_name="Asia/Shanghai", daily_hour=3)
    # 上海 03:07 = UTC 前一天 19:07
    at_3 = datetime(2026, 1, 2, 19, 7, tzinfo=timezone.utc)
    check(should_run(schedule, at_3)[0] is True, "daily 模式 03 点应执行")
    at_4 = datetime(2026, 1, 2, 20, 7, tzinfo=timezone.utc)
    check(should_run(schedule, at_4)[0] is False, "daily 模式非 03 点不该执行")


def test_interval() -> None:
    schedule = Schedule(mode="interval", timezone_name="Asia/Shanghai", start_hour=0, interval_hours=6)
    # 上海时间 06:07、12:07、18:07 命中；05:07、07:07 不命中
    for hour in (0, 6, 12, 18):
        local = datetime(2026, 1, 2, hour, 7, tzinfo=timezone(timedelta(hours=8)))
        check(should_run(schedule, local)[0] is True, f"interval 模式 {hour:02d} 点应执行")
    for hour in (1, 5, 7, 11, 23):
        local = datetime(2026, 1, 2, hour, 7, tzinfo=timezone(timedelta(hours=8)))
        check(should_run(schedule, local)[0] is False, f"interval 模式 {hour:02d} 点不该执行")


def test_interval_offset_start() -> None:
    """从 2 点起每 3 小时：2、5、8、11、14、17、20、23。"""
    schedule = Schedule(mode="interval", timezone_name="UTC", start_hour=2, interval_hours=3)
    hits = {h for h in range(24) if should_run(schedule, datetime(2026, 1, 2, h, 5, tzinfo=timezone.utc))[0]}
    check(hits == {2, 5, 8, 11, 14, 17, 20, 23}, f"锚点偏移结果不对：{sorted(hits)}")


def test_interval_before_anchor() -> None:
    """当地 01:xx、start_hour=6 时应锚到前一天，01 点不该执行。"""
    schedule = Schedule(mode="interval", timezone_name="UTC", start_hour=6, interval_hours=4)
    hit, reason = should_run(schedule, datetime(2026, 1, 2, 1, 5, tzinfo=timezone.utc))
    check(hit is False, f"01 点不该执行，原因：{reason}")


def test_utc_offset() -> None:
    """用 utc_offset 就不用依赖系统时区库。"""
    schedule = Schedule(mode="daily", timezone_name="UTC", utc_offset=8, daily_hour=3)
    hit, _ = should_run(schedule, datetime(2026, 1, 2, 19, 7, tzinfo=timezone.utc))
    check(hit is True, "utc_offset=8 时 UTC 19 点应等于当地 03 点")


def test_strict_checksums() -> None:
    path = write_config("[mirror]\nstrict_checksums = yes\n")
    check(load_config(path).strict_checksums is True, "strict_checksums=yes 应解析为 True")


def main() -> int:
    for case in (
        test_repo_config_defaults,
        test_files_switch,
        test_bad_key,
        test_no_file_enabled,
        test_daily,
        test_interval,
        test_interval_offset_start,
        test_interval_before_anchor,
        test_utc_offset,
        test_strict_checksums,
    ):
        case()
        print(f"✓ {case.__name__}")
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
