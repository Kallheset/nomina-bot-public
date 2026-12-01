from __future__ import annotations

import subprocess
import sys


def build_verification_commands() -> list[list[str]]:
    return [
        ["docker", "compose", "ps"],
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "app",
            "python",
            "-m",
            "ruff",
            "check",
            ".",
        ],
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "app",
            "python",
            "-m",
            "ruff",
            "format",
            "--check",
            ".",
        ],
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "app",
            "python",
            "nomina/manage.py",
            "check",
            "--settings=nomina.config.settings",
        ],
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "app",
            "python",
            "nomina/manage.py",
            "makemigrations",
            "--check",
            "--dry-run",
            "--settings=nomina.config.settings",
        ],
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "app",
            "python",
            "-m",
            "pytest",
            "--basetemp=/tmp/pytest-nomina",
            "--cov=nomina",
            "--cov-report=term-missing",
            "--cov-fail-under=80",
        ],
    ]


def main() -> int:
    for command in build_verification_commands():
        print(f"\n$ {' '.join(command)}", flush=True)
        completed = subprocess.run(command, check=False)
        if completed.returncode != 0:
            return completed.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
