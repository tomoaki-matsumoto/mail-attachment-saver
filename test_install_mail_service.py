from pathlib import Path
import plistlib
import tempfile
import unittest

from install_mail_service import WORKFLOW, LEGACY_COMMAND, install, read_plist


class ServiceRegistrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.library = Path(temp.name)
        self.source = Path(__file__).resolve().with_name(WORKFLOW)
        self.target = self.library / "Services" / WORKFLOW
        self.document = self.target / "Contents/document.wflow"
        install(self.source, self.library)

    def write_command(self, command):
        workflow = read_plist(self.document)
        workflow["actions"][0]["action"]["ActionParameters"]["COMMAND_STRING"] = command
        self.document.write_bytes(plistlib.dumps(workflow))

    def test_current_install_is_idempotent(self):
        before = self.document.stat()
        install(self.source, self.library)
        self.assertEqual(before.st_ino, self.document.stat().st_ino)
        self.assertEqual(before.st_mtime_ns, self.document.stat().st_mtime_ns)

    def test_old_launcher_is_upgraded(self):
        self.write_command(LEGACY_COMMAND)
        install(self.source, self.library)
        self.assertEqual(read_plist(self.document), read_plist(self.source / "Contents/document.wflow"))

    def test_custom_launcher_is_preserved(self):
        self.write_command("echo customized")
        before = self.document.read_bytes()
        with self.assertRaisesRegex(ValueError, "退避"):
            install(self.source, self.library)
        self.assertEqual(self.document.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
