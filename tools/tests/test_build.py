"""Build-path regression checks without a compiler or connected board."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('ota_build', Path(__file__).resolve().parents[1] / 'ota.py')
ota = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ota
spec.loader.exec_module(ota)


class BuildTests(unittest.TestCase):
    def build(self, nested=False, environment='esp32-s3-n16r8', reported=None,
              emit=True, select_environment=False):
        with tempfile.TemporaryDirectory(prefix='z1 build ') as temp:
            app = Path(temp).resolve() / 'game'
            project = app / 'esp32' if nested else app
            project.mkdir(parents=True)
            (project / 'platformio.ini').touch()
            build_dir = project / '.pio/build'
            rom = build_dir / environment / 'firmware.bin'
            metadata = app / 'metadata.json'
            output = io.StringIO()
            environments = {
                'esp32-s3-n16r8': {'platform': 'espressif32 @ 6.12.0'},
                'resource-probe': {'platform': 'espressif32 @ 6.11.0'},
            }
            options = environments[environment]
            packages = ota.sdk_packages_dir(options)

            def check_environment(kwargs, configured=True):
                self.assertEqual(kwargs['env']['PLATFORMIO_BUILD_DIR'], str(build_dir))
                self.assertEqual(kwargs['env']['PLATFORMIO_CORE_DIR'], str(ota.SHARED_CORE))
                self.assertEqual(kwargs['env']['PLATFORMIO_PACKAGES_DIR'],
                                 str(packages if configured else ota.SHARED_CORE / 'packages'))
                for key, child in [('PLATFORMS', 'platforms'), ('CACHE', '.cache')]:
                    self.assertEqual(kwargs['env']['PLATFORMIO_' + key + '_DIR'], str(ota.SHARED_CORE / child))

            def query(args, **kwargs):
                check_environment(kwargs, configured=args[2] != 'config')
                self.assertEqual(args[args.index('--project-dir') + 1], str(project))
                if args[2] == 'config':
                    return json.dumps([['platformio', {'default_envs': ['esp32-s3-n16r8']}],
                                       *[[f'env:{name}', values] for name, values in environments.items()]])
                self.assertEqual(args[args.index('--environment') + 1], environment)
                return json.dumps({environment: {'prog_path': reported or str(rom.with_suffix('.elf'))}})

            def compile_rom(args, **kwargs):
                check_environment(kwargs)
                self.assertEqual(args[args.index('--environment') + 1], environment)
                if emit:
                    rom.parent.mkdir(parents=True)
                    rom.write_bytes(b'test application')

            with patch.dict(os.environ, PLATFORMIO_BUILD_DIR='/wrong/build',
                            PLATFORMIO_CORE_DIR='/wrong/core', PLATFORMIO_PACKAGES_DIR='/wrong/packages'), \
                 patch.object(ota.subprocess, 'check_output', side_effect=query), \
                 patch.object(ota.subprocess, 'run', side_effect=compile_rom), \
                 patch.object(ota, 'validate_rom') as validate, redirect_stdout(output):
                record = ota.build_app(app, 'pio', environment if select_environment else '', metadata)
                self.assertEqual(os.environ['PLATFORMIO_BUILD_DIR'], '/wrong/build')
                validate.assert_called_once_with(b'test application')
                self.assertEqual(record['rom'], str(rom))
                self.assertEqual(record['name'], 'game')
                self.assertEqual(json.loads(metadata.read_text()), record)
                self.assertIn(str(rom), output.getvalue())
                self.assertIn(f'Shared SDK packages: {packages}', output.getvalue())

    def test_sdk_packages_are_shared_by_requirements_not_app_settings(self):
        sdk = {'platform': 'espressif32 @ 6.12.0'}
        self.assertEqual(ota.sdk_packages_dir(sdk),
                         ota.sdk_packages_dir(dict(sdk, board='other', build_flags=['-DOTHER'])))
        self.assertNotEqual(ota.sdk_packages_dir(sdk), ota.sdk_packages_dir({
            'platform': 'https://github.com/pioarduino/platform-espressif32/releases/download/55.03.312-1/platform-espressif32.zip'}))
        overridden = dict(sdk, platform_packages=['vendor/framework @ 1.2.3'])
        self.assertNotEqual(ota.sdk_packages_dir(sdk), ota.sdk_packages_dir(overridden))
        self.assertEqual(ota.sdk_packages_dir(overridden),
                         ota.sdk_packages_dir(dict(sdk, platform_packages='\nvendor/framework @ 1.2.3\n')))

    def test_missing_platform_fails_before_build(self):
        with self.assertRaisesRegex(ota.OtaError, 'no platform'):
            ota.sdk_packages_dir({})

    def test_root_and_nested_projects_override_inherited_build_directory(self):
        for nested in (False, True):
            with self.subTest(nested=nested):
                self.build(nested=nested)

    def test_selected_environment_has_its_own_output(self):
        self.build(environment='resource-probe', select_environment=True)

    def test_relative_metadata_is_resolved_against_project(self):
        self.build(nested=True, reported='.pio/build/esp32-s3-n16r8/firmware.elf')

    def test_nonstandard_metadata_cannot_select_another_rom(self):
        for reported in ('/elsewhere/firmware.elf', '.pio/build/esp32-s3-n16r8/renamed.elf'):
            with self.subTest(reported=reported), self.assertRaisesRegex(ota.OtaError, 'Nonstandard'):
                self.build(reported=reported)

    def test_missing_rom_fails(self):
        with self.assertRaisesRegex(ota.OtaError, 'did not emit'):
            self.build(emit=False)


if __name__ == '__main__':
    unittest.main()
