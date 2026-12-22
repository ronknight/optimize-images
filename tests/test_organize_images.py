from pathlib import Path

import pytest

from organize_images import fetch, main, run


def _touch(folder: Path, *names: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"x")


def _files(folder: Path) -> set:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


CAMPAIGN = [
    "Valentine-Items-1600x500.webp", "Valentine-Items-1600x500L.webp",
    "Valentine-Items-900x525.png", "Valentine-Items-900x525L.webp",
    "thanos-logo.webp", "Doll.webp",
]


def test_campaign_stage_then_sort(tmp_path: Path) -> None:
    opt = tmp_path / "2026-12-10" / "optimized"
    _touch(opt, *CAMPAIGN)
    assert run("stage", opt) == 6
    run("sort", opt)
    assert _files(opt.parent / "staging") == {f"campaign/{n}" for n in CAMPAIGN}
    assert _files(opt) == {
        "Images/banners/Valentine-Items-1600x500.webp",
        "Images/banners/Doll.webp",
        "Images/lp/Valentine-Items-1600x500L.webp",
        "Images/lp/Valentine-Items-900x525L.webp",
        "logo/thanos-logo.webp",
        "Images/banners/Valentine-Items-900x525.png",
    }


def test_any_png_banner_is_a_banner_other_formats_stay(tmp_path: Path) -> None:
    # Email banners of any size stay PNG (convert-webp runs --convert-to auto),
    # so every PNG banner is filed, not only *900x525.png.
    opt = tmp_path / "2026-12-21" / "optimized"
    _touch(opt, "Merry-Christmas-900x525.PNG", "Bright-Snowy-Main-Street-Christmas-Greeting-v1.png", "Other.jpg")
    run("sort", opt)
    assert _files(opt) == {
        "Images/banners/Merry-Christmas-900x525.PNG",
        "Images/banners/Bright-Snowy-Main-Street-Christmas-Greeting-v1.png",
        "Other.jpg",
    }


def test_newsletter_folder(tmp_path: Path) -> None:
    opt = tmp_path / "2026-12-04-Newsletter" / "optimized"
    _touch(opt, "Dec-RetailCalendar-1200x800.png", "Licensed-Toys-&-Collectibles.png", "briar-rose-logo.png")
    run("stage", opt)
    run("sort", opt)
    assert _files(opt.parent / "staging") == {
        "newsletter/Dec-RetailCalendar-1200x800.png",
        "newsletter/Licensed-Toys-&-Collectibles.png",
        "newsletter/briar-rose-logo.png",
    }
    assert _files(opt) == {
        "Images/newsletter/Dec-RetailCalendar-1200x800.png",
        "Images/newsletter/Licensed-Toys-&-Collectibles.png",
        "logo/briar-rose-logo.png",
    }


def test_dry_run_changes_nothing(tmp_path: Path) -> None:
    opt = tmp_path / "optimized"
    _touch(opt, *CAMPAIGN)
    before = _files(tmp_path)
    run("stage", opt, dry_run=True)
    run("sort", opt, dry_run=True)
    assert _files(tmp_path) == before


def test_fetch_splits_email_png(tmp_path: Path) -> None:
    src = tmp_path / "share" / "2026-12-10"
    names = ["V-1600x500.png", "V-1600x500L.png", "V-900x525.png", "V-900x525L.png", "M-900x525.PNG"]
    _touch(src, *names, "Thumbs.db")
    batch = tmp_path / "data" / "2026-12-10"
    assert fetch(src, batch) == 5
    assert _files(batch) == {
        "original-png/V-900x525.png", "original-png/M-900x525.PNG",
        "original-webp/V-1600x500.png", "original-webp/V-1600x500L.png", "original-webp/V-900x525L.png",
    }
    assert _files(src) == {*names, "Thumbs.db"}  # source untouched


def test_fetch_cli_pattern_and_dry_run(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _touch(src, "A-600x400.png", "B-900x525.png")
    batch = tmp_path / "batch"
    assert main(["fetch", str(src), str(batch), "--dry-run"]) == 0
    assert not batch.exists()
    assert main(["fetch", str(src), str(batch), "--png-pattern", "*600x400.png"]) == 0
    assert _files(batch) == {"original-png/A-600x400.png", "original-webp/B-900x525.png"}
    assert main(["fetch", str(tmp_path / "nope"), str(batch)]) == 1


def test_missing_folder_fails(tmp_path: Path) -> None:
    assert main(["sort", str(tmp_path / "nope")]) == 1
    with pytest.raises(FileNotFoundError):
        run("stage", tmp_path / "nope")
