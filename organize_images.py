"""Fetch, stage and sort banner images (OmniCore workflow `banner-images`).

``fetch``  copies the originals from a shared folder (e.g.
D:\\Anna-SharedFolder\\<date>) into a batch folder: files matching
``--png-pattern`` (default ``*900x525.png``, the campaign-email size that
must stay PNG) go to ``original-png/``, every other image to
``original-webp/``. The source is never changed.

``stage`` and ``sort`` work on the image files directly inside an
``optimized`` folder (subfolders are left alone):

``stage``  copies every image to ``staging/<kind>/`` next to ``optimized``
           (``<batch>/staging/<kind>/``, kept out of the optimized output).
``sort``   moves every image into its final folder:

    name contains "logo"           -> optimized/logo/
    kind is newsletter             -> optimized/Images/newsletter/
    name ends in "L.webp"          -> optimized/Images/lp/
    any other .webp or .png         -> optimized/Images/banners/
    anything else                  -> left where it is

``kind`` is "newsletter" when the folder path contains "newsletter" (any
case, e.g. ``2026-12-04-Newsletter``), otherwise "campaign". The "L.webp"
check is case-sensitive, so ``Doll.webp`` stays a banner.

``upload`` sends ``<batch>/staging/<kind>/`` to the staging host over FTP
(``--remote-dir`` with ``{kind}`` filled in; served as
https://pinoyitsolution.com/<kind>/), replacing files of the same name, and
checks each upload's size. Login comes from the environment (``omni secrets
set``): ``STAGING_FTP_CAMPAIGN_USER``/``_PASSWORD`` or
``STAGING_FTP_NEWSLETTER_USER``/``_PASSWORD`` for that kind, else the shared
``STAGING_FTP_USER``/``_PASSWORD``; host ``STAGING_FTP_HOST`` (or
``STAGING_FTP_<KIND>_HOST``). Always FTPS, login and transfers both: there is
no plain-FTP option (``STAGING_FTP_TLS=0`` is refused). ``--dry-run`` lists the
plan without connecting.

``share`` copies the batch folder, all but ``staging/``, to
``<share_root>/<batch folder>-<campaign>`` (the artwork share, e.g.
``\\\\10.0.4.121\\...\\Web-Artworks\\Email\\2026-12-21-Christmas-Greeting``;
``campaign`` is the jinja-generator campaign name; with none, just
``<share_root>/<batch folder>``). Same-name files are
replaced, nothing on the share is deleted, and each copy's size is checked. Its
last line, ``Shared folder: <dest>\\optimized``, is what MCC's Pipelines page
shows.

Usage:
    python organize_images.py fetch <source_dir> <batch_dir> [--png-pattern GLOB] [--dry-run]
    python organize_images.py stage <optimized_dir> [--dry-run]
    python organize_images.py sort  <optimized_dir> [--dry-run]
    python organize_images.py upload <optimized_dir> --remote-dir "/public_html/{kind}" [--dry-run]
    python organize_images.py unstage <optimized_dir> NAME... --remote-dir "/" [--dry-run]
    python organize_images.py share <batch_dir> <share_root> [--campaign NAME] [--dry-run]
"""

import argparse
import fnmatch
import ftplib
import os
import re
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
    if name.lower().endswith((".webp", ".png")):
        return Path("Images") / "banners"
    return None


def staging_dir(folder: Path) -> Path:
    """``<batch>/staging/<kind>/``: beside the optimized folder, never inside it."""
    return folder.parent / "staging" / detect_kind(folder)


def plan_stage(folder: Path) -> List[Tuple[Path, Path]]:
    """(source, destination) pairs for copying every image to ``staging_dir``."""
    dest = staging_dir(folder)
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
        print(f"  {verb} {src.name} -> {dest.parent.relative_to(folder.parent)}")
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


STAGING_URL = "https://pinoyitsolution.com/"


def remote_dir_for(remote_dir: str, kind: str) -> str:
    """``remote_dir`` with ``{kind}`` filled in, e.g. /public_html/{kind} or /."""
    return remote_dir.replace("{kind}", kind).rstrip("/") or "/"


def plan_upload(folder: Path, remote_dir: str) -> List[Tuple[Path, str]]:
    """(local file, remote path) pairs for ``staging_dir(folder)``."""
    kind = detect_kind(folder)
    local = staging_dir(folder)
    if not local.is_dir():
        old = folder / "staging" / kind
        hint = (f" - found {old} from the old layout (staging inside optimized/); "
                f"move it to {local}" if old.is_dir() else "")
        raise FileNotFoundError(f"Staging folder not found (run stage first): {local}{hint}")
    target = remote_dir_for(remote_dir, kind).rstrip("/")
    return [(src, f"{target}/{src.name}") for src in list_images(local)]


def ftp_login(kind: str) -> Tuple[str, str, str, str]:
    """(host, user, password, key used) for ``kind``.

    ``STAGING_FTP_<KIND>_USER``/``_PASSWORD`` (campaign or newsletter) win; the
    shared ``STAGING_FTP_USER``/``_PASSWORD`` is the fallback. A user and its
    password always come from the same pair, never mixed. ``_HOST`` likewise.
    """
    k = kind.upper()
    user_key = f"STAGING_FTP_{k}_USER" if os.environ.get(f"STAGING_FTP_{k}_USER") else "STAGING_FTP_USER"
    pass_key = user_key.replace("_USER", "_PASSWORD")
    host_key = f"STAGING_FTP_{k}_HOST" if os.environ.get(f"STAGING_FTP_{k}_HOST") else "STAGING_FTP_HOST"
    missing = [key for key in (host_key, user_key, pass_key) if not os.environ.get(key)]
    if missing:
        raise OSError(f"Not set (use omni secrets set): {', '.join(missing)}")
    return os.environ[host_key], os.environ[user_key], os.environ[pass_key], user_key


def ftp_connect(kind: str = "campaign") -> ftplib.FTP:
    """Log in to the staging FTP server with ``kind``'s login (see ``ftp_login``).
    FTPS only: the login is never sent unencrypted."""
    if os.environ.get("STAGING_FTP_TLS", "1").strip().lower() in ("0", "false", "no", "off"):
        raise RuntimeError("STAGING_FTP_TLS=0 is not supported: the staging upload is FTPS only. "
                           "Unset STAGING_FTP_TLS.")
    host, user, password, user_key = ftp_login(kind)
    ftp = ftplib.FTP_TLS(timeout=60)
    ftp.connect(host, int(os.environ.get("STAGING_FTP_PORT") or 21))
    ftp.login(user, password)  # FTP_TLS.login runs AUTH TLS before sending USER/PASS
    ftp.prot_p()  # encrypt file transfers too, not only the login
    print(f"  logged in with {user_key} (FTPS)")
    return ftp


def upload(folder: Path, remote_dir: str, dry_run: bool = False, connect=ftp_connect) -> int:
    """Upload ``staging_dir(folder)`` to ``remote_dir`` ({kind} filled in); returns files uploaded."""
    if not folder.is_dir():
        raise FileNotFoundError(f"Optimized folder not found: {folder}")
    kind = detect_kind(folder)
    plan = plan_upload(folder, remote_dir)
    target = remote_dir_for(remote_dir, kind)
    url = f"{STAGING_URL}{kind}/"
    print(f"upload: {staging_dir(folder)} -> ftp {target} ({url}){' [dry run]' if dry_run else ''}")
    if dry_run:
        for src, _ in plan:
            print(f"  put {src.name} -> {url}{src.name}")
        print(f"{len(plan)} file(s) to upload.")
        return len(plan)
    if not plan:
        print("0 file(s) uploaded.")
        return 0
    ftp = connect(kind)
    try:
        ftp.cwd(target)  # never created here: a wrong --remote-dir fails instead of littering
        existing = {n.rsplit("/", 1)[-1] for n in ftp.nlst()}
        for src, _ in plan:
            with open(src, "rb") as fh:
                ftp.storbinary(f"STOR {src.name}", fh)
            size = ftp.size(src.name)
            if size != src.stat().st_size:
                raise OSError(f"{src.name}: uploaded {size} bytes, local file is {src.stat().st_size}")
            print(f"  {'replaced' if src.name in existing else 'new'} {url}{src.name}")
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            ftp.close()
    print(f"{len(plan)} file(s) uploaded.")
    return len(plan)


def unstage(folder: Path, remote_dir: str, names: List[str], dry_run: bool = False,
            connect=ftp_connect) -> int:
    """Delete the named files (plain names only) from the staging FTP folder of
    ``folder``'s kind, e.g. a WebP replaced by a PNG; returns files deleted.
    Nothing else is touched, and a name not on the server is reported, not an error."""
    for name in names:
        if not name or name != Path(name).name or name in (".", "..") or "*" in name:
            raise ValueError(f"Not a plain file name: {name!r}")
    kind = detect_kind(folder)
    target = remote_dir_for(remote_dir, kind)
    url = f"{STAGING_URL}{kind}/"
    print(f"unstage: ftp {target} ({url}){' [dry run]' if dry_run else ''}")
    if dry_run:
        for name in names:
            print(f"  delete {url}{name}")
        print(f"{len(names)} file(s) to delete.")
        return len(names)
    ftp = connect(kind)
    deleted = 0
    try:
        ftp.cwd(target)
        existing = {n.rsplit("/", 1)[-1] for n in ftp.nlst()}
        for name in names:
            if name not in existing:
                print(f"  not on server: {url}{name}")
                continue
            ftp.delete(name)
            deleted += 1
            print(f"  deleted {url}{name}")
        left = {n.rsplit("/", 1)[-1] for n in ftp.nlst()} & set(names)
        if left:
            raise OSError(f"still on server after delete: {sorted(left)}")
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            ftp.close()
    print(f"{deleted} file(s) deleted.")
    return deleted


#: A jinja-generator campaign name as used in the share folder name. Letters,
#: digits, space, ``_ . -`` only: never a path separator, ``..`` or a quote.
CAMPAIGN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]*$")
#: Batch subfolders that never go to the share.
SHARE_SKIP = {"staging"}
#: The line MCC's Pipelines page reads the shared location from.
SHARED_LINE = "Shared folder: "


def share_dir_for(batch_dir: Path, share_root: Path, campaign: str) -> Path:
    """``<share_root>/<batch folder name>-<campaign>``, e.g. ...\\Email\\2026-12-21-Christmas-Greeting,
    or just ``<share_root>/<batch folder name>`` (the date) when no campaign is set."""
    campaign = (campaign or "").strip()
    if not campaign:
        return share_root / batch_dir.name
    if not CAMPAIGN_RE.match(campaign) or ".." in campaign:
        raise ValueError(f"Not a usable campaign name for a folder: {campaign!r}")
    return share_root / f"{batch_dir.name}-{campaign}"


def plan_share(batch_dir: Path, dest: Path) -> List[Tuple[Path, Path]]:
    """(source, destination) pairs: every file in ``batch_dir`` except under staging/."""
    plan = []
    for src in sorted(batch_dir.rglob("*")):
        rel = src.relative_to(batch_dir)
        if src.is_file() and rel.parts[0].lower() not in SHARE_SKIP:
            plan.append((src, dest / rel))
    return plan


def share(batch_dir: Path, share_root: Path, campaign: str, dry_run: bool = False) -> int:
    """Copy the batch (all but staging/) to the artwork share; returns files handled.

    Same-name files on the share are replaced; nothing there is deleted. The
    share root must already exist (a missing network share fails, never makes
    a local folder). Ends with ``Shared folder: <dest>\\optimized``."""
    if not batch_dir.is_dir():
        raise FileNotFoundError(f"Batch folder not found: {batch_dir}")
    dest = share_dir_for(batch_dir, share_root, campaign)
    if not share_root.is_dir():
        raise FileNotFoundError(f"Share not reachable: {share_root}")
    plan = plan_share(batch_dir, dest)
    print(f"share: {batch_dir} -> {dest} (staging/ left out){' [dry run]' if dry_run else ''}")
    for src, target in plan:
        print(f"  copy {target.relative_to(dest)}")
        if dry_run:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        if target.stat().st_size != src.stat().st_size:
            raise OSError(f"{target}: copied {target.stat().st_size} bytes, source is {src.stat().st_size}")
    print(f"{len(plan)} file(s) {'to copy' if dry_run else 'copied'}.")
    print(f"{SHARED_LINE}{dest / 'optimized'}")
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
    u = sub.add_parser("upload", help="FTP <batch>/staging/<kind>/ to the staging host")
    u.add_argument("folder", type=Path, help="The optimized output folder")
    u.add_argument("--remote-dir", required=True,
                   help="FTP folder to upload into; {kind} becomes campaign or newsletter "
                        "(e.g. /public_html/{kind}, or / when each FTP user starts in its own folder)")
    d = sub.add_parser("unstage", help="Delete named files from the staging FTP folder")
    d.add_argument("folder", type=Path, help="The optimized output folder (sets campaign/newsletter)")
    d.add_argument("names", nargs="+", help="Plain file names to delete, e.g. old.webp")
    d.add_argument("--remote-dir", required=True, help="Same as upload's --remote-dir")
    s = sub.add_parser("share", help="Copy the batch (all but staging/) to the artwork share")
    s.add_argument("batch_dir", type=Path, help="Batch folder (optimize-images/data/<date>)")
    s.add_argument("share_root", type=Path, help=r"Share folder the batch goes under (...\Web-Artworks\Email)")
    s.add_argument("--campaign", default="",
                   help="jinja-generator campaign name; the folder is <batch folder>-<campaign>, "
                        "or just <batch folder> (the date) when empty")
    for p in sub.choices.values():
        p.add_argument("--dry-run", action="store_true", help="Print the plan, change nothing")
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            fetch(args.source, args.batch_dir, args.png_pattern, args.dry_run)
        elif args.command == "upload":
            upload(args.folder, args.remote_dir, args.dry_run)
        elif args.command == "unstage":
            unstage(args.folder, args.remote_dir, args.names, args.dry_run)
        elif args.command == "share":
            share(args.batch_dir, args.share_root, args.campaign, args.dry_run)
        else:
            run(args.command, args.folder, args.dry_run)
    except (FileNotFoundError, OSError, ftplib.Error, RuntimeError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
