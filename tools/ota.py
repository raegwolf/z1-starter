#!/usr/bin/env python3
"""z1 publishing: pure partition planning plus a verified esptool-v4 transport."""
import argparse
from dataclasses import dataclass, field, replace
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import re
import site
import struct
import subprocess
import sys
import zlib

TOOLS_DIR = Path(__file__).resolve().parent
SHARED_CORE = TOOLS_DIR / ".pio/pio-core"
SHARED_ESPTOOL = TOOLS_DIR / ".pio/publisher-tools/tool-esptoolpy"

SECTOR = 4096
FLASH_PACKET = 16384
DEFAULT_BAUD = 115200
ALIGN = BLOCK = 65536
TABLE_OFFSET = 0x8000
MIN_SLOT = 1

class OtaError(Exception):
    pass

class NoSpace(OtaError):
    pass

def align(value, boundary=ALIGN):
    return (value + boundary - 1) // boundary * boundary

def required_space(size):
    if size <= 0:
        raise OtaError('ROM size must be positive')
    return align((size * 110 + 99) // 100)

def slot_name(folder):
    """ESP partition labels have 16 bytes; use 15 plus a terminating NUL."""
    clean = re.sub(r'[^A-Za-z0-9_-]', '_', folder)
    if not clean:
        raise OtaError('App folder must have a name')
    if clean != folder or len(clean) > 15:
        clean = clean[:8] + '-' + hashlib.sha256(folder.encode()).hexdigest()[:6]
    return clean

@dataclass(frozen=True)
class Partition:
    type: int
    subtype: int
    offset: int
    size: int
    name: str
    flags: int = 0

    @property
    def slot(self):
        return self.subtype - 0x10 if self.type == 0 and 0x10 <= self.subtype <= 0x1f else None

    @property
    def end(self):
        return self.offset + self.size


def validate_table(parts, flash_size):
    if len(parts) > 94:
        raise OtaError('Partition table is full')
    seen_names, seen_slots = set(), set()
    previous = 0x9000
    for p in sorted(parts, key=lambda p: p.offset):
        if p.offset < previous or p.size <= 0 or p.end > flash_size:
            raise OtaError('Partition table overlaps or exceeds flash')
        if p.offset % (ALIGN if p.type == 0 else SECTOR) or p.size % SECTOR:
            raise OtaError('Partition table is not correctly aligned')
        if not p.name or len(p.name.encode()) > 16 or p.name in seen_names:
            raise OtaError('Invalid or duplicate partition name')
        seen_names.add(p.name)
        if p.slot is not None:
            if p.slot in seen_slots:
                raise OtaError('Duplicate OTA slot')
            seen_slots.add(p.slot)
        previous = p.end
    # IDF uses the number of OTA apps when reducing the boot sequence modulo N.
    if not seen_slots or seen_slots != set(range(max(seen_slots) + 1)):
        raise OtaError('OTA slots must be contiguous from OTA0; provision a compatible layout first')
    ota_data = [p for p in parts if p.type == 1 and p.subtype == 0]
    if len(ota_data) != 1 or ota_data[0].size != 2 * SECTOR:
        raise OtaError('Expected one 8 KiB otadata partition')


def parse_table(data, flash_size):
    parts = []
    digest_seen = False
    for index in range(0, 0xc00, 32):
        entry = data[index:index + 32]
        if len(entry) != 32:
            raise OtaError('Truncated partition table')
        if entry == b'\xff' * 32:
            break
        if entry[:2] == b'\xeb\xeb':
            if digest_seen or entry[2:16] != b'\xff' * 14 or entry[16:] != hashlib.md5(data[:index]).digest():
                raise OtaError('Partition table MD5 mismatch')
            digest_seen = True
            continue
        if digest_seen:
            raise OtaError('Partition entry after MD5 record')
        magic, kind, sub, offset, size, name, flags = struct.unpack('<HBBII16sI', entry)
        if magic != 0x50aa:
            raise OtaError('No valid ESP32 partition table at 0x8000')
        try:
            label = name.split(b'\0', 1)[0].decode('utf-8')
        except UnicodeDecodeError as exc:
            raise OtaError('Invalid partition label encoding') from exc
        parts.append(Partition(kind, sub, offset, size, label, flags))
    else:
        raise OtaError('Unterminated partition table')
    validate_table(parts, flash_size)
    return parts


def encode_table(parts, flash_size):
    validate_table(parts, flash_size)
    data = b''.join(struct.pack('<HBBII16sI', 0x50aa, p.type, p.subtype,
                                p.offset, p.size, p.name.encode(), p.flags) for p in parts)
    data += b'\xeb\xeb' + b'\xff' * 14 + hashlib.md5(data).digest()
    return data.ljust(SECTOR, b'\xff')


def ota_partition(parts, slot):
    return next((p for p in parts if p.slot == slot), None)


def inspect_apps(device, parts):
    result = {}
    for p in parts:
        if p.slot is None:
            continue
        header = device.read(p.offset, 256)
        empty = header == b'\xff' * 256
        project = ''
        if header[:1] == b'\xe9' and header[32:36] == struct.pack('<I', 0xabcd5432):
            project = header[80:112].split(b'\0', 1)[0].decode('utf-8', errors='replace')
        result[p.slot] = {'empty': empty, 'name': p.name, 'project': project}
    return result


@dataclass
class Plan:
    before: list
    after: list
    slot: int
    moves: list  # (old partition, new partition), in descending physical order
    launcher: bool = False  # Only the dedicated launcher publish path may write OTA0.
    removed: list = field(default_factory=list)
    renumbered: list = field(default_factory=list)  # (old partition, new partition)

    @property
    def target(self):
        return ota_partition(self.after, self.slot)


def plan_slot(parts, slot, name, size, flash_size, empty=False, launcher=False,
              allow_ota_overflow=False):
    validate_table(parts, flash_size)
    if launcher:
        if slot != 0:
            raise OtaError('Launcher publishing is hardcoded to OTA0')
    elif not MIN_SLOT <= slot <= 15:
        raise OtaError('App publishing is restricted to OTA1–OTA15; OTA0 is the launcher')
    name = slot_name(name)
    if any(p.name == name and p.slot != slot for p in parts):
        raise OtaError(f'Partition name {name!r} already belongs to another partition')
    target = ota_partition(parts, slot)
    needed = required_space(size)
    if target and target.flags:
        raise OtaError('Flagged/encrypted app partitions cannot be resized or overwritten')
    if not target and slot != max(p.slot for p in parts if p.slot is not None) + 1:
        raise OtaError('New slots must extend the contiguous OTA0..N sequence')
    # An erased slot can be split down to the padded ROM size; installed apps
    # retain their allocation unless growing. This frees the oversized default
    # empty OTA1 for later apps without shrinking an installed image.
    target_size = needed if not target or empty else max(target.size, needed)
    starts = [target.offset] if target else sorted({align(p.end) for p in parts})
    candidates = []
    for start in starts:
        if start < ALIGN:
            continue
        updated = replace(target, name=name, size=target_size) if target else Partition(0, 0x10+slot, start, target_size, name)
        after = [updated if p == target else p for p in parts]
        if not target:
            after.append(updated)
        cursor = updated.end
        moves = []
        removed = []
        feasible = True
        for p in sorted((p for p in parts if p != target), key=lambda p: p.offset):
            if p.end <= start:
                continue
            if p.offset < start:  # Can't insert into the middle of a partition.
                feasible = False
                break
            if p.offset >= cursor:
                break
            if p.slot is None or p.slot == 0 or p.flags:
                feasible = False
                break
            if allow_ota_overflow:
                # Reclaim the entire overlapping OTA entry, including when only
                # the allocation's headroom overlaps. Surviving images stay put.
                after.remove(p)
                removed.append(p)
                continue
            shifted = replace(p, offset=align(cursor))
            after[after.index(p)] = shifted
            moves.append((p, shifted))
            cursor = shifted.end
        if not feasible or cursor > flash_size:
            continue
        renumbered = []
        planned_slot = slot
        if removed:
            for number, p in enumerate(sorted((p for p in after if p.slot is not None),
                                              key=lambda p: p.slot)):
                if p.slot == slot:
                    planned_slot = number
                if p.slot != number:
                    numbered = replace(p, subtype=0x10 + number)
                    after[after.index(p)] = numbered
                    renumbered.append((p, numbered))
        after.sort(key=lambda p: p.offset)
        try:
            validate_table(after, flash_size)
        except OtaError:
            continue
        candidates.append(Plan(list(parts), after, planned_slot,
                               sorted(moves, key=lambda pair: pair[0].offset, reverse=True),
                               launcher, removed, renumbered))
    if candidates:
        # Prefer an existing free gap over relocating apps just to insert a slot
        # at a lower address. If movement is required, copy as little as possible.
        return min(candidates, key=lambda p: (sum(old.size for old in p.removed),
                                             sum(old.size for old, _ in p.moves), p.target.offset))
    raise NoSpace(f"There isn't enough space for OTA{slot}: need {needed:,} bytes including 10% headroom and 64 KiB alignment. Non-OTA partitions will not be moved.")


def choose_plan(parts, apps, name, size, flash_size, input_fn=input, output=print,
                allow_ota_overflow=False, prefer_free=False):
    label = slot_name(name)
    matches = [p.slot for p in parts if p.slot not in (None, 0) and
               (p.name == label or (not prefer_free and apps[p.slot]['project'] == name[:32]))]
    if len(matches) > 1:
        raise OtaError('Multiple apps match this folder; choose a slot explicitly with --slot')
    if matches:
        slot = matches[0]
        output(f'Matched {name}: OTA{slot}')
        return plan_slot(parts, slot, name, size, flash_size, apps[slot]['empty'],
                         allow_ota_overflow=allow_ota_overflow)
    if prefer_free:
        # Only the managed partition label identifies a previous starter deploy.
        # Several unrelated PlatformIO images can share an embedded project name.
        candidates = sorted(slot for slot, app in apps.items() if slot and app['empty'])
        next_slot = max(apps) + 1
        if next_slot <= 15:
            candidates.append(next_slot)
        for slot in candidates:
            if slot in apps and ota_partition(parts, slot).flags:
                continue
            try:
                plan = plan_slot(parts, slot, name, size, flash_size, empty=slot in apps)
            except NoSpace:
                continue
            output(f'Using available game slot OTA{slot} for {name}.')
            return plan
        occupied = ', '.join(f'OTA{slot} ({app["name"]})' for slot, app in sorted(apps.items())
                             if slot and not app['empty'])
        raise NoSpace(f'No free game slot fits. Installed games: {occupied or "none"}. '
                      'To replace a game, confirm its name and rerun with --slot NUMBER.')
    output(f'No matching app named {name!r}. Choose an OTA slot:')
    choices = [p for p in parts if p.slot not in (None, 0)]
    allowed = {p.slot for p in choices}
    for p in sorted(choices, key=lambda p: p.slot):
        detail = apps[p.slot]['project']
        status = ' [empty]' if apps[p.slot]['empty'] else ''
        output(f'{p.slot}: {p.name}' + (f' ({detail})' if detail and detail != p.name else '') + status)
    next_slot = max(apps) + 1
    new_plan = None
    new_slot_error = None
    if next_slot <= 15:
        try:
            new_plan = plan_slot(parts, next_slot, name, size, flash_size,
                                 allow_ota_overflow=allow_ota_overflow)
            allowed.add(next_slot)
            output(f'{next_slot}: [new unused slot]')
        except NoSpace as exc:
            new_slot_error = f'Cannot create OTA{next_slot}: {exc}'
            output(new_slot_error)
    else:
        output('Cannot create another OTA slot: OTA1–OTA15 are already defined.')
    if not allowed:
        raise NoSpace("There isn't enough space to create an app slot")
    output('Selecting an occupied slot overwrites its current app. OTA0 is reserved.')
    while True:
        try:
            answer = input_fn('OTA number (blank to cancel): ').strip()
        except EOFError as exc:
            raise OtaError('No interactive selection available; rerun with --slot NUMBER') from exc
        if not answer:
            raise OtaError('Publish cancelled; flash unchanged')
        if answer.isdigit() and int(answer) in allowed:
            slot = int(answer)
            if new_plan and slot == next_slot:
                return new_plan
            return plan_slot(parts, slot, name, size, flash_size, apps[slot]['empty'],
                             allow_ota_overflow=allow_ota_overflow)
        if new_slot_error and answer.isdigit() and int(answer) == next_slot:
            output(new_slot_error)
        else:
            output('Enter one of the listed OTA numbers; OTA0 cannot be overwritten.')


def checked_write(device, offset, data):
    if offset % SECTOR or len(data) % SECTOR:
        raise OtaError('Internal error: write must cover whole 4 KiB sectors')
    device.write(offset, data)
    if device.digest(offset, len(data)) != hashlib.md5(data).hexdigest():
        raise OtaError(f'Flash verification failed at 0x{offset:x}')


def boot_selection(slot):
    """Replace both otadata sectors with one valid selection for a contiguous layout."""
    if not 0 <= slot <= 15:
        raise OtaError('Boot selection must be OTA0–OTA15')
    # IDF selects (sequence - 1) % OTA count. Clear the other record so an
    # older, higher sequence cannot override this selection. State 2 is VALID.
    seq = struct.pack('<I', slot + 1)
    record = seq + b'\xff'*20 + struct.pack('<II', 2, zlib.crc32(seq, 0xffffffff) & 0xffffffff)
    return record.ljust(SECTOR, b'\xff') + b'\xff'*SECTOR


def apply_plan(device, plan, rom, progress=print):
    """One session: select launcher, move, table, verify app, select published app."""
    if plan.launcher != (plan.slot == 0):
        raise OtaError('Only the launcher publishing path may write OTA0')
    table_before = device.read(TABLE_OFFSET, SECTOR)
    if parse_table(table_before, device.size) != plan.before:
        raise OtaError('Partition table changed after planning; refusing to write')
    ota_data = next(p for p in plan.before if p.type == 1 and p.subtype == 0)
    if ota_data.flags:
        raise OtaError('Encrypted otadata is unsupported')
    if rom is not None and len(rom) > plan.target.size:
        raise OtaError('ROM does not fit the selected slot')
    try:
        # Sequence 1 always selects OTA0, including when the OTA count changes.
        checked_write(device, ota_data.offset, boot_selection(0))
        for index, (old, new) in enumerate(plan.moves, 1):
            original_hash = device.digest(old.offset, old.size)
            done = 0
            # Highest OTA first, then its highest block first: overlapping upward
            # moves never erase a source block that has not yet been copied.
            end = old.size
            while end:
                start = max(0, end-BLOCK)
                data = device.read(old.offset+start, end-start)
                checked_write(device, new.offset+start, data)
                done += len(data)
                progress(f'OTA {index}/{len(plan.moves)} (slot {old.slot}): {done*100//old.size}% rewritten to 0x{new.offset:x}')
                end = start
            if device.digest(new.offset, old.size) != original_hash:
                raise OtaError(f'OTA{old.slot} relocation verification failed')
        new_table = encode_table(plan.after, device.size)
        checked_write(device, TABLE_OFFSET, new_table)
        if rom is not None:
            push_rom(device, plan.target, rom, progress, launcher=plan.launcher)
            if plan.slot != 0:
                # Commit the boot target only after the table and full ROM pass
                # readback verification. Manage-only operations stay on OTA0.
                checked_write(device, ota_data.offset, boot_selection(plan.slot))
    except BaseException:
        progress('Flash operation interrupted; leaving the device in the bootloader.')
        raise


def push_rom(device, target, rom, progress=print, launcher=False):
    allowed = target.slot == 0 if launcher else target.slot in range(MIN_SLOT, 16)
    if not allowed or target.flags or len(rom) > target.size:
        raise OtaError('ROM must fit an unencrypted OTA0 launcher slot' if launcher else
                       'ROM must fit an unencrypted OTA1–OTA15 partition')
    padded = rom.ljust(align(len(rom), SECTOR), b'\xff')
    percent = -1
    def written(done):
        nonlocal percent
        current = done * 100 // len(padded)
        if current != percent:
            percent = current
            progress(f'Push OTA{target.slot}: {current}%')
    # One flash session for the image; transport packets still have individual
    # acknowledgements, but no intermediate flash digest/restart is needed.
    written(0)
    device.write(target.offset, padded, progress=written)
    progress(f'Verifying complete OTA{target.slot} image...')
    if device.digest(target.offset, len(rom)) != hashlib.md5(rom).hexdigest():
        raise OtaError('Final ROM verification failed')
    progress(f'Published {target.name} to OTA{target.slot} at 0x{target.offset:x}')


def load_esptool():
    # Keep the publisher's v4 transport separate from SDK-managed v5 tools.
    candidates = [SHARED_ESPTOOL]
    for directory in candidates:
        manifest = directory/'package.json'
        if manifest.exists() and json.loads(manifest.read_text()).get('version', '').startswith('2.40900.'):
            site.addsitedir(str(directory/'_contrib'))
            sys.path.insert(0, str(directory))
            module = importlib.import_module('esptool')
            if not module.__version__.startswith('4.9.'):
                raise OtaError('Publisher requires the installed esptool 4.9.x')
            return module
    raise OtaError('Shared esptool 4.9.x not found; run the game publisher to install its tools')


def validate_rom(data):
    esptool = load_esptool()
    if data[:1] != b'\xe9' or data[32:36] != struct.pack('<I', 0xabcd5432):
        raise OtaError('Expected an ESP32-S3 application ROM, not a merged flash/bootloader image')
    image = esptool.bin_image.LoadFirmwareImage('esp32s3', io.BytesIO(data))
    if image.chip_id != 9 or image.checksum != image.calculate_checksum():
        raise OtaError('Wrong chip type or invalid ROM checksum')
    if image.append_digest and image.stored_digest != image.calc_digest:
        raise OtaError('ROM SHA256 digest mismatch')
    return image


def select_port(requested):
    if requested:
        if any(s in requested.lower() for s in ('bluetooth', 'debug-console', '://')):
            raise OtaError('Use a local USB serial port')
        return requested
    from serial.tools.list_ports import comports
    ports = [p.device for p in comports() if p.vid is not None]
    if not ports:
        raise OtaError('No USB serial board detected. Connect or reconnect the board with a '
                       'USB data cable, then try again.')
    if len(ports) > 1:
        raise OtaError('Multiple USB serial ports detected: ' + ', '.join(ports)
                       + '. Disconnect the other devices or set PORT to the board\'s port.')
    return ports[0]


class Device:
    def __init__(self, port, baud):
        esptool = load_esptool()
        self.esp = None
        self.dirty = False
        esp = esptool.cmds.detect_chip(select_port(port), baud=115200)
        self.esp = esp
        try:
            if esp.CHIP_NAME != 'ESP32-S3':
                raise OtaError('This publisher supports the z1 ESP32-S3 only')
            if esp.secure_download_mode or esp.get_secure_boot_enabled() or esp.get_flash_encryption_enabled():
                raise OtaError('Secure boot / encrypted flash relocation is unsupported')
            self.identity = bytes(esp.read_mac()).hex(':')
            self.esp = esp.run_stub()
            self.esp.flash_spi_attach(0)
            size = esptool.cmds.detect_flash_size(self.esp)
            if size is None:
                raise OtaError('Cannot determine physical flash capacity')
            self.size = esptool.util.flash_size_bytes(size)
            self.esp.flash_set_parameters(self.size)
            self.esp.FLASH_WRITE_SIZE = FLASH_PACKET
            if baud != 115200:
                self.esp.change_baud(baud)
            print(f'Connected {self.identity}: {self.size:,} bytes flash, '
                  f'{baud:,} baud, {FLASH_PACKET // 1024} KiB packets')
        except BaseException:
            self.close(False)
            raise

    def read(self, offset, size):
        return self.esp.read_flash(offset, size)

    def digest(self, offset, size):
        return self.esp.flash_md5sum(offset, size).lower()

    def write(self, offset, data, progress=None):
        self.dirty = True
        # Packet size is independent of erase-sector size. Send short final
        # packets unchanged: padding table/otadata writes to 16 KiB would touch
        # neighbouring partitions. The stub accepts the exact payload length.
        self.esp.flash_begin(len(data), offset, logging=False)
        for seq, pos in enumerate(range(0, len(data), self.esp.FLASH_WRITE_SIZE)):
            self.esp.flash_block(data[pos:pos+self.esp.FLASH_WRITE_SIZE], seq)
            if progress:
                progress(min(pos+self.esp.FLASH_WRITE_SIZE, len(data)))
        self.esp.flash_finish(reboot=False)

    def check_revision(self, image):
        full = image.max_rev_full not in (0, 65535) or (image.max_rev_full == 65535 and not (image.min_rev_full == 0 and image.min_rev != 0))
        if full:
            revision = self.esp.get_chip_revision()
            valid = image.min_rev_full <= revision <= image.max_rev_full
        else:
            valid = self.esp.get_major_chip_version() >= image.min_rev
        if not valid:
            raise OtaError('ROM does not support this ESP32-S3 chip revision')

    def close(self, reboot):
        if self.esp:
            try:
                if reboot:
                    self.esp.hard_reset()
            finally:
                self.esp._port.close()
                self.esp = None


def sdk_packages_dir(options):
    """Share packages by SDK requirements, never by app or build environment."""
    platform = options.get('platform', '').strip()
    if not platform:
        raise OtaError('Selected build environment has no platform')
    overrides = options.get('platform_packages', [])
    if isinstance(overrides, str):
        overrides = overrides.splitlines()
    requirements = json.dumps([platform, [s.strip() for s in overrides if s.strip()]])
    key = hashlib.sha256(requirements.encode()).hexdigest()[:16]
    return SHARED_CORE / 'sdk-packages' / key


def build_app(app, pio, environment, metadata):
    app = Path(app).resolve()
    if not app.is_dir():
        raise OtaError(f'App folder does not exist: {app}')
    project = app if (app/'platformio.ini').exists() else app/'esp32'
    if not (project/'platformio.ini').exists():
        raise OtaError('Expected platformio.ini in the app folder or its esp32 subfolder')
    # All projects emit into their own .pio/build, including nested esp32 projects.
    build_dir = project / '.pio' / 'build'
    build_env = dict(os.environ, PLATFORMIO_BUILD_DIR=str(build_dir),
                     PLATFORMIO_CORE_DIR=str(SHARED_CORE),
                     PLATFORMIO_PACKAGES_DIR=str(SHARED_CORE / 'packages'),
                     PLATFORMIO_PLATFORMS_DIR=str(SHARED_CORE / 'platforms'),
                     PLATFORMIO_CACHE_DIR=str(SHARED_CORE / '.cache'))
    args = [pio, 'project', 'config', '--project-dir', str(project), '--json-output']
    config = json.loads(subprocess.check_output(args, text=True, env=build_env))
    sections = {name: dict(values) for name, values in config}
    if not environment:
        defaults = sections.get('platformio', {}).get('default_envs', [])
        if isinstance(defaults, str):
            defaults = [s.strip() for s in defaults.split(',') if s.strip()]
        envs = defaults or [s[4:] for s in sections if s.startswith('env:')]
        if len(envs) != 1:
            raise OtaError('Multiple build environments; set PIO_ENV')
        environment = envs[0]
    options = sections.get(f'env:{environment}', {})
    # pioarduino removes version-suffixed Arduino packages during configuration.
    # A single package directory therefore cannot safely hold both SDK families.
    packages = sdk_packages_dir(options)
    build_env['PLATFORMIO_PACKAGES_DIR'] = str(packages)
    print(f'Shared SDK packages: {packages} ({options["platform"]})', flush=True)
    subprocess.run([pio, 'run', '--project-dir', str(project), '--environment', environment],
                   check=True, env=build_env)
    details = json.loads(subprocess.check_output([pio, 'project', 'metadata', '--project-dir', str(project),
        '--environment', environment, '--json-output'], text=True, env=build_env))[environment]
    reported = Path(details['prog_path'])
    if not reported.is_absolute():
        reported = project / reported
    reported = reported.with_suffix('.bin').resolve()
    rom = (build_dir / environment / 'firmware.bin').resolve()
    if reported != rom:
        raise OtaError(f'Nonstandard application ROM path: {reported}; expected {rom}')
    if not rom.is_file():
        raise OtaError(f'Build did not emit the expected application ROM: {rom}')
    data = rom.read_bytes()
    validate_rom(data)
    record = {'app': str(app), 'name': app.name, 'label': slot_name(app.name),
              'project': str(project), 'environment': environment, 'rom': str(rom),
              'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    Path(metadata).write_text(json.dumps(record, indent=2))
    print(f'Build complete. ROM: {rom}', flush=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    build = commands.add_parser('build')
    build.add_argument('--app', default='.')
    build.add_argument('--pio', required=True)
    build.add_argument('--environment', default='')
    build.add_argument('--metadata', required=True)
    for name in ('publish', 'publish-launcher', 'manage', 'push', 'inspect', 'boot-launcher'):
        command = commands.add_parser(name)
        command.add_argument('--port', default=os.environ.get('PORT'))
        command.add_argument('--baud', type=int, default=int(os.environ.get('PUBLISH_BAUD', DEFAULT_BAUD)))
        if name in ('publish', 'manage', 'push'):
            command.add_argument('--slot', type=int, required=name != 'publish')
            command.add_argument('--name', required=name != 'push')
        if name in ('publish', 'publish-launcher', 'manage', 'push', 'boot-launcher'):
            command.add_argument('--dry-run', action='store_true', help='Connect and plan; do not write flash')
        if name in ('publish', 'publish-launcher'):
            command.add_argument('--allow-ota-overflow', action='store_true',
                                 help='Remove overlapping OTA partitions instead of relocating their images')
        if name == 'publish':
            command.add_argument('--prefer-free', action='store_true')
        if name == 'manage':
            command.add_argument('--size', type=int, required=True)
        if name in ('publish', 'publish-launcher', 'push'):
            command.add_argument('--rom', required=True)
    args = parser.parse_args()
    if args.command == 'build':
        build_app(args.app, args.pio, args.environment, args.metadata)
        return
    rom = Path(args.rom).read_bytes() if hasattr(args, 'rom') else None
    image = validate_rom(rom) if rom is not None else None
    device = Device(args.port, args.baud)
    success = False
    try:
        if image:
            device.check_revision(image)
        parts = parse_table(device.read(TABLE_OFFSET, SECTOR), device.size)
        if args.command == 'boot-launcher':
            target = ota_partition(parts, 0)
            ota_data = next(p for p in parts if p.type == 1 and p.subtype == 0)
            if target.flags or ota_data.flags:
                raise OtaError('Encrypted launcher / otadata is unsupported')
            print(f'Boot target: OTA0 (launcher), offset=0x{target.offset:x}')
            if args.dry_run:
                print('Would reboot to OTA0 after verification.')
                print('Dry run: no flash writes')
            else:
                checked_write(device, ota_data.offset, boot_selection(0))
                print('Verified. Rebooting to OTA0 (launcher).')
            success = True
            return
        apps = inspect_apps(device, parts)
        if args.command == 'inspect':
            # Present OTA identities consistently with the selection prompt.
            # Non-OTA regions follow the games in physical address order.
            for p in sorted(parts, key=lambda p: (p.slot is None,
                                                 p.slot if p.slot is not None else p.offset)):
                print(f'{"OTA"+str(p.slot) if p.slot is not None else "data/app"}: {p.name} offset=0x{p.offset:x} size=0x{p.size:x}'
                      + (' empty' if p.slot is not None and apps[p.slot]['empty'] else ''))
            success = True
            return
        if args.command == 'publish-launcher':
            plan = plan_slot(parts, 0, 'launcher', len(rom), device.size, launcher=True,
                             allow_ota_overflow=args.allow_ota_overflow)
        elif args.command == 'push':
            target = ota_partition(parts, args.slot)
            if not target or args.slot == 0 or target.flags or len(rom) > target.size:
                raise OtaError('ROM must fit an existing, unencrypted OTA1–OTA15 slot; run manage-ota first')
            # Push never resizes a partition. A name can be supplied to label it.
            updated = replace(target, name=slot_name(args.name)) if args.name else target
            after = [updated if p == target else p for p in parts]
            validate_table(after, device.size)
            plan = Plan(parts, after, args.slot, [])
        else:
            size = len(rom) if rom is not None else args.size
            allow_overflow = getattr(args, 'allow_ota_overflow', False)
            if args.slot is None:
                plan = choose_plan(parts, apps, args.name, size, device.size,
                                   allow_ota_overflow=allow_overflow, prefer_free=args.prefer_free)
            else:
                plan = plan_slot(parts, args.slot, args.name, size, device.size,
                                 apps.get(args.slot, {}).get('empty', False),
                                 allow_ota_overflow=allow_overflow)
        print(f'Plan: {plan.target.name} -> OTA{plan.slot}, offset=0x{plan.target.offset:x}, allocation={plan.target.size:,} bytes')
        # Display by slot; apply_plan retains descending-address copy order
        # so overlapping relocations cannot overwrite unread source bytes.
        for old, new in sorted(plan.moves, key=lambda pair: pair[0].slot):
            print(f'  Move OTA{old.slot} {old.name}: 0x{old.offset:x} -> 0x{new.offset:x} ({old.size:,} bytes)')
        for old in sorted(plan.removed, key=lambda p: p.slot):
            print(f'  Remove OTA{old.slot} {old.name}: overlaps the new allocation; app must be republished')
        for old, new in sorted(plan.renumbered, key=lambda pair: pair[0].slot):
            print(f'  Renumber {old.name}: OTA{old.slot} -> OTA{new.slot}; image stays at 0x{new.offset:x}')
        if args.dry_run:
            boot_slot = plan.slot if rom is not None else 0
            print(f'Would reboot to OTA{boot_slot} after verification.')
            print('Dry run: no flash writes')
        else:
            apply_plan(device, plan, rom)
            boot_slot = plan.slot if rom is not None else 0
            boot_name = plan.target.name if rom is not None else 'launcher'
            print(f'Verified. Rebooting to OTA{boot_slot} ({boot_name}).')
        success = True
    finally:
        # Never intentionally boot a partially relocated table/image after error.
        device.close(success or not device.dirty)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Includes esptool/pyserial errors without requiring hardware packages
        # when importing the pure planner in tests.
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print('Cancelled', file=sys.stderr)
        sys.exit(130)
