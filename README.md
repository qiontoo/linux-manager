# Linux管理 (`lm`)

CLI-First、模块化的本机 Linux 统一管理中心（Kubuntu 26.04.1 / KDE Plasma 6 / Wayland）。

## 声明式配置目录（Codex 可直接读写）

- `~/.config/linux-manager/config.toml`：全局设置与硬件安全红线
- `~/.config/linux-manager/registry/scripts.toml`：脚本、udev、systemd 单元清单（按 `group` 分组）
- `~/.config/linux-manager/registry/services.toml`：重点系统/自部署服务清单
- `~/.config/linux-manager/registry/apps.toml`：重点手动软件与更新检查清单
- `~/.config/linux-manager/backups/`：自动时间戳快照（支持 `lm backup rollback`）

## 常用命令（全部支持 `--json`，写操作支持 `--dry-run`）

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
lm apps check-updates --source apt
lm apps launch telegram --dry-run --json
lm apps update apt --dry-run --json

# 配置与备份回滚
lm config show --json
lm backup list --json
lm backup rollback <backup_id> --dry-run

# 启动桌面界面（按需打开、关窗即退）
lm gui
```
