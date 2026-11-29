# Tor Browser 镜像

把 [Tor Project](https://www.torproject.org/) 官方最新稳定版安装包自动镜像到本仓库的 Release，供国内下载使用。

数据全部来自官方：

- 桌面版页面 <https://download.torproject.org/tor-browser-for-desktop/>
- Android 页面 <https://download.torproject.org/tor-browser-for-android/>
- 直链目录 <https://dist.torproject.org/torbrowser/{版本}/>

## 镜像的文件

| 平台 | 文件 |
| --- | --- |
| Linux x86_64 | `tor-browser-linux-x86_64-{版本}.tar.xz` |
| macOS | `tor-browser-macos-{版本}.dmg` |
| Windows i686 | `tor-browser-windows-i686-portable-{版本}.exe` |
| Android aarch64 | `tor-browser-android-aarch64-{版本}.apk` |
| Android armv7 | `tor-browser-android-armv7-{版本}.apk` |

下载地址：`https://github.com/JimmyXiao2026/Tor-browser-Mirror/releases/download/{版本}/{文件名}`，
也可以直接用 [data/versions.json](data/versions.json)（含文件名、大小、sha256、镜像直链）。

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
如果最高版只发布了部分平台，会往下退一个版本，直到 5 个包凑齐，否则直接报错（不会静默漏包）。

## GitHub Actions 干了什么

工作流 `.github/workflows/mirror.yml`，每 6 小时 + 手动触发 + `scripts/` 变更时运行：

1. 解析官方页面，得出最新稳定版和 5 条直链；
2. 用 `curl` 把 5 个文件下载到 Runner，边下边算 sha256；
3. 顺手拉官方 `sha256sums.txt` 交叉校验：一致就记一笔；对不上时只警告不阻断（Tor 曾重新签名 macOS 安装包，清单会滞后于实际文件），并在 Release 说明里列出两边的哈希，方便自己核对。要严格失败就加 `--strict-checksums`；
4. 读仓库**最新 Release** 的资产：GitHub 会给每个资产记录 `sha256:` digest，逐个比对版本号、文件名、哈希、大小；
5. 全一致 → 什么都不做，只确认 `data/versions.json`（内容不变就不提交，避免空提交刷屏）；
6. 有差异 → 版本变了就新建 Release（先 draft，资产传完再发布并设为 latest）；同版本但内容变了就覆盖对应资产、更新说明。

## 手动运行

```bash
# 本地解析自测（不需要联网，用 tests/fixtures 里保存的官方页面片段）
python3 tests/test_plan.py

# 只解析+下载+比对，不发布
python3 scripts/mirror.py --repo JimmyXiao2026/Tor-browser-Mirror --dry-run

# 强制重建 Release
gh workflow run mirror.yml -f force=true
```

`--include-optional` 会额外镜像 Windows x86_64 与 Linux aarch64 两个包（默认不镜像）。

## 说明

- Release 的 tag 直接用上游版本号（如 `16.0.3`），文件名保持上游原名，方便按哈希对照。
- 只在 `main` 分支跑，`concurrency` 保证不会有两个任务同时写 Release。
- 上传资产用 `GITHUB_TOKEN`，不需要额外 secret。

## 已知现象：官方 sha256sums.txt 会滞后

16.0.3 上，`tor-browser-macos-16.0.3.dmg` 与 `tor-browser-windows-i686-portable-16.0.3.exe` 的实际哈希和官方
`sha256sums.txt` 里记录的不一样。同一地址多次独立下载得到的是**稳定一致的哈希**，说明是上游在发布后换了包
（Tor 历史上重新签名过 macOS 安装包），清单没跟着更新。

处理方式：默认只警告、不阻断，并在 Release 说明里把「官方清单值 / 实际文件值」并排列出来。
表格里的 SHA256 一律是镜像文件的真实哈希。要严格失败可以加 `--strict-checksums`。
