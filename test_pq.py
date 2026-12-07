import random
import threading
import unittest

from pq import Empty, Full, PriorityQueue, RWLock, make_lock


class HeapTest(unittest.TestCase):
    def test_order(self):
        for sync in ("global", "rw"):
            q = PriorityQueue(64, make_lock(sync), check=True)
            rnd = random.Random(1)
            data = [(rnd.randrange(1000), i) for i in range(64)]
            for p, x in data:
                q.push(p, x)
            self.assertEqual(q.size()[0], 64)
            self.assertEqual(q.peek_max()[0][0], max(p for p, _ in data))
            with self.assertRaises(Full):
                q.push(1, 999)
            got = [q.pop()[0] for _ in range(64)]
            pr = dict((x, p) for p, x in data)
            ps = [pr[x] for x in got]
            self.assertEqual(ps, sorted(ps, reverse=True))
            self.assertEqual(sorted(got), list(range(64)))
            self.assertIsNone(q.peek_max()[0])
            with self.assertRaises(Empty):
                q.pop()

    def test_rwlock_policies(self):
        for policy in RWLock.POLICIES:
            lock = RWLock(policy)
            inside = {"r": 0, "w": 0, "bad": 0}
            guard = threading.Lock()

            def reader():
                for _ in range(2000):
                    lock.acquire_read()
                    with guard:
                        inside["r"] += 1
                        if inside["w"]:
                            inside["bad"] += 1
                    with guard:
                        inside["r"] -= 1
                    lock.release_read()

            def writer():
                for _ in range(2000):
                    lock.acquire_write()
                    with guard:
                        inside["w"] += 1
                        if inside["w"] > 1 or inside["r"]:
                            inside["bad"] += 1
                    with guard:
                        inside["w"] -= 1
                    lock.release_write()

            ts = [threading.Thread(target=f) for f in (writer, reader, writer, reader)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            self.assertEqual(inside["bad"], 0, policy)


if __name__ == "__main__":
    unittest.main()
