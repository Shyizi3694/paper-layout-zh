"""Run paper-layout-zh tools in a reusable, isolated Python 3.10+ environment."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

SCRIPTS = Path(__file__).resolve().parent
REQUIREMENTS = SCRIPTS / "requirements.txt"
TOOLS = {
    "doctor": "fonts.py",
    "inspect": "inspect_pages.py",
    "verify": "verify_layout.py",
    "editions": "editions.py",
}

# Probe the target interpreter, not the interpreter that launched this script.
PROBE = """
import importlib.metadata as md, json, sys
print(json.dumps([sys.prefix, sys.base_prefix, list(sys.version_info[:3]),
                  {d.metadata["Name"].lower().replace('_', '-'): d.version for d in md.distributions()
                   if d.metadata.get("Name")}]))
"""

# Keep the tool modules ahead of the layout's siblings, without changing cwd.
RENDER = """
import os, runpy, sys
sys.argv.pop(0)
if sys.path[0] == "":
    sys.path.pop(0)
sys.path.insert(1, os.path.dirname(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def environment():
    base = Path(os.environ.get("CODEX_HOME") or "~/.codex")
    path = os.environ.get("PAPER_ZH_VENV") or base / "venvs" / "paper-layout-zh"
    return Path(path).expanduser().absolute()


def prepare(home, env):
    pins = {}
    for line in REQUIREMENTS.read_text("utf-8-sig").splitlines():
        line = line.partition("#")[0].strip()
        if line:
            name, version = line.split("==")
            pins[name.strip().lower().replace("_", "-")] = version.strip()
    if not pins:
        raise ValueError(f"No pinned dependencies in {REQUIREMENTS}")

    python = home / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    marker = home / ".paper-layout-zh"
    hint = "Set PAPER_ZH_VENV to a new, writable directory or a compatible isolated venv."
    if not home.exists() or (home.is_dir() and not any(home.iterdir())):
        home.parent.mkdir(parents=True, exist_ok=True)
        if importlib.util.find_spec("venv"):
            cmd = [sys.executable, "-I", "-m", "venv", "--without-pip", home]
        elif shutil.which("uv"):
            cmd = ["uv", "venv", "--python", sys.executable, home]
        else:
            raise RuntimeError(
                f"Python has no venv module. Use Python with venv or install uv. {hint}"
            )
        subprocess.run(cmd, env=env, check=True)
        marker.touch()

    cfg = home / "pyvenv.cfg"
    if not (cfg.is_file() and python.is_file()):
        raise RuntimeError(f"Refusing to overwrite {home}: no usable venv. {hint}")
    if "include-system-site-packages=true" in cfg.read_text("utf-8").lower().replace(" ", ""):
        raise RuntimeError(f"{home} exposes system packages. {hint}")
    cmd = [python, "-I", "-B", "-X", "utf8"]

    def probe():
        return json.loads(subprocess.check_output(cmd + ["-c", PROBE], env=env, encoding="utf-8"))

    prefix, base, version, packages = probe()
    if version[:2] < [3, 10] or prefix == base or not home.samefile(prefix):
        raise RuntimeError(f"Expected an isolated Python 3.10+ venv at {home}. {hint}")
    missing = [f"{k}=={v}" for k, v in pins.items() if packages.get(k) != v]
    if missing:
        if not marker.is_file() and packages.keys() - {"pip", "setuptools", "wheel"}:
            raise RuntimeError(
                f"Leaving existing venv {home} unchanged. Missing: {', '.join(missing)}. {hint}"
            )
        marker.touch(exist_ok=True)
        print(f"Installing {', '.join(missing)} in {home}", file=sys.stderr, flush=True)
        if (
            "pip" in packages
            or subprocess.run(cmd + ["-m", "ensurepip"], env=env, capture_output=True).returncode
            == 0
        ):
            install = cmd + [
                "-m",
                "pip",
                "--disable-pip-version-check",
                "--require-virtualenv",
                "install",
                "--no-user",
            ]
        elif shutil.which("uv"):
            install = ["uv", "pip", "install", "--python", python]
        elif importlib.util.find_spec("pip"):
            # Debian may package pip separately from ensurepip. pip 22.3+
            # can manage a pip-less venv without installing in the host.
            install = [sys.executable, "-m", "pip", "--python", python, "install", "--no-user"]
        else:
            raise RuntimeError(
                f"pip and ensurepip unavailable. Use Python with ensurepip or install uv. {hint}"
            )
        subprocess.run(install + ["-q", "-r", REQUIREMENTS], env=env, check=True)
        packages = probe()[3]
        if any(packages.get(k) != v for k, v in pins.items()):
            raise RuntimeError(
                f"Failed to install the pinned versions in {home}. Check pip settings."
            )
    return python, ".".join(map(str, version)), pins


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=[*TOOLS, "render", "prefs"])
    cli.add_argument(
        "args", nargs=argparse.REMAINDER, help="Tool options, or layout.py [args] for render"
    )
    opts = cli.parse_args()
    if sys.version_info < (3, 10):
        cli.error("Run with Python 3.10 or later.")
    if opts.command == "prefs":
        from preferences import cli as preferences_cli

        return preferences_cli(opts.args)
    if opts.command == "render":
        if not opts.args:
            cli.error("render requires the path to your layout.py")
        target = Path(opts.args.pop(0)).expanduser().absolute()
    else:
        target = SCRIPTS / TOOLS[opts.command]
    if not target.is_file():
        cli.error(f"Script not found: {target}")
    home = environment()
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    for key in ("PYTHONHOME", "VIRTUAL_ENV", "PIP_TARGET", "PIP_PREFIX", "PIP_USER", "PIP_PYTHON"):
        env.pop(key, None)
    try:
        python, version, pins = prepare(home, env)
        if opts.command == "doctor":
            print(
                f"Python {version} ({python})\nDependencies: "
                + ", ".join(f"{k}=={v}" for k, v in pins.items()),
                flush=True,
            )
        env["VIRTUAL_ENV"] = str(home)
        env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")
        env["PYTHONPATH"] = str(SCRIPTS) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        launch = ["-c", RENDER] if opts.command == "render" else []
        return subprocess.call(
            [python, "-B", "-X", "utf8", *launch, target, *opts.args], env=env
        )
    except subprocess.CalledProcessError as exc:
        print(
            f"Environment setup failed for {home}. Check Python, venv and package access.",
            file=sys.stderr,
        )
        return exc.returncode
    except (OSError, ValueError, RuntimeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
