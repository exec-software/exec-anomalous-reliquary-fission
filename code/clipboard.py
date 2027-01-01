# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""One private SPICE guest-agent port, limited to new UTF-8 clipboard copies."""

import socket
import struct
import sys

# spice-protocol, spice/vd_agent.h. No primary selection, file, monitor,
# audio or input capabilities. One connection belongs to one QEMU process.
CHUNK = struct.Struct("<II")
HEADER = struct.Struct("<IIQI")
DATA, CAPS, GRAB, REQUEST, RELEASE = 4, 6, 7, 8, 9
DEMAND, SELECTION = 1 << 5, 1 << 6
TEXT = struct.pack("<I", 1)
ZERO = bytes(4)
LIMIT = 256 * 1024


def packets(kind, payload):
    data = HEADER.pack(1, kind, 0, len(payload)) + payload
    for offset in range(0, len(data), 2048):
        part = data[offset:offset + 2048]
        yield CHUNK.pack(1, len(part)) + part


def plain(data):
    if not data or len(data) > LIMIT or b"\0" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


class Peer:
    def __init__(self, send, publish):
        self.send = send
        self.publish = publish
        self.wire = bytearray()
        self.message = bytearray()
        self.ready = False
        self.generation = 0
        self.pending = None
        self.latest = None
        self.offered = self.echo = None

    def feed(self, data):
        self.wire.extend(data)
        while len(self.wire) >= CHUNK.size:
            port, size = CHUNK.unpack_from(self.wire)
            # Linux spice-vdagentd can return a whole message in one
            # chunk even though clients send at most 2048 bytes per chunk.
            if port != 1 or not 0 < size <= HEADER.size + LIMIT + 8:
                raise ValueError("invalid clipboard chunk")
            end = CHUNK.size + size
            if len(self.wire) < end:
                return
            self.message.extend(self.wire[CHUNK.size:end])
            del self.wire[:end]
            while len(self.message) >= HEADER.size:
                version, kind, _, length = HEADER.unpack_from(self.message)
                if version != 1 or length > LIMIT + 8:
                    raise ValueError("invalid clipboard message")
                total = HEADER.size + length
                if len(self.message) < total:
                    break
                payload = bytes(self.message[HEADER.size:total])
                del self.message[:total]
                self.receive(kind, payload)

    def changed(self):
        self.generation += 1
        self.latest = None
        if self.offered is not None:
            self.offered = None
            self.send(RELEASE, ZERO)
        return self.generation

    def copied(self, generation, data):
        if not self.ready or generation != self.generation:
            return
        echo, self.echo = self.echo, None
        if data != echo and plain(data):
            self.offered = data
            self.send(GRAB, ZERO + TEXT)

    def receive(self, kind, data):
        if kind == CAPS:
            if len(data) < 8 or len(data) % 4:
                raise ValueError("invalid clipboard capabilities")
            request, flags = struct.unpack_from("<II", data)
            self.generation += 1
            self.pending = self.latest = self.offered = self.echo = None
            self.ready = flags & (DEMAND | SELECTION) == DEMAND | SELECTION
            if request:
                self.send(CAPS, struct.pack("<II", 0, DEMAND | SELECTION))
            return
        if not self.ready or data[:4] != ZERO:
            return
        body = data[4:]
        if kind == GRAB and len(body) % 4 == 0:
            self.generation += 1
            self.offered = None
            self.latest = self.generation if (1,) in struct.iter_unpack("<I", body) else None
            if self.pending is None and self.latest is not None:
                self.pending = self.latest
                self.send(REQUEST, ZERO + TEXT)
        elif kind == DATA:
            pending, self.pending = self.pending, None
            if pending == self.generation and body[:4] == TEXT and plain(body[4:]):
                self.echo = body[4:]
                self.publish(self.echo.decode("utf-8"))
            elif pending is not None and pending != self.generation and self.latest == self.generation:
                # Replies have no sequence number. Drain the old request
                # before asking for the newest of several rapid copies.
                self.pending = self.latest
                self.send(REQUEST, ZERO + TEXT)
        elif kind == RELEASE and not body:
            self.generation += 1
            self.latest = None
        elif kind == REQUEST and body == TEXT:
            self.send(DATA, ZERO + (TEXT + self.offered if self.offered else ZERO))


def run(channel):
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    if not Gtk.init_check()[0]:
        raise RuntimeError("clipboard needs a local display")
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    utf8 = Gdk.Atom.intern("UTF8_STRING", False)
    channel.settimeout(1)

    def send(kind, payload):
        channel.sendall(b"".join(packets(kind, payload)))

    peer = Peer(send, lambda text: clipboard.set_text(text, -1))

    def copied(_clipboard, selection, generation):
        try:
            if 0 < selection.get_length() <= LIMIT and selection.get_data_type() == utf8:
                peer.copied(generation, selection.get_data())
        except (OSError, ValueError):
            Gtk.main_quit()

    def changed(_clipboard, _event):
        try:
            if peer.ready:
                clipboard.request_contents(utf8, copied, peer.changed())
        except (OSError, ValueError):
            Gtk.main_quit()

    def read(_fd, _condition):
        try:
            block = channel.recv(8192)
            if block:
                peer.feed(block)
                return True
        except (OSError, ValueError):
            pass
        Gtk.main_quit()
        return False

    clipboard.connect("owner-change", changed)
    GLib.io_add_watch(channel.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, read)
    send(CAPS, struct.pack("<II", 1, DEMAND | SELECTION))
    print("ready", flush=True)
    Gtk.main()


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as connection:
        run(connection)
