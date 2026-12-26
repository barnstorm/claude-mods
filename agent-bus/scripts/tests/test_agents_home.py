"""The bus lives in .agents/bus, a link stays at .claude/bus, and an older bus is found and can be moved."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BUS = Path(__file__).resolve().parents[1] / 'bus.py'


class AgentsHome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.proj = Path(tmp.name).resolve() / 'p'
        (self.proj / '.git').mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('AGENT_BUS', 'ORCA', 'HERDR', 'COORD'))}
        self.env.update(AGENT_BUS_GLOBAL_DIR=str(Path(tmp.name) / 'global'), AGENT_BUS_PIFORGE_SYNC='off',
                        PYTHONIOENCODING='utf-8')
        self.new, self.old = self.proj / '.agents' / 'bus', self.proj / '.claude' / 'bus'

    def bus(self, *args, env=None):
        r = subprocess.run([sys.executable, str(BUS), *args], cwd=self.proj, env={**self.env, **(env or {})},
                           capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_init_makes_it_there_with_a_link(self):
        self.bus('init', '--roles', 'a,b')
        self.assertTrue((self.new / 'registry.json').is_file())
        self.assertTrue(os.path.samefile(self.new, self.old))

    def test_an_older_bus_is_used_until_it_is_moved_with_its_mail(self):
        self.bus('--dir', '.claude/bus', 'init', '--roles', 'a,b')
        self.assertFalse(self.new.exists())
        self.bus('send', 'b', 'before', '--from', 'a')
        self.bus('migrate')
        self.assertTrue(os.path.samefile(self.new, self.old))
        self.bus('send', 'b', 'after', '--from', 'a')
        self.assertRegex(self.bus('digest', '--as', 'b').stdout, r'(?s)before.*after')
        self.assertIn('already at', self.bus('migrate').stdout)

    def test_the_old_default_in_the_environment_is_no_choice(self):
        self.bus('init', '--roles', 'a')
        r = self.bus('whoami', '--as', 'a', env={'AGENT_BUS_DIR': '.claude/bus'})
        self.assertNotIn('busDir', r.stderr)


if __name__ == '__main__':
    unittest.main()
