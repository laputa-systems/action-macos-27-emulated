#!/usr/bin/env python3
"""Record host capabilities and runner policy facts as a JSON receipt.

Every probe is best-effort: a failed probe records its error instead of
aborting the receipt. The receipt contains no credentials; environment
values whose name looks secret are recorded by name only.
"""

import argparse
import datetime
import json
import os
import platform
import resource
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

SENSITIVE = ("TOKEN", "SECRET", "KEY", "PASSWORD", "CREDENTIAL", "COOKIE")
ENV_PREFIXES = (
    "RUNNER_",
    "GITHUB_",
    "CI",
    "AGENT_",
    "IMAGE",
    "Image",
    "ImageOS",
    "ImageVersion",
    "ACTIONS_",
)


def run(cmd, timeout=30, env=None):
    try:
        p = subprocess.run(
            cmd,
            shell=isinstance(cmd, str),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            env=env,
        )
        return {"cmd": cmd, "rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr}
    except Exception as exc:  # noqa: BLE001 - probe records failures
        return {"cmd": cmd, "error": f"{type(exc).__name__}: {exc}"}


def read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as exc:
        return f"<error: {exc}>"


def read_int(path):
    try:
        return int(read_text(path).strip())
    except ValueError:
        return None


def parse_os_release():
    out = {}
    for line in read_text("/etc/os-release").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k] = v.strip().strip('"')
    return out


def cpuinfo():
    text = read_text("/proc/cpuinfo")
    model = None
    flags = []
    features = []
    implementer = None
    part = None
    for line in text.splitlines():
        if line.startswith("model name") and model is None:
            model = line.split(":", 1)[1].strip()
        elif line.startswith("Features") and not features:
            features = line.split(":", 1)[1].split()
        elif line.startswith("flags") and not flags:
            flags = line.split(":", 1)[1].split()
        elif line.startswith("CPU implementer") and implementer is None:
            implementer = line.split(":", 1)[1].strip()
        elif line.startswith("CPU part") and part is None:
            part = line.split(":", 1)[1].strip()
    return {
        "model_name": model,
        "flags": flags,
        "features": features,
        "implementer": implementer,
        "part": part,
        "lse_flag": "atomics" in flags or "lse" in flags or "atomics" in features,
        "pac_flags": [f for f in flags if f.startswith("pac")],
    }


def auxv():
    values = {}
    try:
        with open("/proc/self/auxv", "rb") as f:
            data = f.read()
        for i in range(0, len(data) - 15, 16):
            kind = int.from_bytes(data[i : i + 8], sys.byteorder)
            val = int.from_bytes(data[i + 8 : i + 16], sys.byteorder)
            if kind == 16:
                values["AT_HWCAP"] = hex(val)
            elif kind == 26:
                values["AT_HWCAP2"] = hex(val)
            elif kind == 6:
                values["AT_PAGESZ"] = val
            if kind == 0:
                break
    except OSError as exc:
        values["error"] = str(exc)
    return values


def status_fields():
    wanted = (
        "Seccomp",
        "Seccomp_filters",
        "NoNewPrivs",
        "CapInh",
        "CapPrm",
        "CapEff",
        "CapBnd",
        "CapAmb",
        "Cpus_allowed_list",
        "Mems_allowed_list",
    )
    out = {}
    for line in read_text("/proc/self/status").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            if k in wanted:
                out[k] = v.strip()
    return out


def cgroup_info():
    out = {
        "self_cgroup": read_text("/proc/self/cgroup").strip(),
        "proc1_cgroup": read_text("/proc/1/cgroup").strip(),
        "v2_memory_max": read_text("/sys/fs/cgroup/memory.max").strip(),
        "v2_memory_current": read_text("/sys/fs/cgroup/memory.current").strip(),
        "v2_cpu_max": read_text("/sys/fs/cgroup/cpu.max").strip(),
        "v2_pids_max": read_text("/sys/fs/cgroup/pids.max").strip(),
        "v1_memory_limit": read_text(
            "/sys/fs/cgroup/memory/memory.limit_in_bytes"
        ).strip(),
        "v1_cpu_quota": read_text("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").strip(),
        "v1_cpu_period": read_text("/sys/fs/cgroup/cpu/cpu.cfs_period_us").strip(),
    }
    return out


def disk_info():
    paths = {
        "root": "/",
        "tmp": "/tmp",
        "runner_temp": os.environ.get("RUNNER_TEMP", "/tmp"),
        "home": os.path.expanduser("~"),
        "workspace": os.environ.get("GITHUB_WORKSPACE", "/"),
        "opt": "/opt",
        "usr": "/usr",
        "var": "/var",
    }
    out = {}
    for name, path in paths.items():
        try:
            st = os.statvfs(path)
            out[name] = {
                "path": path,
                "total_bytes": st.f_frsize * st.f_blocks,
                "free_bytes": st.f_frsize * st.f_bavail,
                "inodes_total": st.f_files,
                "inodes_free": st.f_ffree,
            }
        except OSError as exc:
            out[name] = {"path": path, "error": str(exc)}
    return out


def namespaces_probe():
    probes = {
        "user": "unshare --user true",
        "user_root": "unshare --user --map-root-user true",
        "mount": "unshare --mount true",
        "user_mount_tmpfs": (
            "unshare --user --map-root-user --mount sh -c "
            "'d=$(mktemp -d) && mount -t tmpfs tmpfs \"$d\" && umount \"$d\" && rmdir \"$d\" && echo mounted'"
        ),
        "user_mount_bind": (
            "unshare --user --map-root-user --mount sh -c "
            "'d=$(mktemp -d) && touch \"$d/f\" && mount --bind /etc \"$d\" && test -e \"$d/hosts\" && umount \"$d\" && rmdir \"$d\" && echo bind-mounted'"
        ),
        "pid_fork": "unshare --pid --fork true",
        "net": "unshare --net true",
        "uts": "unshare --uts true",
        "ipc": "unshare --ipc true",
        "cgroup": "unshare --cgroup true",
        "user_pid_fork": "unshare --user --map-root-user --pid --fork true",
        "user_mount_proc": "unshare --user --map-root-user --mount --pid --fork --mount-proc true",
    }
    return {name: run(cmd, timeout=20) for name, cmd in probes.items()}


def sudo_mount_probe():
    out = {}
    out["sudo_n_true"] = run("sudo -n true", timeout=20)
    out["sudo_id_u"] = run("sudo -n id -u", timeout=20)
    d = None
    try:
        d = tempfile.mkdtemp(prefix="f0-mount-")
        r = run(["sudo", "-n", "mount", "-t", "tmpfs", "tmpfs", d], timeout=20)
        out["sudo_mount_tmpfs"] = r
        if r.get("rc") == 0:
            out["sudo_mount_tmpfs"]["umount"] = run(["sudo", "-n", "umount", d], timeout=20)
        b = tempfile.mkdtemp(prefix="f0-bind-")
        os.makedirs(os.path.join(b, "target"))
        r2 = run(["sudo", "-n", "mount", "--bind", "/etc/hostname", os.path.join(b, "target")], timeout=20)
        out["sudo_mount_bind"] = r2
        if r2.get("rc") == 0:
            out["sudo_mount_bind"]["umount"] = run(["sudo", "-n", "umount", os.path.join(b, "target")], timeout=20)
        shutil.rmtree(b, ignore_errors=True)
        if d:
            shutil.rmtree(d, ignore_errors=True)
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)
    return out


def tool_probe():
    names = [
        "gcc",
        "g++",
        "clang",
        "clang++",
        "make",
        "cmake",
        "ninja",
        "python3",
        "go",
        "rustc",
        "cargo",
        "node",
        "pnpm",
        "docker",
        "podman",
        "qemu-aarch64-static",
        "qemu-aarch64",
        "zstd",
        "xz",
        "curl",
        "git",
        "unzip",
        "jq",
        "jaq",
        "ld.lld",
        "lld",
        "tar",
        "zstd",
        "setpriv",
        "unshare",
        "mount",
        "findmnt",
        "sudo",
        "capsh",
        "xsh",
    ]
    out = {}
    for name in names:
        path = shutil.which(name)
        entry = {"path": path}
        if path:
            entry["version"] = run([path, "--version"], timeout=10)
        out[name] = entry
    return out


def network_probe():
    targets = [
        ("github_api_zen", "https://api.github.com/zen", "GET"),
        ("github_com", "https://github.com/", "HEAD"),
        (
            "apple_cdn_ipsw",
            "https://updates.cdn-apple.com/2026FallFCS/c202a724-db7e-4d56-917b-110aa0226507/UniversalMac_27.2.1_26B131_Restore.ipsw",
            "HEAD",
        ),
        ("ghcr", "https://ghcr.io/v2/", "GET"),
        ("pypi", "https://pypi.org/simple/", "HEAD"),
    ]
    out = {}
    for name, url, method in targets:
        start = time.monotonic()
        entry = {"url": url, "method": method}
        try:
            req = urllib.request.Request(url, method=method, headers={"User-Agent": "action-macos-27-f0-probe/1"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = resp.read(256) if method == "GET" else b""
                entry["status"] = resp.status
                entry["content_length"] = resp.headers.get("Content-Length")
                entry["sample"] = body.decode("utf-8", "replace")[:200]
        except urllib.error.HTTPError as exc:
            entry["status"] = exc.code
            entry["error"] = f"HTTPError: {exc}"
        except Exception as exc:  # noqa: BLE001
            entry["error"] = f"{type(exc).__name__}: {exc}"
        entry["elapsed_ms"] = round((time.monotonic() - start) * 1000, 1)
        out[name] = entry
    try:
        out["dns_api_github_com"] = sorted(
            {ai[4][0] for ai in socket.getaddrinfo("api.github.com", 443, proto=socket.IPPROTO_TCP)}
        )
    except Exception as exc:  # noqa: BLE001
        out["dns_api_github_com"] = {"error": str(exc)}
    return out


def env_probe():
    out = {}
    for k in sorted(os.environ):
        if any(s in k.upper() for s in SENSITIVE):
            if any(k.startswith(p) for p in ENV_PREFIXES):
                out[k] = "<redacted>"
            continue
        if any(k.startswith(p) for p in ENV_PREFIXES) or k in ("CI", "HOME", "PATH", "SHELL", "LANG", "TZ"):
            if k == "PATH":
                out[k] = os.environ[k]
            else:
                out[k] = os.environ[k]
    return out


def limits_probe():
    names = ("AS", "CORE", "CPU", "DATA", "FSIZE", "MEMLOCK", "NOFILE", "NPROC", "RSS", "STACK")
    out = {}
    for name in names:
        key = getattr(resource, f"RLIMIT_{name}", None)
        if key is None:
            continue
        try:
            soft, hard = resource.getrlimit(key)
            out[name] = {"soft": soft, "hard": hard}
        except (ValueError, OSError) as exc:
            out[name] = {"error": str(exc)}
    return out


def misc_probe():
    return {
        "hostname": socket.gethostname(),
        "fqdn": socket.getfqdn(),
        "time_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "time_epoch": time.time(),
        "monotonic": time.monotonic(),
        "pid": os.getpid(),
        "uid": os.getuid(),
        "gid": os.getgid(),
        "groups": os.getgroups(),
        "cwd": os.getcwd(),
        "umask": oct(os.umask(0o022)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--runner-label", default="")
    args = ap.parse_args()
    os.umask(0o022)
    receipt = {
        "schema": "action-macos-27.host-probe.v1",
        "runner_label": args.runner_label,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "uname": run(["uname", "-a"]),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "libc": list(platform.libc_ver()),
            "python": sys.version,
            "page_size": os.sysconf("SC_PAGESIZE"),
            "cpu_count": os.cpu_count(),
            "affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        },
        "os_release": parse_os_release(),
        "cpuinfo": cpuinfo(),
        "auxv": auxv(),
        "proc_status": status_fields(),
        "cgroup": cgroup_info(),
        "disk": disk_info(),
        "mounts": run(["findmnt", "-rn", "-o", "TARGET,FSTYPE,OPTIONS"], timeout=20),
        "lsm": read_text("/sys/kernel/security/lsm").strip(),
        "sysctls": {
            "kernel.unprivileged_userns_clone": read_text("/proc/sys/kernel/unprivileged_userns_clone").strip(),
            "kernel.apparmor_restrict_unprivileged_userns": read_text(
                "/proc/sys/kernel/apparmor_restrict_unprivileged_userns"
            ).strip(),
            "user.max_user_namespaces": read_text("/proc/sys/user/max_user_namespaces").strip(),
            "user.max_pid_namespaces": read_text("/proc/sys/user/max_pid_namespaces").strip(),
            "kernel.yama.ptrace_scope": read_text("/proc/sys/kernel/yama/ptrace_scope").strip(),
            "vm.mmap_min_addr": read_text("/proc/sys/vm/mmap_min_addr").strip(),
            "kernel.randomize_va_space": read_text("/proc/sys/kernel/randomize_va_space").strip(),
        },
        "binfmt_misc": run("ls -1 /proc/sys/fs/binfmt_misc 2>&1", timeout=10),
        "kvm": {
            "exists": os.path.exists("/dev/kvm"),
            "stat": run("ls -l /dev/kvm 2>&1", timeout=10),
        },
        "dev_loop": run("ls -l /dev/loop-control /dev/loop* 2>&1 | head", timeout=10),
        "virt": run("systemd-detect-virt 2>&1", timeout=10),
        "dockerenv": os.path.exists("/.dockerenv"),
        "id": run("id", timeout=10),
        "limits": limits_probe(),
        "namespaces": namespaces_probe(),
        "sudo_mount": sudo_mount_probe(),
        "tools": tool_probe(),
        "network": network_probe(),
        "env": env_probe(),
        "misc": misc_probe(),
        "sysctl_a": run("sysctl -a 2>/dev/null | grep -E 'user.max|unprivileged|apparmor|seccomp|page_size|mmap_min' | head -40", timeout=20),
        "free": run("free -b 2>&1", timeout=10),
        "df_h": run("df -h 2>&1", timeout=10),
        "lscpu": run("lscpu 2>&1", timeout=10),
        "ip": run("ip -o addr 2>&1 | head -20", timeout=10),
        "ulimit": run("ulimit -a 2>&1", timeout=10),
    }
    outdir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(outdir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(receipt, f, indent=2, sort_keys=True)
        f.write("\n")
    summary = {
        "runner_label": args.runner_label,
        "uname": receipt["uname"].get("stdout", "").strip(),
        "page_size": receipt["platform"]["page_size"],
        "cpu_count": receipt["platform"]["cpu_count"],
        "lse_flag": receipt["cpuinfo"]["lse_flag"],
        "pac_flags": receipt["cpuinfo"]["pac_flags"],
        "seccomp": receipt["proc_status"].get("Seccomp"),
        "user_ns": receipt["namespaces"]["user"].get("rc"),
        "user_mount_tmpfs": receipt["namespaces"]["user_mount_tmpfs"].get("rc"),
        "sudo": receipt["sudo_mount"]["sudo_n_true"].get("rc"),
    }
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
