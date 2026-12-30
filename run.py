"""Launch ShareCheck from a source checkout, even with an older python3 alias."""
import os
import pathlib
import shutil
import subprocess
import sys


def select_runtime():
    for name in ("python3.14", "python3.13", "python3.12", "python3.11", "python3.10", "python3"):
        executable = shutil.which(name)
        if executable is None:
            continue
        try:
            probe = subprocess.run(
                [executable, "-B", "-c",
                 "import sqlite3, sys; sys.exit(int(sys.version_info < (3, 10)))"],
                capture_output=True, timeout=5, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probe.returncode == 0:
            return executable
    raise SystemExit("ShareCheck 需要含 sqlite3 的 Python 3.10 或更新版本。请用对应解释器运行 run.py。")


def launch():
    sys.dont_write_bytecode = True
    if sys.version_info < (3, 10):
        exe = select_runtime()
        os.execv(exe, [exe, "-B", str(pathlib.Path(__file__).resolve()), *sys.argv[1:]])
    if sys.argv[1:] in (["-h"], ["--help"]):
        print("源码目录另提供 explain（四口径诊断）、certificate（确定性汇总验证）"
              "和 replay（离线复算）。各命令后加 --help 查看参数。\n")
    if sys.argv[1:2] == ["explain"]:
        from sharecheck.explain import main
        return main(sys.argv[2:])
    if sys.argv[1:2] == ["replay"]:
        from tools.replay import main
        del sys.argv[1]
        return main()
    if sys.argv[1:2] == ["certificate"]:
        from sharecheck.certificate import main
        return main(sys.argv[2:])
    from sharecheck.cli import main
    return main()


if __name__ == "__main__":
    raise SystemExit(launch())
