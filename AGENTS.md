# Linux管理 (`linux-manager`) 仓库协作规则

- **Git 提交与推送**：每次修改或更新本仓库后，必须先跑通自动化测试（`QT_QPA_PLATFORM=offscreen PYTHONPATH=src /usr/bin/python3 -m unittest discover -s tests`），随后使用 Git 在 `main` 分支提交改动，并直接执行 `git push` 推送到远端私有仓库 `origin`（`git@github-linux-manager:qiontoo/linux-manager.git`）。
- **安全与红线**：禁止提交密钥或令牌文件；独显监控禁止调用 `nvidia-smi`。先读 sysfs `power_state`，仅在已确认供电的 D0 直连或 D0 且 `power/runtime_status=active` 的混合输出下短时调用 NVML 读取利用率，采完释放。休眠、断电、状态未知时不得查询 NVML。
