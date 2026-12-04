import hashlib
import binascii
import importlib.util
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import Mock, call, patch
from contextlib import redirect_stdout, redirect_stderr
import io

spec = importlib.util.spec_from_file_location('ota', Path(__file__).resolve().parents[1]/'ota.py')
ota = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ota
spec.loader.exec_module(ota)
K = ota.ALIGN

class Flash:
    identity = 'test-device'
    def __init__(self, size, parts):
        self.size=size
        self.bytes=bytearray(b'\xff'*size)
        self.writes=[]
        self.dirty=False
        self.fail_at=None
        self.corrupt_at=None
        self.read_fail=False
        for p in parts:
            if p.slot is not None:
                self.bytes[p.offset:p.end]=bytes([0x20+p.slot])*p.size
        self.bytes[ota.TABLE_OFFSET:ota.TABLE_OFFSET+ota.SECTOR]=ota.encode_table(parts,size)
    def read(self, offset, size):
        if self.read_fail: raise OSError('lost connection reading flash')
        assert 0<=offset<=offset+size<=self.size
        return bytes(self.bytes[offset:offset+size])
    def digest(self, offset, size): return hashlib.md5(self.read(offset,size)).hexdigest()
    def write(self, offset, data, progress=None):
        assert offset % ota.SECTOR == 0 and len(data) % ota.SECTOR == 0
        assert 0<=offset<offset+len(data)<=self.size
        self.writes.append((offset,len(data)))
        self.dirty=True
        self.bytes[offset:offset+len(data)]=data
        if len(self.writes)==self.corrupt_at: self.bytes[offset]^=1
        if len(self.writes)==self.fail_at: raise OSError('power loss after write')
        if progress: progress(len(data))


def layout(count=3, fixed_data=False):
    parts=[ota.Partition(1,2,0x9000,0x5000,'nvs'),ota.Partition(1,0,0xe000,0x2000,'otadata')]
    for slot in range(count+1):
        parts.append(ota.Partition(0,0x10+slot,K+slot*2*K,2*K,'launcher' if slot==0 else f'game{slot}'))
    if fixed_data: parts.append(ota.Partition(1,0x82,(1+(count+1)*2)*K,K,'storage'))
    return parts

class PublisherTests(unittest.TestCase):
    def test_image_is_one_write_with_one_final_digest(self):
        parts=layout(); device=Flash(16*K,parts)
        target=ota.ota_partition(parts,1)
        rom=b'R'*(K+123)
        progress=[]
        with patch.object(device,'digest',wraps=device.digest) as digest:
            ota.push_rom(device,target,rom,progress.append)
        self.assertEqual(device.writes,[(target.offset,K+ota.SECTOR)])
        digest.assert_called_once_with(target.offset,len(rom))
        self.assertEqual(device.read(target.offset,len(rom)),rom)
        self.assertEqual(device.read(target.offset+len(rom),ota.SECTOR-123),b'\xff'*(ota.SECTOR-123))
        self.assertIn('Push OTA1: 100%',progress)
        self.assertIn('Verifying complete OTA1 image...',progress)

    def test_corrupt_image_does_not_select_app_or_reset(self):
        parts=layout(); device=Flash(16*K,parts); resets=[]
        device.corrupt_at=3  # Launcher selection, table, continuous image write.
        device.check_revision=lambda _:None
        device.close=resets.append
        with patch.object(sys,'argv',['ota.py','publish','--rom','game.bin','--name','game1']), \
             patch.object(Path,'read_bytes',return_value=b'R'*(K+123)), \
             patch.object(ota,'validate_rom',return_value=object()), \
             patch.object(ota,'Device',return_value=device), redirect_stdout(io.StringIO()), \
             self.assertRaisesRegex(ota.OtaError,'Final ROM verification failed'):
            ota.main()
        self.assertEqual(len(device.writes),3)
        self.assert_boot_slot(device,parts,0)
        self.assertEqual(resets,[False])

    def test_transport_streams_past_64k_without_restarting(self):
        device=ota.Device.__new__(ota.Device)
        device.esp=Mock(FLASH_WRITE_SIZE=ota.FLASH_PACKET)
        data=bytes(range(256))*(K//256+16)
        progress=[]
        device.write(3*K,data,progress=progress.append)
        device.esp.flash_begin.assert_called_once_with(len(data),3*K,logging=False)
        self.assertEqual(device.esp.flash_block.call_args_list,[
            call(data[pos:pos+ota.FLASH_PACKET],seq)
            for seq,pos in enumerate(range(0,len(data),ota.FLASH_PACKET))])
        device.esp.flash_finish.assert_called_once_with(reboot=False)
        device.esp.flash_md5sum.assert_not_called()
        self.assertEqual(progress,[16384,32768,49152,65536,len(data)])
        self.assertTrue(device.dirty)

    def test_transport_does_not_pad_small_metadata_writes_to_packet_size(self):
        for offset, size in ((ota.TABLE_OFFSET,ota.SECTOR),(0xe000,2*ota.SECTOR)):
            with self.subTest(offset=offset):
                device=ota.Device.__new__(ota.Device)
                device.esp=Mock(FLASH_WRITE_SIZE=ota.FLASH_PACKET)
                data=b'M'*size
                device.write(offset,data)
                device.esp.flash_begin.assert_called_once_with(size,offset,logging=False)
                device.esp.flash_block.assert_called_once_with(data,0)
                device.esp.flash_finish.assert_called_once_with(reboot=False)

    def test_transport_initializes_16k_packets_and_requested_baud(self):
        esptool=Mock()
        rom=esptool.cmds.detect_chip.return_value
        rom.CHIP_NAME='ESP32-S3'
        rom.secure_download_mode=False
        rom.get_secure_boot_enabled.return_value=False
        rom.get_flash_encryption_enabled.return_value=False
        rom.read_mac.return_value=b'\x01\x02\x03\x04\x05\x06'
        esptool.util.flash_size_bytes.return_value=16*1024*1024
        for baud in (ota.DEFAULT_BAUD,921600,115200):
            with self.subTest(baud=baud), patch.object(ota,'load_esptool',return_value=esptool), \
                 patch.object(ota,'select_port',return_value='usb-test'), redirect_stdout(io.StringIO()):
                stub=rom.run_stub.return_value
                stub.reset_mock()
                device=ota.Device(None,baud)
                self.assertEqual(stub.FLASH_WRITE_SIZE,16384)
                if baud==115200:
                    stub.change_baud.assert_not_called()
                else:
                    stub.change_baud.assert_called_once_with(baud)
                stub.flash_begin.assert_not_called()
                device.close(False)
        esptool.cmds.detect_chip.assert_called_with('usb-test',baud=115200)

    def test_cli_baud_default_and_overrides(self):
        import os
        for environment, arguments, expected in (
                ({},[],115200),({'PUBLISH_BAUD':'2000000'},[],2000000),
                ({'PUBLISH_BAUD':'2000000'},['--baud','921600'],921600)):
            device=Flash(16*K,layout())
            device.close=Mock()
            with self.subTest(expected=expected), patch.dict(os.environ,environment,clear=True), \
                 patch.object(sys,'argv',['ota.py','inspect']+arguments), \
                 patch.object(ota,'Device',return_value=device) as connect, redirect_stdout(io.StringIO()):
                ota.main()
                connect.assert_called_once_with(None,expected)

    def assert_boot_slot(self, device, parts, slot):
        data=next(p for p in parts if p.type==1 and p.subtype==0)
        record=device.read(data.offset,2*ota.SECTOR)
        seq=struct.unpack_from('<I',record)[0]
        state,crc=struct.unpack_from('<II',record,24)
        self.assertEqual(state,2)  # ESP_OTA_IMG_VALID
        self.assertEqual(crc,binascii.crc32(record[:4],0xffffffff)&0xffffffff)
        self.assertEqual((seq-1)%sum(p.slot is not None for p in parts),slot)
        self.assertEqual(record[32:],b'\xff'*(2*ota.SECTOR-32))

    def test_display_order_uses_slots_when_addresses_differ(self):
        parts=[ota.replace(p,subtype=0x13 if p.slot==1 else 0x11)
               if p.slot in (1,3) else p for p in layout()]
        device=Flash(16*K,parts)
        device.close=Mock()
        output=io.StringIO()
        with patch.object(sys,'argv',['ota.py','inspect']), \
             patch.object(ota,'Device',return_value=device), redirect_stdout(output):
            ota.main()
        self.assertEqual([line.split(':')[0] for line in output.getvalue().splitlines()],
                         ['OTA0','OTA1','OTA2','OTA3','data/app','data/app'])
        choices=[]
        ota.choose_plan(parts,ota.inspect_apps(device,parts),'new-game',100,device.size,
                        input_fn=lambda _:'4',output=choices.append)
        self.assertEqual([line for line in choices if line[:1].isdigit()],
                         ['1: game3','2: game2','3: game1','4: [new unused slot]'])
        self.assertEqual(device.writes,[])

    def test_move_summary_is_slot_sorted_without_reordering_copies(self):
        parts=layout()
        device=Flash(16*K,parts)
        device.close=Mock()
        output=io.StringIO()
        with patch.object(sys,'argv',['ota.py','manage','--slot','1','--name','game1',
                                     '--size',str(2*K),'--dry-run']), \
             patch.object(ota,'Device',return_value=device), redirect_stdout(output):
            ota.main()
        self.assertEqual([line.split()[1] for line in output.getvalue().splitlines()
                          if line.startswith('  Move ')],['OTA2','OTA3'])
        plan=ota.plan_slot(parts,1,'game1',2*K,device.size)
        self.assertEqual([old.slot for old,new in plan.moves],[3,2])
        self.assertEqual(device.writes,[])

    def test_published_boot_selection_for_all_slots_and_new_slot(self):
        for slot in range(1,16):
            with self.subTest(slot=slot):
                parts=layout(15); device=Flash(40*K,parts)
                # Stale high sequence records must not override the new target.
                device.bytes[0xe000:0x10000]=b'\x7f'*(2*ota.SECTOR)
                plan=ota.plan_slot(parts,slot,f'game{slot}',100,device.size)
                ota.apply_plan(device,plan,b'R'*100,lambda _:None)
                self.assert_boot_slot(device,plan.after,slot)
                self.assertEqual(device.writes[-1],(0xe000,2*ota.SECTOR))
                self.assertEqual(device.writes[-2][0],plan.target.offset)
        parts=layout(1); device=Flash(12*K,parts)
        plan=ota.plan_slot(parts,2,'new-game',100,device.size)
        ota.apply_plan(device,plan,b'R'*100,lambda _:None)
        self.assert_boot_slot(device,plan.after,2)

    def test_boot_launcher_changes_only_boot_selection(self):
        for dry in (False, True):
            with self.subTest(dry=dry):
                parts=layout(); device=Flash(16*K,parts)
                data=next(p for p in parts if p.type==1 and p.subtype==0)
                device.bytes[data.offset:data.end]=ota.boot_selection(2)
                original=bytes(device.bytes)
                device.close=Mock()
                args=['ota.py','boot-launcher'] + (['--dry-run'] if dry else [])
                with patch.object(sys,'argv',args), \
                     patch.object(ota,'Device',return_value=device), redirect_stdout(io.StringIO()):
                    ota.main()
                device.close.assert_called_once_with(True)
                if dry:
                    self.assertEqual(bytes(device.bytes),original)
                    self.assertEqual(device.writes,[])
                else:
                    self.assert_boot_slot(device,parts,0)
                    self.assertEqual(device.writes,[(data.offset,data.size)])
                    self.assertEqual(device.bytes[:data.offset],original[:data.offset])
                    self.assertEqual(device.bytes[data.end:],original[data.end:])

    def test_boot_launcher_failure_does_not_reset(self):
        for failure_kind in ('fail_at','corrupt_at'):
            with self.subTest(failure_kind=failure_kind):
                device=Flash(16*K,layout())
                setattr(device,failure_kind,1)
                device.close=Mock()
                with patch.object(sys,'argv',['ota.py','boot-launcher']), \
                     patch.object(ota,'Device',return_value=device), redirect_stdout(io.StringIO()), \
                     self.assertRaises((OSError,ota.OtaError)):
                    ota.main()
                device.close.assert_called_once_with(False)

    def test_boot_launcher_rejects_flagged_partitions(self):
        for index in (1,2):  # otadata, launcher
            with self.subTest(index=index):
                parts=layout()
                parts[index]=ota.replace(parts[index],flags=1)
                device=Flash(16*K,parts)
                device.close=Mock()
                with patch.object(sys,'argv',['ota.py','boot-launcher']), \
                     patch.object(ota,'Device',return_value=device), redirect_stdout(io.StringIO()), \
                     self.assertRaisesRegex(ota.OtaError,'Encrypted'):
                    ota.main()
                self.assertEqual(device.writes,[])

    def test_manage_only_keeps_launcher_selected(self):
        parts=layout(); device=Flash(16*K,parts)
        plan=ota.plan_slot(parts,1,'larger',2*K,device.size)
        ota.apply_plan(device,plan,None,lambda _:None)
        self.assert_boot_slot(device,plan.after,0)
        self.assertEqual(device.writes[-1][0],ota.TABLE_OFFSET)

    def test_commands_boot_published_slot_and_dry_run_preserves_flash(self):
        for command in ('publish','push'):
            for dry in (False,True):
                with self.subTest(command=command,dry=dry):
                    parts=layout(); device=Flash(16*K,parts)
                    original=bytes(device.bytes); resets=[]
                    device.check_revision=lambda _:None
                    device.close=resets.append
                    args=['ota.py',command,'--rom','game.bin','--name','game2','--slot','2']
                    if dry: args.append('--dry-run')
                    output=io.StringIO()
                    with patch.object(sys,'argv',args), \
                         patch.object(Path,'read_bytes',return_value=b'R'*100), \
                         patch.object(ota,'validate_rom',return_value=object()), \
                         patch.object(ota,'Device',return_value=device), redirect_stdout(output):
                        ota.main()
                    self.assertEqual(resets,[True])
                    if dry:
                        self.assertEqual(bytes(device.bytes),original)
                        self.assertEqual(device.writes,[])
                        self.assertIn('Would reboot to OTA2',output.getvalue())
                    else:
                        self.assert_boot_slot(device,parts,2)
                        self.assertIn('Rebooting to OTA2 (game2)',output.getvalue())

    def test_final_boot_selection_failure_does_not_reset(self):
        for failure_kind in ('fail_at','corrupt_at'):
            with self.subTest(failure_kind=failure_kind):
                parts=layout(); device=Flash(16*K,parts); resets=[]
                # Temporary launcher selection, table, ROM, final boot selection.
                setattr(device,failure_kind,4)
                device.check_revision=lambda _:None
                device.close=resets.append
                with patch.object(sys,'argv',['ota.py','publish','--rom','game.bin','--name','game2']), \
                     patch.object(Path,'read_bytes',return_value=b'R'*100), \
                     patch.object(ota,'validate_rom',return_value=object()), \
                     patch.object(ota,'Device',return_value=device), redirect_stdout(io.StringIO()), \
                     self.assertRaises((OSError,ota.OtaError)):
                    ota.main()
                self.assertEqual(len(device.writes),4)
                self.assertEqual(resets,[False])

    def test_launcher_growth_moves_later_apps_and_preserves_contents(self):
        parts=layout(); device=Flash(16*K,parts)
        original=bytes(device.bytes); rom=b'L'*(2*K)
        plan=ota.plan_slot(parts,0,'launcher',len(rom),device.size,launcher=True)
        self.assertEqual(plan.target.offset,K)
        self.assertEqual(plan.target.size,3*K)
        self.assertEqual([old.slot for old,new in plan.moves],[3,2,1])
        ota.apply_plan(device,plan,rom,lambda _:None)
        for old,new in plan.moves:
            self.assertEqual(device.read(new.offset,new.size),original[old.offset:old.end])
        self.assertEqual(device.read(plan.target.offset,len(rom)),rom)
        self.assertEqual(device.read(0x9000,0x5000),original[0x9000:0xe000])
        self.assertEqual(ota.parse_table(device.read(0x8000,4096),device.size),plan.after)
        self.assertEqual(device.writes[-2][0],ota.TABLE_OFFSET)
        self.assertEqual(device.writes[-1],(plan.target.offset,len(rom)))
        self.assert_boot_slot(device,plan.after,0)

    def test_launcher_fixed_slot_and_space_checks(self):
        parts=layout(); device=Flash(16*K,parts)
        with self.assertRaises(ota.OtaError):
            ota.plan_slot(parts,1,'launcher',100,device.size,launcher=True)
        with self.assertRaises(ota.OtaError):
            ota.push_rom(device,parts[2],b'L'*100,lambda _:None)
        with self.assertRaises(ota.OtaError):
            ota.apply_plan(device,ota.Plan(parts,parts,0,[]),b'L'*100,lambda _:None)
        self.assertEqual(device.writes,[])
        with self.assertRaises(ota.NoSpace):
            ota.plan_slot(layout(fixed_data=True),0,'launcher',2*K,16*K,launcher=True)
        with self.assertRaises(ota.NoSpace):
            ota.plan_slot(parts,0,'launcher',12*K,16*K,launcher=True)

    def test_overflow_removes_only_overlapping_partitions_without_copying(self):
        for slot, size, removed in ((0,2*K,[1]), (0,4*K,[1,2]),
                                    (0,7*K,[1,2,3]), (1,2*K,[2])):
            with self.subTest(slot=slot,size=size):
                parts=layout(fixed_data=True); device=Flash(10*K,parts)
                original=bytes(device.bytes); rom=b'R'*size
                plan=ota.plan_slot(parts,slot,'launcher' if slot==0 else 'game1',size,
                                   device.size,launcher=slot==0,allow_ota_overflow=True)
                self.assertEqual([p.slot for p in plan.removed],removed)
                self.assertEqual(plan.moves,[])
                self.assertEqual(plan.target.offset,ota.ota_partition(parts,slot).offset)
                self.assertEqual(sorted(p.slot for p in plan.after if p.slot is not None),
                                 list(range(4-len(removed))))
                ota.apply_plan(device,plan,rom,lambda _:None)
                self.assertEqual(ota.parse_table(device.read(ota.TABLE_OFFSET,ota.SECTOR),device.size),plan.after)
                for p in plan.after:
                    if p != plan.target and p.name != 'otadata':
                        self.assertEqual(device.read(p.offset,p.size),original[p.offset:p.end])
                self.assertEqual([offset for offset,_ in device.writes],
                                 [0xe000,ota.TABLE_OFFSET,plan.target.offset]+([0xe000] if slot else []))
                self.assert_boot_slot(device,plan.after,plan.slot)

    def test_overflow_unchanged_when_rom_fits_and_rejects_protected_ranges(self):
        parts=layout()
        plan=ota.plan_slot(parts,0,'launcher',100,16*K,launcher=True,allow_ota_overflow=True)
        self.assertEqual(plan.after,parts)
        self.assertEqual(plan.removed,[])
        self.assertEqual(plan.renumbered,[])
        for blocked,size,capacity in ((layout(fixed_data=True),8*K,16*K),
                                      (parts,8*K,9*K),
                                      ([ota.replace(p,flags=1) if p.slot==1 else p for p in parts],2*K,16*K),
                                      ([ota.replace(p,subtype=0) if p.slot==3 else p for p in parts],6*K,16*K)):
            with self.subTest(size=size,capacity=capacity), self.assertRaises(ota.NoSpace):
                ota.plan_slot(blocked,0,'launcher',size,capacity,launcher=True,allow_ota_overflow=True)

    def test_overflow_renumbers_target_in_nonphysical_slot_order(self):
        parts=[ota.replace(p,subtype=0x13 if p.slot==1 else 0x11) if p.slot in (1,3) else p
               for p in layout()]
        device=Flash(16*K,parts)
        plan=ota.plan_slot(parts,3,'game1',4*K,device.size,allow_ota_overflow=True)
        self.assertEqual([p.slot for p in plan.removed],[2,1])
        self.assertEqual(plan.slot,1)
        self.assertEqual(plan.target.offset,3*K)
        ota.apply_plan(device,plan,b'R'*(4*K),lambda _:None)
        self.assert_boot_slot(device,plan.after,1)

    def test_overflow_commands_and_dry_run(self):
        for command, selection in (('publish-launcher',[]), ('publish',['--name','game1']),
                                    ('publish',['--name','game1','--slot','1'])):
            for dry in (False,True):
                with self.subTest(command=command,selection=selection,dry=dry):
                    parts=layout(); device=Flash(16*K,parts); original=bytes(device.bytes)
                    device.check_revision=lambda _:None
                    device.close=Mock()
                    args=['ota.py',command,'--rom','app.bin','--allow-ota-overflow']+selection
                    if dry: args.append('--dry-run')
                    output=io.StringIO()
                    with patch.object(sys,'argv',args), patch.object(Path,'read_bytes',return_value=b'R'*(2*K)), \
                         patch.object(ota,'validate_rom',return_value=object()), \
                         patch.object(ota,'Device',return_value=device), redirect_stdout(output):
                        ota.main()
                    self.assertIn('Remove OTA',output.getvalue())
                    self.assertIn('Renumber',output.getvalue())
                    self.assertNotIn('  Move OTA',output.getvalue())
                    if dry:
                        self.assertEqual(bytes(device.bytes),original)
                        self.assertEqual(device.writes,[])
                    else:
                        after=ota.parse_table(device.read(ota.TABLE_OFFSET,ota.SECTOR),device.size)
                        self.assertEqual(sum(p.slot is not None for p in after),3)
                        self.assert_boot_slot(device,after,0 if command=='publish-launcher' else 1)

    def test_overflow_stops_on_write_or_verification_failure(self):
        parts=layout()
        plan=ota.plan_slot(parts,0,'launcher',2*K,16*K,launcher=True,allow_ota_overflow=True)
        for kind in ('fail_at','corrupt_at'):
            for stage in range(1,4):
                with self.subTest(kind=kind,stage=stage):
                    device=Flash(16*K,parts); setattr(device,kind,stage)
                    with self.assertRaises((OSError,ota.OtaError)):
                        ota.apply_plan(device,plan,b'R'*(2*K),lambda _:None)
                    self.assertEqual(len(device.writes),stage)

    def test_overflow_interactive_selection_and_new_slot_prefer_free_space(self):
        parts=layout(); device=Flash(16*K,parts)
        apps=ota.inspect_apps(device,parts)
        plan=ota.choose_plan(parts,apps,'new-game',2*K,device.size,
                             input_fn=lambda _:'1',output=lambda _:None,allow_ota_overflow=True)
        self.assertEqual([p.slot for p in plan.removed],[2])
        plan=ota.choose_plan(parts,apps,'new-game',2*K,device.size,
                             input_fn=lambda _:'4',output=lambda _:None,allow_ota_overflow=True)
        self.assertEqual(plan.removed,[])
        self.assertEqual(plan.target.offset,9*K)
        self.assertEqual(plan.slot,4)

    def test_overflow_exact_end_and_launcher_barrier(self):
        parts=layout()
        # The padded allocation ends exactly at the following surviving OTA.
        plan=ota.plan_slot(parts,0,'launcher',3*K,16*K,launcher=True,allow_ota_overflow=True)
        self.assertEqual(plan.target.end,5*K)
        self.assertEqual([p.slot for p in plan.removed],[1])
        swapped=[ota.replace(p,offset=5*K if p.slot==0 else K) if p.slot in (0,2) else p
                 for p in parts]
        with self.assertRaises(ota.NoSpace):
            ota.plan_slot(swapped,1,'game1',2*K,16*K,allow_ota_overflow=True)

    def test_launcher_command_never_matches_or_prompts_for_app_slots(self):
        parts=layout(); device=Flash(16*K,parts)
        original=bytes(device.bytes)
        device.check_revision=lambda _:None
        device.close=lambda success:self.assertTrue(success)
        with patch.object(sys,'argv',['ota.py','publish-launcher','--rom','launcher.bin']), \
             patch.object(Path,'read_bytes',return_value=b'L'*100), \
             patch.object(ota,'validate_rom',return_value=object()), \
             patch.object(ota,'Device',return_value=device), \
             patch.object(ota,'choose_plan',side_effect=AssertionError('Launcher must not ask for an app slot')), \
             redirect_stdout(io.StringIO()):
            ota.main()
        self.assertEqual(device.read(K,100),b'L'*100)
        self.assertEqual(bytes(device.bytes[3*K:]),original[3*K:])
        for override in (['--slot','1'], ['--name','mario']):
            with patch.object(sys,'argv',['ota.py','publish-launcher','--rom','launcher.bin']+override), \
                 patch.object(ota,'Device') as connect, redirect_stderr(io.StringIO()), \
                 self.assertRaises(SystemExit):
                ota.main()
            connect.assert_not_called()

    def test_table_codec_and_rejection(self):
        parts=layout()
        self.assertEqual(ota.parse_table(ota.encode_table(parts,16*K),16*K),parts)
        bad=bytearray(ota.encode_table(parts,16*K)); bad[13]^=1
        with self.assertRaises(ota.OtaError): ota.parse_table(bytes(bad),16*K)
        with self.assertRaises(ota.OtaError): ota.parse_table(b'\xff'*4096,16*K)
        with self.assertRaises(ota.OtaError): ota.validate_table(parts+[parts[-1]],16*K)
        with self.assertRaises(ota.OtaError): ota.validate_table(parts[:-2]+[parts[-1]],16*K)

    def test_padding_and_names(self):
        self.assertEqual(ota.required_space(K),2*K)
        self.assertEqual(ota.required_space(100),K)
        self.assertEqual(ota.required_space(100000),2*K)
        self.assertEqual(ota.slot_name('Mini_Arcade'),'Mini_Arcade')
        self.assertLessEqual(len(ota.slot_name('a very long app folder')),15)
        self.assertNotEqual(ota.slot_name('a very long app folder'),ota.slot_name('a very long app folder2'))
        with self.assertRaises(ota.OtaError): ota.required_space(0)

    def test_growth_moves_highest_first_preserving_data(self):
        parts=layout()
        device=Flash(16*K,parts)
        original=bytes(device.bytes)
        rom=b'R'*(2*K)
        plan=ota.plan_slot(parts,1,'new-game',len(rom),device.size)
        self.assertEqual(plan.target.size,3*K)
        self.assertEqual([old.slot for old,new in plan.moves],[3,2])
        self.assertTrue(all(new.offset-old.offset==K for old,new in plan.moves))
        progress=[]
        ota.apply_plan(device,plan,rom,progress.append)
        for old,new in plan.moves:
            self.assertEqual(device.read(new.offset,new.size),original[old.offset:old.end])
        self.assertEqual(device.read(K,2*K),original[K:3*K]) # Launcher unchanged.
        self.assertEqual(device.read(0x9000,0x5000),original[0x9000:0xe000]) # NVS unchanged.
        self.assertEqual(device.read(plan.target.offset,len(rom)),rom)
        self.assertEqual(ota.parse_table(device.read(0x8000,4096),device.size),plan.after)
        self.assertTrue(any('OTA 1/2 (slot 3): 100%' in line for line in progress))
        table_index=next(i for i,(offset,_) in enumerate(device.writes) if offset==0x8000)
        self.assertTrue(all(offset>=plan.target.end for offset,_ in device.writes[1:table_index]))
        self.assertEqual(device.writes[table_index+1][0],plan.target.offset)
        self.assert_boot_slot(device,plan.after,1)
        moved3=[offset for offset,_ in device.writes[:table_index] if offset>=plan.moves[0][1].offset]
        self.assertEqual(moved3,sorted(moved3,reverse=True))

    def test_no_space_immovable_data_and_reserved_launcher(self):
        parts=layout(fixed_data=True)
        with self.assertRaisesRegex(ota.NoSpace,"isn't enough space"):
            ota.plan_slot(parts,1,'new-game',2*K,16*K)
        with self.assertRaises(ota.OtaError): ota.plan_slot(parts,0,'new-game',100,16*K)
        with self.assertRaises(ota.NoSpace): ota.plan_slot(layout(),1,'new-game',10*K,9*K)

    def test_erased_slot_shrinks_and_new_slot_uses_freed_space(self):
        parts=layout(1,fixed_data=True)
        plan=ota.plan_slot(parts,1,'reference',100,8*K,empty=True)
        self.assertEqual(plan.target.size,K)
        self.assertEqual(plan.moves,[])
        second=ota.plan_slot(plan.after,2,'nextgame',100,8*K)
        self.assertEqual(second.target.offset,4*K)
        self.assertEqual(second.moves,[])

    def test_new_slot_can_insert_by_shifting_defined_slots(self):
        parts=layout(2)
        parts=[ota.replace(p,offset=p.offset+K) if p.slot in (1,2) else p for p in parts]
        plan=ota.plan_slot(parts,3,'newgame',K,9*K)
        self.assertEqual(plan.target.slot,3)
        self.assertTrue(plan.moves)
        self.assertEqual([old.slot for old,new in plan.moves],[2,1])

    def test_starter_uses_named_empty_or_new_slot_and_boots_it(self):
        for name, empty, expected in [('game2', None, 2), ('new-game', 1, 1), ('new-game', None, 3)]:
            with self.subTest(name=name, empty=empty):
                parts = layout(2)
                device = Flash(12*K, parts)
                apps = ota.inspect_apps(device, parts)
                if empty:
                    apps[empty]['empty'] = True
                apps[2]['project'] = 'new-game'  # Unrelated image with a generic project name.
                plan = ota.choose_plan(parts, apps, name, 100, device.size, prefer_free=True)
                self.assertEqual(plan.slot, expected)
                ota.apply_plan(device, plan, b'G' * 100, lambda _: None)
                self.assert_boot_slot(device, plan.after, expected)

    def test_starter_never_replaces_a_different_game_when_full(self):
        parts = layout(2, fixed_data=True)
        device = Flash(8*K, parts)
        with self.assertRaisesRegex(ota.NoSpace, 'OTA1 .*game1.*OTA2 .*game2'):
            ota.choose_plan(parts, ota.inspect_apps(device, parts), 'new-game', 100,
                            device.size, prefer_free=True)
        self.assertEqual(device.writes, [])

    def test_matching_unused_creation_and_overwrite_prompt(self):
        parts=layout(2)
        device=Flash(12*K,parts)
        apps=ota.inspect_apps(device,parts)
        self.assertEqual(ota.choose_plan(parts,apps,'game2',100,12*K,input_fn=lambda _:self.fail('Matching name must not prompt'),output=lambda _:None).slot,2)
        apps[1]['empty']=True
        self.assertEqual(ota.choose_plan(parts,apps,'hello',100,12*K,input_fn=lambda _:'1',output=lambda _:None).slot,1)
        apps[1]['empty']=False
        self.assertEqual(ota.choose_plan(parts,apps,'hello',100,12*K,input_fn=lambda _:'3',output=lambda _:None).slot,3)
        parts=layout(2,fixed_data=True)
        answers=iter(['0','bogus','2']); lines=[]
        plan=ota.choose_plan(parts,apps,'hello',100,8*K,input_fn=lambda _:next(answers),output=lines.append)
        self.assertEqual(plan.slot,2)
        self.assertIn('1: game1',lines); self.assertIn('2: game2',lines)
        self.assertFalse(any(line.startswith('0:') for line in lines))
        with self.assertRaisesRegex(ota.OtaError,'cancelled'):
            ota.choose_plan(parts,apps,'hello',100,8*K,input_fn=lambda _:'',output=lambda _:None)

    def test_unavailable_new_slot_explains_space_failure_and_preserves_flash(self):
        parts=layout(2, fixed_data=True); device=Flash(8*K, parts)
        apps=ota.inspect_apps(device, parts)
        answers=iter(['3', '2']); lines=[]
        plan=ota.choose_plan(parts, apps, 'new-game', 100, device.size,
                             input_fn=lambda _: next(answers), output=lines.append)
        self.assertEqual(plan.slot, 2)
        reasons=[line for line in lines if line.startswith('Cannot create OTA3:')]
        self.assertEqual(len(reasons), 2)
        self.assertIn('including 10% headroom', reasons[0])
        self.assertNotIn('3: [new unused slot]', lines)
        self.assertEqual(device.writes, [])

    def test_no_match_always_prompts_even_with_unused_space(self):
        parts=layout(2); device=Flash(12*K,parts)
        apps=ota.inspect_apps(device,parts); apps[1]['empty']=True
        lines=[]; prompts=[]
        def select(prompt):
            prompts.append(prompt)
            return '2'
        plan=ota.choose_plan(parts,apps,'mario',100,12*K,input_fn=select,output=lines.append)
        self.assertEqual(plan.slot,2)
        self.assertEqual(len(prompts),1)
        self.assertIn('1: game1 [empty]',lines)
        self.assertIn('3: [new unused slot]',lines)
        def no_stdin(_):
            raise EOFError
        with self.assertRaisesRegex(ota.OtaError,'--slot'):
            ota.choose_plan(parts,apps,'mario',100,12*K,input_fn=no_stdin,output=lambda _:None)
        self.assertEqual(device.writes,[])

    def test_failure_stops_at_every_write_and_verification_error(self):
        parts=layout()
        rom=b'R'*2*K
        plan=ota.plan_slot(parts,1,'new-game',len(rom),16*K)
        # 1 otadata + 4 move blocks + 1 table + 1 ROM write + 1 selection = 8.
        for failure in range(1,9):
            with self.subTest(failure=failure):
                device=Flash(16*K,parts)
                device.fail_at=failure
                with self.assertRaises(OSError): ota.apply_plan(device,plan,rom,lambda _:None)
                self.assertEqual(len(device.writes),failure)
                if failure < 8:
                    self.assert_boot_slot(device,parts,0)
        device=Flash(16*K,parts); device.corrupt_at=2
        with self.assertRaisesRegex(ota.OtaError,'verification failed'):
            ota.apply_plan(device,plan,rom,lambda _:None)
        self.assertEqual(len(device.writes),2)

    def test_stale_table_and_read_failure_never_write(self):
        parts=layout(); device=Flash(16*K,parts)
        plan=ota.plan_slot(parts,1,'new-game',2*K,device.size)
        changed=list(parts); changed[-1]=ota.replace(changed[-1],name='other')
        device.bytes[0x8000:0x9000]=ota.encode_table(changed,device.size)
        with self.assertRaises(ota.OtaError):
            ota.apply_plan(device,plan,b'R'*2*K,lambda _:None)
        self.assertEqual(device.writes,[])
        device=Flash(16*K,parts); device.read_fail=True
        with self.assertRaises(OSError):
            ota.apply_plan(device,plan,b'R'*2*K,lambda _:None)
        self.assertEqual(device.writes,[])

    def test_full_slot_numbers_require_selection(self):
        parts=layout(15); device=Flash(40*K,parts)
        apps=ota.inspect_apps(device,parts); lines=[]
        plan=ota.choose_plan(parts,apps,'new',100,40*K,input_fn=lambda _:'15',output=lines.append)
        self.assertEqual(plan.slot,15)
        self.assertIn('15: game15',lines)

    def test_slot_metadata_name_readback(self):
        parts=layout(1); device=Flash(8*K,parts)
        app=ota.ota_partition(parts,1)
        device.bytes[app.offset]=0xe9
        device.bytes[app.offset+32:app.offset+36]=struct.pack('<I',0xabcd5432)
        device.bytes[app.offset+80:app.offset+112]=b'MyGame\0'.ljust(32,b'\0')
        info=ota.inspect_apps(device,parts)
        self.assertEqual(info[1]['project'],'MyGame')
        self.assertEqual(ota.choose_plan(parts,info,'MyGame',100,8*K,output=lambda _:None).slot,1)

    def test_publishing_never_creates_backup_files(self):
        for size in (100, 2*K):
            with self.subTest(size=size):
                parts=layout(); device=Flash(16*K,parts)
                plan=ota.plan_slot(parts,1,'game1',size,device.size)
                progress=[]
                # Neither an unchanged layout nor one requiring relocation uses disk.
                with patch.object(Path, 'open', side_effect=AssertionError('Unexpected disk I/O')), \
                     patch.object(Path, 'mkdir', side_effect=AssertionError('Unexpected directory')):
                    ota.apply_plan(device,plan,b'R'*size,progress.append)
                self.assertEqual(device.read(plan.target.offset,size),b'R'*size)
                self.assertFalse(any('backup' in line.lower() for line in progress))

    def test_non_64k_partition_tail_moves_without_overwriting_neighbor(self):
        parts=layout(2)
        parts[-1]=ota.replace(parts[-1],size=2*K+ota.SECTOR)
        device=Flash(12*K,parts); original=bytes(device.bytes)
        plan=ota.plan_slot(parts,1,'larger',2*K,device.size)
        ota.apply_plan(device,plan,b'R'*(2*K),lambda _:None)
        old,new=plan.moves[0]
        self.assertEqual(device.read(new.offset,new.size),original[old.offset:old.end])
        self.assertEqual(device.read(new.end,ota.SECTOR),original[new.end:new.end+ota.SECTOR])

if __name__=='__main__': unittest.main()
