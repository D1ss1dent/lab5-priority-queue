from time import perf_counter_ns


class Full(Exception):
    pass


class Empty(Exception):
    pass


class InvariantError(AssertionError):
    pass


class PriorityQueue:
    def __init__(self, capacity, lock, check=False):
        self.capacity = capacity
        self._lock = lock
        self._p = [0] * capacity
        self._x = [0] * capacity
        self._size = 0
        self._version = 0
        self.check = check

    def push(self, p, x):
        lock = self._lock
        lock.acquire_write()
        t_acq = perf_counter_ns()
        try:
            n = self._size
            if n >= self.capacity:
                raise Full()
            ps, xs = self._p, self._x
            i = n
            while i > 0:
                parent = (i - 1) >> 1
                if ps[parent] >= p:
                    break
                ps[i] = ps[parent]
                xs[i] = xs[parent]
                i = parent
            ps[i] = p
            xs[i] = x
            self._size = n + 1
            self._version += 1
            if self.check:
                self._check_heap()
        finally:
            t_rel = perf_counter_ns()
            lock.release_write()
        return t_acq, t_rel

    def pop(self):
        lock = self._lock
        lock.acquire_write()
        t_acq = perf_counter_ns()
        try:
            n = self._size
            if n == 0:
                raise Empty()
            ps, xs = self._p, self._x
            if self.check and ps[0] != max(ps[:n]):
                raise InvariantError("pop: root is not the maximum")
            top = xs[0]
            n -= 1
            p, x = ps[n], xs[n]
            i = 0
            while True:
                c = 2 * i + 1
                if c >= n:
                    break
                if c + 1 < n and ps[c + 1] > ps[c]:
                    c += 1
                if ps[c] <= p:
                    break
                ps[i] = ps[c]
                xs[i] = xs[c]
                i = c
            if n > 0:
                ps[i] = p
                xs[i] = x
            self._size = n
            self._version += 1
            if self.check:
                self._check_heap()
        finally:
            t_rel = perf_counter_ns()
            lock.release_write()
        return top, t_acq, t_rel

    def peek_max(self):
        lock = self._lock
        lock.acquire_read()
        t_acq = perf_counter_ns()
        try:
            if self.check:
                before = self._snapshot()
            if self._size:
                res = (self._p[0], self._x[0])
            else:
                res = None
            if self.check:
                n = self._size
                if res is not None and res[0] != max(self._p[:n]):
                    raise InvariantError("peek_max: returned p is not the maximum")
                if self._snapshot() != before:
                    raise InvariantError("peek_max changed the structure")
        finally:
            t_rel = perf_counter_ns()
            lock.release_read()
        return res, t_acq, t_rel

    def size(self):
        lock = self._lock
        lock.acquire_read()
        t_acq = perf_counter_ns()
        try:
            if self.check:
                before = self._snapshot()
            res = self._size
            if self.check:
                if not 0 <= res <= self.capacity:
                    raise InvariantError("size out of range")
                if self._snapshot() != before:
                    raise InvariantError("size changed the structure")
        finally:
            t_rel = perf_counter_ns()
            lock.release_read()
        return res, t_acq, t_rel

    def _snapshot(self):
        return (self._size, self._version, tuple(self._p), tuple(self._x))

    def _check_heap(self):
        n = self._size
        if not 0 <= n <= self.capacity:
            raise InvariantError(f"size {n} out of range")
        ps = self._p
        for i in range(1, n):
            if ps[(i - 1) >> 1] < ps[i]:
                raise InvariantError(f"heap order broken at {i}")

    def items(self):
        return list(zip(self._p[:self._size], self._x[:self._size]))

    def verify(self):
        try:
            self._check_heap()
            return True
        except InvariantError:
            return False
