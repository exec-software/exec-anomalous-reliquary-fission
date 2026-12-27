# 0012 · Remember resources only on the operator's request

Accepted for the Linux development build on 2026-12-27.

A saved machine can carry its own optional, private Dimension settings
store in a sibling of its disk named `preferences`. Old machines have
no store. Reading an unconfigured machine leaves it that way. A reset
returns to the Ny profile defaults. A damaged store is an error and
must never cause an implicit rewrite. Recovery of the disk stays
independent of the settings service.

The trusted host binds one preference under `org.anomalous.fission`,
module `org.anomalous.fission.host`, context `machine`, key `resources`.
Each machine has a separate store. The one record contains either
`defaults` or a canonical memory size in MiB, vCPU count and acceleration
preference separated by colons. A single versioned update keeps these
values together. Ny checks the resource bounds on every launch.

Automatic acceleration chooses KVM where available and TCG otherwise.
The operator may prefer TCG. Requiring KVM remains a per-launch option.
Explicit launch flags override just their own field. Setup edits alone
never change the saved record. Saving defaults and resetting them are
local operator actions. No guest verb or assistant grant can perform
either action.

Keep paths, console visibility, theme, model choice, approvals and
attached media out of the record. Keep the existing disk descriptor
unchanged. Disk snapshots and restored machines do not inherit preferences.
An ordinary image never acquires settings.

Verify by reopening a machine after closing the application, overriding
one field for one boot, observing the running guest's resources, resetting
and reopening. Test stale versions, concurrent use, failed writes and a
damaged store. Check isolation between machines and after recovery.
