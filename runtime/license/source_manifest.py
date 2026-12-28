#!/usr/bin/env python3
"""Generate the corresponding-source manifest and notice index for a pinned Darling runtime.

Reads a Darling checkout (superproject) at a pinned commit and writes:

  SOURCE-MANIFEST.tsv   path <TAB> repository <TAB> commit <TAB> status
  NOTICES-INDEX.tsv     path <TAB> notice_file (in-tree or submodule licence path)
  NOTICES-DIGESTS.tsv   notice_file <TAB> sha256 (for files copied into the bundle)

Every submodule gitlink in the superproject tree at the pinned commit is listed with the
repository it comes from (relative `.gitmodules` URLs resolve against darlinghq, as the
superproject's upstream owner) and its pinned commit; nested gitlinks are the submodule's
own tree at that commit. When `--fetch-licenses` is given, the submodule licence/notice text
is fetched from the public repository at the pinned commit (raw.githubusercontent.com) and
copied under `submodules/<path>/` for the notice set.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

LICENSE_NAMES = (
    "LICENSE",
    "LICENSE.md",
    "LICENSE.txt",
    "LICENSE.rst",
    "COPYING",
    "COPYING.md",
    "COPYING.txt",
    "COPYING.LESSER",
    "LICENCE",
    "LICENCE.md",
    "LICENCE.txt",
    "UNLICENSE",
    "NOTICE",
    "NOTICE.txt",
    "LICENSE.TXT",
    "COPYING.TXT",
    "LICENCE.TXT",
)
UPSTREAM_OWNER = "darlinghq"


def git(repo, *args):
    proc = subprocess.run(["git", "-C", repo, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise SystemExit("git %s failed: %s" % (" ".join(args), proc.stderr.decode("utf-8", "replace").strip()[:300]))
    return proc.stdout.decode("utf-8", "replace")


def parse_gitmodules(repo, commit):
    raw = git(repo, "show", "%s:.gitmodules" % commit)
    entries = {}
    cur = {}
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("[submodule"):
            if cur.get("path"):
                entries[cur["path"]] = cur
            cur = {}
        m = re.match(r"(\w+)\s*=\s*(.*)", s)
        if m:
            cur[m.group(1)] = m.group(2)
    if cur.get("path"):
        entries[cur["path"]] = cur
    return entries


def resolve_repo(url):
    url = url.strip()
    if url.endswith(".git"):
        url = url[:-4]
    if url.startswith("../") or url.startswith("./"):
        name = url.split("/")[-1]
        return "%s/%s" % (UPSTREAM_OWNER, name)
    m = re.match(r"https?://github\.com/([^/]+/[^/]+)/?$", url)
    if m:
        return m.group(1)
    m = re.match(r"git@github\.com:([^/]+/[^/]+)$", url)
    if m:
        return m.group(1)
    return url


def raw_url(repo, commit, path):
    return "https://raw.githubusercontent.com/%s/%s/%s" % (repo, commit, path)


def fetch(url):
    for attempt in range(4):
        req = urllib.request.Request(url, headers={"User-Agent": "macos27-source-manifest"})
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                if resp.status == 200:
                    return resp.read()
            return None
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            time.sleep(1.5 * (attempt + 1))
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    return None


def probe_license(repo, commit, bundle_dir, rel_path):
    for name in LICENSE_NAMES:
        data = fetch(raw_url(repo, commit, name))
        if data:
            dest = os.path.join(bundle_dir, "submodules", rel_path)
            os.makedirs(dest, exist_ok=True)
            with open(os.path.join(dest, name), "wb") as handle:
                handle.write(data)
            return "%s (sha256:%s)" % (name, hashlib.sha256(data).hexdigest())
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--darling", required=True, help="path to the Darling superproject checkout")
    ap.add_argument("--commit", required=True, help="pinned superproject commit (40 hex)")
    ap.add_argument("--out", required=True, help="bundle output directory")
    ap.add_argument("--fetch-licenses", action="store_true", help="fetch submodule licence files from public repositories")
    ap.add_argument("--jobs", type=int, default=12)
    args = ap.parse_args()

    repo = os.path.abspath(args.darling)
    commit = args.commit
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    # Superproject files.
    for name in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
        data = git(repo, "show", "%s:%s" % (commit, name)).encode("utf-8", "replace")
        with open(os.path.join(out, name), "wb") as handle:
            handle.write(data)

    tree = git(repo, "ls-tree", "-r", commit)
    gitlinks = []
    in_tree_notices = []
    for line in tree.splitlines():
        meta, path = line.split("\t", 1)
        mode, kind, sha = meta.split()
        if mode == "160000":
            gitlinks.append((path, sha))
        base = os.path.basename(path).upper()
        if kind == "blob" and path != "Developer" and not path.startswith("Developer/") and any(
            base == n.upper() or base.startswith("LICENSE.") or base.startswith("COPYING.") or base.startswith("LICENCE.")
            for n in LICENSE_NAMES
        ):
            in_tree_notices.append(path)

    modules = parse_gitmodules(repo, commit)
    rows = []
    for path, sha in sorted(gitlinks):
        entry = modules.get(path, {})
        repo_url = resolve_repo(entry.get("url", ""))
        rows.append((path, repo_url, sha, "submodule"))
    with open(os.path.join(out, "SOURCE-MANIFEST.tsv"), "w", encoding="utf-8") as handle:
        handle.write("path\trepository\tcommit\tkind\n")
        handle.write(".\t%s %s%s\n" % ("laputa-systems/darling", commit, "\tsuperproject"))
        for row in rows:
            handle.write("%s\t%s\t%s\t%s\n" % row)
        handle.write("\n# Superproject source: laputa-systems/darling @ %s (upstream base 20a5aba22f89967c98f9ef36e20176e068d9ad5e).\n" % commit)
        handle.write("# Relative .gitmodules URLs resolve against https://github.com/darlinghq/ as in the upstream superproject.\n")

    with open(os.path.join(out, "NOTICES-INDEX.tsv"), "w", encoding="utf-8") as handle:
        handle.write("path\tnotice\n")
        handle.write("LICENSE\tLICENSE\n")
        handle.write("THIRD-PARTY-NOTICES.md\tTHIRD-PARTY-NOTICES.md\n")
        for path in sorted(in_tree_notices):
            if path in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
                continue
            handle.write("%s\t%s\n" % (path, path))
        handle.write("# Per-submodule licence files (fetched from the submodule repository at its pinned commit):\n")
        lines = []
        if args.fetch_licenses:
            def work(row):
                rel = os.path.relpath(row[0], "src/external") if row[0].startswith("src/external/") else row[0]
                return row, probe_license(row[1], row[2], out, rel)
            with ThreadPoolExecutor(max_workers=args.jobs) as ex:
                for row, found in ex.map(work, rows):
                    if found:
                        lines.append("%s\t%s" % (row[0], found))
        for line in sorted(lines):
            handle.write(line + "\n")

    # Digest every notice file in the bundle (for the manifest / release).
    digests = []
    for dirpath, _dirnames, filenames in os.walk(out):
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, out)
            with open(full, "rb") as handle:
                digests.append((rel, hashlib.sha256(handle.read()).hexdigest(), os.path.getsize(full)))
    with open(os.path.join(out, "NOTICES-DIGESTS.tsv"), "w", encoding="utf-8") as handle:
        for rel, sha, size in sorted(digests):
            if rel == "NOTICES-DIGESTS.tsv":
                continue
            handle.write("%s\t%s\t%d\n" % (rel, sha, size))

    print("source manifest rows: %d submodules, %d in-tree notice files; bundle files: %d" % (len(rows), len(in_tree_notices), len(digests) + 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
