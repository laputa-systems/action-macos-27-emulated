##! Fetch the Darling superproject fork's submodules for the fork runtime build.
##!
##! Runs from the campaign repository root on the build runner, where the fork is
##! checked out in `darling/`. Relative submodule URLs in the fork's `.gitmodules` resolve
##! against the upstream darlinghq remote, so the blanket rewrite maps the laputa-systems
##! org onto it; every forked submodule (xnu, darlingserver, libkqueue) is mapped back to
##! its laputa-systems fork. Prints the number of submodule status lines as a smoke check.

const ORG = "https://github.com/laputa-systems/"
const UPSTREAM = "https://github.com/darlinghq/"
const FORKS = ["darling-xnu", "darlingserver", "darling-libkqueue"]

run git config --global f"url.{UPSTREAM}.insteadOf" $ORG
for name in FORKS {
  let url = f"{ORG}{name}.git"
  run git config --global f"url.{url}.insteadOf" $url
}

cd (p"darling") {
  run git remote set-url origin f"{UPSTREAM}darling.git"
  env ({GIT_LFS_SKIP_SMUDGE: "1"}) {
    run git submodule update --init --recursive --depth 1 --jobs 8
  }
  let status = run.text git submodule status --recursive
  print (status.lines().len())
}
