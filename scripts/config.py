"""config.ini 的读取与调度判定。

fork 的人只需要改 config.ini：镜像哪些包、多久跑一次、时区、是否严格校验。
GitHub Actions 的 cron 只能写在 workflow 里，所以 workflow 每小时唤醒一次，
由本模块判断「这一小时该不该干活」，实现「每天几点」和「从现在开始每 N 小时」两种策略。
"""

from __future__ import annotations

from configparser import ConfigParser
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

DEFAULT_CONFIG_PATH = Path("config.ini")

# config.ini [files] 里的键 ←→ plan.TARGETS 的键
# （ini 用下划线更好读，TARGETS 用连字符更贴合上游包名）
FILES = {
    "linux_x86_64": "linux-x86_64",
    "linux_aarch64": "linux-aarch64",
    "macos": "macos",
    "windows_i686": "windows-i686",
    "windows_x86_64": "windows-x86_64",
    "android_aarch64": "android-aarch64",
    "android_armv7": "android-armv7",
    "android_x86_64": "android-x86_64",
}

_TRUE = {"1", "yes", "true", "on", "y"}
_FALSE = {"0", "no", "false", "off", "n", ""}


def _as_bool(value: str, where: str) -> bool:
    text = value.strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(f"{where} 只能是 yes / no，现在是 {value!r}")


@dataclass
class Schedule:
    mode: str = "interval"
    timezone_name: str = "UTC"
    utc_offset: float | None = None
    daily_hour: int = 3
    start_hour: int = 0
    interval_hours: int = 6

    def tz(self) -> tzinfo:
        if self.utc_offset is not None:
            return timezone(timedelta(hours=self.utc_offset))
        try:
            from zoneinfo import ZoneInfo
        except ImportError as exc:  # pragma: no cover
            raise ValueError("当前 Python 没有 zoneinfo，请改用 utc_offset") from exc
        try:
            return ZoneInfo(self.timezone_name)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(
                f"无法识别时区 {self.timezone_name!r}：{exc}\n"
                "  改用 IANA 名称（Asia/Shanghai），或在 config.ini 里写 utc_offset = 8"
            ) from exc


@dataclass
class Config:
    schedule: Schedule = field(default_factory=Schedule)
    files: list[str] = field(default_factory=lambda: list(FILES.values()))
    strict_checksums: bool = False
    path: Path | None = None


def load_config(path: Path | str = DEFAULT_CONFIG_PATH) -> Config:
    """读 config.ini；文件不存在时全部用默认值（interval 6 小时、全平台）。"""
    target = Path(path)
    if not target.exists():
        return Config(path=target)

    parser = ConfigParser(inline_comment_prefixes=("#", ";"))
    parser.read(target, encoding="utf-8")

    config = Config(path=target)

    if parser.has_section("schedule"):
        section = parser["schedule"]
        mode = section.get("mode", "interval").strip().lower()
        if mode not in {"daily", "interval"}:
            raise ValueError(f"[schedule] mode 只能是 daily / interval，现在是 {mode!r}")
        offset_text = section.get("utc_offset", "").strip()
        config.schedule = Schedule(
            mode=mode,
            timezone_name=section.get("timezone", "UTC").strip() or "UTC",
            utc_offset=float(offset_text) if offset_text else None,
            daily_hour=_int(section, "daily_hour", 3, 0, 23),
            start_hour=_int(section, "start_hour", 0, 0, 23),
            interval_hours=_int(section, "interval_hours", 6, 1, 24),
        )

    if parser.has_section("files"):
        enabled: list[str] = []
        for raw_key, raw_value in parser["files"].items():
            key = raw_key.strip()
            if key not in FILES:
                raise ValueError(
                    f"[files] 里有不认识的键 {key!r}，可用：{', '.join(FILES)}"
                )
            if _as_bool(raw_value, f"[files] {key}"):
                enabled.append(FILES[key])
        if not enabled:
            raise ValueError("[files] 里至少要把一个包设成 yes")
        config.files = [key for key in FILES.values() if key in enabled]

    if parser.has_section("mirror"):
        config.strict_checksums = _as_bool(
            parser["mirror"].get("strict_checksums", "no"), "[mirror] strict_checksums"
        )

    return config


def _int(section, key: str, default: int, low: int, high: int) -> int:
    raw = section.get(key, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"[schedule] {key} 必须是整数，现在是 {raw!r}") from exc
    if not low <= value <= high:
        raise ValueError(f"[schedule] {key} 应在 {low}-{high} 之间，现在是 {value}")
    return value


def should_run(schedule: Schedule, now: datetime | None = None) -> tuple[bool, str]:
    """判断当前这一小时要不要执行同步，返回 (是否执行, 原因)。"""
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(schedule.tz())

    if schedule.mode == "daily":
        hit = local.hour == schedule.daily_hour
        return hit, (
            f"daily 模式：每天 {schedule.daily_hour:02d} 点跑一次，"
            f"当前当地时间 {local:%Y-%m-%d %H:%M}"
            + ("" if hit else "，不在执行时段")
        )

    # interval 模式：以「当地时间的 start_hour」为锚点，每 interval_hours 小时一次
    anchor = local.replace(hour=schedule.start_hour, minute=0, second=0, microsecond=0)
    if anchor > local:
        anchor -= timedelta(days=1)
    elapsed = (local - anchor).total_seconds() / 3600
    nearest = round(elapsed)
    # GitHub 定时任务常有几分钟延迟，留半小时容差
    hit = abs(elapsed - nearest) <= 0.5 and nearest % schedule.interval_hours == 0
    reason = (
        f"interval 模式：从 {schedule.start_hour:02d} 点起每 {schedule.interval_hours} 小时一次，"
        f"当前当地时间 {local:%Y-%m-%d %H:%M}，距上次锚点 {elapsed:.2f} 小时"
        + ("" if hit else f"，最近一次应为 {nearest} 小时（{'不是' if nearest else '是'}间隔点）")
    )
    return hit, reason
