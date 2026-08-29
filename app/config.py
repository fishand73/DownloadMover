from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


DEFAULT_TEMP_EXTENSIONS = (
    ".xltd",
    ".td",
    ".part",
    ".tmp",
    ".download",
    ".crdownload",
    ".aria2",
    ".!qb",
)


class ConfigError(ValueError):
    """Raised when the user supplies an unsafe or invalid configuration."""


@dataclass(frozen=True, slots=True)
class AppConfig:
    monitor_dir: str = "/downloads"
    destination_dir: str = "/completed"
    scan_interval: float = 2.0
    stable_seconds: int = 10
    recursive: bool = True
    temp_extensions: tuple[str, ...] = DEFAULT_TEMP_EXTENSIONS

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["temp_extensions"] = list(self.temp_extensions)
        return value


def _absolute_directory(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{field_name} 不能为空")
    path = os.path.expandvars(os.path.expanduser(value.strip()))
    if not os.path.isabs(path):
        raise ConfigError(f"{field_name} 必须是容器内的绝对路径")
    normalized = os.path.normpath(os.path.abspath(path))
    if Path(normalized).parent == Path(normalized):
        raise ConfigError(f"{field_name} 不能设置为文件系统根目录")
    return normalized


def _paths_overlap(first: str, second: str) -> bool:
    try:
        common = os.path.normcase(os.path.commonpath((first, second)))
        return common in (os.path.normcase(first), os.path.normcase(second))
    except ValueError:
        return False


def parse_config(data: dict[str, Any], base: AppConfig | None = None) -> AppConfig:
    if not isinstance(data, dict):
        raise ConfigError("设置内容必须是 JSON 对象")

    seed = base.to_dict() if base else AppConfig().to_dict()
    seed.update(data)
    monitor_dir = _absolute_directory(seed.get("monitor_dir"), "监控目录")
    destination_dir = _absolute_directory(seed.get("destination_dir"), "目标目录")
    if _paths_overlap(monitor_dir, destination_dir):
        raise ConfigError("监控目录和目标目录不能相同，也不能互相包含")

    try:
        scan_interval = float(seed.get("scan_interval"))
    except (TypeError, ValueError) as exc:
        raise ConfigError("扫描间隔必须是数字") from exc
    if not 0.5 <= scan_interval <= 3600:
        raise ConfigError("扫描间隔必须在 0.5 到 3600 秒之间")

    try:
        stable_seconds = int(seed.get("stable_seconds"))
    except (TypeError, ValueError) as exc:
        raise ConfigError("稳定等待时间必须是整数") from exc
    if not 2 <= stable_seconds <= 86400:
        raise ConfigError("稳定等待时间必须在 2 到 86400 秒之间")

    recursive = seed.get("recursive")
    if not isinstance(recursive, bool):
        raise ConfigError("递归监控必须是布尔值")

    raw_extensions = seed.get("temp_extensions")
    if not isinstance(raw_extensions, (list, tuple)) or not raw_extensions:
        raise ConfigError("临时文件扩展名至少需要填写一项")
    extensions: list[str] = []
    for raw_extension in raw_extensions:
        if not isinstance(raw_extension, str) or not raw_extension.strip():
            raise ConfigError("临时文件扩展名格式不正确")
        extension = raw_extension.strip().lower()
        if not extension.startswith("."):
            extension = f".{extension}"
        if any(character in extension for character in ("/", "\\", "*", "?")):
            raise ConfigError(f"无效的临时文件扩展名：{extension}")
        if extension not in extensions:
            extensions.append(extension)

    return AppConfig(
        monitor_dir=monitor_dir,
        destination_dir=destination_dir,
        scan_interval=scan_interval,
        stable_seconds=stable_seconds,
        recursive=recursive,
        temp_extensions=tuple(extensions),
    )


def config_from_environment() -> AppConfig:
    values: dict[str, Any] = {
        "monitor_dir": os.getenv("MONITOR_DIR", "/downloads"),
        "destination_dir": os.getenv("DESTINATION_DIR", "/completed"),
        "scan_interval": os.getenv("SCAN_INTERVAL", "2"),
        "stable_seconds": os.getenv("STABLE_SECONDS", "10"),
        "recursive": os.getenv("RECURSIVE", "true").lower() in ("1", "true", "yes", "on"),
    }
    return parse_config(values)


class ConfigStore:
    def __init__(self, path: Path, default: AppConfig) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._revision = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._config = self._load(default)

    def _load(self, default: AppConfig) -> AppConfig:
        if not self.path.exists():
            self._write(default)
            return default
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return parse_config(raw, default)
        except (OSError, json.JSONDecodeError, ConfigError) as exc:
            raise ConfigError(f"无法读取配置文件 {self.path}: {exc}") from exc

    def _write(self, config: AppConfig) -> None:
        temporary_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        temporary_path.write_text(
            json.dumps(config.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary_path, self.path)

    def snapshot(self) -> tuple[AppConfig, int]:
        with self._lock:
            return self._config, self._revision

    def update(self, values: dict[str, Any]) -> AppConfig:
        with self._lock:
            config = parse_config(values, self._config)
            self._write(config)
            self._config = config
            self._revision += 1
            return config
