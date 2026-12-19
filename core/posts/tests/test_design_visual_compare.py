import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from PIL import Image


class VisualComparatorTests(SimpleTestCase):
    def test_identical_images_pass_and_changed_or_resized_images_fail(self):
        script = Path(settings.BASE_DIR) / "tools/design-system/compare.py"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a, b = root / "a.png", root / "b.png"
            Image.new("RGB", (20, 20), "white").save(a)
            Image.new("RGB", (20, 20), "white").save(b)
            result = subprocess.run([sys.executable, str(script), str(a), str(b)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            Image.new("RGB", (20, 20), "black").save(b)
            result = subprocess.run([sys.executable, str(script), str(a), str(b)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(Path(str(b) + ".diff.png").exists())
            Image.new("RGB", (21, 20), "white").save(b)
            result = subprocess.run([sys.executable, str(script), str(a), str(b)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
