"""Create one game next to the reference, including its dotfiles."""
import argparse
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parents[1]


def create_game(name):
    if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', name):
        raise ValueError('Use lowercase letters, numbers and single hyphens for the game folder.')
    if re.fullmatch(r'con|prn|aux|nul|com[1-9]|lpt[1-9]', name):
        raise ValueError('Choose a folder name supported on Windows.')
    destination = ROOT / name
    destination.mkdir()  # Refuse to merge into an existing game or tool directory.
    try:
        shutil.copytree(ROOT / 'reference', destination, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('.pio', '__pycache__', 'logs', '.DS_Store'))
    except BaseException:
        shutil.rmtree(destination)
        raise
    print(f'Created {destination}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name', help='game folder, e.g. moon-race')
    try:
        create_game(parser.parse_args().name)
    except (ValueError, OSError) as error:
        parser.exit(1, f'{error}\n')
