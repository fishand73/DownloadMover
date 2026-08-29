from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.config import AppConfig, ConfigError, ConfigStore, parse_config
from app.database import MoveDatabase
from app.monitor import MonitorEngine


class FakeClock:
    def __init__(self) -> None:
        self.value = 100.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class MonitorEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.downloads = self.root / "downloads"
        self.completed = self.root / "completed"
        self.data = self.root / "data"
        self.downloads.mkdir()
        self.completed.mkdir()
        config = AppConfig(
            monitor_dir=str(self.downloads),
            destination_dir=str(self.completed),
            scan_interval=1,
            stable_seconds=10,
        )
        self.store = ConfigStore(self.data / "config.json", config)
        self.database = MoveDatabase(self.data / "history.db")
        self.clock = FakeClock()
        self.monitor = MonitorEngine(self.store, self.database, self.clock)

    def tearDown(self) -> None:
        self.database.close()
        self.temporary.cleanup()

    def test_moves_a_file_only_after_it_is_stable(self) -> None:
        source = self.downloads / "movie.mkv"
        source.write_bytes(b"video")

        self.monitor.scan_once()
        self.assertTrue(source.exists())
        self.assertEqual(self.monitor.snapshot()["active_count"], 1)

        self.clock.advance(11)
        self.monitor.scan_once()
        self.assertFalse(source.exists())
        self.assertEqual((self.completed / "movie.mkv").read_bytes(), b"video")
        self.assertEqual(self.monitor.snapshot()["moved_count"], 1)

    def test_temporary_extension_is_never_moved(self) -> None:
        temporary_file = self.downloads / "archive.zip.xltd"
        temporary_file.write_bytes(b"partial")
        self.monitor.scan_once()
        self.clock.advance(60)
        self.monitor.scan_once()
        self.assertTrue(temporary_file.exists())
        self.assertEqual(self.monitor.snapshot()["moved_count"], 0)

    def test_preserves_subdirectories_and_avoids_overwrite(self) -> None:
        source_directory = self.downloads / "show"
        destination_directory = self.completed / "show"
        source_directory.mkdir()
        destination_directory.mkdir()
        (destination_directory / "episode.mp4").write_bytes(b"old")
        source = source_directory / "episode.mp4"
        source.write_bytes(b"new")

        self.monitor.scan_once()
        self.clock.advance(11)
        self.monitor.scan_once()

        self.assertEqual((destination_directory / "episode.mp4").read_bytes(), b"old")
        self.assertEqual((destination_directory / "episode (1).mp4").read_bytes(), b"new")


class ConfigTests(unittest.TestCase):
    def test_rejects_overlapping_directories(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(ConfigError):
                parse_config(
                    {
                        "monitor_dir": str(root),
                        "destination_dir": str(root / "completed"),
                    }
                )

    def test_config_store_persists_updates(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            target = root / "target"
            config_path = root / "config.json"
            store = ConfigStore(
                config_path,
                AppConfig(monitor_dir=str(source), destination_dir=str(target)),
            )
            store.update({"stable_seconds": 30})
            saved = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["stable_seconds"], 30)


if __name__ == "__main__":
    unittest.main()
