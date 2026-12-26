"""A Claude session keeps the role it registered: the hooks find it by session id, with no AGENT_BUS_ROLE set."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BUS = Path(__file__).resolve().parents[1] / 'bus.py'


class SessionRole(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.proj = Path(tmp.name).resolve() / 'p'
        (self.proj / '.git').mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(('AGENT_BUS', 'ORCA', 'HERDR', 'COORD', 'CLAUDE'))}
        self.env.update(AGENT_BUS_GLOBAL_DIR=str(Path(tmp.name) / 'global'), AGENT_BUS_PIFORGE_SYNC='off',
                        PYTHONIOENCODING='utf-8')
        self.bus('init', '--roles', 'boss')

    def bus(self, *args, sid=None, **env):
        if sid:
            env['CLAUDE_CODE_SESSION_ID'] = sid
        r = subprocess.run([sys.executable, str(BUS), *args], cwd=self.proj, env={**self.env, **env},
                           capture_output=True, text=True, encoding='utf-8')
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return r.stdout.strip()

    def register(self, role, sid, **env):
        return self.bus('register', role, '--kind', env.pop('kind', 'claude'), '--mode', 'file', sid=sid, **env)

    def hook(self, sid, event='SessionStart'):
        return json.loads(self.bus('hook', '--event', event, '--session', sid))

    def test_the_hooks_know_a_registered_session_and_bring_its_mail(self):
        self.assertIn('art', self.register('art', 's1'))
        self.bus('send', 'art', 'hello there', '--from', 'boss')
        out = self.hook('s1', 'PostToolUse')
        self.assertEqual(out['role'], 'art')
        self.assertIn('hello there', out['text'])
        self.assertTrue(self.hook('s1')['needWatch'])

    def test_its_own_commands_act_as_that_role(self):
        self.register('art', 's1')
        self.assertEqual(self.bus('whoami', sid='s1'), 'art')
        self.bus('send', 'boss', 'from art', sid='s1')
        self.assertIn('art', self.bus('digest', '--as', 'boss'))

    def test_another_session_has_no_role(self):
        self.register('art', 's1')
        self.assertIsNone(self.hook('s2')['role'])

    def test_registering_again_renames_and_a_successor_takes_the_role_over(self):
        self.register('art', 's1')
        self.register('music', 's1')
        self.assertEqual(self.hook('s1')['role'], 'music')
        self.register('music', 's2')
        self.assertEqual(self.hook('s2')['role'], 'music')
        self.assertIsNone(self.hook('s1')['role'])

    def test_a_session_started_with_a_role_can_register_others(self):
        self.register('worker', 's1', AGENT_BUS_ROLE='boss')
        self.assertIsNone(self.hook('s1')['role'])  # nothing saved: the environment decides
        self.assertEqual(self.bus('whoami', sid='s1', AGENT_BUS_ROLE='boss'), 'boss')

    def test_the_role_set_for_one_command_counts(self):
        self.register('art', 's1', AGENT_BUS_ROLE='art')
        self.assertEqual(self.hook('s1')['role'], 'art')

    def test_other_agents_started_inside_a_claude_session_do_not_rename_it(self):
        self.register('art', 's1')
        self.register('pixel', 's1', kind='codex')
        self.assertEqual(self.hook('s1')['role'], 'art')

    def test_unregister_ends_it(self):
        self.register('art', 's1')
        self.bus('unregister', 'art')
        self.assertIsNone(self.hook('s1')['role'])

    def test_a_damaged_record_is_no_role(self):
        self.register('art', 's1')
        (self.proj / '.agents' / 'bus' / 'sessions' / 's1.json').write_text('{oops', encoding='utf-8')
        self.assertIsNone(self.hook('s1')['role'])


if __name__ == '__main__':
    unittest.main()
