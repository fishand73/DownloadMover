from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from .config import AppConfig, ConfigStore
from .database import MoveDatabase


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class Observation:
    size: int
    modified_ns: int
    last_changed: float
    status: str = "正在检测文件稳定性"
    error: str | None = None


class MonitorEngine:
    def __init__(
        self,
        config_store: ConfigStore,
        database: MoveDatabase,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config_store = config_store
        self.database = database
        self.clock = clock
        self._observations: dict[str, Observation] = {}
        self._configuration_revision = -1
        self._state_lock = threading.RLock()
        self._current_files: list[dict[str, Any]] = []
        self._last_scan_at: str | None = None
        self._last_error: str | None = None
        self._running = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run, name="directory-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._running = False

    def wake(self) -> None:
        self._wake_event.set()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.scan_once()
            except Exception:
                LOGGER.exception("Unexpected error while scanning download directory")
                with self._state_lock:
                    self._last_error = "扫描过程中发生未知错误，请查看容器日志"
            config, _ = self.config_store.snapshot()
            self._wake_event.wait(config.scan_interval)
            self._wake_event.clear()

    @staticmethod
    def _files_in(config: AppConfig) -> Iterable[Path]:
        root = Path(config.monitor_dir)
        if config.recursive:
            for directory, child_directories, files in os.walk(root, followlinks=False):
                child_directories[:] = [
                    child for child in child_directories if not Path(directory, child).is_symlink()
                ]
                for filename in files:
                    yield Path(directory, filename)
        else:
            with os.scandir(root) as entries:
                for entry in entries:
                    if entry.is_file(follow_symlinks=False):
                        yield Path(entry.path)

    @staticmethod
    def _is_temporary(path: Path, config: AppConfig) -> bool:
        lower_name = path.name.lower()
        return any(lower_name.endswith(extension) for extension in config.temp_extensions)

    @staticmethod
    def _unique_destination(path: Path) -> Path:
        if not path.exists():
            return path
        counter = 1
        while True:
            candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
            if not candidate.exists():
                return candidate
            counter += 1

    def _move_file(self, source: Path, config: AppConfig, size: int) -> Path:
        monitor_root = Path(config.monitor_dir)
        relative_path = source.relative_to(monitor_root)
        destination = self._unique_destination(Path(config.destination_dir) / relative_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        self.database.record_move(source, destination, size)
        LOGGER.info("Moved completed download: %s -> %s", source, destination)
        return destination

    def scan_once(self) -> None:
        config, revision = self.config_store.snapshot()
        now = self.clock()
        if revision != self._configuration_revision:
            self._observations.clear()
            self._configuration_revision = revision

        root = Path(config.monitor_dir)
        if not root.is_dir():
            self._observations.clear()
            self._set_scan_state([], f"监控目录不存在或不可访问：{root}")
            return

        active: list[dict[str, Any]] = []
        seen: set[str] = set()
        scan_error: str | None = None

        try:
            files = list(self._files_in(config))
        except OSError as exc:
            self._set_scan_state([], f"无法读取监控目录：{exc}")
            return

        for path in files:
            key = os.path.normcase(os.path.abspath(path))
            seen.add(key)
            try:
                stat = path.stat(follow_symlinks=False)
                if path.is_symlink() or not path.is_file():
                    continue
            except OSError as exc:
                scan_error = f"读取文件失败：{path}（{exc}）"
                continue

            observation = self._observations.get(key)
            if observation is None:
                observation = Observation(stat.st_size, stat.st_mtime_ns, now)
                self._observations[key] = observation
            elif observation.size != stat.st_size or observation.modified_ns != stat.st_mtime_ns:
                observation.size = stat.st_size
                observation.modified_ns = stat.st_mtime_ns
                observation.last_changed = now
                observation.status = "文件仍在写入"
                observation.error = None

            stable_for = max(0.0, now - observation.last_changed)
            is_temporary = self._is_temporary(path, config)
            if is_temporary:
                observation.status = "迅雷临时文件，等待下载完成"
            elif stable_for >= config.stable_seconds:
                try:
                    self._move_file(path, config, stat.st_size)
                    self._observations.pop(key, None)
                    continue
                except (OSError, shutil.Error) as exc:
                    observation.status = "移动失败，稍后重试"
                    observation.error = str(exc)
                    scan_error = f"移动文件失败：{path}（{exc}）"
            else:
                observation.status = "正在检测文件稳定性"
                observation.error = None

            active.append(
                {
                    "name": path.name,
                    "path": str(path),
                    "size": stat.st_size,
                    "temporary": is_temporary,
                    "status": observation.status,
                    "error": observation.error,
                    "stable_for": round(stable_for, 1),
                    "remaining_seconds": (
                        None if is_temporary else max(0, round(config.stable_seconds - stable_for, 1))
                    ),
                }
            )

        for missing_key in self._observations.keys() - seen:
            self._observations.pop(missing_key, None)

        active.sort(key=lambda item: item["name"].lower())
        self._set_scan_state(active, scan_error)

    def _set_scan_state(self, files: list[dict[str, Any]], error: str | None) -> None:
        with self._state_lock:
            self._current_files = files
            self._last_error = error
            self._last_scan_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def snapshot(self) -> dict[str, Any]:
        config, _ = self.config_store.snapshot()
        with self._state_lock:
            current_files = list(self._current_files)
            last_scan_at = self._last_scan_at
            last_error = self._last_error
        result: dict[str, Any] = {
            "running": self._running,
            "active_count": len(current_files),
            "current_files": current_files[:200],
            "last_scan_at": last_scan_at,
            "last_error": last_error,
            "config": config.to_dict(),
            "recent_moves": self.database.recent(30),
        }
        result.update(self.database.summary())
        return result
