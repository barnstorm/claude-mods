"""Direct messages between projects: `send blackaxiom/blax46 "..."` puts mail in that project's own bus.

    <globalDir>/projects.json    the bus folders of this machine's projects; each is added the first time it is used

The recipient gets ordinary mail, `from` the sender's own address (`Destroya/arcade`), so it wakes and is read like any
other, and is answered by sending to that address. The sender's bus keeps a copy with the same id, which is what lets
an answer name the message it answers, `thread` show both sides, and `status` tell whether it was seen.

A project is named by its folder. When two have the same folder name, the address needs more of the path
(`work/game/art`). `install` adds this to orca-bus's Bus, so the CLI, the web chat and the terminal client all have it.
"""
import json
import os
import sys
from pathlib import Path

import global_bus


def index_path(global_dir=None):
    return Path(global_dir or os.environ.get('AGENT_BUS_GLOBAL_DIR') or global_bus.default_dir()) / 'projects.json'


def bus_dirs(index):
    """The known bus folders that still exist."""
    try:
        dirs = json.loads(index.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [Path(d) for d in dirs if isinstance(d, str) and Path(d, 'registry.json').is_file()]


def note(index, root):
    """Remember this bus. A write lost to another process is made again by the next command here."""
    root, known = Path(root).resolve(), bus_dirs(index)
    if root in known or not (root / 'registry.json').is_file():
        return
    try:
        index.parent.mkdir(parents=True, exist_ok=True)
        tmp = index.with_suffix(f'.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(sorted(str(d) for d in [*known, root]), indent=1), encoding='utf-8')
        os.replace(tmp, index)
    except OSError:
        pass


def project_dir(root):
    """The project a bus folder belongs to: the folder that holds .agents/bus or .claude/bus."""
    root = Path(root).resolve()
    if root.parent.name in ('.agents', '.claude'):
        return root.parent.parent
    return root.parent if root.name == 'bus' else root


def matches(name, dirs):
    want = [p.lower() for p in name.split('/') if p]
    return [d for d in dirs if want and [p.lower() for p in project_dir(d).parts[-len(want):]] == want]


def address(root, dirs):
    """The shortest name that means only this project."""
    parts = project_dir(root).parts
    for n in range(1, len(parts)):
        name = '/'.join(parts[-n:])
        if len(matches(name, dirs)) <= 1:
            return name
    return '/'.join(parts[1:])


def roles(root):
    try:
        return sorted(n for n in json.loads(Path(root, 'registry.json').read_text(encoding='utf-8')) if n != 'user')
    except (OSError, ValueError):
        return []


def others(index, root):
    """[(project, roles)] of every other project with a bus."""
    dirs, me = bus_dirs(index), Path(root).resolve()
    return sorted((address(d, dirs), roles(d)) for d in dirs if d != me)


def install(global_dir=None):
    """Teach orca-bus's Bus to send to `project/role`, and to look there for what was seen."""
    from orca_bus import chat
    from orca_bus.store import Bus, BusError, now_iso
    if getattr(Bus, 'cross_project', False):
        return
    index = index_path(global_dir)
    plain_send, plain_seen = Bus.send, Bus.seen

    class Outgoing(Bus):
        """Another project's bus while one message is put into it."""
        thread = None

        def _append(self, ev, path=None):
            if ev.get('ev') == 'msg' and self.thread:
                ev = {**ev, 'thread': self.thread}
            Bus._append(self, ev, path)

    def find(bus, addr):
        """(the other bus's folder or None for this project, role, full address) of `project/role`."""
        name, _, role = addr.strip().lstrip('@').rpartition('/')
        dirs = bus_dirs(index)
        found = matches(name, dirs)
        if not found:
            known = ', '.join(p for p, _ in others(index, bus.root)) or 'none'
            raise BusError(f'no project {name!r} with a bus on this machine; others: {known}')
        if len(found) > 1:
            raise BusError(f'{name!r} is several projects; use one of: '
                           + ', '.join(f'{address(d, dirs)}/{role}' for d in found))
        root, reg = found[0], Bus(found[0]).registry()
        if role not in reg:
            role = next((n for n in reg if n.lower() == role.lower()), role)
        if role not in reg:
            raise BusError(f'no {role!r} in {address(root, dirs)}; its roles: {", ".join(roles(root)) or "none"}')
        return (None if root == bus.root.resolve() else root), role, f'{address(root, dirs)}/{role}'

    def direct(bus, frm, there, text, reply_to, prio, topic, body, parent):
        root, role, full = there
        other = Outgoing(root)
        known = reply_to and chat.find_msg(other, reply_to)
        thread = parent and (parent.get('thread') or chat.base_id(parent['id']))
        other.thread = thread if known else None
        m = plain_send(other, f'{address(bus.root, bus_dirs(index))}/{frm}', role, text,
                       reply_to if known else None, prio=prio, topic=topic, body=body)
        copy = {**m, 'ev': 'msg', 'from': frm, 'to': full, 'state': 'inbox', 'reply_to': reply_to}
        if thread:
            copy['thread'] = thread
        with bus.lock():
            bus._append(copy)
            if reply_to:
                bus._append({'ev': 'state', 'id': reply_to, 'state': 'acked', 'time': now_iso(),
                             'detail': f'replied by {frm} with {m["id"]}', 'acked_by': frm})
        return {k: v for k, v in copy.items() if k != 'ev'}

    def names(v):
        return [n.strip() for n in (v.split(',') if isinstance(v, str) else v or ()) if n.strip()]

    def send(self, frm, to, text, reply_to=None, cc=(), prio='normal', topic=None, body=None, route=False):
        tos, ccs, away = names(to), names(cc), {}
        if route and any('/' in n and not n.startswith('#') for n in tos + ccs):
            note(index, self.root)  # every name is looked up before anything is sent
            for group in (tos, ccs):
                for i, n in enumerate(group):
                    if '/' in n and not n.startswith('#'):
                        there = find(self, n)
                        group[i] = there[1] if there[0] is None else None
                        if there[0] is not None:
                            away[there[2]] = there
                group[:] = [n for n in group if n]
        if not away:
            try:
                return plain_send(self, frm, to if not route else tos, text, reply_to, cc=ccs, prio=prio, topic=topic,
                                  body=body, route=route)
            except BusError as ex:
                hint = [f'{p}/{n}' for p, rs in others(index, self.root) for n in tos + ccs if n in rs]
                if route and hint and str(ex).startswith('no such recipient'):
                    raise BusError(f'{ex}. In another project: {", ".join(hint)}') from None
                raise
        parent = chat.find_msg(self, reply_to) if reply_to else None
        if reply_to and parent is None:
            raise BusError(f'--re {reply_to}: no such message')
        out = []
        if tos or ccs:
            ms = plain_send(self, frm, tos, text, reply_to, cc=ccs, prio=prio, topic=topic, body=body, route=True)
            out += ms if isinstance(ms, list) else [ms]
        out += [direct(self, frm, there, text, reply_to, prio, topic, body, parent) for there in away.values()]
        return out[0] if len(out) == 1 else out

    def seen(self, name):
        if '/' in str(name):
            try:
                root, role, _ = find(self, name)
            except BusError:
                return set()
            return plain_seen(Bus(root) if root else self, role)
        return plain_seen(self, name)

    Bus.send, Bus.seen, Bus.cross_project = send, seen, True


def print_others(index, root, out=None):
    rows = others(index, root)
    if rows:
        print('Other projects (send to project/role):', file=out or sys.stdout)
        for p, rs in rows:
            print(f'  {p}: {", ".join(rs) or "no roles"}', file=out or sys.stdout)
