from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from linux_mgr.core.backup import list_backups, rollback_backup
from linux_mgr.modules.scripts import service as scripts
from linux_mgr.modules.services import service as services


_MODULES = {"scripts": scripts, "services": services}
_FIELDS = ("id", "name", "group", "description", "unit", "scope")
_SCRIPT_FIELDS = ("kind", "path", "tags")


class RegistryBridge(QObject):
    changed = pyqtSignal()
    failed = pyqtSignal(str)

    @pyqtSlot(str, result="QVariantList")
    def load(self, section: str) -> list[dict[str, Any]]:
        try:
            if section == "backups":
                return [record.to_dict() for record in list_backups(limit=100)]
            fields = _FIELDS + _SCRIPT_FIELDS if section == "scripts" else _FIELDS
            items = _MODULES[section]._load_registry()["items"]
            return [{key: item[key] for key in fields if key in item} for item in items]
        except Exception as error:
            self.failed.emit(str(error))
            return []

    @pyqtSlot(str, str, "QVariantMap", result=bool)
    def save(self, section: str, original_id: str, fields: dict[str, Any]) -> bool:
        try:
            module = _MODULES[section]
            registry = module._load_registry()
            item_id = fields.get("id", "").strip()
            if not item_id or (original_id and original_id != item_id):
                raise ValueError("ID")
            matches = [item for item in registry["items"] if item.get("id") == item_id]
            if len(matches) != int(bool(original_id)):
                raise ValueError(f"ID: {item_id} · {len(matches)}")
            entry = matches[0] if matches else {}
            values = {**entry, **fields}
            name = values.get("name", "").strip()
            unit = values.get("unit", "").strip()
            scope = values.get("scope", "user")
            if not name:
                raise ValueError("name")
            if scope not in ("user", "system"):
                raise ValueError("scope")
            options = {
                "name": name,
                "group": values.get("group", "").strip(),
                "description": values.get("description", ""),
                "unit": unit,
                "scope": scope,
                "dry_run": bool(original_id),
            }
            if module is scripts:
                kind = values.get("kind", "script")
                path = values.get("path", "").strip()
                if kind not in ("script", "udev", "systemd", "config"):
                    raise ValueError("kind")
                if not path:
                    raise ValueError("path")
                tags = values.get("tags", [])
                if isinstance(tags, str):
                    tags = [tag.strip() for tag in tags.split(",") if tag.strip()]
                result = scripts.register_item(item_id, kind=kind, path=path, tags=tags, **options)
            else:
                if not unit or unit.startswith("-") or any(char.isspace() for char in unit):
                    raise ValueError("unit")
                result = services.register_service(item_id, **options)
            if original_id:
                if module is scripts and not unit:
                    entry.pop("unit", None)
                    entry.pop("scope", None)
                entry.update(result["item"])
                module._save_registry(registry, reason=f"{section}-register-{item_id}")
        except Exception as error:
            self.failed.emit(str(error))
            return False
        self.changed.emit()
        return True

    @pyqtSlot(str, str, result=bool)
    def remove(self, section: str, item_id: str) -> bool:
        try:
            if section == "scripts":
                scripts.remove_item(item_id)
            elif section == "services":
                services.remove_service(item_id)
            else:
                raise ValueError(section)
        except Exception as error:
            self.failed.emit(str(error))
            return False
        self.changed.emit()
        return True

    @pyqtSlot(str, result=bool)
    def rollback(self, backup_id: str) -> bool:
        try:
            if not any(record.id == backup_id for record in list_backups(limit=100)):
                raise ValueError(f"Backup not found: {backup_id}")
            rollback_backup(backup_id)
        except Exception as error:
            self.failed.emit(str(error))
            return False
        self.changed.emit()
        return True
