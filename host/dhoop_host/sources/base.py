"""Common base for data sources. Each source runs in its own daemon thread and
pushes data into a DataHub; it never touches Qt."""
from __future__ import annotations

import threading

from ..hub import DataHub


class Source:
    name = "source"  # written to the CSV "source" column
    can_zero_yaw = False

    def __init__(self, hub: DataHub, auto_reconnect: bool = True):
        self.hub = hub
        self.auto_reconnect = auto_reconnect
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_safe, name=f"dhoop-{self.name}", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        self._wake()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def zero_yaw(self) -> bool:
        return False

    def _wake(self) -> None:
        """Override to interrupt a blocking wait in the worker."""

    def _run_safe(self) -> None:
        try:
            self.run()
        except Exception as exc:  # never kill the app from a worker thread
            self.hub.set_status(f"{self.name} error: {exc}", connected=False)
            self.hub.console(f"{self.name} worker stopped: {exc!r}", "host")

    def run(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError
