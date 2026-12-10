"""Fetch, stage and sort banner images (OmniCore workflow `banner-images`).

``fetch``  copies the originals from a shared folder (e.g.
D:\\Anna-SharedFolder\\<date>) into a batch folder: files matching
``--png-pattern`` (default ``*900x525.png``, the campaign-email size that
must stay PNG) go to ``original-png/``, every other image to
``original-webp/``. The source is never changed.

``stage`` and ``sort`` work on the image files directly inside an
``optimized`` folder (subfolders are left alone):

``stage``  copies every image to ``optimized/staging/<kind>/``.
``sort``   moves every image into its final folder:

    name contains "logo"           -> optimized/logo/
    kind is newsletter             -> optimized/Images/newsletter/
    name ends in "L.webp"          -> optimized/Images/lp/
    any other .webp                -> optimized/Images/banners/
    anything else                  -> left where it is

``kind`` is "newsletter" when the folder path contains "newsletter" (any
case, e.g. ``2026-12-04-Newsletter``), otherwise "campaign". The "L.webp"
check is case-sensitive, so ``Doll.webp`` stays a banner.

Usage:
    python organize_images.py fetch <source_dir> <batch_dir> [--png-pattern GLOB] [--dry-run]
    python organize_images.py stage <optimized_dir> [--dry-run]
    python organize_images.py sort  <optimized_dir> [--dry-run]
"""

import argparse
import fnmatch
import shutil
import sys
from pathlib import Path
from typing import List, Optional, Tuple

IMAGE_EXTS = {".webp", ".png", ".jpg", ".jpeg", ".gif"}


def detect_kind(folder: Path) -> str:
    """'newsletter' if any part of the folder's path says so, else 'campaign'."""
    return "newsletter" if "newsletter" in str(folder.resolve()).lower() else "campaign"


def list_images(folder: Path) -> List[Path]:
    """Image files directly inside ``folder``, sorted by name."""
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)


def sort_target(name: str, kind: str) -> Optional[Path]:
    """Folder (relative to optimized/) a file is moved to, or None to leave it."""
    if "logo" in name.lower():
        return Path("logo")
    if kind == "newsletter":
        return Path("Images") / "newsletter"
    if name.endswith("L.webp"):
        return Path("Images") / "lp"
    if name.lower().endswith(".webp"):
        return Path("Images") / "banners"
    return None


def plan_stage(folder: Path) -> List[Tuple[Path, Path]]:
    """(source, destination) pairs for copying every image to staging/<kind>/."""
    dest = folder / "staging" / detect_kind(folder)
    return [(src, dest / src.name) for src in list_images(folder)]


def plan_sort(folder: Path) -> List[Tuple[Path, Path]]:
    """(source, destination) pairs for moving images into their final folders."""
    kind = detect_kind(folder)
    plan = []
    for src in list_images(folder):
        target = sort_target(src.name, kind)
        if target is not None:
            plan.append((src, folder / target / src.name))
    return plan


DEFAULT_PNG_PATTERN = "*900x525.png"


def plan_fetch(source: Path, batch_dir: Path, png_pattern: str = DEFAULT_PNG_PATTERN) -> List[Tuple[Path, Path]]:
    """(source, destination) pairs: ``png_pattern`` matches (any case) go to
    original-png/, every other image to original-webp/."""
    plan = []
    for src in list_images(source):
        keep_png = fnmatch.fnmatchcase(src.name.lower(), png_pattern.lower())
        plan.append((src, batch_dir / ("original-png" if keep_png else "original-webp") / src.name))
    return plan


def fetch(source: Path, batch_dir: Path, png_pattern: str = DEFAULT_PNG_PATTERN, dry_run: bool = False) -> int:
    """Copy the originals from ``source`` into ``batch_dir``; returns files handled."""
    if not source.is_dir():
        raise FileNotFoundError(f"Source folder not found: {source}")
    plan = plan_fetch(source, batch_dir, png_pattern)
    print(f"fetch: {source} -> {batch_dir} (PNG: {png_pattern}){' [dry run]' if dry_run else ''}")
    for src, dest in plan:
        print(f"  copy {src.name} -> {dest.parent.name}")
        if not dry_run:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
    print(f"{len(plan)} file(s) {'to copy' if dry_run else 'copied'}.")
    return len(plan)


def run(command: str, folder: Path, dry_run: bool = False) -> int:
    """Carry out ``stage`` or ``sort`` on ``folder``; returns files handled."""
    if not folder.is_dir():
        raise FileNotFoundError(f"Optimized folder not found: {folder}")
    plan = plan_stage(folder) if command == "stage" else plan_sort(folder)
    verb = "copy" if command == "stage" else "move"
    print(f"{command}: {folder} (kind: {detect_kind(folder)}){' [dry run]' if dry_run else ''}")
    for src, dest in plan:
        print(f"  {verb} {src.name} -> {dest.parent.relative_to(folder)}")
        if dry_run:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if command == "stage":
            shutil.copy2(src, dest)
        else:
            shutil.move(str(src), str(dest))  # replaces dest, like xcopy /Y
    left = [p.name for p in list_images(folder)] if command == "sort" and not dry_run else []
    for name in left:
        print(f"  left in place: {name}")
    done = {"copy": "copied", "move": "moved"}[verb]
    print(f"{len(plan)} file(s) {'to ' + verb if dry_run else done}.")
    return len(plan)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch, stage and sort banner images.")
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="Copy originals into original-webp/ and original-png/")
    f.add_argument("source", type=Path, help="Folder the originals are copied from")
    f.add_argument("batch_dir", type=Path, help="Batch folder (gets original-webp/, original-png/)")
    f.add_argument("--png-pattern", default=DEFAULT_PNG_PATTERN,
                   help=f"Files kept as PNG (default {DEFAULT_PNG_PATTERN})")
    for name in ("stage", "sort"):
        p = sub.add_parser(name)
        p.add_argument("folder", type=Path, help="The optimized output folder")
    for p in sub.choices.values():
        p.add_argument("--dry-run", action="store_true", help="Print the plan, change nothing")
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            fetch(args.source, args.batch_dir, args.png_pattern, args.dry_run)
        else:
            run(args.command, args.folder, args.dry_run)
    except (FileNotFoundError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
