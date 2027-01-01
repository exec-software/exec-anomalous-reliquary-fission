# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Keep operator setup independent of the guest, requests and build environment."""

from argparse import Namespace
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader("launcher", str(ROOT / "fission"))
host = importlib.util.module_from_spec(importlib.util.spec_from_loader("launcher", loader))
loader.exec_module(host)

from archives import ArchiveSelection, create_archive
from machine import Snapshot, create_machine, create_snapshot, open_machine, open_snapshot
from media import open_media
from provider import Refused
from startup import Choice, desktop_commands, display_command, image_label, parse_setup, review_machine
from test_media import change_payload, hybrid_disc


class PlannerTests(unittest.TestCase):
    def test_refused_frame_keeps_interactive_guest_alive_but_lost_monitor_is_fatal(self):
        for error in (host.CaptureError("No readable scanout"), host.MonitorError("lost monitor")):
            session = Mock()
            session.process.poll.return_value = None
            act = Mock(side_effect=[error, None, None])
            emit = Mock()
            with tempfile.TemporaryFile() as stream, patch.object(sys, "stdin", stream):
                stream.write(b"screen\nstatus\nshutdown\n")
                stream.seek(0)
                if isinstance(error, host.CaptureError):
                    host.interactive(session, act, emit)
                    emit.assert_called_once_with("refused", reason="No readable scanout")
                    self.assertEqual([entry.args for entry in act.call_args_list],
                                     [("screen",), ("status",), ("shutdown",)])
                else:
                    with self.assertRaisesRegex(host.MonitorError, "lost monitor"):
                        host.interactive(session, act, emit)
                    act.assert_called_once_with("screen")
                    emit.assert_not_called()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "nil.project.nildata").touch()
        self.bytecode = self.root / ".execute/djinn-void/build/fission.nil"
        self.bytecode.parent.mkdir(parents=True)
        self.bytecode.write_bytes(b"checked planner")
        self.sdk = self.root / "sdk"
        (self.sdk / "nilstd").mkdir(parents=True)
        (self.sdk / "nilstd/prelude.ny").touch()
        for tool in ("nilbuild", "nilcompiler", "nilinterpreter"):
            (self.sdk / tool).touch(mode=0o700)

    def build(self, advertised, output):
        replies = [subprocess.CompletedProcess([], 0, data) for data in (advertised, os.fsencode(output) + b"\n")]
        with patch.object(host, "ROOT", self.root), patch("subprocess.run", side_effect=replies) as run, \
             patch.object(host, "planner_command") as planner:
            host.build_planner(self.sdk, self.root)
        planner.assert_called_once_with([self.sdk / "nilinterpreter", "--no-ai", "--strict-bounds",
                                         self.root / "fission.nil", "--"])
        self.assertEqual((self.root / "fission.nil").read_bytes(), self.bytecode.read_bytes())
        return run.call_args.args[0]

    def test_request_loose_bytecode_only_when_supported(self):
        self.assertIn("--no-bundle", self.build(b"  --no-bundle   Emit loose NIL", self.bytecode))
        self.assertNotIn("--no-bundle", self.build(b"  --target vm", self.bytecode))

    def test_bundle_cannot_reuse_stale_bytecode(self):
        with self.assertRaisesRegex(Refused, "requested Fission bytecode"):
            self.build(b"--no-bundle", self.bytecode.with_suffix(""))
        self.assertFalse((self.root / "fission.nil").exists())


class SettingsTests(unittest.TestCase):
    def test_firmware_reply_must_explicitly_match_the_offer(self):
        prefix = b"start 512 2 tcg 0 0 create 16 remember"
        both = ("bios", "uefi")
        for mode in both:
            reply = prefix + b" " + mode.encode() + b"\n"
            for offered in (both, (mode,)):
                choice = parse_setup(reply, boot_modes=offered)
                self.assertEqual(choice.firmware, mode)
                self.assertTrue(choice.remember)
            with self.assertRaises(Refused):
                parse_setup(reply, boot_modes=("uefi" if mode == "bios" else "bios",))
        for suffix in (b"", b" auto", b" BIOS", b" uefi bios", b" uefi\nstart", b" uefi ", b" /tmp/fw"):
            with self.subTest(suffix=suffix), self.assertRaises(Refused):
                parse_setup(prefix + suffix + b"\n", boot_modes=both)
        self.assertIsNone(parse_setup(b"cancel\n", boot_modes=("uefi",)))
        with self.assertRaises(Refused):
            parse_setup(b"restore 256 1 tcg 0 0 snapshot 8 uefi\n")

    def test_setup_preserves_a_supported_choice_and_rechecks_installer_modes(self):
        disk = Namespace(size=512, kind="raw", persistent=True, boot_modes=("bios", "uefi"))
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        previous = None
        for installer, answer, expected in (
                (None, "uefi", ("bios", "both")),
                (None, "uefi", ("uefi", "both")),
                (("bios",), "bios", ("bios", "bios")),
                (("uefi",), "uefi", ("uefi", "uefi"))):
            reply = f"cdrom 256 1 tcg 0 0 saved 8 {answer}\n".encode()
            with self.subTest(installer=installer), patch("startup._display", return_value=reply) as display:
                previous = review_machine([], None, "Lab.fission", disk, plan, False, False, previous,
                                          cdrom="Setup.iso" if installer else None, boot_modes=installer)
                self.assertEqual(display.call_args.args[2][17:], expected)
                self.assertEqual(previous.firmware, answer)
        with patch("startup._display", return_value=b"start 256 1 tcg 0 0 saved 8 bios\n"), \
                self.assertRaisesRegex(Refused, "firmware"):
            review_machine([], None, "Lab.fission", disk, plan, False, False, previous,
                           cdrom="Setup.iso", boot_modes=("uefi",))

    def test_only_known_firmware_choices_reach_the_window(self):
        plan = dict(profile="iso", memory_mib=512, cpus=1, accelerator="tcg")
        for modes in ((), ("other",), ("bios", "bios"), ("uefi", "bios"), "uefi"):
            with self.subTest(modes=modes), patch("startup._display") as display, self.assertRaises(Refused):
                review_machine([], None, "image.iso", Namespace(size=512, boot_modes=modes), plan, False, False)
            display.assert_not_called()

    def test_qcow2_requires_a_new_iso_disk_and_an_explicit_firmware(self):
        valid = b"start 512 2 tcg 2 1 create 16 remember bios qcow2\n"
        for action in (b"start", b"choose"):
            reply = valid.replace(b"start", action)
            choice = parse_setup(reply, boot_modes=("bios",), iso_source=True)
            self.assertEqual(choice, Choice(action.decode(), "512", "2", "tcg", 2, True,
                                            "create", "16", True, "bios", "qcow2"))
        with self.assertRaises(Refused):
            parse_setup(valid, boot_modes=("bios",))
        for bad in (b"unknown", b"raw", b"qcow2 qcow2", b"qcow2 remember", b"-f qcow2", b"file.img"):
            with self.subTest(suffix=bad), self.assertRaises(Refused):
                parse_setup(valid.replace(b"qcow2", bad), boot_modes=("bios",), iso_source=True)
        for storage in (b"temporary", b"saved", b"snapshot", b"archive"):
            with self.subTest(storage=storage), self.assertRaises(Refused):
                parse_setup(valid.replace(b"create", storage).replace(b" remember", b""),
                            boot_modes=("bios",), iso_source=True)
        with self.assertRaises(Refused):
            parse_setup(valid.replace(b" bios", b""), iso_source=True)
        with self.assertRaises(Refused):
            parse_setup(valid.replace(b"start", b"cdrom"), boot_modes=("bios",), iso_source=True)

    def test_disk_copies_and_saved_machines_cannot_request_conversion(self):
        for kind, profile in (("raw", "anomalous"), ("qcow2", "lambda")):
            plan = dict(profile=profile, memory_mib=256, cpus=1, accelerator="tcg")
            for saved in (False, True):
                disk = Namespace(size=512, kind=kind, persistent=saved, boot_modes=("bios", "uefi"))
                with self.subTest(kind=kind, saved=saved), self.assertRaises(Refused), \
                        patch("startup._display", return_value=b"start 256 1 tcg 0 0 create 8 uefi qcow2\n"):
                    review_machine([], None, "Guest", disk, plan, False, False)

    def test_qcow2_machine_can_attach_and_eject_an_installer(self):
        disk = Namespace(size=512, kind="qcow2", persistent=True, boot_modes=("bios", "uefi"))
        plan = dict(profile="lambda", memory_mib=512, cpus=1, accelerator="tcg")
        with patch("startup._display", side_effect=[b"cdrom 512 1 tcg 1 0 saved 8 bios\n",
                                                   b"cdrom 512 1 tcg 1 0 saved 8 uefi\n"]) as display:
            attach = review_machine([], None, "Guest", disk, plan, False, False)
            eject = review_machine([], None, "Guest", disk, plan, False, False, attach,
                                   cdrom="Disc.iso", boot_modes=("uefi",))
        self.assertEqual([choice.action for choice in (attach, eject)], ["cdrom", "cdrom"])
        self.assertTrue(all(choice.disk_format is None for choice in (attach, eject)))
        self.assertEqual(display.call_args.args[2][12], "Disc.iso")
        self.assertEqual(display.call_args.args[2][17:], ("uefi", "uefi"))

    def test_stream_is_an_exclusive_display_choice_and_survives_a_dialog(self):
        previous = parse_setup(b"choose 256 1 tcg 2 1 saved 8\n")
        self.assertEqual(previous.console, 2)
        with patch("startup._display", return_value=b"start 256 1 tcg 2 1 saved 8\n") as display:
            choice = review_machine([], None, "Disk.fission", Namespace(size=512, kind="raw", persistent=True),
                                    dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg"),
                                    False, False, previous)
        self.assertEqual(display.call_args.args[2][8:10], (2, 1))
        self.assertEqual(choice.console, 2)
        with self.assertRaises(Refused):
            parse_setup(b"start 256 1 tcg 3 1 saved 8\n")

    def test_exact_single_response(self):
        self.assertEqual(parse_setup(b"start 64 1 tcg 0 1 temporary 8\n"),
                         Choice("start", "64", "1", "tcg", False, True))
        self.assertEqual(parse_setup(b"start 4096 4 kvm 1 0 create 32\n"),
                         Choice("start", "4096", "4", "kvm", True, False, "create", "32"))
        self.assertIsNone(parse_setup(b"cancel\n"))
        self.assertEqual(parse_setup(b"choose 256 1 tcg 1 0 saved 8\n").action, "choose")
        good = b"start 256 1 tcg 0 0 temporary 8\n"
        for reply in (b"", b"allow\n", b"pause\n", good + good, good.replace(b"temporary", b"other"),
                      good.replace(b"8", b"512"), good.rstrip(), good + b"other.img\n",
                      good.replace(b"256", b"16385"), good.replace(b"1 ", b"9 "), good.replace(b"tcg", b"auto"),
                      good.replace(b"0 0", b"1 2"), b"start 256 1 tcg 0 0\x00\n"):
            with self.subTest(reply=reply), self.assertRaises(Refused):
                parse_setup(reply)

    def test_workstation_setup_sizes(self):
        for capacity in ("64", "128", "256"):
            reply = f"start 16384 8 kvm 0 0 create {capacity} remember uefi qcow2\n".encode()
            self.assertEqual(parse_setup(reply, boot_modes=("uefi",), iso_source=True),
                             Choice("start", "16384", "8", "kvm", 0, False, "create", capacity, True, "uefi", "qcow2"))

    def test_remember_requires_new_machine_and_exact_resource_bounds(self):
        self.assertTrue(parse_setup(b"start 320 3 tcg 1 0 create 8 remember\n").remember)
        self.assertEqual(parse_setup(b"save 365 1 tcg 0 1 saved 8\n").memory, "365")
        for mode in (b"saved", b"temporary", b"snapshot", b"archive"):
            with self.assertRaises(Refused):
                parse_setup(b"start 256 1 tcg 1 0 " + mode + b" 8 remember\n")
        for size in (b"63", b"16385", b"0128", b"+128", b"99999"):
            with self.assertRaises(Refused):
                parse_setup(b"save " + size + b" 1 tcg 1 0 saved 8\n")

    def test_label_does_not_leak_directories_or_extend_the_record(self):
        name = image_label("/hidden/location/" + "x" * 90 + "\u202e|\n.iso")
        self.assertLessEqual(len(name), 42)
        self.assertTrue(name.endswith(".iso") and name.isascii())
        for char in ("/", "|", "\n", "\r"):
            self.assertNotIn(char, name)

    def test_return_from_picker_does_not_report_unsaved_values_as_saved(self):
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        media = Namespace(kind="raw", persistent=True, size=512)
        choice = Choice("choose", "256", "1", "tcg", True, False, "saved")
        captured = []

        def show(command, **kwargs):
            captured.append(command[-2].read_text().split("|")[13])
            return subprocess.CompletedProcess(command, 0, b"cancel\n")

        with tempfile.TemporaryDirectory() as base, patch("startup.subprocess.run", side_effect=show):
            for review in (choice, choice._replace(memory="384"), choice._replace(cores="2"),
                           choice._replace(engine="kvm"), choice._replace(console=False)):
                review_machine(["desk"], Path(base), "Lab.fission", media, plan, True, False,
                               review, notice="Defaults saved.")
        self.assertEqual(captured[0], "Defaults saved.")
        self.assertEqual(captured[-1], "Defaults saved.")
        self.assertTrue(all("apply once" in hint for hint in captured[1:-1]))

    def test_failed_display_cannot_return_a_start(self):
        plan = dict(profile="iso", memory_mib=512, cpus=1, accelerator="tcg")
        with tempfile.TemporaryDirectory() as base, patch("startup.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, b"start 512 1 tcg 1 0 saved 8\n")
            with self.assertRaises(Refused):
                review_machine(["desk"], Path(base), "disk.iso", Namespace(size=1024), plan, False, False)
            self.assertEqual(list(Path(base).iterdir()), [])
            self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_display_cannot_switch_a_source_into_a_writable_machine(self):
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        with tempfile.TemporaryDirectory() as base, patch("startup.subprocess.run") as run:
            for saved, answer in ((False, b"start 256 1 tcg 1 0 saved 8\n"),
                                  (True, b"start 256 1 tcg 1 0 temporary 8\n"),
                                  (False, b"cdrom 256 1 tcg 1 0 temporary 8\n")):
                run.return_value = subprocess.CompletedProcess([], 0, answer)
                media = Namespace(size=1024, persistent=saved, kind="raw")
                with self.assertRaisesRegex(Refused, "does not match"):
                    review_machine(["desk"], Path(base), "file", media, plan, False, False)

    def test_snapshot_actions_are_specific_to_the_reviewed_disk(self):
        snapshot = Snapshot(-1, "raw", 512, "a" * 64)
        saved = Namespace(kind="qcow2", size=512, persistent=True)
        plain = Namespace(kind="raw", size=512, persistent=False)
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        with tempfile.TemporaryDirectory() as base, patch("startup.subprocess.run") as run:
            for media, mode, action in (
                (snapshot, "snapshot", "start"), (snapshot, "saved", "start"),
                (snapshot, "snapshot", "cdrom"), (snapshot, "snapshot", "snapshot"),
                (saved, "saved", "restore"), (saved, "saved", "check"),
                (plain, "create", "snapshot"), (plain, "temporary", "check"),
                (plain, "temporary", "archive"), (plain, "create", "archive"),
                (saved, "archive", "restore"), (snapshot, "archive", "check"),
                (snapshot, "snapshot", "save"), (snapshot, "snapshot", "reset"),
                (plain, "create", "reset"), (plain, "temporary", "save"),
            ):
                reply = f"{action} 256 1 tcg 1 0 {mode} 8\n".encode("ascii")
                run.return_value = subprocess.CompletedProcess([], 0, reply)
                with self.subTest(reply=reply), self.assertRaisesRegex(Refused, "does not match"):
                    review_machine(["desk"], Path(base), "file", media, plan, False, False)

    def test_desktop_keeps_the_selected_sdk_and_explicit_display_override(self):
        with tempfile.TemporaryDirectory() as base, patch("startup.build_admission"), \
             patch.dict(os.environ, NIL_SDK="/changed", NIL_DISPLAY_RUNTIME="/custom"), \
             patch("startup.subprocess.run") as run:
            desktop_commands(ROOT, Path("/selected"), Path(base), None)
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["NIL_SDK"], "/selected")
            self.assertEqual(env["NIL_DISPLAY_RUNTIME"], "/custom")

    def test_history_window_discovers_the_sdk_without_a_planner(self):
        with tempfile.TemporaryDirectory() as base, patch("startup.subprocess.run") as run, \
             patch("startup.sdk_path", return_value=Path("/installed")) as discover:
            display_command(ROOT, Path(base), None)
            discover.assert_called_once_with(ROOT)
            self.assertEqual(run.call_args.kwargs["env"]["NIL_SDK"], "/installed")

    def test_missing_prebuilt_worker_cannot_select_development_tools(self):
        with tempfile.TemporaryDirectory() as base, patch("startup.build_admission") as build:
            runtime = Path(base)
            (runtime / "desk.native").symlink_to(sys.executable)
            with self.assertRaisesRegex(Refused, "approval.native"):
                desktop_commands(ROOT, None, runtime, runtime)
            build.assert_not_called()


class SelectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.disk = self.base / "boot disk.img"
        self.disk.write_bytes(bytes(510) + b"\x55\xaa")
        self.args = Namespace(image=str(self.disk), assistant=None, requests=False)
        self.planner = Mock(return_value=dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg"))

        def plan(command, *args):
            if command == "firmware":
                return {"firmware": args[1]}
            if command == "storage":
                return {"capacity": 512}
            self.assertEqual(command, "plan")
            return self.planner.return_value.copy()

        self.planner.side_effect = plan
        for target, value in (("launcher.session_planner", self.planner), ("launcher.has_kvm", False),
                              ("startup.desktop_commands", (["desk"], ["worker"])),
                              ("desk.run_desk", None), ("chooser.choose_image", None)):
            module, name = target.split(".")
            if module == "launcher":
                context = patch.object(host, name, return_value=value)
            else:
                context = patch(target, return_value=value)
            setattr(self, name, context.start())
            self.addCleanup(context.stop)
        display = patch.dict(os.environ, DISPLAY=":private")
        display.start()
        self.addCleanup(display.stop)

    def launch(self):
        host.open_graphical(self.args, None, self.base, "qemu", Mock())

    def catalogue(self, registration, **options):
        args = Namespace(image=None, assistant=None, requests=False, record=None)
        vars(args).update(options)
        host.open_graphical(args, None, self.base, "qemu", Mock(), registration=registration)

    def test_library_reply_cannot_redirect_a_bound_launch(self):
        from test_catalogue import SELECTED
        registration = Mock(edition=SELECTED)
        with patch("startup._display", return_value=b"library\n") as display, patch("chooser.choose_library") as pick:
            for options in (dict(image=str(self.disk)), dict(assistant=Path("model.gguf")),
                            dict(assistant=Path("model.gguf"), record=self.base / "log")):
                with self.subTest(options=options), self.assertRaisesRegex(Refused, "valid selection"):
                    self.catalogue(registration, **options)
                self.assertEqual(len(display.call_args.args[2]), 5)
            pick.assert_not_called()
        self.choose_image.assert_not_called()
        self.run_desk.assert_not_called()

    def test_cancel_or_withdraw_in_folder_picker_never_opens_the_folder(self):
        registration = Mock()

        def withdrawn():
            registration.recheck.side_effect = ValueError("withdrawn")
            return str(self.base)

        with patch("startup.review_catalogue", return_value="library"), patch("library.open_library") as opened, \
                patch("chooser.choose_library", return_value=None) as picker:
            self.catalogue(registration)
            picker.side_effect = withdrawn
            with self.assertRaisesRegex(ValueError, "withdrawn"):
                self.catalogue(registration)
            opened.assert_not_called()
        self.choose_image.assert_not_called()
        self.run_desk.assert_not_called()

    def test_withdraw_during_scan_hides_results_and_releases_the_folder(self):
        registration = Mock()
        folders = []

        def scan(library):
            folders.append(library)
            registration.recheck.side_effect = ValueError("withdrawn")
            return ()

        with patch("startup.review_catalogue", return_value="library"), patch("startup.review_library") as show, \
                patch("chooser.choose_library", return_value=str(self.base)), patch("library.Library.scan", scan):
            with self.assertRaisesRegex(RuntimeError, "withdrawn"):
                self.catalogue(registration)
            show.assert_not_called()
        with self.assertRaisesRegex(ValueError, "closed"):
            folders[0].scan()
        self.run_desk.assert_not_called()

    def test_withdraw_in_installer_or_storage_dialog_prevents_the_operation(self):
        from test_catalogue import SELECTED
        machine = self.base / "Sample.fission"
        with open_media(self.disk) as media, create_machine(machine, media, media.size):
            pass
        for action in ("cdrom", "usage"):
            registration = Mock(edition=SELECTED)

            def withdraw(*args):
                registration.recheck.side_effect = ValueError("withdrawn")
                return b"limit 3\n" if action == "usage" else "installer.iso"

            choice = Choice(action, "256", "1", "tcg", 0, False, "saved")
            with self.subTest(action=action), patch("startup.review_catalogue", return_value="open"), \
                    patch("startup.review_machine", side_effect=[choice, None]), \
                    patch("chooser.choose_installer", side_effect=withdraw), patch.object(host, "installer") as attach, \
                    patch("startup._display", side_effect=withdraw), patch("startup.folder_usage") as usage, \
                    patch("chooser.show_error") as error, self.assertRaisesRegex(RuntimeError, "withdrawn"):
                self.catalogue(registration, image=machine)
            self.assertEqual(usage.call_count, int(action == "usage"))  # Initial read only.
            attach.assert_not_called()
            error.assert_not_called()
        self.run_desk.assert_not_called()

    def test_library_setup_passes_the_original_registration_to_the_desk(self):
        from test_catalogue import SELECTED
        machine = self.base / "Selected.fission"
        with open_media(self.disk) as media, create_machine(machine, media, media.size):
            pass
        registration = Mock(edition=SELECTED)
        replies = [b"library\n", b"review 1 machine 1 0\n", b"start 256 1 tcg 0 0 saved 8 bios\n"]
        with patch("chooser.choose_library", return_value=str(self.base)), \
                patch("startup._display", side_effect=replies) as display:
            self.catalogue(registration)
        self.assertEqual(display.call_args_list[0].args[2][-1], "browse")
        self.assertEqual(display.call_args.args[2][4], machine.name)
        self.assertIs(self.run_desk.call_args.args[-1], registration)
        self.assertEqual(self.run_desk.call_args.args[2].directory, self.base)
        self.choose_image.assert_not_called()
        with open_machine(machine):
            pass

    def test_changed_library_disc_returns_to_the_iso_filter_without_creating_a_machine(self):
        from test_catalogue import SELECTED
        disc = self.base / "Installer.iso"
        disc.write_bytes(hybrid_disc())
        registration = Mock(edition=SELECTED)
        calls = []

        def respond(command, scratch, fields, mode="setup"):
            calls.append(mode)
            if mode == "catalogue":
                return b"library\n"
            if mode == "setup":
                self.assertEqual((fields[4], fields[10], *fields[17:]), (disc.name, "temporary", "bios", "bios"))
                change_payload(disc)
                return b"start 512 1 tcg 0 1 create 8 bios\n"
            if len(calls) == 2:
                return b"review 1 iso 1 1\n"
            self.assertIn("|iso|1|1\n", fields[0])
            return b"cancel\n"

        with patch("chooser.choose_library", return_value=str(self.base)), \
                patch("startup._display", side_effect=respond), patch("chooser.choose_machine") as save, \
                patch("chooser.show_error") as error:
            self.catalogue(registration)
        self.assertEqual(calls, ["catalogue", "library", "setup", "library"])
        self.assertEqual(error.call_args.kwargs["title"], "Image changed")
        self.choose_image.assert_not_called()
        save.assert_not_called()
        self.run_desk.assert_not_called()

    def test_guest_display_does_not_suppress_graphical_errors_on_launch_failure(self):
        self.args.window = True
        self.run_desk.side_effect = Refused("Guest unavailable")
        for mode in (0, 1, 2):
            choice = Choice("start", "256", "1", "tcg", mode, False)
            with self.subTest(mode=mode), patch("startup.review_machine", return_value=choice):
                with self.assertRaisesRegex(Refused, "Guest unavailable"):
                    self.launch()
                session = self.run_desk.call_args.args[2]
                self.assertEqual((session.window, session.stream), (mode == 1, mode == 2))
                self.assertTrue(self.args.window)
                self.assertFalse(hasattr(self.args, "stream"))

    def test_explicit_firmware_reaches_the_planner_and_guest_after_review(self):
        previous = Choice("start", "256", "1", "tcg", 0, False, firmware="uefi")
        with patch("startup.review_machine", return_value=previous):
            self.launch()
        firmware = [call.args for call in self.planner.call_args_list if call.args[0] == "firmware"]
        self.assertEqual(len(firmware), 1)
        self.assertEqual(firmware[0][:3], ("firmware", "both", "uefi"))
        self.assertIn(firmware[0][3], ("available", "unavailable"))
        self.assertEqual(self.run_desk.call_args.args[5]["firmware"], "uefi")

    def test_firmware_refusal_returns_to_setup_before_creating_a_disk(self):
        request = Choice("start", "512", "2", "tcg", 2, True, "create", firmware="uefi")
        self.planner.side_effect = [self.planner.return_value, Refused("UEFI needs OVMF")]
        with patch("startup.review_machine", side_effect=[request, None]) as review, \
                patch("chooser.show_error") as error, patch("chooser.choose_machine") as save:
            self.launch()
        error.assert_called_once_with("UEFI needs OVMF", title="Cannot start with this firmware")
        self.assertEqual(review.call_count, 2)
        self.assertIs(review.call_args.args[3], review.call_args_list[0].args[3])
        self.assertEqual(review.call_args.args[7], request)
        save.assert_not_called()
        self.run_desk.assert_not_called()

    def test_file_replacement_cannot_retarget_the_reviewed_guest(self):
        inode = self.disk.stat().st_ino

        def replace(*args):
            self.disk.rename(self.base / "original.img")
            self.disk.write_bytes(b"other image")
            return Choice("start", "512", "2", "tcg", False, True)

        def confirm(commands, scratch, args, executable, media, *rest, review_install):
            self.assertFalse(review_install)
            self.assertEqual(os.fstat(media.fd).st_ino, inode)
            self.assertFalse(args.window)

        self.run_desk.side_effect = confirm
        with patch("startup.review_machine", side_effect=replace):
            self.launch()
        self.run_desk.assert_called_once()
        self.planner.assert_called_with("plan", "raw", "512", "2", "tcg", "unavailable")

    def test_changed_image_requires_fresh_review_even_if_reselected_by_name(self):
        self.disk.write_bytes(self.disk.read_bytes() + bytes(512))
        self.choose_image.return_value = str(self.disk)
        create = Choice("start", "512", "2", "tcg", False, True, "create")
        reviews = []

        def review(*args):
            reviews.append(args)
            if len(reviews) == 1:
                change_payload(self.disk)
                return create
            return None

        with patch("startup.review_machine", side_effect=review), patch("chooser.show_error") as error, \
                patch("chooser.choose_machine") as save:
            self.launch()
        self.assertEqual(len(reviews), 2)
        self.assertIsNot(reviews[0][3], reviews[1][3])
        self.assertIsNone(reviews[1][-1])
        self.assertEqual(error.call_args.kwargs["title"], "Image changed")
        self.choose_image.assert_called_once()
        save.assert_not_called()
        self.run_desk.assert_not_called()

    def test_source_change_in_save_dialog_returns_to_picker_without_creating_a_disk(self):
        destination = self.base / "New.fission"
        self.disk.write_bytes(self.disk.read_bytes() + bytes(512))
        choice = Choice("start", "512", "2", "tcg", False, True, "create")

        def save():
            change_payload(self.disk)
            return destination

        with patch("startup.review_machine", return_value=choice), patch("chooser.show_error") as error, \
                patch("chooser.choose_machine", side_effect=save):
            self.launch()
        self.assertEqual(error.call_args.kwargs["title"], "Image changed")
        self.assertEqual(list(self.base.iterdir()), [self.disk])
        self.choose_image.assert_called_once()
        self.run_desk.assert_not_called()

    def test_ejecting_a_bios_only_installer_restores_the_saved_uefi_choice(self):
        machine = self.base / "Lab.fission"
        iso = self.base / "bios.iso"
        iso.write_bytes(hybrid_disc())
        with open_media(self.disk) as image, create_machine(machine, image, image.size):
            pass
        variables = machine / "uefi-vars.fd"
        variables.write_bytes(bytes(4096))
        variables.chmod(0o600)
        self.args.image = machine
        choices = []

        def display(command, scratch, fields):
            choices.append(fields[17:])
            if len(choices) == 3:
                return b"cancel\n"
            return f"cdrom 256 1 tcg 1 0 saved 8 {fields[17]}\n".encode()

        with patch("startup._display", side_effect=display), patch("chooser.choose_installer", return_value=iso):
            self.launch()
        self.assertEqual(choices, [("uefi", "both", "uefi-vars"), ("bios", "bios", "uefi-vars"),
                                   ("uefi", "both", "uefi-vars")])
        self.run_desk.assert_not_called()

    def test_new_install_releases_iso_and_panel_before_review_and_cancel(self):
        self.disk.write_bytes(hybrid_disc())
        target = self.base / "Installed.fission"
        plan = self.planner.side_effect
        self.planner.side_effect = lambda cmd, *args: ({"capacity": 1024**3} if cmd == "storage"
                                                       else plan(cmd, *args))
        panels = []

        def install(commands, scratch, args, executable, disk, *rest, review_install):
            self.assertTrue(review_install)
            self.assertEqual(rest[-2].kind, "iso")
            (scratch / "panel").touch()
            panels.append(scratch)
            return disk

        def display(command, scratch, fields):
            if not panels:
                return b"start 512 2 tcg 2 1 create 1 bios\n"
            self.assertFalse(panels[0].exists())
            self.assertTrue(self.run_desk.call_args.args[-2].owner.closed)
            self.assertEqual(fields[1:5], ("256", "1", "tcg", target.name))
            self.assertEqual(fields[8:14], (2, 1, "saved", "8", "-", "ISO detached. Review the disk before starting."))
            self.assertEqual(fields[16:], (0, "bios", "both"))
            with self.assertRaisesRegex(ValueError, "already in use"), open_machine(target):
                self.fail("The new disk must stay locked through setup.")
            return b"cancel\n"

        self.run_desk.side_effect = install
        with patch("startup._display", side_effect=display), patch("chooser.choose_machine", return_value=target) as save:
            self.launch()
        save.assert_called_once()
        self.run_desk.assert_called_once()
        with open_machine(target) as machine:
            self.assertEqual(machine.size, 1024**3)

    def test_repair_returns_to_saved_uefi_and_waits_for_another_start(self):
        target = self.base / "Repair.fission"
        with open_media(self.disk) as image, create_machine(target, image, image.size):
            pass
        self.args.image = target / "machine.fission"
        variables = target / "uefi-vars.fd"
        variables.write_bytes(bytes(4096))
        variables.chmod(0o600)
        self.disk.write_bytes(hybrid_disc())
        replies = iter((b"cdrom 512 2 tcg 1 0 saved 8 uefi\n", b"start 512 2 tcg 1 0 saved 8 bios\n",
                        b"start 256 1 tcg 1 0 saved 8 uefi\n"))
        launches = []

        def run(commands, scratch, args, executable, disk, plan, *rest, review_install):
            launches.append((scratch, disk, rest[-2]))
            if len(launches) == 1:
                self.assertTrue(review_install)
                self.assertEqual(plan["firmware"], "bios")
                return disk
            self.assertFalse(review_install)
            self.assertIsNone(rest[-2])
            self.assertTrue(launches[0][2].owner.closed)
            self.assertIs(launches[0][1], disk)
            self.assertFalse(launches[0][0].exists())
            self.assertEqual(plan["firmware"], "uefi")

        self.run_desk.side_effect = run
        with patch("startup._display", side_effect=replies) as display, patch.object(host, "inspect_variables"), \
                patch("chooser.choose_installer", return_value=self.disk):
            self.launch()
        self.assertEqual(len(launches), 2)
        reviewed = display.call_args.args[2]
        self.assertEqual(reviewed[12], "-")
        self.assertEqual(reviewed[17:], ("uefi", "both", "uefi-vars"))

    def test_reattaching_after_return_clears_the_detached_notice_only_on_success(self):
        target = self.base / "Repair.fission"
        with open_media(self.disk) as image, create_machine(target, image, image.size):
            pass
        self.args.image = target
        self.disk.write_bytes(hybrid_disc())
        attach = b"cdrom 256 1 tcg 1 0 saved 8 bios\n"
        replies = (attach, b"start 256 1 tcg 1 0 saved 8 bios\n", attach, attach, b"cancel\n")
        self.run_desk.side_effect = lambda *args, **kwargs: args[4]
        with patch("startup._display", side_effect=replies) as display, \
                patch("chooser.choose_installer", side_effect=[self.disk, None, self.disk]):
            self.launch()
        detached, cancelled, attached = [call.args[2][12:14] for call in display.call_args_list[2:]]
        self.assertEqual(detached, ("-", "ISO detached. Review the disk before starting."))
        self.assertEqual(cancelled, detached)
        self.assertEqual(attached, (self.disk.name, "-"))
        self.run_desk.assert_called_once()

    def test_machine_replaced_during_returned_review_cannot_start(self):
        target = self.base / "Repair.fission"
        with open_media(self.disk) as image, create_machine(target, image, image.size):
            pass
        self.args.image = target
        self.disk.write_bytes(hybrid_disc())
        replies = iter(("cdrom", "start", "start"))

        def review(*args, **options):
            if self.run_desk.called:
                target.rename(self.base / "Moved.fission")
                target.mkdir(mode=0o700)
            return Choice(next(replies), "256", "1", "tcg", 1, False, "saved")

        self.run_desk.side_effect = lambda *args, **kwargs: args[4]
        with patch("startup.review_machine", side_effect=review), patch("chooser.choose_installer", return_value=self.disk):
            with self.assertRaisesRegex(ValueError, "moved or replaced"):
                self.launch()
        self.run_desk.assert_called_once()

    def test_invalid_installer_keeps_disk_and_edits_for_another_review(self):
        machine = self.base / "Lab.fission"
        valid = self.base / "Retry.iso"
        valid.write_bytes(hybrid_disc())
        with open_media(self.disk) as image, create_machine(machine, image, image.size):
            pass
        self.args.image = machine
        choice = Choice("cdrom", "512", "2", "tcg", False, True, "saved")
        with patch("startup.review_machine", side_effect=[choice, choice, None]) as review, \
                patch("chooser.choose_installer", side_effect=[self.disk, valid]), patch("chooser.show_error") as error:
            self.launch()
        first, retry, attached = review.call_args_list
        self.assertIs(first.args[3], retry.args[3])
        self.assertIs(first.args[3], attached.args[3])
        self.assertEqual(retry.args[-1], choice)
        self.assertNotIn("cdrom", retry.kwargs)
        self.assertEqual(attached.kwargs["cdrom"], valid)
        self.assertEqual(error.call_args.kwargs["title"], "Cannot attach ISO")
        self.run_desk.assert_not_called()

    def test_changed_installer_is_ejected_without_falling_through_to_disk_boot(self):
        machine = self.base / "Lab.fission"
        iso = self.base / "install.iso"
        iso.write_bytes(hybrid_disc())
        with open_media(self.disk) as image, create_machine(machine, image, image.size):
            pass
        self.args.image = machine
        choice = Choice("cdrom", "512", "2", "tcg", False, True, "saved")
        reviews = []

        def review(*args, **options):
            reviews.append((args, options))
            if len(reviews) == 1:
                return choice
            if len(reviews) == 2:
                change_payload(iso)
                return choice._replace(action="start")
            return None

        with patch("startup.review_machine", side_effect=review), patch("chooser.show_error") as error, \
                patch("chooser.choose_installer", return_value=iso):
            self.launch()
        self.assertEqual(len(reviews), 3)
        self.assertEqual(reviews[1][1]["cdrom"], iso)
        self.assertEqual(reviews[1][1]["boot_modes"], ("bios",))
        self.assertNotIn("cdrom", reviews[2][1])
        self.assertNotIn("boot_modes", reviews[2][1])
        self.assertIs(reviews[1][0][3], reviews[2][0][3])
        self.assertEqual(reviews[2][0][-1].memory, "512")
        self.assertEqual(error.call_args.kwargs["title"], "Installer changed")
        self.choose_image.assert_not_called()
        self.run_desk.assert_not_called()

    def test_picker_dismissal_preserves_the_reviewed_image_and_settings(self):
        choice = Choice("choose", "512", "2", "tcg", False, True)
        with patch("startup.review_machine", side_effect=[choice, None]) as review:
            self.launch()
        self.choose_image.assert_called_once()
        first, second = review.call_args_list
        self.assertIs(first.args[3], second.args[3])
        self.assertEqual(second.args[-1], choice)
        self.run_desk.assert_not_called()

    def test_replacement_gets_fresh_defaults_and_a_separate_start_decision(self):
        replacement = self.base / "replacement.img"
        replacement.write_bytes(self.disk.read_bytes())
        self.choose_image.return_value = str(replacement)
        choice = Choice("choose", "512", "2", "tcg", False, True)
        with patch("startup.review_machine", side_effect=[choice, None]) as review:
            self.launch()
        first, second = review.call_args_list
        self.assertIsNot(first.args[3], second.args[3])
        self.assertEqual(second.args[2], str(replacement))
        self.assertIsNone(second.args[-1])
        self.run_desk.assert_not_called()

    def test_picker_cancel_skips_compilation_and_guest(self):
        self.args.image = None
        self.launch()
        self.session_planner.assert_not_called()
        self.desktop_commands.assert_not_called()
        self.run_desk.assert_not_called()

    def test_cancel_save_returns_to_original_setup_without_creating_a_machine(self):
        create = Choice("start", "512", "2", "tcg", False, True, "create")
        with patch("chooser.choose_machine", return_value=None), \
                patch("startup.review_machine", side_effect=[create, None]) as review:
            self.launch()
        first, second = review.call_args_list
        self.assertIs(first.args[3], second.args[3])
        self.assertEqual(second.args[-1], create)
        self.run_desk.assert_not_called()
        self.assertEqual(list(self.base.iterdir()), [self.disk])

    def test_cancel_iso_destination_keeps_qcow2_until_the_operator_switches_back(self):
        self.disk.write_bytes(hybrid_disc())
        self.planner.return_value["profile"] = "iso"
        replies = [b"start 512 2 tcg 2 1 create 16 remember bios qcow2\n",
                   b"start 512 2 tcg 2 1 create 16 remember bios\n", b"cancel\n"]
        with patch("chooser.choose_machine", return_value=None) as choose, \
                patch("startup._display", side_effect=replies) as display:
            self.launch()
        self.assertEqual(choose.call_count, 2)
        initial, qcow, raw = (call.args[2] for call in display.call_args_list)
        self.assertEqual(initial[10], "temporary")
        self.assertEqual(qcow[10:12], ("create", "16"))
        self.assertEqual(qcow[16:], (1, "bios", "bios", "qcow2"))
        self.assertEqual(raw, qcow[:-1])
        self.run_desk.assert_not_called()
        self.assertEqual(list(self.base.iterdir()), [self.disk])

    def test_mismatched_disk_plan_never_creates_or_substitutes_an_image(self):
        self.disk.write_bytes(hybrid_disc())
        target = self.base / "New.fission"
        with open_media(self.disk) as source, patch.object(host, "create_machine") as create:
            for reply in ({"capacity": 1024**3}, {"capacity": 1024**3, "format": "raw"}):
                with self.subTest(reply=reply), self.assertRaisesRegex(Refused, "selected format"):
                    host.new_machine(Mock(return_value=reply), source, target, "1", disk_format="qcow2")
            create.assert_not_called()

    def test_missing_formatter_keeps_iso_and_edited_target_for_review(self):
        self.disk.write_bytes(hybrid_disc())
        target = self.base / "New.fission"
        choice = Choice("start", "512", "2", "tcg", 2, True, "create", "1", False, "bios", "qcow2")
        plan = self.planner.side_effect

        def with_format(command, *args):
            if command == "storage":
                self.assertEqual(args, ("iso", "0", "1", "qcow2"))
                return {"capacity": 1024**3, "format": "qcow2"}
            return plan(command, *args)

        self.planner.side_effect = with_format
        with patch("startup.review_machine", side_effect=[choice, None]) as review, \
                patch("chooser.choose_machine", return_value=target), patch("chooser.show_error") as error, \
                patch("machine.shutil.which", return_value=None):
            self.launch()
        self.assertIn("qemu-img", error.call_args.args[0])
        self.assertEqual(review.call_args.args[-1], choice)
        self.assertEqual(list(self.base.iterdir()), [self.disk])
        self.run_desk.assert_not_called()

    def test_new_machine_has_its_own_descriptor_before_guest_dispatch(self):
        dest = self.base / "Copy.fission"
        create = Choice("start", "512", "2", "tcg", False, True, "create")

        def inspect(commands, scratch, args, executable, disk, *rest, review_install):
            self.assertFalse(review_install)
            self.assertTrue(disk.persistent)
            self.assertNotEqual(os.fstat(disk.fd).st_ino, self.disk.stat().st_ino)
            self.assertEqual(os.fstat(disk.fd).st_ino, (dest / "disk.img").stat().st_ino)
            self.assertIsNone(rest[-1])

        self.run_desk.side_effect = inspect
        with patch("chooser.choose_machine", return_value=dest), patch("startup.review_machine", return_value=create):
            self.launch()
        self.planner.assert_called_with("storage", "raw", "512", "auto")
        self.run_desk.assert_called_once()
        self.assertEqual(self.disk.read_bytes(), (dest / "disk.img").read_bytes())

    def test_failed_initial_defaults_do_not_publish_or_boot_a_machine(self):
        dest = self.base / "New.fission"
        create = Choice("start", "512", "2", "tcg", False, True, "create", "8", True)
        with patch("chooser.choose_machine", return_value=dest), patch("startup.review_machine", return_value=create), \
                patch("resources.Resources.save", side_effect=ValueError("write failed")), \
                self.assertRaisesRegex(ValueError, "write failed"):
            self.launch()
        self.assertEqual(list(self.base.iterdir()), [self.disk])
        self.run_desk.assert_not_called()

    def make_snapshot(self):
        machine = self.base / "Source.fission"
        backup = self.base / "Before.fission-snapshot"
        with open_media(self.disk) as image, create_machine(machine, image, image.size) as disk:
            create_snapshot(backup, disk)
        self.args.image = backup / "snapshot.fission"
        return backup

    def make_archive(self):
        snapshot = self.make_snapshot()
        self.args.image = self.base / "Before.FISSION-ARCHIVE"
        return create_archive(snapshot, self.args.image)

    def test_archive_review_only_accepts_offline_actions_and_never_exposes_a_path(self):
        info = self.make_archive()
        with self.assertRaisesRegex(Refused, "Restore"):
            host.selected_media(self.args.image)
        with host.selected_media(self.args.image, setup=True) as media, patch("startup._display") as show:
            for action in ("start", "cdrom", "usage", "save", "reset", "snapshot", "archive", "allow-shared"):
                show.return_value = f"{action} 256 1 tcg 1 0 archive 8\n".encode()
                with self.subTest(action=action), self.assertRaises(Refused):
                    review_machine([], self.base, self.args.image, media, self.planner.return_value, False, True)
            for action in ("choose", "check", "restore"):
                show.return_value = f"{action} 256 1 tcg 1 0 archive 8\n".encode()
                selected = review_machine([], self.base, self.args.image, media, self.planner.return_value, False, True)
                self.assertEqual(selected.action, action)
            fields = show.call_args.args[2]
            self.assertEqual(len(fields), 18)
            self.assertEqual((fields[4], fields[5], fields[10]), (self.args.image.name, "0.5 KiB", "archive"))
            self.assertNotIn(str(self.base), str(fields))
            self.assertEqual("".join(fields[14:16]), info.digest)
            self.assertEqual(fields[17], f"{info.archive_bytes / 1024:.1f} KiB")

    def test_archive_recovery_requires_a_new_start_decision_even_without_qemu(self):
        self.make_archive()
        copy = self.base / "Recovered.fission"
        review = Choice("restore", "256", "1", "tcg", True, True, "archive")
        selected = []

        def respond(commands, scratch, path, media, plan, kvm, assistant, previous, **options):
            if isinstance(media, ArchiveSelection):
                selected.append(media)
                return review
            self.assertTrue(selected[0].owner.closed)
            self.assertEqual((previous.dark, previous.storage, path), (True, "saved", copy))
            with self.assertRaisesRegex(ValueError, "in use"), open_machine(copy):
                self.fail("Restored disk was unlocked")
            return None

        with patch("startup.review_machine", side_effect=respond), patch("chooser.choose_copy", return_value=copy), \
                patch("chooser.disk_progress"):
            host.open_graphical(self.args, None, self.base, None, Mock())
        self.run_desk.assert_not_called()
        self.assertEqual((copy / "disk.img").read_bytes(), self.disk.read_bytes())

    def test_recovery_discloses_the_store_and_defaults_to_uefi_before_any_boot(self):
        machine = self.base / "Source.fission"
        snapshot = self.base / "Backup.fission-snapshot"
        archive = self.base / "Backup.fission-archive"
        with open_media(self.disk) as image, create_machine(machine, image, image.size):
            pass
        variables = machine / "uefi-vars.fd"
        variables.write_bytes(bytes(4096))
        variables.chmod(0o600)
        with open_machine(machine) as disk:
            create_snapshot(snapshot, disk)
        create_archive(snapshot, archive)
        for source, category, count in ((snapshot, "snapshot", 18), (archive, "archive", 19)):
            self.args.image = source
            target = self.base / f"From {category}.fission"
            replies = [f"restore 256 1 tcg 1 1 {category} 8\n".encode(),
                       b"archive 256 1 tcg 1 1 saved 8 bios\n", b"cancel\n"]
            with self.subTest(category=category), patch("startup._display", side_effect=replies) as display, \
                    patch("chooser.choose_copy", return_value=target), patch("chooser.disk_progress"), \
                    patch("chooser.choose_archive", return_value=None):
                self.launch()
                recovery, restored, edited = (call.args[2] for call in display.call_args_list)
                self.assertEqual((len(recovery), recovery[10], recovery[-1]), (count, category, "uefi-vars"))
                self.assertEqual(restored[9:11], (1, "saved"))
                self.assertEqual(restored[17:], ("uefi", "both", "uefi-vars"))
                self.assertEqual(edited[17:], ("bios", "both", "uefi-vars"))
                self.assertNotIn(variables.name, str(display.call_args_list))
                self.run_desk.assert_not_called()

    def test_changed_archive_cannot_be_restored_after_a_successful_check(self):
        self.make_archive()
        target = self.base / "Other.fission"

        def damage(path, *, restoring):
            self.assertTrue(restoring)
            with path.open("ab") as output:
                output.write(b"changed")
            return target

        check = Choice("check", "256", "1", "tcg", True, False, "archive")
        with patch("startup.review_machine", side_effect=[check, check._replace(action="restore"), None]) as review, \
                patch("chooser.choose_copy", side_effect=damage), patch("chooser.disk_progress"), \
                patch("chooser.show_error") as error:
            self.launch()
        self.assertIn("matched", review.call_args_list[1].kwargs["notice"])
        self.assertNotIn("notice", review.call_args_list[2].kwargs)
        self.assertIn("changed", error.call_args.args[0])
        self.assertFalse(target.exists())
        self.run_desk.assert_not_called()

    def test_restore_holds_the_new_machine_for_a_fresh_preboot_review(self):
        backup = self.make_snapshot()
        copy = self.base / "Copy.fission"
        choice = Choice("restore", "256", "1", "tcg", True, True, "snapshot")

        def review(commands, scratch, path, media, *args, **options):
            if isinstance(media, Snapshot):
                return choice
            self.assertEqual(path, copy)
            self.assertIn("restored", options["notice"])
            with open_snapshot(backup):
                pass
            with self.assertRaisesRegex(ValueError, "already in use"), open_machine(copy):
                self.fail("Released the restored disk before settings review")
            return None

        with patch("startup.review_machine", side_effect=review), patch("chooser.choose_copy", return_value=copy), \
                patch("chooser.disk_progress"):
            host.open_graphical(self.args, None, self.base, None, Mock())
        self.run_desk.assert_not_called()
        self.assertEqual((copy / "disk.img").read_bytes(), self.disk.read_bytes())

    def test_failed_restore_returns_to_review_without_starting_a_guest(self):
        backup = self.make_snapshot()
        (backup / "disk.img").write_bytes(bytes(512))
        copy = self.base / "Copy.fission"
        request = Choice("restore", "256", "1", "tcg", True, False, "snapshot")
        with patch("startup.review_machine", side_effect=[request, None]) as review, \
                patch("chooser.choose_copy", return_value=copy), patch("chooser.disk_progress"), \
                patch("chooser.show_error") as error:
            self.launch()
        self.assertIn("checksum", error.call_args.args[0])
        self.assertIs(review.call_args_list[0].args[3], review.call_args_list[1].args[3])
        self.assertFalse(copy.exists())
        self.run_desk.assert_not_called()

    def test_recheck_acceleration_at_start(self):
        self.has_kvm.side_effect = [True, False]
        self.planner.side_effect = [self.planner.return_value, {"firmware": "bios"}, Refused("KVM unavailable")]
        with patch("startup.review_machine", return_value=Choice("start", "256", "1", "kvm", True, False)):
            with self.assertRaisesRegex(Refused, "KVM unavailable"):
                self.launch()
        self.planner.assert_called_with("plan", "raw", "256", "1", "kvm", "unavailable")
        self.run_desk.assert_not_called()
