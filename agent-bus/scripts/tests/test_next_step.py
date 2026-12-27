"""Every way mail reaches an agent ends with the same next step, and a quiet coordinator is checked in on."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import next_step  # noqa: E402

ROLES = ('coordinator', 'art')


class NextStep(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.proj = Path(tmp.name).resolve() / 'p'
        (self.proj / '.git').mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(('AGENT_BUS', 'ORCA', 'HERDR', 'COORD', 'CLAUDE'))}
        self.env.update(AGENT_BUS_GLOBAL_DIR=str(Path(tmp.name) / 'global'), AGENT_BUS_PIFORGE_SYNC='off',
                        AGENT_BUS_TW=str(Path(tmp.name) / 'none'), PYTHONIOENCODING='utf-8')
        self.bus('init', '--roles', 'coordinator,art,x')
        self.root = self.proj / '.agents' / 'bus'

    def bus(self, *args):
        r = subprocess.run([sys.executable, str(SCRIPTS / 'bus.py'), *args], cwd=self.proj, env=self.env,
                           capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_the_hook_and_the_watch_say_the_same(self):
        for role in ROLES:
            want = next_step.after_mail(role)
            self.bus('send', role, 'one', '--from', 'x')
            hook = json.loads(self.bus('hook', '--event', 'PostToolUse', '--as', role))['text']
            self.assertEqual(hook.splitlines()[-1], want)
            self.bus('send', role, 'two', '--from', 'x')
            self.bus('send', role, 'three', '--from', 'x')
            watch = self.bus('watch', '--as', role, '--for', '2').splitlines()
            self.assertEqual(watch[-1], want)
            self.assertEqual(watch.count(want), 1)  # once for a burst

    def test_each_role_is_told_to_carry_on(self):
        boss, worker = map(next_step.after_mail, ROLES)
        self.assertIn('start from the goal', boss)
        self.assertNotIn('ontinue', boss)  # it sends one that has wandered off further the same way
        self.assertNotIn('resume', boss)
        self.assertIn('resume your assigned work', worker)
        for t in (boss, worker):
            self.assertNotIn('hen stop', t)
            self.assertIn('paused or cancelled', t)

    def check(self, now, *tasks, role='coordinator'):
        return next_step.check_in(self.root, role, tasks=lambda r: [list(t) for t in tasks], now=now)

    def test_check_in_only_while_work_moves(self):
        t = time.time()
        a, b = ('u', 'art', 'T1'), ('u', 'art', 'T2')
        self.assertIsNone(self.check(t + 60, a))  # not quiet for long
        self.assertIsNone(self.check(t + 2000, a, role='art'))
        self.assertIn('1 task is active', self.check(t + 2000, a))
        self.assertIsNone(self.check(t + 2100, a))
        self.assertTrue(self.check(t + 4000, a))
        self.assertIsNone(self.check(t + 6000, a))
        self.assertIsNone(self.check(t + 8000, a, ('v', 'coordinator', 'T9')))  # only its own note
        self.assertTrue(self.check(t + 10000, b))
        self.assertIsNone(self.check(t + 13 * 3600, a))

    def test_the_task_list_is_asked_once_per_interval(self):
        t, asked = time.time(), []

        def none(root):
            asked.append(1)
            return []
        for later in (2000, 2300, 2600, 4000):
            self.assertIsNone(next_step.check_in(self.root, 'coordinator', tasks=none, now=t + later))
        self.assertEqual(len(asked), 2)
        self.assertEqual(next_step.last_check_in(self.root, 'coordinator'), 0)

    def test_no_check_in_during_a_global_pause(self):
        import bus
        self.bus('broadcast', '--pause', 'hold', '--from', 'x', '--no-piforge')
        cfg = {'global': True, 'globalDir': self.env['AGENT_BUS_GLOBAL_DIR'], 'globalMaxChars': 1000, 'globalRate': '5/60'}
        due, next_step.check_in = next_step.check_in, lambda *a, **k: 'due'
        self.addCleanup(setattr, next_step, 'check_in', due)
        self.assertIsNone(bus.due_check_in(cfg, self.root, 'coordinator'))
        self.bus('broadcast', '--resume', '--from', 'x', '--no-piforge')
        self.assertEqual(bus.due_check_in(cfg, self.root, 'coordinator'), 'due')

    def test_no_task_list_no_check_in(self):
        self.assertEqual(self.bus('checkin', '--as', 'coordinator'), '')


if __name__ == '__main__':
    unittest.main()
