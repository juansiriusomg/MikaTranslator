"""Exercise Windows setup in an isolated tree with no network, model or dependency loading."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
PS = shutil.which('powershell.exe')


@unittest.skipUnless(PS, 'Windows PowerShell required')
class InstallationTests(unittest.TestCase):
    def setUp(self):
        data = ROOT / '.data'
        data.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=data)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.scripts = self.root / 'scripts'
        self.scripts.mkdir()
        for script in ('install.ps1', 'file_integrity.ps1', 'diagnostic.ps1'):
            shutil.copy(SCRIPTS / script, self.scripts / script)

    def execute(self, name, *args, expected=0):
        result = subprocess.run([PS, '-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'RemoteSigned',
                                 '-File', str(self.scripts / name), *args], timeout=30, cwd=self.root,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='ascii', errors='replace',
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, expected, result.stdout)
        return result.stdout

    def plan(self, *args):
        return json.loads(self.execute('install.ps1', '-PlanOnly', *args))

    def test_default_dry_run_pins_both_qwens_and_their_proper_projector(self):
        plan = self.plan()
        self.assertTrue(plan['Editorial'])
        self.assertEqual(plan['Models'], ['translation', 'japanese', 'reviewer', 'lightprojector',
                                          'director', 'projector'])
        self.assertEqual(plan['ModelBytes'], 8_518_059_808)
        self.assertEqual(plan['Inpaint'], ['--comic-text-detector', '--lama'])
        self.assertEqual(list(self.root.iterdir()), [self.scripts])
        (self.scripts / 'probe.ps1').write_text(
            ". (Join-Path $PSScriptRoot 'file_integrity.ps1')\n"
            "$a = Get-StudioModelAssets\n"
            "@($a.Keys | ForEach-Object { Get-StudioModelUrl $a[$_] }) | ConvertTo-Json\n", encoding='ascii')
        urls = json.loads(self.execute('probe.ps1'))
        for url in urls:
            self.assertRegex(url, r'^https://huggingface\.co/[^/]+/[^/]+/resolve/[0-9a-f]{40}/[^/]+\.gguf$')
        self.assertEqual(urls[-1], urls[-2].rsplit('/', 1)[0] + '/mmproj-F16.gguf')
        self.assertIn('Qwen3.5-4B', urls[-1])
        self.assertEqual(urls[3], urls[2].rsplit('/', 1)[0] + '/mmproj-F16.gguf')
        self.assertIn('Qwen3.5-2B', urls[3])

    def test_minimal_and_individual_options(self):
        self.assertEqual(self.plan('-Minimal')['Components'], ['translation'])
        result = self.plan('-InstallJapaneseTranslator', '-InstallReviewer', '-InstallComicTextDetector', '-InstallLama')
        self.assertEqual(result['Components'], ['translation', 'japanese', 'reviewer', 'ctd', 'lama'])
        self.assertFalse(result['Editorial'])
        self.assertEqual(self.plan('-InstallVisualDirector')['Models'], ['translation', 'director', 'projector'])
        self.execute('install.ps1', '-PlanOnly', '-InstallEditorial', '-Minimal', expected=1)

    def test_repair_recovers_missing_resources_without_implicitly_upgrading_legacy_installations(self):
        models = self.root / 'models'
        models.mkdir()
        (models / 'Hy-MT3-1.8B-Q4_K_M.gguf').touch()
        self.assertEqual(self.plan('-Repair')['Components'], ['translation'])
        light = models / 'Qwen3.5-2B-mmproj-F16.gguf'
        light.touch()
        self.assertEqual(self.plan('-Repair')['Models'], ['translation', 'reviewer', 'lightprojector'])
        light.unlink()
        (models / 'Qwen3.5-4B-Q4_K_M.gguf').touch()
        (self.root / '.runtime').mkdir()
        profile = self.root / '.runtime' / 'installation-components.txt'
        profile.write_text('translation\njapanese\nreviewer\nctd\nlama\n', encoding='ascii')
        self.assertTrue(self.plan('-Repair')['Editorial'])
        self.assertEqual(self.plan('-Repair', '-Minimal')['Components'], ['translation'])
        profile.write_text('translation\n../other\n', encoding='ascii')
        self.execute('install.ps1', '-PlanOnly', '-Repair', expected=1)
        self.assertTrue(self.plan('-Repair', '-InstallEditorial')['Editorial'])

    def test_diagnostic_rejects_absent_truncated_or_corrupt_weights(self):
        model = self.root / 'models' / 'Hy-MT3-1.8B-Q4_K_M.gguf'
        model.parent.mkdir()
        manifest = self.scripts / 'file_integrity.ps1'
        # Substitute only the fixture's declared size and hash. Never download or touch real assets.
        tiny = manifest.read_text(encoding='utf-8-sig').replace('Bytes = 1348432160', 'Bytes = 3')
        tiny = re.sub(r"Hash = '[0-9a-f]{64}'",
                      "Hash = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'", tiny, count=1)
        manifest.write_text(tiny, encoding='utf-8-sig')
        base = ('diagnostic.ps1', '-ModelsOnly', '-VerifyModel')
        self.execute(*base, '-Minimal', expected=1)
        model.write_bytes(b'ab')
        self.execute(*base, '-Minimal', expected=1)
        model.write_bytes(b'abd')
        self.execute(*base, '-Minimal', expected=1)
        model.write_bytes(b'abc')
        self.execute(*base, '-Minimal')
        missing = self.execute(*base, '-InstallEditorial', expected=1)
        self.assertIn('Proyector visual Qwen3.5 2B: pendiente', missing)
        self.assertIn('Proyector visual Qwen3.5 4B: pendiente', missing)


class AssetManifestTests(unittest.TestCase):
    def test_diagnostic_follows_ocr_and_inpaint_hashes(self):
        diagnostic = (SCRIPTS / 'diagnostic.ps1').read_text(encoding='utf-8-sig')
        sources = '\n'.join((SCRIPTS / path).read_text(encoding='utf-8')
                            for path in ('install_ocr.py', 'install_inpaint.py'))
        hashes = re.findall(r"'([0-9a-f]{64})'", diagnostic)
        self.assertEqual(len(hashes), 7)
        for digest in hashes:
            self.assertIn(digest, sources)
