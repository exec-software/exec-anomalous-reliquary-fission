# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Discover installed SDK images and run one disposable, offline Android guest."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import re
import secrets
import select
import stat
import struct
import subprocess
import tempfile
from typing import BinaryIO

from bundle import _directory as _parent_directory


_MAX_APK = 512 * 1024**2
_SEALS = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL


@dataclass(frozen=True)
class PreparedApk:
    name: str
    size: int
    sha256: str
    _source: BinaryIO

    def reader(self):
        """Open a fresh cursor on the sealed copy, even if the build path changed."""
        fd = self._source.fileno()
        if (fcntl.fcntl(fd, fcntl.F_GET_SEALS) & _SEALS != _SEALS or os.fstat(fd).st_size != self.size
                or not re.fullmatch(r"[0-9a-f]{64}", self.sha256)):
            raise ValueError("Invalid Android application snapshot.")
        return open(f"/proc/self/fd/{fd}", "rb", buffering=0)


@contextmanager
def prepare_apk(path, expected=None):
    """Copy one regular APK into immutable memory before asking the operator."""
    path = Path(path).absolute()
    if path.suffix.lower() != ".apk" or ".." in path.parts or not path.name.isprintable():
        raise ValueError("Select a single local .apk file.")
    if expected is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("Use a 64-character SHA-256 digest.")
    with ExitStack() as stack:
        parent = stack.enter_context(_parent_directory(path.parent))
        ref = os.open(path.name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
        stack.callback(os.close, ref)
        before = os.fstat(ref)
        if not stat.S_ISREG(before.st_mode) or not 4 <= before.st_size <= _MAX_APK:
            raise ValueError("Select a regular APK of at most 512 MiB without symbolic links.")
        fd = os.memfd_create("fission-apk", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        copy = stack.enter_context(os.fdopen(fd, "w+b"))
        digest = hashlib.sha256()
        with open(f"/proc/self/fd/{ref}", "rb", buffering=0) as source:
            remaining = before.st_size
            while remaining:
                block = source.read(min(remaining, 1024**2))
                if not block:
                    raise ValueError("The APK changed during review.")
                copy.write(block)
                digest.update(block)
                remaining -= len(block)
            after = os.fstat(source.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ValueError("The APK changed during review.")
        copy.flush()
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, _SEALS)
        if os.pread(fd, 4, 0) != b"PK\x03\x04":
            raise ValueError("This file does not have an APK archive header.")
        if expected is not None and digest.hexdigest() != expected.lower():
            raise ValueError("The APK does not match the expected SHA-256 digest.")
        yield PreparedApk(path.name, before.st_size, digest.hexdigest(), copy)


_API = re.compile(r"android-[1-9][0-9]{0,2}")
_TAGS = ("default", "google_apis", "google_apis_playstore")
_AVD = "/home/.android/avd/Fission"
_TOOLS = (("emulator", "emulator"), ("platform-tools", "adb"))


def _sdk(sdk):
    if sdk is None:
        sdk = os.environ.get("ANDROID_HOME") or Path.home() / "Android/Sdk"
    return Path(sdk).expanduser()


def _directory(stack, name, parent=None):
    fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


def _regular(folder, name, *, executable=False):
    info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or not info.st_size:
        raise ValueError(f"Missing or invalid Android SDK file {name}.")
    if executable and not os.access(name, os.X_OK, dir_fd=folder, follow_symlinks=False):
        raise ValueError(f"Android SDK tool {name} is not executable.")


def _image(stack, root, image):
    parts = image.split("/") if isinstance(image, str) else []
    if (len(parts) != 3 or not _API.fullmatch(parts[0])
            or parts[1] not in _TAGS or parts[2] != "x86_64"):
        raise ValueError("Choose an exact installed Android x86_64 SDK image ID.")
    folder = root
    for name in ("system-images", *parts):
        folder = _directory(stack, name, folder)
    for name in ("system.img", "vendor.img", "ramdisk.img", "kernel-ranchu", "source.properties"):
        _regular(folder, name)
    fd = os.open("source.properties", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as stream:
        raw = stream.read(65537)
    expected = {"AndroidVersion.ApiLevel": parts[0][8:], "SystemImage.TagId": parts[1],
                "SystemImage.Abi": parts[2]}
    found = {}
    for line in raw.decode("utf-8").splitlines():
        key, _, value = line.partition("=")
        key = key.strip()
        if key in expected:
            if key in found:
                raise ValueError("Duplicate Android image metadata.")
            found[key] = value.strip()
    if len(raw) > 65536 or found != expected:
        raise ValueError("Android image metadata does not match the selected ID.")
    return folder


def images(sdk=None):
    """Read only the system image tree. Missing or incomplete installs are absent."""
    result = []
    with ExitStack() as stack:
        try:
            root = _directory(stack, _sdk(sdk))
            system = _directory(stack, "system-images", root)
            apis = sorted(name for name in os.listdir(system) if _API.fullmatch(name))
        except OSError:
            return ()
        for api in apis:
            for tag in _TAGS:
                image = f"{api}/{tag}/x86_64"
                with ExitStack() as candidate:
                    try:
                        _image(candidate, root, image)
                    except (ValueError, OSError):
                        continue
                    result.append(image)
    return tuple(result)


def _configuration(image):
    api, tag, abi = image.split("/")
    yield _AVD + ".ini", f"avd.ini.encoding=UTF-8\npath={_AVD}.avd\ntarget={api}\n"
    yield _AVD + ".avd/config.ini", f"""AvdId=Fission
avd.ini.displayname=Fission
abi.type={abi}
image.sysdir.1=system-images/{image}/
tag.id={tag}
hw.cpu.arch={abi}
hw.cpu.ncore=4
hw.lcd.width=720
hw.lcd.height=1280
hw.lcd.density=320
hw.ramSize=2048
hw.gpu.enabled=yes
hw.gpu.mode=software
hw.keyboard=yes
hw.audioInput=no
hw.audioOutput=no
hw.camera.front=none
hw.camera.back=none
hw.sdCard=no
showDeviceFrame=no
skin.dynamic=yes
skin.name=720x1280
disk.dataPartition.size=6G
fastboot.forceColdBoot=yes
"""


# This fixed probe runs inside the new PID and network namespaces only. The
# private init tears down adb and the emulator as soon as the probe exits.
_VERIFY = """
import subprocess, sys, time
adb = "/sdk/platform-tools/adb"
subprocess.run([adb, "start-server"], check=True, timeout=15)
guest = subprocess.Popen(sys.argv[1:])
while guest.poll() is None:
    time.sleep(1)
    try:
        ready = subprocess.run([adb, "-s", "emulator-5554", "shell", "getprop", "sys.boot_completed"],
                               capture_output=True, timeout=5)
    except subprocess.TimeoutExpired:
        continue
    if ready.returncode == 0 and ready.stdout.strip() == b"1" and guest.poll() is None:
        sys.exit(0)
sys.exit(1)
"""


@contextmanager
def _child(command, *, stdout=subprocess.DEVNULL, **options):
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stdout,
                               stderr=subprocess.DEVNULL, **options)
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)


def _display(stack):
    # Qt syncs its clipboard to its X server. Give it a new server with a
    # private cookie and expose only that server's filesystem socket.
    display = os.getenv("DISPLAY", "")
    if not re.fullmatch(r":[0-9]+(?:\.[0-9]+)?", display):
        raise RuntimeError("The Android window needs a local X11 or XWayland display.")
    directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="fission-android-"))
    authority = Path(directory) / "Xauthority"
    protocol = b"MIT-MAGIC-COOKIE-1"
    authority.write_bytes(struct.pack(">HHHH", 65535, 0, 0, len(protocol)) +
                          protocol + struct.pack(">H", 16) + secrets.token_bytes(16))
    env = {"DISPLAY": display, "HOME": directory, "PATH": os.defpath,
           "XAUTHORITY": os.getenv("XAUTHORITY") or str(Path.home() / ".Xauthority")}
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as incoming:
        with os.fdopen(writer, "wb"):
            server = stack.enter_context(_child(
                ["/usr/bin/Xephyr", "-displayfd", str(writer), "-auth", str(authority),
                 "-screen", "560x800", "-noreset", "-nolisten", "tcp", "-no-host-grab",
                 "-title", "Fission Android"], pass_fds=(writer,), env=env))
        number = os.read(reader, 32) if select.select([incoming], [], [], 10)[0] else b""
    if not re.fullmatch(rb"[0-9]{1,5}\n", number) or server.poll() is not None:
        raise RuntimeError("Could not start a private Android display with Xephyr.")
    number = number.strip().decode("ascii")
    socket = f"/tmp/.X11-unix/X{number}"
    return server, ["--ro-bind", socket, socket, "--ro-bind", str(authority), "/tmp/xauth",
                    "--setenv", "DISPLAY", ":" + number, "--setenv", "XAUTHORITY", "/tmp/xauth",
                    "--setenv", "QT_QPA_PLATFORM", "xcb"]


def _sandbox(stack, sdk, image):
    root = _directory(stack, _sdk(sdk))
    mounts = {f"/sdk/system-images/{image}": _image(stack, root, image)}
    for folder, tool in _TOOLS:
        fd = _directory(stack, folder, root)
        _regular(fd, tool, executable=True)
        mounts["/sdk/" + folder] = fd
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise RuntimeError("Android x86_64 needs read and write access to /dev/kvm.")
    # Loopback, process table, tmpfs and device tree all belong to this run.
    command = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
               "--setenv", "HOME", "/home", "--setenv", "PATH", "/usr/bin:/bin",
               "--setenv", "ANDROID_SDK_ROOT", "/sdk", "--setenv", "ANDROID_HOME", "/sdk",
               "--setenv", "XDG_RUNTIME_DIR", "/home/run", "--setenv", "TMPDIR", "/home/tmp",
               "--setenv", "LANG", "C.UTF-8", "--setenv", "ANDROID_AVD_HOME", "/home/.android/avd"]
    for path in ("/usr", "/etc/ld.so.cache", "/etc/fonts", "/etc/localtime", "/sys/devices/system/cpu"):
        command.extend(["--ro-bind", path, path])
    command.extend(["--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
                    "--symlink", "usr/bin", "/bin", "--dev", "/dev", "--dev-bind", "/dev/kvm", "/dev/kvm",
                    "--proc", "/proc", "--tmpfs", "/tmp", "--size", str(8 << 30), "--tmpfs", "/home",
                    "--dir", "/home/run", "--dir", "/home/tmp", "--dir", _AVD + ".avd", "--chdir", "/home"])
    fds = []
    for path, contents in _configuration(image):
        source = stack.enter_context(tempfile.TemporaryFile())
        source.write(contents.encode("ascii"))
        source.seek(0)
        fds.append(source.fileno())
        command.extend(["--file", str(source.fileno()), path])
    for destination, fd in mounts.items():
        fds.append(fd)
        command.extend(["--ro-bind-fd", str(fd), destination])
    return command, tuple(fds)


_DEPLOY_ERRORS = {
    40: "The private copy of the APK did not match the reviewed build.",
    41: "Android did not finish booting for application deployment.",
    42: "Android could not verify a new application. Select one signed, compatible, single APK.",
    43: "Android did not confirm a launcher activity for this application.",
}


def _deployment(stack, command, fds, apk, verify, timeout):
    if type(apk) is not PreparedApk:
        raise ValueError("Review an APK before deployment.")
    application = stack.enter_context(apk.reader())
    worker = stack.enter_context(Path(__file__).with_name("android_device.py").open("rb"))
    for source, destination in ((application, "/run/application.apk"), (worker, "/run/deploy.py")):
        command.extend(["--ro-bind-data", str(source.fileno()), destination])
    command.extend(["/usr/bin/python3", "-I", "-B", "/run/deploy.py",
                    "verify" if verify else "run", str(timeout), apk.sha256])
    return (*fds, application.fileno(), worker.fileno())


def _result(stream, *, allow_cancel=False):
    data = stream.read(257)
    if allow_cancel and data == b"":
        return None
    if (len(data) > 256 or
            not re.fullmatch(rb"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+\n", data)):
        raise RuntimeError("Android did not confirm which application started.")
    return data[:-1].decode("ascii")


def launch(image, *, sdk=None, verify=False, timeout=300, apk=None):
    """Run the operator's selection until window close, or prove a bounded cold boot."""
    if type(timeout) is not int or not 1 <= timeout <= 600:
        raise ValueError("Choose a verification timeout from 1 through 600 seconds.")
    with ExitStack() as stack:
        command, fds = _sandbox(stack, sdk, image)
        if not verify:
            server, display = _display(stack)
            command.extend(display)
        if apk is not None:
            fds = _deployment(stack, command, fds, apk, verify, timeout)
        elif verify:
            command.extend(["/usr/bin/python3", "-I", "-B", "-c", _VERIFY])
        command.extend(["/sdk/emulator/emulator", "-avd", "Fission", "-port", "5554", "-cores", "4",
                        "-accel", "on", "-gpu", "software", "-feature", "-ModemSimulator",
                        "-no-metrics", "-no-snapshot", "-no-audio",
                        "-camera-back", "none", "-camera-front", "none"])
        if verify:
            command.extend(["-no-window", "-no-boot-anim"])
        output = subprocess.PIPE if apk is not None else subprocess.DEVNULL
        window_closed = False
        with _child(command, pass_fds=fds, env={"PATH": os.defpath}, stdout=output) as guest:
            if apk is not None:
                stack.callback(guest.stdout.close)
            if verify:
                try:
                    guest.wait(timeout=timeout if apk is None else timeout + 300)
                except subprocess.TimeoutExpired:
                    raise RuntimeError("Timed out waiting for Android verification.") from None
            else:
                while guest.poll() is None:
                    if server.poll() is not None:
                        window_closed = True
                        break
                    try:
                        guest.wait(timeout=0.25)
                    except subprocess.TimeoutExpired:
                        continue
        # Stop the namespace before draining its bounded report. Closing
        # Xephyr must preserve an already-confirmed start and distinguish
        # a cancelled cold boot from a successful deployment.
        if not verify and not window_closed:
            window_closed = server.poll() is not None
        if apk is not None and guest.returncode in _DEPLOY_ERRORS and not window_closed:
            raise RuntimeError(_DEPLOY_ERRORS[guest.returncode])
        if guest.returncode and not window_closed:
            raise RuntimeError("Android stopped unexpectedly. Check the SDK, KVM and bubblewrap support.")
        if apk is not None:
            return _result(guest.stdout, allow_cancel=window_closed)
