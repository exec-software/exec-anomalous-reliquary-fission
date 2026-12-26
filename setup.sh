#!/bin/sh
# setup.sh — the one script a fresh execute-startkit clone runs.
#
# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
#
# The layout (docs are in djinn-hoard, which is the gospel):
#
#   .execute/
#   ├── djinn.an           the built tool, installed at the root of .execute
#   │                      (.an: Anomalous has no file extensions; the tool
#   │                      is an embedded VM, so the extension is the same
#   │                      on every OS)
#   ├── djinn/             Djinn's in-source working folder; all code in code/
#   ├── djinn-hoard/       the gospel documents: canon, standards, prompts,
#   │                      templates, profiles.  Everything conforms to this.
#   ├── djinn-runtime/     compiled support applications, versioned.  Support
#   │                      tools are cloned into void, built, and installed
#   │                      here, organized and versioned.  The Enigma
#   │                      databases live under runtime/warehouse.
#   ├── djinn-void/        the void: temp clones, scratch, trash.  Never canon.
#   ├── djinn-templates/   what djinn.an generates from the hoard templates
#   └── djinn-licensing/   licensing artifacts djinn.an produces
#
# Failure rule, earned the hard way: if a step cannot be completed, report a
# partial bootstrap, name the missing step, and exit non-zero.  This script
# never prints "ready" and then points at a tool that does not exist.

set -u

# The starter has already been named. Accept its original bootstrap command
# on a repeat run, without creating a second project manifest.
debug_mode=no
while [ "$#" -gt 0 ]; do
    case "$1" in
        --debug) debug_mode=yes ;;
        --name=fission) ;;
        --name)
            if [ "${2:-}" != fission ]; then
                printf 'Expected --name fission for this checkout.\n' >&2
                exit 2
            fi
            shift ;;
        *) printf 'Usage: ./setup.sh [--debug] [--name fission]\n' >&2; exit 2 ;;
    esac
    shift
done

root="$(cd -- "$(dirname -- "$0")" && pwd)"
exec_dir="$root/.execute"
missing=""

step()  { printf '  ..   %s\n' "$1"; }
ok()    { printf '  ok   %s\n' "$1"; }
warn()  { printf '  --   %s\n' "$1"; }
fail()  { printf '  FAIL %s\n' "$1"; missing="$missing $1"; }
note()  { if [ "$debug_mode" = yes ]; then printf '  [debug] %s\n' "$1"; fi; }

printf '\nExecute bootstrap — %s\n' "$(basename -- "$root")"
printf -- '------------------------------------------------\n'

# 1. The runtime areas ship with the repo, each carrying a placeholder keep
#    file — they are NOT generated here.  Setup only verifies they exist, and
#    says so honestly when one is missing.  (djinn-hoard and djinn-runtime are
#    checked below / are real content, not placeholders.)
for area in djinn-void djinn-templates djinn-licensing djinn-api djinn-archive \
            djinn-runtime/audits djinn-runtime/logs djinn-runtime/warehouse; do
    if [ -d "$exec_dir/$area" ]; then
        ok "runtime area .execute/$area"
    else
        fail "runtime area .execute/$area is missing (ships with the repo — was it deleted?)"
    fi
done

# 2. The hoard is the single source of truth — the gospel.  Everything,
#    including Djinn itself and every sandbox project, conforms to the files
#    already in djinn-hoard.  If it is gone, nothing can be trusted, so fail.
hoard="$exec_dir/djinn-hoard"
if [ -d "$hoard" ]; then
    ok "hoard present (the gospel): .execute/djinn-hoard"
    # Conformance check: corp docs that exist in both places must match.
    for doc in "$hoard"/*.md; do
        [ -f "$doc" ] || continue
        name="$(basename -- "$doc")"
        if [ -f "$root/docs/$name" ]; then
            if cmp -s "$doc" "$root/docs/$name"; then
                note "hoard conforms: docs/$name"
            else
                warn "docs/$name differs from the hoard copy — hoard wins; reconciled"
                cp -- "$doc" "$root/docs/$name"
            fi
        fi
    done
else
    fail "djinn-hoard is missing — the single source of truth is gone"
fi

# 3. The vault placeholder: sealed Enigma store directory; keys never commit.
if [ ! -e "$exec_dir/djinn-runtime/warehouse/.gitkeep" ]; then
    : > "$exec_dir/djinn-runtime/warehouse/.gitkeep" 2>/dev/null \
        && ok "warehouse placeholder" || warn "warehouse placeholder not written"
fi

# 4. Audit the bootstrap itself — the audit trail starts at birth.
audit="$exec_dir/djinn-runtime/audits/bootstrap-$(date -u +%Y%m%dT%H%M%SZ).nildata"
if printf 'schema is "execute.audit.v1"\nevent is "bootstrap"\nproject is "%s"\nstamp is "%s"\n' \
        "$(basename -- "$root")" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$audit" 2>/dev/null; then
    ok "audit trail entry written"
else
    warn "could not write the audit entry (continuing)"
fi

# 5. Djinn.  Source lives in .execute/djinn/code; the exe installs to
#    .execute/djinn.an.  If the code is not written yet, say so plainly.
if [ -d "$exec_dir/djinn/code" ] && [ -n "$(ls -A "$exec_dir/djinn/code" 2>/dev/null)" ]; then
    step "djinn code present; build is Djinn's own job once it exists"
    if [ -x "$exec_dir/djinn.an" ]; then
        ok "djinn.an installed"
    else
        warn "djinn code present but djinn.an is not built yet"
    fi
else
    warn "djinn/code is empty: the tool is not written yet (nothing is built beyond the scaffold)"
fi

# 6. Report honestly.
printf -- '------------------------------------------------\n'
if [ -n "$missing" ]; then
    printf 'PARTIAL BOOTSTRAP.  Missing:%s\n' "$missing"
    printf 'Fix the above, then re-run ./setup.sh\n\n'
    exit 1
fi

if [ ! -f "$root/djinn.fission.nildata" ] || [ ! -f "$root/nil.project.nildata" ]; then
    fail 'missing Fission project manifest'
    exit 1
fi
if [ ! -x "$exec_dir/djinn.an" ]; then
    fail 'missing executable .execute/djinn.an'
    exit 1
fi
ok 'Fission project and runtime layout ready'
printf '\nNext: .execute/djinn.an inspect\n\n'
