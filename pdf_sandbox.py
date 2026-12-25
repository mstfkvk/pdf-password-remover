import fcntl
import os
import subprocess


SANDBOX_OPTIONS = (
    "/usr/bin/bwrap",
    "--unshare-all", "--unshare-user", "--disable-userns",
    "--die-with-parent", "--new-session", "--clearenv",
    "--setenv", "LC_ALL", "C.UTF-8",
    "--ro-bind", "/usr", "/usr",
    "--ro-bind-try", "/etc/fonts", "/etc/fonts",
    "--symlink", "usr/bin", "/bin",
    "--symlink", "usr/lib", "/lib",
    "--symlink", "usr/lib64", "/lib64",
    "--proc", "/proc", "--dev", "/dev",
    "--size", str(64 * 1024**2), "--tmpfs", "/tmp",
)
WORKER_LIMITS = (
    "/usr/bin/prlimit", "--core=0", f"--as={2 * 1024**3}", f"--fsize={1024**3}", "--",
)
WORKER_TIMEOUT = 180


def sandbox_ready():
    probe = 'import ctypes; ctypes.CDLL("libqpdf.so.29")'
    try:
        result = subprocess.run(
            [*SANDBOX_OPTIONS, "--", *WORKER_LIMITS, "/usr/bin/python3", "-I", "-c", probe],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={}, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and os.access("/usr/bin/mutool", os.X_OK)


def run_pdf_worker(script, original, output, password_input):
    script_path = f"/worker{script.suffix}"
    if script.suffix == ".py":
        engine = ["/usr/bin/python3", "-I", script_path]
    else:
        engine = ["/usr/bin/mutool", "run", script_path]

    source_fd = original.fileno()
    command = [
        *SANDBOX_OPTIONS,
        "--ro-bind-fd", str(source_fd), "/input.pdf",
        "--ro-bind", script, script_path,
        "--bind", output.parent, "/work",
        "--", *WORKER_LIMITS, *engine, "/input.pdf", f"/work/{output.name}",
    ]

    # Only the worker status comes back. Keep it in memory and cap how much can be written.
    fd = os.memfd_create("pdf-worker-status", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    with os.fdopen(fd, "w+b") as reply:
        reply.truncate(128)
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK)
        result = subprocess.run(
            command, input=password_input, stdout=reply, stderr=subprocess.DEVNULL,
            env={}, pass_fds=(source_fd,), timeout=WORKER_TIMEOUT, check=False,
        )
        if result.returncode != 0:
            return "invalid-input"
        reply.seek(0)
        return reply.read().rstrip(b"\0").decode("ascii", errors="replace").strip()
