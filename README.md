# Linux管理 (`lm`)

CLI-First、模块化的本机 Linux 统一管理中心（Kubuntu 26.04.1 / KDE Plasma 6 / Wayland）。

## 桌面入口

双击桌面的「Linux管理」，或在 KDE 应用菜单搜索「Linux管理」，也可以开机随 KDE 自动启动到系统托盘（`lm gui --tray`）。关闭窗口后程序常驻托盘，隐藏时停止界面轮询且按需延迟创建主窗口。托盘菜单支持快速切换性能模式、暴风强冷、直达各页面和退出。左侧导航在窄窗口切换到顶部，侧栏分为电源与监控、硬件与性能、脚本与服务、软件管理、网络状态、设置六组。

- 电源与监控将 CPU、内存和双显卡温度与活动状态并排显示。右上角可确认重启进 Windows。应用榜先按可执行文件分组，再取前五。CPU 为进程生存期平均用量之和，内存为 RSS 之和，可能重复统计共享页。点行尾「…」查看明细，结束操作只针对选中的 PID。
- 硬件与性能 → 显卡模式管理 MUX、独显运行时供电与切换提醒。展开「应用策略与例外」可管理全局默认、应用例外和自动重启。混合输出下插电且均衡、狂暴或自定义时优先使用 NVIDIA，拔电或办公时优先使用 AMD。混合输出下内屏由 AMD 驱动，KWin 保留原设置。独显直连或硬件状态未知时全局默认跟随系统。
- 硬件与性能 → 硬件开关通过 rmechrevo 0.1.6 的 Unix socket 控制暴风强冷、键盘 RGB、Fn/Win 锁、触控板。显卡模式页在 MUX 待生效时提供 KDE 重启确认入口。MUX 与运行时断电都需要手动确认，自动策略不会写入 MUX 或强制断电。
- 硬件与性能 → 性能调优支持自定义模式（`custom`）、狂暴子模式、CPU PL1/PL2/PL4（含高功耗解锁确认）、GPU 偏置与 Dynamic Boost、双风扇转速与 10 点温控曲线及本地预设。
- 设置 → 托盘与自动化管理开机自启方式、插拔电自动性能模式规则、智能 MUX 切换提醒、设备规格与驱动安装、电池健康/充电区间详情和本次操作记录。
- 设置 → 外观设置管理窗口背景、透明度与视觉样式，默认沿用原生 KDE 外观，零后台联网。

### 本机显卡策略

开启「全局默认」后，KDE 新建的 `app-*.service` 在启动时通过用户级 `app-.service.d/70-linux-manager-gpu.conf` 读取 `%t/lm-global-gpu.env`。新安装的普通菜单应用无需单独添加。Linux管理的软件页也会按当前策略启动程序。本地交互式 Bash 通过 `~/.bashrc` 加载 `assets/gpu-prompt.bash`，启动和刷新提示符时同步。安装前打开的终端需要重新打开。后台服务、旧进程、其他 shell、沙盒、绕过 KDE 启动服务或自行选择设备的软件可能不跟随。独显仍有占用时无法保证休眠。

用 `lm gpu enable global` 开启，`lm gpu disable global` 回到原来五项调度并保留例外。`lm gpu list` 显示应用 ID，`lm gpu route 应用ID amd` 固定核显，`nvidia` 固定独显，`system` 使用系统默认，`auto` 清除例外。普通应用的例外按 KDE 菜单 ID 生效，写入当前用户的运行时 systemd 模板，退出登录后由服务重新生成。直接从终端运行程序不一定能关联到菜单 ID。更改后等待约两秒，已运行的程序需退出后再开启。

`lm gpu` 显示目标与桌面启动策略，`lm gpu run 程序名` 按当下状态启动应用。`lm gpu disable plasma` 让桌面回到系统默认，`lm gpu enable plasma` 恢复自动切换。其他可选键为 `steam`、`giligili`、`ardia`、`chatgpt`。单独的 `dgpu` 快捷命令仍强制独显。

菜单启动器经 `~/.local/bin/lm-gpu` 保留参数并选择 PRIME 环境。游戏继承 Steam 的启动环境。应用自有的解码器和启动参数也可能选择其他设备。显卡模式页列出的进程持有设备句柄，不一定正在渲染。

显卡模式页的「自动重启」默认仅对 GiliGili 开启。`lm gpu disable restart_giligili` 关闭自动重启，`lm gpu enable restart_giligili` 恢复。也可用 `restart_steam`、`restart_ardia` 和 `restart_chatgpt`，开启前注意保存工作。只有选用「自动」时才执行。关闭管理窗口后，用户服务仍然工作。

目标显卡改变并稳定两秒后，服务只对已识别且显卡不匹配的运行实例请求正常退出，再从菜单入口重新启动。首次启动服务、应用未打开、未识别启动环境、同一程序多个主实例或显卡未变时跳过。KWin 只关闭单个可关闭的普通窗口，Steam 则检查游戏进程后请求客户端退出。拒绝退出时保留原进程。GiliGili 依靠自身会话恢复重新打开视频，媒体标题和时长匹配时通过 MPRIS 尝试补回进度及暂停状态。直播、无痕模式、切换账号或网络异常时不保证原视频可恢复。

用户服务 `linux-manager-gpu` 订阅机身模式并读取交流供电，只为 Plasma 写入临时环境文件 `%t/lm-plasma.env`。切换时重载桌面外壳，保留 KWin。63 秒内最多自动重载桌面两次。若启动检查失败，本次登录回退到系统默认。用户服务 `rmechrevo-display-sync` 同步内屏 60 Hz SDR 或 240 Hz HDR，仅办公模式限制亮度。两项服务独立于管理窗口。

GiliGili 的菜单和命令行共用 `~/.local/bin/giligili`。启用调度且目标为核显时，`lm-gpu` 用 bubblewrap 给播放器单独挂载设备目录，只映射 AMD 显卡节点，保留共享内存和声音设备，通过 Mesa、radeonsi 使用 VA-API。这里仅隔离设备，不隔离用户文件。独显模式、系统默认和关闭 GiliGili 调度时跳过这一步。若 bubblewrap 或 AMD 设备缺失，可在显卡模式页关闭 GiliGili 开关恢复普通启动。

### 其他功能

- 电源、脚本、服务：监看硬件、按组查看脚本与日志、管理 systemd 服务。独显供电状态只读 sysfs `power_state`，独显温度来自机身 EC。直连时在 D0 下通过 NVML 按 PCI 地址在单次会话中读取真实利用率与功耗，混合输出还需确认运行状态为 active。每次采样后释放 NVML，休眠、断电或状态未知时不查询。`/proc` 设备句柄只用于进程列表。功耗卡片显示 APU 封装功率、独显功率与电池充放电功率，并汇总总功耗（插电为 APU + 独显 + 充电，电池供电时取电池放电功率），附走势与占比条。
- 软件：打开窗口时自动发现本地安装包、`~/.local/opt` 和主目录限深范围内的 AppImage。进入「新发现」确认纳管；`~/.local/bin` 可在「opt / bin」浏览。
- 软件 → 可用更新：启动时异步检查 APT 本地索引、Snap、Flatpak 和已配置 `github_repo` / `gitea_repo` / `radicle_repo` 的软件。刷新 APT 索引需要单独点击。GitHub 与 Gitea 软件比对最新稳定版标签；Radicle 软件按 `radicle_branch`（默认 `main`）查询分支最新提交，与 `version_cmd` 输出中的提交哈希比对，并可拉取该提交的说明。更新页可打开对应发布页，不会自动下载安装。没有更新源的软件不保证能检查到新版。
- 网络：进入时读取本机接口、服务、监听端口和 UFW 状态；可手动刷新，不常驻轮询。权限不足时显示未知。
- 脚本与服务 → 配置与恢复 → 脚本清单 / 服务清单：新增、编辑或移除清单条目，不删除原文件或卸载服务。配置与恢复 → 备份快照：确认后恢复对应文件，已有文件会先留一份 `before-rollback` 快照。回滚不撤销软件升级、服务启停或手动修改的脚本内容。

## 声明式配置目录（Codex 可直接读写）

- `~/.config/linux-manager/config.toml`：全局设置与硬件安全红线
- `~/.config/linux-manager/resident.json`：托盘插拔电自动模式与智能 MUX 提醒规则
- `~/.config/linux-manager/gpu.json`：全局与单应用显卡调度策略及自动重启开关
- `~/.config/linux-manager/tuning_presets.json`：性能调优自定义预设
- `~/.config/linux-manager/appearance.ini`：窗口外观与背景设置
- `~/.config/linux-manager/registry/scripts.toml`：脚本、udev、systemd 单元清单（按 `group` 分组）
- `~/.config/linux-manager/registry/services.toml`：重点系统/自部署服务清单
- `~/.config/linux-manager/registry/apps.toml`：重点手动软件与更新检查清单
- `~/.config/linux-manager/backups/`：自动时间戳快照（支持 `lm backup rollback`）
- 可选 GitHub API 认证按 `GITHUB_TOKEN`、`GH_TOKEN`、配置目录的 `github_token` 文件依次读取。文件权限应为 `0600`，不要把令牌写进仓库或清单。手动编辑 TOML 前请自行备份。

## 常用命令

```bash
# 整体状态（支持 --json）
lm status
lm status --json

# 电源与硬件监控
lm power status --json
lm power set-mode office --dry-run
lm power set-mode custom --dry-run
lm power set-refresh 60 --dry-run

# 本机脚本与自动化规则
lm scripts list
lm scripts show rmechrevo-power
lm scripts logs rmechrevo-display-sync --lines 40

# 系统服务与自部署后台
lm services list --view managed
lm services status magpie --json
lm services logs sunshine --lines 40
lm services action restart magpie --dry-run --json

# Linux 软件管理（启动 + 目录 + 更新检查）
lm apps list --view managed
lm apps list --view desktop
lm apps list --view opt
lm apps discover --json
lm apps discover --auto-register --dry-run --json
lm apps release hyperclix --json
lm apps check-updates --source apt
lm apps launch telegram --dry-run --json
lm apps update apt --dry-run --json

# 网络、配置与备份回滚
lm network status --json
lm config show --json
lm backup list --json
lm backup rollback <backup_id> --dry-run

# 启动桌面界面（按需打开、关窗即退）
# 启动桌面界面或常驻托盘
lm gui
lm gui --tray
```

## 开发验证

在项目根目录执行 `PYTHONPATH=src python3 -m unittest discover -s tests`。桌面测试需要 PyQt6、Qt Quick 和 Kirigami 6；配置写入测试使用临时目录。
