"""Exercise the actual shell restore workflow on ordinary temporary folders only."""
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "restore.sh"


class RestoreSafety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "tools"
        self.src = self.root / "source EFI"
        self.target = self.root / "mounted fixture"
        self.bin.mkdir()
        (self.target / "EFI").mkdir(parents=True)
        for folder in ("BOOT", "OC"):
            (self.src / folder).mkdir(parents=True)
            (self.target / "EFI" / folder).mkdir()
        for folder, name in (("OC", "OpenCore.efi"), ("BOOT", "BOOTx64.efi")):
            (self.src / folder / name).write_bytes(b"synthetic; not executable")
            (self.target / "EFI" / folder / "old file").write_bytes(b"original")
        (self.src / "OC/config.plist").write_bytes(plistlib.dumps({"fixture": True}))
        self.vendor = self.target / "EFI/APPLE/preserve"
        self.vendor.parent.mkdir()
        self.vendor.write_bytes(b"vendor")
        # No fallback to host disk management, NVRAM, sync, or power commands.
        for util in "dirname sed awk du diff date mkdir rmdir rm mktemp mv cp".split():
            (self.bin / util).symlink_to(shutil.which(util))
        self.mock("diskutil", '''printf '%s\\n' "$*" >>"$LOG"
case "$1" in
list) printf '1: EFI EFI 209 MB fixture1\\n' ;;
info) if [ "$2" = fixture1 ]; then
        printf 'Device Identifier: fixture1\\nContent (IOContent): EFI\\nPart of Whole: fixture\\nMounted: %s\\nMount Point: %s\\n' "${ALREADY:-No}" "$TARGET"
      else printf 'Media Name: Fake disk\\nDisk Size: 1 GB\\n'; fi ;;
mount|unmount) : ;;
*) exit 42 ;;
esac''')
        self.mock("ditto", '''if [ "${MODE:-}" = copy_fail ]; then exit 1; fi
cp -R "$1" "$2" || exit 1
if [ "${MODE:-}" = corrupt ] && [ -f "$2/OpenCore.efi" ]; then printf altered >"$2/OpenCore.efi"; fi''')
        self.mock("df", "printf 'Filesystem Blocks Used Available Capacity Mount\\nfixture 100000 10 99990 1%% fixture\\n'")
        self.mock("sync", '[ "${MODE:-}" != sync_fail ]')
        (self.bin / "plutil").write_text(
            "#!" + sys.executable + "\nimport plistlib,sys\n"
            "try:\n with open(sys.argv[-1],'rb') as f: plistlib.load(f)\n"
            "except Exception: sys.exit(1)\n"
        )
        (self.bin / "plutil").chmod(0o755)
        self.log = self.root / "log"
        self.log.touch()

    def mock(self, name, body):
        path = self.bin / name
        if path.is_symlink():
            path.unlink()
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def invoke(self, mode="", confirmation="RESTORE-fixture1", **env):
        return subprocess.run(
            ["/bin/sh", str(SCRIPT)], cwd=self.root, timeout=10,
            input=f"{self.src}\n1\n{confirmation}\nn\nn\nn\n", text=True,
            env={"PATH": str(self.bin), "TARGET": str(self.target), "LOG": str(self.log),
                 "MODE": mode, **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )

    def preserved(self):
        for part in ("BOOT", "OC"):
            self.assertEqual((self.target / "EFI" / part / "old file").read_bytes(), b"original")
        self.assertEqual(self.vendor.read_bytes(), b"vendor")
        self.assertFalse(list((self.target / "EFI").glob("*_OLD_*")))

    def test_cancel_does_not_mount(self):
        self.assertEqual(self.invoke(confirmation="no").returncode, 0)
        self.assertNotIn("mount fixture", self.log.read_text())
        self.preserved()

    def test_invalid_plist_does_not_mount(self):
        (self.src / "OC/config.plist").write_bytes(b"not a plist")
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertNotIn("mount fixture", self.log.read_text())
        self.preserved()

    def test_missing_loader_does_not_mount(self):
        (self.src / "BOOT/BOOTx64.efi").unlink()
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertNotIn("mount fixture", self.log.read_text())
        self.preserved()

    def test_copy_error_cleans_only_own_stage(self):
        self.assertNotEqual(self.invoke("copy_fail").returncode, 0)
        self.preserved()
        self.assertFalse(list((self.target / "EFI").glob(".restore_stage_*")))

    def test_corrupt_copy_never_published(self):
        self.assertNotEqual(self.invoke("corrupt").returncode, 0)
        self.preserved()

    def test_failed_flush_rolls_back(self):
        self.assertNotEqual(self.invoke("sync_fail").returncode, 0)
        self.preserved()

    def test_failed_stage_creation_does_not_remove_existing_folder(self):
        self.mock("mkdir", r'''case "$1" in
*/.restore_stage_*) "$REAL_MKDIR" "$1" || exit 1
printf owned-by-someone-else >"$1/marker"; exit 1 ;;
*) exec "$REAL_MKDIR" "$@" ;;
esac''')
        self.mock("mktemp", '''d="${2%/*}/.restore_stage_existing"; "$REAL_MKDIR" "$d"
printf owned-by-someone-else >"$d/marker"; printf '%s\\n' "$d"; exit 1''')
        self.assertNotEqual(self.invoke(REAL_MKDIR=shutil.which("mkdir")).returncode, 0)
        markers = list((self.target / "EFI").glob(".restore_stage_*/marker"))
        self.assertEqual([p.read_text() for p in markers], ["owned-by-someone-else"])
        self.preserved()

    def test_non_directory_at_expected_target_is_preserved(self):
        old = self.target / "EFI/BOOT"
        (old / "old file").unlink()
        old.rmdir()
        old.write_bytes(b"unrelated")
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertEqual(old.read_bytes(), b"unrelated")
        self.assertEqual(self.vendor.read_bytes(), b"vendor")

    def test_preexisting_mount_and_unrelated_files_survive(self):
        result = self.invoke(ALREADY="Yes")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertFalse(any(s.split()[0] in ("mount", "unmount") for s in self.log.read_text().splitlines()))
        self.assertEqual(self.vendor.read_bytes(), b"vendor")
        for part in ("OC", "BOOT"):
            (backup,) = (self.target / "EFI").glob(part + "_OLD_*")
            self.assertEqual((backup / "old file").read_bytes(), b"original")

    def test_signal_after_each_successful_rename_restores_originals(self):
        self.mock("mv", r'''"$REAL_MV" "$@" || exit 1
case "$1|$2" in
 */.restore_stage_*/BOOT\|*) step=new_boot ;;
 */.restore_stage_*/OC\|*) step=new_oc ;;
 *\|*/BOOT_OLD_*) step=old_boot ;;
 *\|*/OC_OLD_*) step=old_oc ;;
 *) step=rollback ;;
esac
if [ "$step" = "$AT" ]; then kill -TERM "$PPID"; fi''')
        for step in ("new_boot", "new_oc", "old_boot", "old_oc"):
            with self.subTest(step=step):
                self.assertEqual(self.invoke(AT=step, REAL_MV=shutil.which("mv")).returncode, 143)
                self.preserved()


if __name__ == "__main__":
    unittest.main()
