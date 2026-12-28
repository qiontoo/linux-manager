# Linux管理 (`lm`)

CLI-First、模块化的本机 Linux 统一管理中心（Kubuntu 26.04.1 / KDE Plasma 6 / Wayland）。

## 桌面入口

双击桌面的「Linux管理」，或在 KDE 应用菜单搜索「Linux管理」。关闭最后一个窗口即退出。左侧导航在窄窗口切换到顶部，六页共用同一套核心逻辑。

- 电源、脚本、服务：监看硬件、按组查看脚本与日志、管理 systemd 服务。独显状态只读 sysfs `power_state`。
- 软件：打开窗口时自动发现本地安装包、`~/.local/opt` 和主目录限深范围内的 AppImage。进入「新发现」确认纳管；`~/.local/bin` 可在「opt / bin」浏览。
- 软件 → 可用更新：启动时异步检查 APT 本地索引、Snap、Flatpak 和已配置 `github_repo` 的软件。刷新 APT 索引需要单独点击。GitHub 软件可打开官方最新稳定版发布页，不会自动下载安装。没有更新源的软件不保证能检查到新版。
- 网络：进入时读取本机接口、服务、监听端口和 UFW 状态；可手动刷新，不常驻轮询。权限不足时显示未知。
- 配置 → 脚本 / 服务：新增、编辑或移除清单条目，不删除原文件或卸载服务。配置 → 快照：确认后恢复对应文件，已有文件会先留一份 `before-rollback` 快照。回滚不撤销软件升级、服务启停或手动修改的脚本内容。

## 声明式配置目录（Codex 可直接读写）

- `~/.config/linux-manager/config.toml`：全局设置与硬件安全红线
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
lm gui
```

## 开发验证

在项目根目录执行 `PYTHONPATH=src python3 -m unittest discover -s tests`。桌面测试需要 PyQt6、Qt Quick 和 Kirigami 6；配置写入测试使用临时目录。
