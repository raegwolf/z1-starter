"""Compile and run the portable input, video, audio and launcher gesture checks."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

PROJECT = Path(__file__).resolve().parents[1]


def run_tests():
    windows = os.name == 'nt'
    compiler = os.environ.get('CXX') or ('clang++' if windows else 'c++')
    if not shutil.which(compiler):
        sys.exit(f'Cannot find {compiler}. See the host compiler setup in the root README.')
    flags = ['-std=c++11', '-O1', '-Wall', '-Wextra', '-Werror']
    if not windows:
        flags += ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
    with tempfile.TemporaryDirectory(prefix='z1-host-') as temp:
        binary = Path(temp) / ('test.exe' if windows else 'test')
        def check(sources, extra=()):
            subprocess.run([compiler, *flags, *extra, *sources, '-o', binary], cwd=PROJECT, check=True)
            subprocess.run([binary], check=True)

        for test in ('joystick_axis', 'video', 'loader_return', 'audio_volume'):
            check([f'tests/test_{test}.cpp'])
        for capacity in (0, 184320, 460800):
            check(['tests/test_async_tft.cpp', 'src/async_tft.cpp'],
                  ['-Itests/fakes', '-DTFT_CS=3', '-DTFT_DC=18', '-DTFT_RST=8', '-DTFT_MOSI=17',
                   '-DTFT_MISO=-1', '-DTFT_SCK=16', '-DSPI_FREQUENCY=40000000',
                   f'-DZ1_TFT_PSRAM_DMA={int(capacity > 0)}', f'-DZ1_TFT_DIRECT_MAX_BYTES={capacity}'])


if __name__ == '__main__':
    try:
        run_tests()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
