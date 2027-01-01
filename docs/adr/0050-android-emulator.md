# 0050 · Start a disposable Android SDK guest

Accepted for the hosted Linux desktop on 2027-01-01.

## Problem

An Android SDK system image is a set of partitions, a kernel and
device metadata. Opening one partition as a PC disk does not recreate
the target phone. Reusing a developer's Android Virtual Device (AVD)
would also expose its data, debug connections and clipboard.

## Decision

List installed images from `ANDROID_HOME/system-images`, falling back to
`~/Android/Sdk/system-images`. Use the exact SDK-relative ID, for example
`android-36/google_apis/x86_64`. Accept numeric API levels with the
`default`, `google_apis` and `google_apis_playstore` tags and an x86_64 ABI.
Require matching metadata, a kernel, ramdisk, system and vendor images.
Reopen without following links and repeat these checks on launch. Treat
the selected SDK and its executable code as trusted host software.

Require an explicit disposable launch. Give the official Android Emulator
a new AVD with four virtual CPUs, 2 GiB of memory, KVM and software graphics.
Use bubblewrap to isolate processes, network, mounts and IPC. Map the
selected image and tools read-only from pinned directories. Create a fresh
home on an 8 GiB tmpfs. Leave the developer's AVDs, debug keys, desktop
sockets, cameras, audio devices and storage outside the namespace.
Android's console, ADB and gRPC endpoints stay on its private network,
which has only loopback. Do not fall back to running on the host.

For a window, run Qt on a dedicated Xephyr display with a new cookie and
host grabbing disabled. Pass only its socket and cookie into the namespace.
Closing the device or the outer window ends the run. For verification,
start a private ADB server inside the same namespace and read only
`sys.boot_completed` from `emulator-5554`. Require a successful read of
`1` with the emulator still running. End the namespace after verification,
on failure or after the five-minute default timeout.

## Tradeoffs

This path needs a Linux x86_64 host, KVM access, a merged `/usr`, system
Python 3, bubblewrap with `--ro-bind-fd` and working user and network
namespaces. Install the Android Emulator, Platform Tools and a supported
image separately. Windows need Xephyr and a local X11 or XWayland display.
Cold boots and software graphics can be slow. The tmpfs limit applies
to the temporary home only. It does not reserve memory for the guest.
SDK inspection checks layout and identity fields, not publisher signatures
or OS compatibility. App data disappears at exit. Networking, clipboard
exchange with the host, saved AVDs, host debugging and assistant control
are outside this launch mode.

## Verification

Run `python3 -I -B tests/test_android.py`. From a private home with
`ANDROID_HOME` set to a trusted SDK, run the following with an installed ID.

```sh
./fission android list
./fission android verify android-36/google_apis/x86_64 --disposable
./fission android run android-36/google_apis/x86_64 --disposable
```

Check for an explicit boot completion result. Repeat without
`--disposable` and with a malformed ID and require refusal before launch.
Use a private X server to reach the launcher, swipe to the app drawer
and move the pointer outside. Compare independent clipboard selections
on both displays. Check the guest process has a different network
namespace with only loopback. Close the window and check the processes,
display cookie and temporary guest are gone. Repeat with a short
verification timeout and confirm no new AVD appeared in the host home.
