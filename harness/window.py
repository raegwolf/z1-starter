"""Host build callbacks for the native window. Started by run.py."""
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
from pathlib import Path
import sys
import time

from run import ACTIVE, HERE, LIBRARY_SUFFIX, compile_library, games, lock

Select = c.CFUNCTYPE(None, c.c_int)
Poll = c.CFUNCTYPE(c.c_int, c.POINTER(c.c_void_p), c.c_void_p, c.c_int)


def build_game(game, output):
    src = game / 'src'
    if not (src / 'game/game.h').is_file():
        raise ValueError('Add src/game/game.h to this game. See harness/README.md for the shared game interface.')
    compile_library(output, [HERE/'game_bridge.cpp', *sorted((src/'game').rglob('*.cpp'))], [src])
    return c.CDLL(str(output))


def run(session, initial=None):
    folders = games()
    names = [p.name.encode('utf-8') for p in folders]
    window = c.CDLL(str(session/('window' + LIBRARY_SUFFIX))).z1_window
    window.argtypes = [c.POINTER(c.c_char_p), c.c_int, c.c_int, Select, Poll]
    window.restype = c.c_int
    current = [p.name for p in folders].index(initial) if initial else -1
    with (session/'lease').open('w+b') as lease, ThreadPoolExecutor(max_workers=1) as builds:
        lease.write(b'1')
        lease.flush()
        lock(lease)
        marker = session/'active'
        marker.write_text(session.name, encoding='ascii')
        marker.replace(ACTIVE)
        jobs = {}
        pending = None
        loaded = None
        next_check = 0.

        @Select
        def select(index):
            nonlocal pending, loaded
            if loaded:
                loaded.z1_stop()
                loaded = None
            pending = None
            if index >= 0:
                if index not in jobs:
                    jobs[index] = builds.submit(build_game, folders[index], session/f'game-{index}{LIBRARY_SUFFIX}')
                pending = index

        @Poll
        def poll(frame, message, capacity):
            nonlocal pending, loaded, next_check
            now = time.monotonic()
            if now >= next_check:
                next_check = now + .2
                if not ACTIVE.exists() or ACTIVE.read_text(encoding='ascii') != session.name:
                    return -2
            if pending is None or not jobs[pending].done():
                return 0
            index, pending = pending, None
            try:
                loaded = jobs[index].result()
                loaded.z1_start.restype = loaded.z1_stop.restype = None
                loaded.z1_start()
                frame[0] = c.cast(loaded.z1_frame, c.c_void_p).value
                return 1
            except Exception as exc:
                jobs.pop(index)
                print(f'{folders[index].name}: {exc}', file=sys.stderr, flush=True)
                detail = str(exc) if isinstance(exc, ValueError) else 'Build failed. See the terminal for compiler details.'
                data = detail.encode()[:capacity-1] + b'\0'
                c.memmove(message, data, len(data))
                return -1

        try:
            return window((c.c_char_p*len(names))(*names), len(names), current, select, poll)
        finally:
            if loaded:
                loaded.z1_stop()


if __name__ == '__main__':
    sys.exit(run(Path(sys.argv[1]), *sys.argv[2:]))
