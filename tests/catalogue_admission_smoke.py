# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Race a real packaged inventory writer against a simulated QMP monitor."""

from dataclasses import replace
import fcntl
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import Mock


def exercise(prefix, base):
    library = prefix / "lib/fission"
    sys.path.insert(0, str(library / "code"))
    from catalogue import catalogue, opening
    from desk import Desk, now_ms
    from history import recording, read_history
    from provider import Session

    store = base / "Catalogue"
    command = [library / "runtime/approval.native", library / "code/fission.nildata"]
    catalogue(prefix, store, "init")

    def publish(withdraw=False):
        plan = catalogue(prefix, store, "plan", withdraw=withdraw)
        return catalogue(prefix, store, "apply", approve=plan.digest, withdraw=withdraw)

    def attempt(name, plan_hook, effect_hook, expected):
        # The worker and provider guard run unchanged. The two hooks expose
        # the exact intervals before the guard and during the monitor call.
        registration = opening(prefix, store)
        log = base / name
        calls = []
        guest = Session.__new__(Session)
        guest.incarnation = "private-provider"
        guest.process = Mock()
        guest.process.poll.return_value = None
        guest.monitor = Mock()

        def monitor(op):
            if op == "query-status":
                return {"status": "paused" if calls else "running"}
            if op != "stop":
                raise RuntimeError(f"Unexpected provider command {op}")
            effect_hook()
            calls.append(op)

        def planner(verb, state, action):
            if (verb, state, action) != ("transition", "running", "pause"):
                raise RuntimeError("Unexpected transition")
            row, = read_history(log).entries
            if row.outcome != "unconfirmed" or not row.tag:
                raise RuntimeError("Planning preceded the checked receipt")
            plan_hook()
            return {"expected": "paused"}

        guest.monitor.execute.side_effect = monitor
        guest.planner = planner
        with recording(log, "local") as recorder:
            desk = Desk(guest, command, False, Mock(), lambda: True, lambda: False,
                        model=Mock(), recorder=recorder, registration=registration)
            desk.state = "running"
            desk.offer("pause")
            desk.review = replace(desk.review, expires=now_ms() + 20000)
            desk.input(f"{desk.revision} allow".encode("ascii"))
        row, = read_history(log).entries
        if (row.decision != "allowed" or not row.tag or row.outcome != expected
                or calls != (["stop"] if expected == "completed" else [])):
            raise RuntimeError(f"Incorrect outcome for {name}: {row.outcome}, calls {calls}")
        return desk

    def nothing():
        pass

    publish()
    old = attempt("reinstalled", publish, nothing, "blocked")
    if not old.withdrawn:
        raise RuntimeError("Reinstalling an identical package kept the old assistant active.")

    version = prefix / "share/doc/fission/version"
    original = version.read_bytes()
    changed = attempt("changed", lambda: version.write_bytes(original + b"\n"), nothing, "blocked")
    version.write_bytes(original)
    if not changed.withdrawn or changed.check_registration():
        raise RuntimeError("Restoring the old package reconnected a retired assistant.")

    with (store / "inventory.lock").open("rb") as competing:
        def busy():
            fcntl.flock(competing, fcntl.LOCK_EX | fcntl.LOCK_NB)

        refused = attempt("busy", busy, nothing, "blocked")
        if refused.withdrawn:
            raise RuntimeError("Temporary contention permanently retired the registration.")

    removal = catalogue(prefix, store, "plan", withdraw=True)
    held = []

    def try_withdraw():
        try:
            catalogue(prefix, store, "apply", approve=removal.digest, withdraw=True)
        except ValueError as exc:
            if "Cannot open the Fission inventory" not in str(exc):
                raise
            held.append(True)
        else:
            raise RuntimeError("A withdrawal interleaved with the provider operation.")

    live = attempt("locked", nothing, try_withdraw, "completed")
    if held != [True] or live.withdrawn:
        raise RuntimeError("The dispatch did not own the reviewed installation.")
    catalogue(prefix, store, "apply", approve=removal.digest, withdraw=True)
    live.observe()
    if not live.withdrawn:
        raise RuntimeError("The stale assistant survived the next observation.")
    print("Rechecked installation after planning and serialized the monitor effect with Dimension.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        package = folder / "Fission"
        shutil.copytree(Path(sys.argv[1]).resolve(), package, symlinks=True)
        exercise(package, folder)
