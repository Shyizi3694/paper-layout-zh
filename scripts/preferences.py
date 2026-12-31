"""Resolve a reading request or edit per-user defaults. Uses only the standard library."""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

MODES = ("original", "parallel", "sentence", "paragraph")
LABELS = ("中文原版式", "左右对照", "逐句对照", "逐段对照")
ALIASES = {
    alias: mode
    for index, (mode, label) in enumerate(zip(MODES, LABELS), 1)
    for alias in (mode, label, str(index), "①②③④"[index - 1])
}


def location():
    home = Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser().absolute()
    return home / "paper-layout-zh" / "preferences.json"


def parse_modes(values):
    result = []
    for value in values:
        for key in value.replace("，", ",").lower().split(","):
            key = key.strip()
            if key not in ALIASES:
                raise ValueError(
                    f"Unknown mode: {key!r}. Choose from {', '.join(MODES)}"
                )
            if ALIASES[key] not in result:
                result.append(ALIASES[key])
    return result


def read_defaults():
    path = location()
    try:
        if path.is_symlink():
            raise ValueError("Unexpected symbolic link")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if (
            not isinstance(data, dict)
            or type(data.get("version")) is not int
            or data["version"] != 1
        ):
            raise ValueError("Unknown preferences version")
        modes = data.get("modes")
        if (
            not isinstance(modes, list)
            or not modes
            or any(m not in MODES for m in modes)
        ):
            raise ValueError("Invalid mode list")
        return list(dict.fromkeys(modes)), None
    except FileNotFoundError:
        return [], None
    except (OSError, ValueError) as exc:
        return (
            [],
            f"Could not read {path}: {exc}. Defaults unavailable; file left intact.",
        )


def save_defaults(modes):
    path = location()
    if path.is_symlink():
        raise ValueError(f"Refusing to change a symlink: {path}")
    if not modes:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(dict(version=1, modes=modes), indent=2) + "\n"
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        new = Path(tmp) / "preferences.json"
        new.write_text(data, encoding="utf-8")
        new.replace(path)


def resolve(modes=(), *, add=(), bilingual=False):
    """Resolve only this invocation. Never prompt, persist, or invent a default."""
    if modes:
        if add or bilingual:
            raise ValueError(
                "Explicit modes cannot be combined with --add or --bilingual"
            )
        return {"modes": parse_modes(modes), "reason": "explicit"}
    defaults, warning = read_defaults()
    choices = MODES[1:] if bilingual else MODES
    selected = [m for m in defaults if m in choices]
    if add:
        extra = parse_modes(add)
        if any(m not in choices for m in extra):
            raise ValueError("Cannot add original to a bilingual request")
        selected = list(dict.fromkeys(selected + extra))
    result = {"modes": selected, "reason": "added" if add else "defaults"}
    if warning:
        result["warning"] = warning
    if not selected:
        result.update(
            reason="ask",
            choices=list(choices),
            labels=list(LABELS[1:] if bilingual else LABELS),
        )
    return result


def cli(argv):
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="action", required=True)
    commands.add_parser("show")
    commands.add_parser("reset")
    for action in ("set", "add", "remove"):
        commands.add_parser(action).add_argument("modes", nargs="+")
    query = commands.add_parser(
        "resolve", help="Read-only; reason=ask needs a user choice"
    )
    query.add_argument("--modes", nargs="+", default=[])
    query.add_argument("--add", nargs="+", default=[])
    query.add_argument("--bilingual", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.action == "resolve":
            result = resolve(args.modes, add=args.add, bilingual=args.bilingual)
        else:
            modes, warning = read_defaults()
            if args.action == "show":
                result = dict(modes=modes, warning=warning, path=str(location()))
            else:
                if warning and args.action != "reset":
                    raise ValueError(warning)
                if args.action == "reset":
                    modes = []
                else:
                    requested = parse_modes(args.modes)
                    if args.action == "add":
                        modes = list(dict.fromkeys(modes + requested))
                    elif args.action == "remove":
                        modes = [m for m in modes if m not in requested]
                    else:
                        modes = requested
                save_defaults(modes)
                result = dict(modes=modes, saved=True, path=str(location()))
    except (ValueError, OSError) as exc:
        print(
            json.dumps({"error": str(exc), "saved": False}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
