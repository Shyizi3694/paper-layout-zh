"""Compose selected reading editions from reviewed translation material, or check one PDF."""

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

import pymupdf as fitz

if __package__:
    from . import preferences, verify_layout
    from .inspect_pages import file_digest
else:
    import preferences
    import verify_layout
    from inspect_pages import file_digest

SUFFIXES = dict(
    original="layout", parallel="parallel", sentence="sentence", paragraph="paragraph"
)


def read_record(path):
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(obj, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return obj


def prepare_content(args, source_hash, count):
    if not args.content:
        raise ValueError(
            "Supply --content with reviewed bilingual units for vertical editions"
        )
    content = read_record(args.content)
    if content.get("source_sha256") != source_hash:
        raise ValueError(
            "Content/source mismatch. Check the PDF version and selected pages."
        )
    if content.get("version") != 1 or not isinstance(content.get("blocks"), list):
        raise ValueError("Expected content version 1 with a blocks array")
    covered = set()
    for block in content["blocks"]:
        if not isinstance(block, dict) or not isinstance(block.get("pages"), list):
            raise ValueError("Each block needs its 1-based source pages")
        for page in block["pages"]:
            if type(page) is not int or not 1 <= page <= count:
                raise ValueError(f"Invalid source page {page}")
            covered.add(page)
    missing = set(range(1, count + 1)) - covered
    if missing and not args.excerpt:
        raise ValueError(
            f"Missing pages {sorted(missing)}. Preserve them or request --excerpt."
        )
    return content


def prepare_layout(args, source_hash):
    if not args.layout:
        raise ValueError("Supply --layout with the corresponding Chinese in-place PDF")
    if args.layout.samefile(args.source) or file_digest(args.layout) == source_hash:
        raise ValueError("Expected a translated layout, not the source PDF")
    # Recheck the actual pair even if a previously reviewed receipt was supplied.
    result = verify_layout.verify(args.source, args.layout, args.protect)
    if result["source_sha256"] != source_hash:
        raise ValueError("Source changed during verification")
    if args.layout_audit:
        previous = read_record(args.layout_audit)
        if previous.get("status") not in {"passed", "review"} or any(
            previous.get(k) != result[k] for k in ("source_sha256", "layout_sha256")
        ):
            raise ValueError("Layout audit does not match this source and translation")
    if result["errors"]:
        raise ValueError(f"Layout failed verification: {result['errors'][:3]}")
    if not result["source_bound"] and not args.layout_audit:
        result["warnings"].append(
            {
                "code": "unbound_layout",
                "message": "Confirm the source version and page order before reusing a legacy layout.",
            }
        )
    return result


def basename(args):
    name = args.name or re.sub(r"-original$", "", args.source.stem, flags=re.I)
    if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name in (".", ".."):
        raise ValueError(
            "Use a file stem for --name, without directories or reserved characters"
        )
    return name + ("-excerpt" if args.excerpt else "")


def paths(args, mode):
    if args.check:
        target = args.check
        reports = args.audit_dir or target.parent / ".checks"
        return target, reports / (target.stem + ".json")
    root = args.output_dir
    reports = args.audit_dir or root / ".checks"
    name = basename(args)
    for number in range(1, 10001):
        serial = "" if number == 1 else f"-{number}"
        stem = f"{name}{serial}-zh-{SUFFIXES[mode]}"
        target, audit = root / (stem + ".pdf"), reports / (stem + ".json")
        if not any(p.exists() or p.is_symlink() for p in (target, audit)):
            return target, audit
    raise FileExistsError("Choose a different output name")


def deliver(staged, target):
    """Publish only a complete, verified file. Never clobber even on a name race."""
    try:
        target.hardlink_to(staged)
    except FileExistsError:
        raise
    except OSError:
        # FAT and some network shares do not support hard links.
        with staged.open("rb") as src, target.open("xb") as dst:
            try:
                shutil.copyfileobj(src, dst)
                dst.flush()
            except OSError:
                dst.close()
                target.unlink(missing_ok=True)
                raise


def process(args, mode, source_hash, cache, pdf, audit):
    checking = args.check is not None
    old = read_record(audit) if checking else {}
    if checking and (
        old.get("mode") != mode or old.get("source_sha256") != source_hash
    ):
        raise ValueError("Wrong source or reading mode for this report")
    record = dict(version=1, mode=mode, source_sha256=source_hash, excerpt=args.excerpt)
    if mode in ("original", "parallel"):
        if "layout" not in cache:
            cache["layout"] = prepare_layout(args, source_hash)
        base = cache["layout"]
        record["layout_sha256"] = base["layout_sha256"]
        if checking and old.get("layout_sha256") != record["layout_sha256"]:
            raise ValueError("Changed layout PDF")
        if mode == "original":
            if not checking:
                shutil.copyfile(args.layout, pdf)
            result = dict(base)
            if file_digest(pdf) != record["layout_sha256"]:
                result["errors"] = [{"code": "changed_layout_copy"}]
        else:
            if __package__:
                from . import parallel
            else:
                import parallel
            paper = old["paper"] if checking else args.paper
            record["paper"] = paper
            if not checking:
                parallel.build(args.source, args.layout, pdf, paper)
            result = parallel.verify(args.source, args.layout, pdf, paper)
            result["warnings"].extend(base["warnings"])
    else:
        if __package__:
            from . import reflow
        else:
            import reflow
        if "content" not in cache:
            with fitz.open(args.source) as doc:
                cache["content"] = prepare_content(args, source_hash, len(doc))
        content = cache["content"]
        record["content_sha256"] = file_digest(args.content)
        if checking and old.get("content_sha256") != record["content_sha256"]:
            raise ValueError("Changed content record")
        placements = (
            old["placements"]
            if checking
            else reflow.build(args.source, content, pdf, mode)
        )
        record["placements"] = placements
        result = reflow.verify(args.source, content, pdf, mode, placements)
    record["output_sha256"] = file_digest(pdf)
    if checking and old.get("output_sha256") != record["output_sha256"]:
        result["errors"].append({"code": "output_changed"})
    record["verification"] = result
    if result["errors"]:
        raise ValueError(f"Failed verification: {result['errors'][:5]}")
    result["status"] = "review" if result["warnings"] else "passed"
    return record


def run_one(args, mode, source_hash, cache):
    pdf, audit = paths(args, mode)
    if args.check:
        record = process(args, mode, source_hash, cache, pdf, audit)
    else:
        pdf.parent.mkdir(parents=True, exist_ok=True)
        audit.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=pdf.parent) as tmp:
            staged = Path(tmp) / "edition.pdf"
            record = process(args, mode, source_hash, cache, staged, audit)
            report = Path(tmp) / "audit.json"
            report.write_text(
                json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False),
                "utf-8",
            )
            deliver(report, audit)
            try:
                deliver(staged, pdf)
            except OSError:
                audit.unlink(missing_ok=True)
                raise
    warnings = record["verification"]["warnings"]
    return dict(
        mode=mode,
        path=str(pdf),
        audit=str(audit),
        warnings=len(warnings),
        status="review" if warnings else "passed",
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--layout", type=Path, help="Verified in-place Chinese PDF")
    cli.add_argument(
        "--layout-audit",
        type=Path,
        help="Prior verify --json receipt for this exact pair",
    )
    cli.add_argument(
        "--protect", type=Path, help="Protected source regions for layout checks"
    )
    cli.add_argument(
        "--content", type=Path, help="Reviewed bilingual JSON for sentence/paragraph"
    )
    cli.add_argument(
        "--excerpt",
        action="store_true",
        help="Identify a selected excerpt, allowing partial coverage",
    )
    cli.add_argument(
        "--paper", default="double", choices=("double", "a4", "letter", "source")
    )
    cli.add_argument(
        "--modes", nargs="+", help="Override personal defaults for this invocation"
    )
    cli.add_argument(
        "--bilingual", action="store_true", help="Only saved bilingual modes"
    )
    cli.add_argument("--add", nargs="+", default=[], help="Extend defaults once")
    cli.add_argument("--name", help="Output filename stem")
    cli.add_argument("--output-dir", type=Path, default=Path("Chinese"))
    cli.add_argument(
        "--audit-dir",
        type=Path,
        help="Report directory (default: .checks beside output)",
    )
    cli.add_argument(
        "--check", type=Path, help="Check an existing edition against its saved audit"
    )
    args = cli.parse_args()
    try:
        if args.check:
            audit = (args.audit_dir or args.check.parent / ".checks") / (
                args.check.stem + ".json"
            )
            old = read_record(audit)
            mode = old.get("mode")
            if mode not in SUFFIXES or args.modes or args.add or args.bilingual:
                cli.error("Check one recorded mode at a time without mode overrides")
            args.excerpt = old["excerpt"]
            selection = {"modes": [mode]}
        else:
            selection = preferences.resolve(
                args.modes, add=args.add, bilingual=args.bilingual
            )
        if not selection["modes"]:
            print(json.dumps(selection, ensure_ascii=False))
            return 2
        source_hash = file_digest(args.source)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        cli.error(str(exc))
    cache, results = {}, []
    for mode in selection["modes"]:
        try:
            results.append(run_one(args, mode, source_hash, cache))
        except (
            ValueError,
            OSError,
            RuntimeError,
            TypeError,
            KeyError,
            IndexError,
            OverflowError,
        ) as exc:
            results.append(dict(mode=mode, status="failed", error=str(exc)))
    print(json.dumps({**selection, "results": results}, ensure_ascii=False, indent=2))
    return int(any(r["status"] == "failed" for r in results))


if __name__ == "__main__":
    sys.exit(main())
