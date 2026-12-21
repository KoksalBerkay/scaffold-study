import unittest
from unittest import mock

from offline import config

from app import codexpool, llm
from app.codexpool import CodexPool, PoolError, PoolHealth, PoolPaused, unauthorized


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Unauthorized(unittest.TestCase):
    def test_detection(self):
        for t in ("unexpected status 401 Unauthorized", '{"httpStatusCode":401}', "Not logged in", "Your refresh token was already used"):
            self.assertTrue(unauthorized(t), t)
        for t in ("usage limit reached", '{"tokens": 401}', "thread 0199-401a", "stream disconnected"):
            self.assertFalse(unauthorized(t), t)


class Health(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.health = PoolHealth(self.clock)
        self.seen = []
        self.health.on_change = self.seen.append

    def test_wait_grows_and_is_bounded(self):
        waits = []
        self.health.refused(self.health.enter())
        for _ in range(8):
            waits.append(self.health.until - self.clock.now)
            self.clock.now = self.health.until
            probe = self.health.enter()
            self.assertTrue(probe)
            self.health.refused(probe)
            self.health.probing = False
        self.assertEqual(waits[:3], [60, 120, 240])
        self.assertEqual(max(waits), codexpool.COOLDOWN_MAX)

    def test_parallel_refusals_count_once(self):
        for _ in range(5):
            self.health.refused(False)
        self.assertEqual((self.health.failures, len(self.seen)), (1, 1))

    def test_only_one_call_tries_again(self):
        self.health.refused(False)
        self.clock.now = self.health.until
        self.assertTrue(self.health.enter())
        with self.assertRaises(PoolPaused):
            self.health.enter()

    def test_status_is_announced_until_recovered(self):
        self.health.refused(False)
        self.health.one_off(False)
        self.health.one_off(True)
        self.health.worked(True)
        self.assertEqual([s["state"] for s in self.seen], ["paused", "signed_out", "paused", "ok"])


class Pool(unittest.IsolatedAsyncioTestCase):
    async def test_storm_is_stopped_and_recovers_with_a_new_server(self):
        pool = CodexPool()
        pool.health.clock = clock = Clock()
        pool._run = mock.AsyncMock(side_effect=PoolError("status 401 Unauthorized"))
        for _ in range(10):
            with self.assertRaises(PoolError):
                await pool.run()
        self.assertEqual(pool._run.await_count, 1)
        self.assertTrue(pool.restart)
        clock.now = pool.health.until
        pool._run = mock.AsyncMock(return_value=("hi", None))
        self.assertEqual(await pool.run(), ("hi", None))
        self.assertEqual(pool.health.status()["state"], "ok")

    async def test_other_errors_do_not_pause(self):
        pool = CodexPool()
        pool._run = mock.AsyncMock(side_effect=PoolError("app-server stopped"))
        for _ in range(2):
            with self.assertRaises(PoolError):
                await pool.run()
        self.assertEqual(pool._run.await_count, 2)


class Fallback(unittest.IsolatedAsyncioTestCase):
    async def test_calls_fall_back_while_paused_and_background_waits_when_signed_out(self):
        pool = CodexPool()
        pool._run = mock.AsyncMock(side_effect=PoolError("401 Unauthorized"))
        refused = mock.AsyncMock(return_value=(1, "", "401 Unauthorized"))
        with mock.patch.object(codexpool, "POOL", pool), mock.patch.object(llm.shutil, "which", return_value="/bin/codex"), \
                mock.patch.object(llm, "_run", refused):
            for _ in range(3):
                with self.assertRaises(llm.LLMError):
                    await llm.complete("tutor", "s", [{"role": "user", "content": "hi"}])
            self.assertEqual((pool._run.await_count, refused.await_count), (1, 3))
            with self.assertRaises(llm.LLMError) as e:
                await llm.complete("background", "s", [{"role": "user", "content": "hi"}])
            self.assertIn("signed in", str(e.exception))
            self.assertEqual(refused.await_count, 3)  # the background call started nothing
        log = (config.WORKSPACE / "logs" / "codex-pool.log").read_text()
        self.assertEqual(log.count("fell back"), 1)


if __name__ == "__main__":
    unittest.main()
