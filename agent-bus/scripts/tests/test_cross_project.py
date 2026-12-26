"""Direct messages between projects, through the real CLI, on throwaway projects."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BUS = Path(__file__).resolve().parents[1] / 'bus.py'


class DirectMessages(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('AGENT_BUS', 'ORCA', 'HERDR', 'CLAUDE'))}
        self.env.update(AGENT_BUS_GLOBAL_DIR=str(self.tmp / 'global'), AGENT_BUS_PAUSE_PIFORGE='off',
                        AGENT_BUS_PIFORGE_SYNC='off', PYTHONIOENCODING='utf-8')
        self.game = self.project('a/Game', 'arcade,coordinator')
        self.engine = self.project('b/engine', 'smith,arcade')

    def project(self, path, roles):
        d = self.tmp / path
        (d / '.git').mkdir(parents=True)
        self.bus(d, 'init', '--roles', roles)
        return d

    def bus(self, cwd, *args, ok=True):
        r = subprocess.run([sys.executable, str(BUS), *args], cwd=cwd, env=self.env, capture_output=True,
                           text=True, encoding='utf-8')
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout if ok else (r.returncode, r.stderr)

    def dm(self, cwd, frm, to, text, *more):
        return self.bus(cwd, 'send', to, text, '--from', frm, *more).split()[1]

    def inbox(self, project, role):
        p = project / '.agents/bus/inbox' / f'{role}.jsonl'
        return [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []

    def test_arrives_and_can_be_answered(self):
        mid = self.dm(self.game, 'arcade', 'engine/smith', 'is the clock on main?')
        self.assertIn('Game/arcade: is the clock on main?', self.bus(self.engine, 'digest', '--as', 'smith'))
        self.assertEqual(self.inbox(self.engine, 'arcade'), [])  # the same role name here, but not addressed
        re = self.dm(self.engine, 'smith', 'Game/arcade', 'yes', '--re', mid)
        got = self.inbox(self.game, 'arcade')[0]
        self.assertEqual((got['from'], got['text'], got['reply_to']), ('engine/smith', 'yes', mid))
        for p in (self.game, self.engine):  # both sides see the whole exchange
            t = self.bus(p, 'thread', re)
            self.assertIn('is the clock on main?', t)
            self.assertIn('yes', t)

    def test_receipt_comes_from_the_other_project(self):
        mid = self.dm(self.game, 'arcade', 'engine/smith', 'hello')
        self.assertNotIn('vv', self.bus(self.game, 'status', mid))
        self.bus(self.engine, 'digest', '--as', 'smith', '--mark')
        self.assertIn('vv', self.bus(self.game, 'status', mid))

    def test_the_hook_serves_it_and_the_watch_prints_it(self):
        self.dm(self.game, 'arcade', 'engine/smith', 'one')
        self.assertIn('from Game/arcade] one', self.bus(self.engine, 'watch', '--as', 'smith', '--for', '2'))
        self.dm(self.game, 'arcade', 'engine/smith', 'two')
        out = json.loads(self.bus(self.engine, 'hook', '--event', 'PostToolUse', '--as', 'smith'))
        self.assertIn('two', out['text'])

    def test_here_and_there_in_one_send(self):
        self.bus(self.game, 'send', 'coordinator,ENGINE/smith', 'both', '--from', 'arcade')
        self.assertEqual([m['text'] for m in self.inbox(self.game, 'coordinator')], ['both'])
        self.assertEqual([m['text'] for m in self.inbox(self.engine, 'smith')], ['both'])

    def test_own_project_by_name_is_ordinary_mail(self):
        self.dm(self.game, 'arcade', 'Game/coordinator', 'local')
        self.assertEqual(self.inbox(self.game, 'coordinator')[0]['from'], 'arcade')

    def test_long_text_is_readable_there(self):
        self.dm(self.game, 'arcade', 'engine/smith', 'top\n' + 'x' * 900)
        mid = self.inbox(self.engine, 'smith')[0]['id']
        self.assertIn('x' * 900, self.bus(self.engine, 'read', mid, '--as', 'smith'))

    def test_mistakes_send_nothing_and_say_what_to_use(self):
        for to, hint in (('nowhere/smith', 'engine'), ('engine/bob', 'arcade, smith'), ('smith', 'engine/smith'),
                         ('coordinator,engine/bob', 'arcade, smith')):
            code, err = self.bus(self.game, 'send', to, 'x', '--from', 'arcade', ok=False)
            self.assertEqual(code, 2)
            self.assertIn(hint, err)
        self.assertEqual(self.inbox(self.engine, 'smith') + self.inbox(self.game, 'coordinator'), [])

    def test_two_projects_with_one_name(self):
        twin = self.project('c/engine', 'smith')
        code, err = self.bus(self.game, 'send', 'engine/smith', 'x', '--from', 'arcade', ok=False)
        self.assertIn('c/engine/smith', err)
        self.dm(self.game, 'arcade', 'c/engine/smith', 'x')
        self.assertEqual(len(self.inbox(twin, 'smith')), 1)
        self.dm(twin, 'smith', 'Game/arcade', 'y')
        self.assertEqual(self.inbox(self.game, 'arcade')[0]['from'], 'c/engine/smith')

    def test_who_lists_other_projects(self):
        self.assertIn('engine: arcade, smith', self.bus(self.game, 'who'))


if __name__ == '__main__':
    unittest.main()
