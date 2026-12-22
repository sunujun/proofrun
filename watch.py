"""Session-only opt-in watchers, with debounce and one trailing check."""

import threading
import time

import snapshots


class Watchers:
    def __init__(self, resolve, launch, interval=1.2, delay=1.4):
        self.lock = threading.Lock()
        self.resolve = resolve
        self.launch = launch
        self.interval = interval
        self.delay = delay
        self.slots = {}
        self.errors = {}

    def state(self):
        with self.lock:
            return {"watching": list(self.slots), "watchErrors": dict(self.errors)}

    def disable(self, key):
        with self.lock:
            self.errors.pop(key, None)
            slot = self.slots.pop(key, None)
            if slot:
                slot.set()

    def stop(self):
        with self.lock:
            for slot in self.slots.values():
                slot.set()
            self.slots.clear()

    @staticmethod
    def _identity(root):
        entry = root.lstat()
        return entry.st_dev, entry.st_ino

    def enable(self, key):
        with self.lock:
            if key in self.slots:
                return
        root, _ = self.resolve(key)
        identity = self._identity(root)
        baseline = snapshots.fingerprint(root)
        with self.lock:
            if key in self.slots:
                return
            slot = threading.Event()
            self.slots[key] = slot
            self.errors.pop(key, None)
        threading.Thread(
            target=self._monitor,
            args=(key, slot, root, baseline, identity),
            daemon=True,
        ).start()

    def _monitor(self, key, slot, root, seen, identity):
        pending = 0.0
        try:
            while not slot.wait(self.interval):
                if self._identity(root) != identity:
                    raise RuntimeError("폴더 교체")
                current = snapshots.fingerprint(root)
                if current != seen:
                    seen = current
                    pending = time.monotonic() + self.delay
                    continue
                if pending and time.monotonic() >= pending:
                    with self.lock:
                        if slot.is_set():
                            break
                        if self.launch(key):
                            pending = 0.0
        except Exception:  # noqa: BLE001 - a failed daemon must revoke its slot
            with self.lock:
                if self.slots.get(key) == slot:
                    self.errors[key] = "작업 폴더를 확인할 수 없어 감시를 중지했습니다."
                    self.slots.pop(key, None)
