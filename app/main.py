from __future__ import annotations

import logging
import os
import signal
import threading
from pathlib import Path

from .config import ConfigError, ConfigStore, config_from_environment
from .database import MoveDatabase
from .monitor import MonitorEngine
from .server import DashboardHandler, DashboardServer


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    data_directory = Path(os.getenv("APP_DATA_DIR", "/data"))
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8080"))

    try:
        config_store = ConfigStore(data_directory / "config.json", config_from_environment())
    except ConfigError as exc:
        raise SystemExit(f"配置错误：{exc}") from exc

    database = MoveDatabase(data_directory / "history.db")
    monitor = MonitorEngine(config_store, database)
    server = DashboardServer((host, port), DashboardHandler, monitor, config_store)

    def stop_server(_signal_number: int, _frame: object) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop_server)
    signal.signal(signal.SIGINT, stop_server)
    monitor.start()
    logging.getLogger(__name__).info("Dashboard listening on http://%s:%s", host, port)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        monitor.stop()
        server.server_close()
        database.close()


if __name__ == "__main__":
    main()
