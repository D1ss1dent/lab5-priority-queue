import threading


class GlobalLock:
    name = "global"

    def __init__(self):
        m = threading.Lock()
        self.acquire_write = m.acquire
        self.release_write = m.release
        self.acquire_read = m.acquire
        self.release_read = m.release


class RWLock:
    name = "rw"
    POLICIES = ("writer", "reader", "phase")

    def __init__(self, policy="writer"):
        if policy not in self.POLICIES:
            raise ValueError(f"unknown policy {policy}")
        self.policy = policy
        self._cond = threading.Condition(threading.Lock())
        self._readers = 0
        self._writer = False
        self._waiting_writers = 0
        self._waiting_readers = 0
        self._read_turn = False

    def _read_blocked(self):
        if self._writer:
            return True
        if self.policy == "writer":
            return self._waiting_writers > 0
        if self.policy == "phase":
            return self._waiting_writers > 0 and not self._read_turn
        return False

    def _write_blocked(self):
        if self._writer or self._readers:
            return True
        if self.policy == "reader":
            return self._waiting_readers > 0
        if self.policy == "phase":
            return self._read_turn
        return False

    def acquire_read(self):
        with self._cond:
            self._waiting_readers += 1
            while self._read_blocked():
                self._cond.wait()
            self._waiting_readers -= 1
            self._readers += 1
            if self._waiting_readers == 0:
                self._read_turn = False

    def release_read(self):
        with self._cond:
            self._readers -= 1
            if self._readers == 0 and self._waiting_writers:
                self._cond.notify_all()

    def acquire_write(self):
        with self._cond:
            self._waiting_writers += 1
            while self._write_blocked():
                self._cond.wait()
            self._waiting_writers -= 1
            self._writer = True

    def release_write(self):
        with self._cond:
            self._writer = False
            if self.policy == "phase":
                self._read_turn = self._waiting_readers > 0
            if self._waiting_readers or self._waiting_writers:
                self._cond.notify_all()


def make_lock(sync, policy="writer"):
    if sync == "global":
        return GlobalLock()
    if sync == "rw":
        return RWLock(policy)
    raise ValueError(f"unknown sync {sync}")
