#!/usr/bin/env -S python3 -I -B
# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Build a relocatable Linux prefix without touching a live installation."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))

from admission import build_native_admission
from catalogue import COMMANDS, HOST_FILES, LINK, PACKAGE
from resources import build_preferences
from toolchain import has_tools, planner_sdk


def copy(source, destination, mode=0o644):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    destination.chmod(mode)


def link_native(sdk, program, destination):
    obj = program.with_suffix(".o")
    for command in (
        [sdk / "nilassembler", "-o", obj, program],
        [sdk / "nillinker", "-o", destination, obj],
    ):
        subprocess.run(command, cwd=program.parent, check=True, stdin=subprocess.DEVNULL, timeout=120)


def build_catalogue(source, work, sdk, target):
    siblings = ROOT.parent
    dimension = Path(os.getenv("DIMENSION_ROOT") or siblings / "exec-anomalous-dimension").resolve() / "code"
    lattice = Path(os.getenv("LAMBDA_ROOT") or siblings / "exec-lambda").resolve() / "src"
    modules = ("inventory", "admission", "warrant", "reactor", "application", "desk")
    program = work / "catalogue.nil"
    sources = [
        source / "catalogue.ny", source / "desk-layout.ny",
        dimension / "bridges/placement.ny", dimension / "bridges/lambda.ny",
        *(dimension / f"anomalous.{name}/open.ny" for name in modules),
        lattice / "lattice/document.ny", lattice / "lattice/operation.ny",
        lattice / "host/manifest.ny", lattice / "host/catalogue.ny", lattice / "surface/layout.ny",
    ]
    subprocess.run([sdk / "nilcompiler", "--quiet", "--no-bundle", "-I", source, "-o", program, *sources],
                   cwd=work, env=dict(os.environ, NIL_STDLIB_PATH=str(sdk / "nilstd")),
                   check=True, stdin=subprocess.DEVNULL, timeout=120)
    link_native(sdk, program, target)


def build(prefix, work, sdk):
    lib = prefix / "lib/fission"
    runtime = lib / "runtime"
    runtime.mkdir(parents=True)
    source = ROOT / "code"
    planner = work / "planner.nil"
    subprocess.run([sdk / "nilcompiler", "--quiet", "--no-bundle", "-I", source, "-o", planner, source / "main.ny"],
                   cwd=work, env=dict(os.environ, NIL_STDLIB_PATH=str(sdk / "nilstd")),
                   check=True, stdin=subprocess.DEVNULL, timeout=120)
    link_native(sdk, planner, runtime / "planner.native")
    preferences = work / "preferences.nil"
    build_preferences(ROOT, sdk, preferences)
    link_native(sdk, preferences, runtime / "preferences.native")
    build_native_admission(ROOT, sdk, runtime / "approval.native")
    build_catalogue(source, work, sdk, runtime / "catalogue.native")
    display = work / "display"
    subprocess.run(["bash", ROOT / "code/desk-build.sh", display, "--package"],
                   env=dict(os.environ, NIL_SDK=str(sdk)), check=True, timeout=180, stdin=subprocess.DEVNULL)
    if not (display / "desk.native").is_file():
        raise RuntimeError("The display SDK needs native assembly and linking support.")
    for name in ("desk.native", "linux-nested.so"):
        copy(display / name, runtime / name, 0o755)
    # Do this on the staged copies only. Debug data in the provider
    # can include absolute paths to the builder's development tree.
    for binary in runtime.iterdir():
        subprocess.run(["strip", "--strip-debug", binary], check=True, timeout=30)
        binary.chmod(0o755)

    # Include only the runtime host modules and the checked declaration.
    for name in HOST_FILES:
        copy(ROOT / "code" / name, lib / "code" / name)
    copy(ROOT / "fission", lib / "fission", 0o755)
    (prefix / "bin").mkdir()
    (prefix / "bin/fission").symlink_to(LINK)
    copy(ROOT / "code/desktop/Fission", prefix / "Fission", 0o755)
    app = "org.anomalous.fission"
    share = prefix / "share"
    for suffix, directory in (("desktop", "applications"), ("svg", "icons/hicolor/scalable/apps")):
        name = f"{app}.{suffix}"
        copy(ROOT / "code/desktop" / name, share / directory / name)
    for name in ("readme.md", "notice.md", "version"):
        copy(ROOT / name, share / "doc/fission" / name)

    licenses = share / "licenses/fission"
    for name, source in (("Fission", ROOT / "license"), ("NIL", sdk / "LICENSE")):
        copy(source, licenses / name)
    for name, variable, sibling, file in (
        ("Dimension", "DIMENSION_ROOT", "exec-anomalous-dimension", "license"),
        ("Lambda", "LAMBDA_ROOT", "exec-lambda", "LICENSE"),
    ):
        checkout = Path(os.environ.get(variable) or ROOT.parent / sibling)
        copy(checkout / file, licenses / name)
    for name in ("Display", "Runtime"):
        copy(display / name, licenses / name)


def check(prefix, work):
    # No developer tools are needed to execute any of these five Ny artifacts.
    runtime = prefix / "lib/fission/runtime"
    declaration = prefix / "lib/fission/code/fission.nildata"
    env = {"PATH": os.defpath, "HOME": str(work), "SDL_VIDEODRIVER": "dummy"}

    def run(name, *args, data=b""):
        return subprocess.run([runtime / name, *args], cwd=work, env=env, input=data,
                              stdout=subprocess.PIPE, timeout=15, check=True).stdout

    plan = run("planner.native", "plan", "raw", "auto", "auto", "auto", "unavailable")
    if json.loads(plan) != dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg"):
        raise RuntimeError("Unexpected native planner response.")
    for modes, expected in (("both", "bios"), ("uefi", "uefi")):
        selected = run("planner.native", "firmware", modes, "auto", "available")
        if json.loads(selected) != {"firmware": expected}:
            raise RuntimeError("Incorrect native firmware choice.")
    if json.loads(run("planner.native", "storage", "iso", "0", "8")) != {"capacity": 8 * 1024**3}:
        raise RuntimeError("Incorrect native disk capacity.")
    for kind in ("raw", "qcow2"):
        target = run("planner.native", "storage", "iso", "0", "1", kind)
        if json.loads(target) != {"capacity": 1024**3, "format": kind}:
            raise RuntimeError("Incorrect native installation disk plan.")
    if run("approval.native", declaration, data=b"invalid\n") != b"denied\n":
        raise RuntimeError("Unexpected native approval response.")
    # Exercise the declaration and both phases of admission without a VM.
    for action in ("start", "status", "pause", "resume", "shutdown",
                   "key-up", "key-down", "key-left", "key-right", "key-esc", "key-enter"):
        caller = "assistant agent" if action.startswith("key-") else "operator person"
        subject = f"{action} {caller} test-session guest 1"
        issue = f"issue {subject} 100 200 provider-binding review-tag\n"
        consume = f"consume {subject} 110 1 provider-binding review-tag\n"
        reply = run("approval.native", declaration, data=(issue + consume + consume).encode("ascii"))
        if reply != b"issued\nallowed review-tag 1\ndenied\n":
            raise RuntimeError(f"The packaged declaration failed the {action} approval check.")
    # Exercise the packaged launcher and both display paths without an
    # SDK, a host display or a running guest.
    def offline(action, *args):
        result = subprocess.run([prefix / "bin/fission", "--json", action, *args], cwd=work, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=20, check=True)
        return json.loads(result.stdout)

    source = work / "test.img"
    source.write_bytes(bytes(510) + b"\x55\xaa")
    offline("storage", ".", "--limit", "1")
    offline("create", source, "Test.fission")
    offline("configure", "Test.fission", "--memory", "384", "--cpus", "2", "--accel", "tcg")
    configured = offline("inspect", "Test.fission")
    if (configured["memory_mib"], configured["cpus"], configured["accelerator"]) != (384, 2, "tcg"):
        raise RuntimeError("Packaged machine defaults did not survive reopening.")
    digest = offline("snapshot", "Test.fission", "Copy.fission-snapshot")["sha256"]
    checked = offline("check-snapshot", "Copy.fission-snapshot")
    restored = offline("restore", "Copy.fission-snapshot", "Recovered.fission")
    if (checked["sha256"] != digest or restored["sha256"] != digest
            or (work / "Recovered.fission/disk.img").read_bytes() != source.read_bytes()):
        raise RuntimeError("The packaged disk recovery check failed.")
    if (offline("configure", "Recovered.fission")["customized"]
            or offline("configure", "Test.fission", "--reset")["customized"]
            or offline("configure", "Test.fission")["customized"]):
        raise RuntimeError("Packaged machine defaults leaked through recovery or reset.")
    usage = offline("storage", ".")
    if (usage["machines"], usage["snapshots"], usage["remaining_bytes"]) != (2, 1, 1024 ** 3 - 1536):
        raise RuntimeError("The packaged storage check did not account for the recovered disks.")
    saved = offline("archive", "Test.fission", "Test.fission-archive")
    if saved["sha256"] != digest or offline("check-archive", "Test.fission-archive")["sha256"] != digest:
        raise RuntimeError("The packaged archive failed to verify.")
    listing = offline("library", ".")
    items = listing["items"]
    if ([item["category"] for item in items] != ["snapshot", "machine", "machine", "archive"]
            or any(item["state"] != "ready" or item["capacity"] != 512 for item in items)):
        raise RuntimeError("The packaged machine library did not list the expected disks.")
    offline("hub", "add", "linux", source, "--name", "Sample")
    offline("hub", "add", "anomalous", "Test.fission", "--name", "Workspace")
    (work / "reference.ipsw").write_bytes(b"reference only")
    offline("hub", "add", "ios", "reference.ipsw", "--name", "Reference")
    if ([item["state"] for item in offline("hub")["items"]] != ["review", "review", "mac-required"]
            or offline("android", "list")["images"]):
        raise RuntimeError("Unexpected development hub inventory.")
    # Exercise the packaged preflight without any SDK, ADB server or guest.
    (work / "example.apk").write_bytes(b"PK\x03\x04sample")
    attempt = subprocess.run([prefix / "bin/fission", "--json", "android", "verify",
                              "android-36/google_apis/x86_64", "--disposable", "--apk", "example.apk",
                              "--apk-sha256", "0" * 64], cwd=work, env=env, stdin=subprocess.DEVNULL,
                             capture_output=True, timeout=15)
    if attempt.returncode != 1 or attempt.stdout or b"does not match" not in attempt.stderr:
        raise RuntimeError("The packaged launcher accepted an unreviewed application.")
    offline("hub", "forget", "Sample")
    if not source.exists() or len(offline("hub")["items"]) != 2:
        raise RuntimeError("Forgetting a reference must preserve the image.")
    panel = work / "hub"
    for screen in ("ios|1|0", "all|1|1\nlinux|Sample|Raw|Setup\nanomalous|Workspace|Machine|Setup\n"
                   "windows|Installer|ISO|Setup\nandroid|android-36/default/x86_64|SDK|Emulator\n"
                   "macos|Recovery|Reference|Mac required\nios|Phone|Reference|Mac required"):
        panel.write_text(screen, encoding="ascii")
        run("desk.native", runtime / "linux-nested.so", declaration, panel, "--hub-once")
    panel = work / "library"
    for rows in ([], items):
        labels = [f"{item['category']}|{Path(item['name']).stem}|raw|0.5 KiB|ready" for item in rows]
        panel.write_text("\n".join(["Library|1.5 TiB|all|1|0", *labels]), encoding="ascii")
        run("desk.native", runtime / "linux-nested.so", declaration, panel, "--library-once")
    panel.write_text("Library|1.5 TiB|iso|1|1\niso|Legacy|bios|128.0 MiB|ready\n"
                     "iso|Modern|uefi|1.2 GiB|ready\niso|Installer|both|1.4 GiB|ready\n"
                     "iso|Incomplete|-|-|unavailable", encoding="ascii")
    run("desk.native", runtime / "linux-nested.so", declaration, panel, "--library-once")
    # Page two exists only if the restored search finds all seven mixed-case labels.
    matches = [f"iso|Linux {i}|both|1.4 GiB|ready" for i in range(7)]
    for category in ("iso", "attach"):
        panel.write_text("\n".join([f"Library|1.5 TiB|{category}|2|1|nUX", *matches]), encoding="ascii")
        run("desk.native", runtime / "linux-nested.so", declaration, panel, "--library-once")
    setup = work / "setup"
    setup.write_text("anomalous|256|1|tcg|test.img|0.5 KiB|0|0|2|0|temporary|8|-|-|-|-|0", encoding="ascii")
    run("desk.native", runtime / "linux-nested.so", declaration, setup, "--setup-once")
    setup.write_text("iso|512|1|tcg|test.iso|2 MiB|0|0|2|0|temporary|8|-|-|-|-|0|uefi|uefi", encoding="ascii")
    run("desk.native", runtime / "linux-nested.so", declaration, setup, "--setup-once")
    setup.write_text("iso|512|1|tcg|test.iso|2 MiB|0|0|2|0|create|8|-|-|-|-|0|bios|both|qcow2", encoding="ascii")
    run("desk.native", runtime / "linux-nested.so", declaration, setup, "--setup-once")
    snapshot = "3|anomalous|256|1|tcg|running|none|0|-|off|AABBCCDDEE|1|temporary|desk|-|0"
    for suffix in ("", "|-|boot", "|-|shell", "|-|desktop", "|stream|workspace", "|-|halted"):
        panel.write_text(snapshot + suffix, encoding="ascii")
        run("desk.native", runtime / "linux-nested.so", declaration, panel, "--once")
    panel.write_text(snapshot + "|-|unknown", encoding="ascii")
    refused = subprocess.run([runtime / "desk.native", runtime / "linux-nested.so", declaration, panel, "--once"],
                             cwd=work, env=env, input=b"", capture_output=True, timeout=15)
    if refused.returncode != 1 or refused.stderr.strip() != b"Invalid guest report.":
        raise RuntimeError("The packaged desk did not reject an unknown guest report.")
    for view, transport in (("watch", "ready"), ("watch", "stream"), ("watch", "fallback"), ("compose", "stream")):
        panel.write_text(f"3|anomalous|256|1|tcg|running|none|0|-|off|AABBCCDDEE|1|temporary|{view}|12:01:02|2|"
                         + transport, encoding="ascii")
        run("desk.native", runtime / "linux-nested.so", declaration, panel, "--once")
    setup.write_text(f"anomalous|256|1|tcg|Test.fission-archive|0.5 KiB|0|0|1|0|archive|8|-|-|"
                     f"{digest[:32]}|{digest[32:]}|0|{saved['archive_bytes'] / 1024:.1f} KiB", encoding="ascii")
    run("desk.native", runtime / "linux-nested.so", declaration, setup, "--setup-once")
    for name, details in (("test.img", "temporary|8|-|-|-|-"),
                          ("Copy.fission-snapshot", f"snapshot|8|-|-|{digest[:32]}|{digest[32:]}"),
                          ("Recovered.fission", "saved|8|-|Machine restored.|-|-")):
        setup.write_text(f"anomalous|256|1|tcg|{name}|0.5 KiB|0|0|1|0|{details}|0", encoding="ascii")
        run("desk.native", runtime / "linux-nested.so", declaration, setup, "--setup-once")
    with setup.open("a", encoding="ascii") as record:
        record.write(f"|Test folder|2|1|1024|512|1|{usage['available_bytes']}")
    run("desk.native", runtime / "linux-nested.so", declaration, setup, "--setup-once")

    store = "Test catalogue"
    offline("cards", "init", store)
    proposed = offline("cards", "plan", store)
    offline("cards", "apply", store, "--approve", proposed["digest"])
    menu = offline("cards", "list", store)
    if (menu["revision"] != 1 or menu["artifact_sha256"] != proposed["artifact_sha256"]
            or menu["digest"] != proposed["digest"] or menu["divider"] != 500
            or menu["commands"] != list(COMMANDS)):
        raise RuntimeError("The packaged catalogue did not restore the reviewed overview.")
    # Exercise the catalogue path in the actual product, including builds
    # made without a model or a graphical session. Never fall back to direct
    # admission when the reviewed revision does not match.
    for action in ("status", "pause", "resume", "shutdown"):
        scope = f"{action} local.test agent test-session guest 1"
        wire = (f"issue {scope} 100 200 provider-binding review-tag\n"
                f"consume {scope} 110 1 provider-binding review-tag\n").encode("ascii")
        reply = run("approval.native", declaration, work / store, "1", menu["digest"],
                    menu["artifact_sha256"], data=wire)
        if reply != b"issued\nallowed review-tag 1\n":
            raise RuntimeError(f"Catalogue admission failed for {action}.")
    for action, revision in (("status", "2"), ("start", "1")):
        issue = f"issue {action} local.test agent test-session guest 1 100 200 provider-binding review-tag\n"
        if run("approval.native", declaration, work / store, revision, menu["digest"],
               menu["artifact_sha256"], data=issue.encode("ascii")) != b"denied\n":
            raise RuntimeError(f"Unexpected catalogue admission for {action} at revision {revision}.")
    panel = work / "catalogue"
    placement = f"1|{menu['artifact_sha256']}|500|{PACKAGE}.status|{PACKAGE}.lifecycle"
    for suffix in ("", "|browse"):
        panel.write_text(placement + suffix, encoding="ascii")
        run("desk.native", runtime / "linux-nested.so", declaration, panel, "--catalogue-once")

    history = work / "reviews"
    history.write_text("fission.history.v1 AABBCCDDEE local\nreview 2026-12-27 16:20:00 1 pause\ndenied\n",
                       encoding="ascii")
    history.chmod(0o600)
    report = offline("history", history)
    row, = report["entries"]
    if (row["decision"], row["outcome"], row["tag"]) != ("denied", "none", None):
        raise RuntimeError("Unexpected assistant history result.")
    panel.write_text("AABBCCDDEE|local\n2026-12-27 16:20:00|1|pause|denied|none", encoding="ascii")
    run("desk.native", runtime / "linux-nested.so", declaration, panel, "--history-once")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="new output directory in an existing parent")
    args = parser.parse_args()
    if not os.getenv("NIL_SDK"):
        parser.error("Set NIL_SDK to the flat Linux SDK with native tools.")
    sdk = Path(os.environ["NIL_SDK"]).resolve()
    if not planner_sdk(sdk) or not has_tools(sdk, "nilassembler", "nillinker"):
        parser.error("Set NIL_SDK to an installed NIL SDK with native tools. A source checkout cannot be used directly.")
    destination = args.prefix.absolute()
    if os.path.lexists(destination):
        parser.error("Choose a new output directory.")
    with tempfile.TemporaryDirectory(prefix=".fission-", dir=destination.parent) as temp:
        work = Path(temp)
        prefix = work / "prefix"
        build(prefix, work, sdk)
        check(prefix, work)
        if os.path.lexists(destination):
            raise RuntimeError("The output path is now in use.")
        prefix.rename(destination)
    print(f"Fission is ready in {destination}")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Fission packaging failed: {exc}")
