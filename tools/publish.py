"""Build a game, then optionally install it through the verified z1 OTA publisher."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
CACHE = TOOLS / '.pio'
CORE = CACHE / 'pio-core'
SCRIPTS = CACHE / 'pio-venv' / ('Scripts' if os.name == 'nt' else 'bin')
PYTHON = SCRIPTS / ('python.exe' if os.name == 'nt' else 'python')
PIO = SCRIPTS / ('pio.exe' if os.name == 'nt' else 'pio')


def setup():
    import lzma
    import ssl
    if not (3, 10) <= sys.version_info < (3, 15):
        raise ValueError('Install Python 3.10–3.14 with SSL, LZMA and venv support.')
    os.environ.update(PLATFORMIO_CORE_DIR=str(CORE), PLATFORMIO_PACKAGES_DIR=str(CORE / 'packages'),
                      PLATFORMIO_PLATFORMS_DIR=str(CORE / 'platforms'), PLATFORMIO_CACHE_DIR=str(CORE / '.cache'))
    print(f'Shared tool cache: {CACHE}', flush=True)
    if not PYTHON.is_file():
        subprocess.run([sys.executable, '-m', 'venv', CACHE / 'pio-venv'], check=True)
    version = subprocess.run([PYTHON, '-c', 'import platformio; print(platformio.__version__)'],
                             capture_output=True, text=True)
    if version.returncode or version.stdout.strip() != '6.2.0':
        subprocess.run([PYTHON, '-m', 'pip', 'install', 'platformio==6.2.0'], check=True)
    transport = CACHE / 'publisher-tools'
    manifest = transport / 'tool-esptoolpy/package.json'
    if not manifest.exists() or json.loads(manifest.read_text()).get('version') != '2.40900.250804':
        transport.mkdir(parents=True, exist_ok=True)
        subprocess.run([PIO, 'pkg', 'install', '--global', '--storage-dir', transport,
                        '--tool', 'platformio/tool-esptoolpy@2.40900.250804'], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--build-only', action='store_true', help='build without opening a serial port')
    mode.add_argument('--dry-run', action='store_true', help='show the connected console’s plan without writing')
    parser.add_argument('--slot', type=int, choices=range(1, 16), help='explicitly replace this game slot')
    parser.add_argument('--port', help='USB serial port, e.g. COM4')
    parser.add_argument('--baud', type=int)
    args = parser.parse_args()
    setup()
    ota = [PYTHON, TOOLS / 'ota.py']
    with tempfile.TemporaryDirectory() as temp:
        record = Path(temp) / 'build.json'
        subprocess.run([*ota, 'build', '--app', args.game, '--metadata', record, '--pio', PIO,
                        '--environment', os.environ.get('PIO_ENV', '')], check=True)
        if args.build_only:
            return
        game = json.loads(record.read_text())
    command = [*ota, 'publish', '--name', game['name'], '--rom', game['rom'], '--prefer-free']
    for option in ('slot', 'port', 'baud'):
        value = getattr(args, option)
        if value is not None:
            command.extend(['--' + option, str(value)])
    if args.dry_run:
        command.append('--dry-run')
    subprocess.run(command, check=True)


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
    except (OSError, ValueError, ImportError) as error:
        sys.exit(str(error))
