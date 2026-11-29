#!/usr/bin/env python3
"""按 config.ini 的 [schedule] 判断这次 workflow 该不该真的同步。

GitHub 的 cron 只能固化在 workflow 里，所以 workflow 每小时唤醒一次，
这里负责把「每天几点」「从现在开始每 N 小时」这两种配置翻译成 yes/no，
结果写进 $GITHUB_OUTPUT 的 should_run 给后面的步骤用。

非定时触发（push / 手动 workflow_dispatch）一律执行，方便调试。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import DEFAULT_CONFIG_PATH, load_config, should_run  # noqa: E402


def write_output(key: str, value: str) -> None:
    """写到 $GITHUB_OUTPUT；本地运行时直接打印出来。"""
    target = os.environ.get("GITHUB_OUTPUT")
    line = f"{key}={value}"
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    print(line, flush=True)


def main() -> int:
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    config_path = os.environ.get("CONFIG_PATH", str(DEFAULT_CONFIG_PATH))
    config = load_config(config_path)

    if event and event != "schedule":
        run, reason = True, f"触发方式是 {event}，不是定时任务，直接执行"
    else:
        run, reason = should_run(config.schedule, datetime.now(timezone.utc))

    print(reason, flush=True)
    write_output("should_run", "true" if run else "false")
    write_output("reason", reason.replace("\n", " "))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
