"""Start the native z1 game library or open a named game directly."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = HERE / '.build'
ACTIVE = BUILD / 'active'
LIBRARY_SUFFIX = '.dll' if os.name == 'nt' else '.dylib'


def games():
    return sorted((p for p in ROOT.iterdir()
                   if p.name not in {'reference', 'tools', 'harness'} and not p.name.startswith('.')
                   and (p / 'platformio.ini').is_file() and (p / 'src/main.cpp').is_file()),
                  key=lambda p: (p.name.casefold(), p.name))


def lock(file):
    if os.name == 'nt':
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


def running():
    try:
        session = ACTIVE.read_text(encoding='ascii')
        with (BUILD / session / 'lease').open('r+b') as lease:
            try:
                lock(lease)
            except (BlockingIOError, PermissionError):
                return True
    except FileNotFoundError:
        pass
    return False


def compile_library(output, sources, includes, extra=()):
    compiler = os.environ.get('CXX') or 'clang++'
    args = [compiler, '-std=c++17', '-O2', '-Wall', '-Wextra',
            '-dynamiclib' if sys.platform == 'darwin' else '-shared']
    for path in includes:
        args.extend(['-I', path])
    subprocess.run([*args, *sources, *extra, '-o', output], cwd=output.parent, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game', nargs='?', help='name of a game folder in the starter')
    parser.add_argument('--restart-if-running', action='store_true',
                        help='rebuild and replace an open harness, otherwise leave it closed')
    args = parser.parse_args()
    if sys.platform not in ('darwin', 'win32'):
        parser.error('Run on macOS or Windows.')
    names = [p.name for p in games()]
    if args.game and args.game not in names:
        parser.error(f'No game folder named {args.game!r}. Available games: {", ".join(names) or "none"}.')
    if args.restart_if_running and not running():
        return
    BUILD.mkdir(exist_ok=True)
    # Each window owns its binaries. Windows can keep an older DLL mapped
    # while the next revision builds; the parent removes files after child exit.
    with tempfile.TemporaryDirectory(dir=BUILD, prefix='window-') as temp:
        session = Path(temp)
        if sys.platform == 'darwin':
            source, flags = 'macos.mm', ['-fobjc-arc', '-framework', 'Cocoa']
        else:
            source, flags = 'windows.cpp', ['-lgdiplus', '-lgdi32', '-luser32']
        compile_library(session / ('window' + LIBRARY_SUFFIX), [HERE/'scene.cpp', HERE/source],
                        [ROOT/'reference/src'], flags)
        subprocess.run([sys.executable, HERE/'window.py', session, *([args.game] if args.game else [])],
                       check=True)


if __name__ == '__main__':
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
