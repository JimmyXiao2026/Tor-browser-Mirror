# Tor Browser 镜像

把 [Tor Project](https://www.torproject.org/) 官方最新稳定版安装包自动镜像到本仓库的 Release，供国内下载使用。

数据全部来自官方：

- 桌面版页面 <https://download.torproject.org/tor-browser-for-desktop/>
- Android 页面 <https://download.torproject.org/tor-browser-for-android/>
- 直链目录 <https://dist.torproject.org/torbrowser/{版本}/>

## 镜像的文件

| 平台 | 文件 | config.ini 里的键 |
| --- | --- | --- |
| Linux x86_64 | `tor-browser-linux-x86_64-{版本}.tar.xz` | `linux_x86_64` |
| Linux aarch64 | `tor-browser-linux-aarch64-{版本}.tar.xz` | `linux_aarch64` |
| macOS Universal | `tor-browser-macos-{版本}.dmg` | `macos` |
| Windows i686 | `tor-browser-windows-i686-portable-{版本}.exe` | `windows_i686` |
| Windows x86_64 | `tor-browser-windows-x86_64-portable-{版本}.exe` | `windows_x86_64` |
| Android aarch64 | `tor-browser-android-aarch64-{版本}.apk` | `android_aarch64` |
| Android armv7 | `tor-browser-android-armv7-{版本}.apk` | `android_armv7` |
| Android x86_64 | `tor-browser-android-x86_64-{版本}.apk` | `android_x86_64` |

下载地址：`https://github.com/JimmyXiao2026/Tor-browser-Mirror/releases/download/{版本}/{文件名}`，
也可以直接用 [data/versions.json](data/versions.json)（含文件名、大小、sha256、镜像直链）。
想要图形界面就去下载站：<https://03456789.xyz/Tor-browser-Mirror/>。

## 配置：只改 config.ini

fork 之后**不需要动 workflow 文件**，所有可调项都在根目录的 [config.ini](config.ini)：

```ini
[schedule]
mode = interval          ; daily = 每天几点一次；interval = 从几点起每 N 小时一次
timezone = Asia/Shanghai ; 也可写 utc_offset = 8
daily_hour = 3           ; mode=daily 时生效
start_hour = 0           ; mode=interval 时生效
interval_hours = 6

[files]
linux_x86_64 = yes
linux_aarch64 = yes
macos = yes
windows_i686 = yes
windows_x86_64 = yes
android_aarch64 = yes
android_armv7 = yes
android_x86_64 = yes

[mirror]
strict_checksums = no
```

- `mode = daily`：每天到 `daily_hour` 点跑一次；
- `mode = interval`：以当地时间的 `start_hour` 为锚点，每隔 `interval_hours` 小时跑一次；
- 时间都按 `timezone` 计算，GitHub 定时任务通常有几分钟延迟，所以实际执行会比整点晚几分钟；
- `[files]` 里把某个包改成 `no` 就不再镜像它，键名写错会直接报错，不会静默漏包。

## 直链是怎么“通配符”拿到的

官方直链的规律是版本号在路径里出现两次：

```
https://dist.torproject.org/torbrowser/16.0.3/tor-browser-linux-x86_64-16.0.3.tar.xz
                                  ^^^^^^                          ^^^^^^
```

所以每个平台只写一个通配符模板（`scripts/plan.py` 里的 `TARGETS`）：

```python
"https://dist.torproject.org/torbrowser/*/tor-browser-linux-x86_64-*.tar.xz"
```

模板编译成正则后，每个 `*` 变成一个捕获组，**所有捕获组必须等于同一个版本号**才算命中。
这样既能从页面里“捞”到直链，又不会误抓到 `16.0a14`（alpha 通道）或者目录段、文件名段版本对不上的拼接链接。

版本号本身来自页面里所有 `dist.torproject.org/torbrowser/*/` 目录段，取其中数字最大且不含 `a`/`b` 的稳定版；
如果最高版只发布了部分平台，会往下退一个版本，直到配置里要的包凑齐，否则直接报错（不会静默漏包）。

## GitHub Actions 干了什么

工作流 `.github/workflows/mirror.yml` 每小时唤醒一次，先由 `scripts/schedule.py` 读 `config.ini`
判断这一小时该不该干活（`push` 和手动触发则一律执行）：

1. 解析官方页面，得出最新稳定版和配置里启用的直链；
2. 用 `curl` 把文件下载到 Runner，边下边算 sha256；
3. 顺手拉官方 `sha256sums.txt` 交叉校验：一致就记一笔；对不上时只警告不阻断（Tor 曾重新签名 macOS 安装包，清单会滞后于实际文件），并在 Release 说明里列出两边的哈希。要严格失败可以在 config.ini 里打开 `strict_checksums`；
4. 读仓库**最新 Release** 的资产：GitHub 会给每个资产记录 `sha256:` digest，逐个比对版本号、文件名、哈希、大小；
5. 全一致 → 什么都不做，只确认 `data/versions.json`（内容不变就不提交，避免空提交刷屏）；
6. 有差异 → 版本变了就新建 Release（先 draft，资产传完再发布并设为 latest）；同版本但内容变了就覆盖对应资产、更新说明。

## 下载站（GitHub Pages）

`page` 分支上放着一个静态下载站，地址 <https://03456789.xyz/Tor-browser-Mirror/>，仿 Tor 官网的紫色风格，
所有下载按钮都指向本仓库 Release 的真实直链，不经过第三方跳转。

- 页面由 `scripts/site.py` 读 `data/versions.json` 生成，模板在 `site/template.html`，样式脚本在 `site/assets/`；
- 点「下载」不会直接跳走，而是弹一个悬浮窗显示大小和 SHA256，两种下载方式任选：
  「GitHub 加速下载」= `https://fastgit.cc/` 拼上 Release 直链，「GitHub 直链」= 原始 Release 地址。
  两者是同一个文件，SHA256 一致；
- 每次同步结束后，workflow 会把生成的 `index.html`、`assets/`、`data/versions.json`、`.nojekyll`
  推到 `page` 分支（只覆盖这几项，不动分支里的其它文件；内容无变化就跳过）；
- 本地想看效果：`python3 scripts/site.py --out site-dist`，再打开 `site-dist/index.html`；
- fork 之后仓库名变了，页面里的 GitHub / Release 链接会自动跟着 `versions.json` 里的 `release_url` 走，
  只要把 Pages 指到自己的 `page` 分支、改成自己的域名就行。

## 手动运行

```bash
# 离线自测：通配符解析 + config 解析/调度判定 + 站点生成（不联网）
python3 tests/test_plan.py
python3 tests/test_config.py
python3 tests/test_site.py

# 只看这次该不该跑
GITHUB_EVENT_NAME=schedule python3 scripts/schedule.py

# 只解析+下载+比对，不发布
python3 scripts/mirror.py --repo JimmyXiao2026/Tor-browser-Mirror --dry-run

# 强制重建 Release
gh workflow run mirror.yml -f force=true
```

`scripts/schedule.py` 会把 `should_run` 写进 `$GITHUB_OUTPUT`，本地直接运行则打印到终端。

## 说明

- Release 的 tag 直接用上游版本号（如 `16.0.3`），文件名保持上游原名，方便按哈希对照。
- 只在 `main` 分支跑，`concurrency` 保证不会有两个任务同时写 Release。
- 上传资产用 `GITHUB_TOKEN`，不需要额外 secret。

## 已知现象：官方 sha256sums.txt 会滞后

16.0.3 上，官方 `sha256sums.txt` 只覆盖 5 个桌面安装包，其中
`tor-browser-macos-16.0.3.dmg`、`tor-browser-windows-i686-portable-16.0.3.exe`、
`tor-browser-windows-x86_64-portable-16.0.3.exe` 的实际哈希和清单里记录的不一样
（2 个 Linux 包对得上）。三个 APK 根本不在 `sha256sums.txt` 里，无法交叉核对。
同一地址多次独立下载得到的是**稳定一致的哈希**，说明是上游在发布后换了包
（Tor 历史上重新签名过 macOS 安装包），清单没跟着更新。

处理方式：默认只警告、不阻断，并在 Release 说明里把「官方清单值 / 实际文件值」并排列出来。
表格里的 SHA256 一律是镜像文件的真实哈希。要严格失败就把 `config.ini` 里的 `strict_checksums` 设成 `yes`。
