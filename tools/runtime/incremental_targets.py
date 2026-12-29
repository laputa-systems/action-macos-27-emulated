#!/usr/bin/env python3
"""Ninja targets to rebuild for an incremental fork-runtime candidate.

Compares the baseline fork commit and the candidate commit of the Darling superproject, maps
the changed paths to the Ninja `all` targets of the build directories that build and install
them, and refuses anything outside the mapped directories: such a change needs an explicit
--targets list or a full build.

A change inside a submodule (the superproject diff only shows the gitlink path) is resolved in
the submodule checkout: the changed submodule paths are checked against the directories the
submodule contributes to the build.
"""

import argparse
import subprocess
import sys

# Direct superproject paths -> Ninja target of the build directory that builds and installs them.
# The directories are the ones add_subdirectory()-ed under src/ (`<dir>/all` is the Ninja
# per-directory target; building it relinks only that directory's binaries and its deps).
MAPPED = (
    ("src/external/xnu/darling/src/libsystem_kernel/", "src/external/xnu/darling/src/libsystem_kernel/all"),
    ("src/external/xnu/libkern/kxld/", "src/external/xnu/libkern/kxld/all"),
    ("src/launchd/", "src/launchd/all"),
    ("src/startup/mldr/", "src/startup/mldr/all"),
    ("src/external/libpthread/", "src/external/libpthread/all"),
    ("src/external/libc/", "src/external/libc/all"),
    ("src/external/libm/", "src/external/libm/all"),
    ("src/external/libplatform/", "src/external/libplatform/all"),
    ("src/external/darling/src/", None),  # placeholder that never matches; see SUBMODULE_DIRS
    # libkqueue's build definition (the ppoll hint and declaration) lives in the superproject
    ("src/CMakeLists.txt", "src/external/libkqueue/all"),
    ("src/libkqueue_ppoll.h", "src/external/libkqueue/all"),
)

# Paths whose change also requires rebuilding a target that compiles the changed sources/headers:
# - the SDK's darling/emulation/... headers are symlinks into the xnu submodule's
#   libsystem_kernel/emulation/include, and libkqueue includes them (kq_fd.h -> common/internal_fd.h);
# - dyld statically links system_kernel_static64, built from the same emulation sources
#   (emulation_dyld objects), so its copy of the fd translation, vchroot and path code must be
#   relinked whenever libsystem_kernel changes;
# - libkqueue is linked into libsystem_kernel.dylib as object files, so a change inside it (or to
#   its build definition: the superproject CMake files and src/libkqueue_ppoll.h) must relink
#   libsystem_kernel as well.
EXTRA_TARGETS = (
    ("src/external/xnu/darling/src/libsystem_kernel/", "src/external/dyld/all"),
    ("src/external/xnu/darling/src/libsystem_kernel/emulation/include/", "src/external/libkqueue/all"),
    ("src/external/libkqueue/", "src/external/xnu/darling/src/libsystem_kernel/all"),
    ("src/CMakeLists.txt", "src/external/xnu/darling/src/libsystem_kernel/all"),
    ("src/libkqueue_ppoll.h", "src/external/xnu/darling/src/libsystem_kernel/all"),
)

# Direct superproject paths that are not part of the installed runtime (tests, docs): no target.
# `.gitmodules` only records submodule URLs: the build follows the gitlink commits, which are mapped
# through SUBMODULE_DIRS.
IGNORED_PREFIXES = ("tests/",)

# Submodule gitlink path -> {submodule path prefix: Ninja target}.
SUBMODULE_DIRS = {
    "src/external/xnu": {
        "darling/src/libsystem_kernel/": "src/external/xnu/darling/src/libsystem_kernel/all",
        "libkern/kxld/": "src/external/xnu/libkern/kxld/all",
    },
    "src/external/darlingserver": {"": "src/external/darlingserver/all"},
    "src/external/libpthread": {"": "src/external/libpthread/all"},
    "src/external/libc": {"": "src/external/libc/all"},
    "src/external/libm": {"": "src/external/libm/all"},
    "src/external/libplatform": {"": "src/external/libplatform/all"},
    "src/external/dyld": {"": "src/external/dyld/all"},
    "src/external/libkqueue": {"": "src/external/libkqueue/all"},
}


def git(repo, *args, check=True):
    proc = subprocess.run(["git", "-C", repo, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if check and proc.returncode != 0:
        raise SystemExit("git -C %s %s failed: %s" % (repo, " ".join(args), proc.stderr.strip()[:300]))
    return proc


def gitlink(repo, commit, path):
    proc = git(repo, "ls-tree", commit, path, check=False)
    for line in proc.stdout.splitlines():
        meta, name = line.split("\t", 1)
        mode, kind, sha = meta.split()
        if mode == "160000" and name == path:
            return sha
    return None


def submodule_targets(darling, path, baseline, fork):
    rules = SUBMODULE_DIRS[path]
    old = gitlink(darling, baseline, path)
    new = gitlink(darling, fork, path)
    if old is None or new is None:
        raise SystemExit("incremental: %s is not a submodule gitlink at both commits" % path)
    sub = "%s/%s" % (darling, path)
    if git(sub, "cat-file", "-e", old + "^{commit}", check=False).returncode != 0:
        # The submodule checkout is shallow (depth 1): fetch the baseline commit from its remote.
        if git(sub, "fetch", "-q", "--depth", "1", "origin", old, check=False).returncode != 0:
            raise SystemExit("incremental: cannot fetch baseline submodule commit %s of %s" % (old, path))
    diff = git(sub, "diff", "--name-only", old, new).stdout.splitlines()
    targets = set()
    unmapped = []
    for subpath in diff:
        for prefix, target in rules.items():
            if subpath.startswith(prefix):
                targets.add(target)
                break
        else:
            unmapped.append(subpath)
    return targets, unmapped, diff


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--darling", required=True, help="path to the Darling superproject checkout")
    ap.add_argument("--baseline-sha", required=True)
    ap.add_argument("--fork-sha", required=True)
    ap.add_argument("--targets", default="", help="explicit space-separated Ninja targets (no derivation)")
    args = ap.parse_args()

    if args.targets:
        print(args.targets)
        return 0

    changed = git(args.darling, "diff", "--name-only", args.baseline_sha, args.fork_sha).stdout.splitlines()
    if not changed:
        sys.stderr.write("incremental: no changed paths between %s and %s\n" % (args.baseline_sha, args.fork_sha))
        return 1
    targets = set()
    unmapped = []
    for path in changed:
        mapped = False
        for prefix, target in MAPPED:
            if target and path.startswith(prefix):
                targets.add(target)
                mapped = True
                break
        if mapped:
            for prefix, target in EXTRA_TARGETS:
                if path.startswith(prefix):
                    targets.add(target)
            continue
        if any(path.startswith(prefix) for prefix in IGNORED_PREFIXES):
            continue
        if path == ".gitmodules":
            continue
        if path in SUBMODULE_DIRS:
            sub_targets, sub_unmapped, diff = submodule_targets(args.darling, path, args.baseline_sha, args.fork_sha)
            targets |= sub_targets
            for subpath in diff:
                for prefix, target in EXTRA_TARGETS:
                    if (path + "/" + subpath).startswith(prefix):
                        targets.add(target)
            unmapped += ["%s:%s" % (path, p) for p in sub_unmapped]
            print("incremental: %s changed at %d path(s)" % (path, len(diff)), file=sys.stderr)
            continue
        unmapped.append(path)
    if unmapped:
        sys.stderr.write(
            "incremental_targets: changed paths outside the mapped rebuild directories "
            "(pass --targets or use a full build):\n  " + "\n  ".join(unmapped[:30]) + "\n"
        )
        return 1
    if not targets:
        sys.stderr.write("incremental_targets: no build targets for the changed paths\n")
        return 1
    print(" ".join(sorted(targets)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
