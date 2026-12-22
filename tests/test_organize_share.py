"""organize_images share: copy a batch (all but staging/) to the artwork share.

The "share" here is a tmp folder: nothing touches \\\\10.0.4.121.
"""

from pathlib import Path

import pytest

from organize_images import main, share


def _touch(folder: Path, *names: str) -> None:
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())


def _files(folder: Path) -> set:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def batch(tmp_path: Path) -> Path:
    batch = tmp_path / "data" / "2026-12-21"
    _touch(batch, "original-png/Merry-Christmas-900x525.png",
           "optimized/Images/banners/Merry-Christmas-900x525.png",
           "optimized/logo/4sgm-logo-with-ornament.png",
           "staging/campaign/Merry-Christmas-900x525.png")
    return batch


def test_copies_everything_but_staging_and_names_the_folder(batch: Path, tmp_path: Path, capsys) -> None:
    root = tmp_path / "Email"
    root.mkdir()
    assert share(batch, root, "Christmas-Greeting") == 3
    dest = root / "2026-12-21-Christmas-Greeting"
    assert _files(dest) == {"original-png/Merry-Christmas-900x525.png",
                            "optimized/Images/banners/Merry-Christmas-900x525.png",
                            "optimized/logo/4sgm-logo-with-ornament.png"}
    assert capsys.readouterr().out.strip().endswith(f"Shared folder: {dest / 'optimized'}")


def test_replaces_same_name_and_keeps_other_files(batch: Path, tmp_path: Path) -> None:
    dest = tmp_path / "Email" / "2026-12-21-Christmas-Greeting"
    _touch(dest, "optimized/logo/4sgm-logo-with-ornament-267x71.png")
    (dest / "original-png").mkdir()
    (dest / "original-png" / "Merry-Christmas-900x525.png").write_bytes(b"old")
    share(batch, tmp_path / "Email", "Christmas-Greeting")
    assert (dest / "original-png" / "Merry-Christmas-900x525.png").read_bytes() == \
        b"original-png/Merry-Christmas-900x525.png"
    assert (dest / "optimized/logo/4sgm-logo-with-ornament-267x71.png").exists()


def test_dry_run_copies_nothing(batch: Path, tmp_path: Path, capsys) -> None:
    root = tmp_path / "Email"
    root.mkdir()
    assert share(batch, root, "Christmas-Greeting", dry_run=True) == 3
    assert _files(root) == set()
    assert "Shared folder: " in capsys.readouterr().out


def test_missing_share_root_fails_and_creates_nothing(batch: Path, tmp_path: Path) -> None:
    root = tmp_path / "offline-share"
    assert main(["share", str(batch), str(root), "--campaign", "Christmas-Greeting"]) == 1
    assert not root.exists()


@pytest.mark.parametrize("campaign", ["", "  ", None])
def test_no_campaign_shares_to_the_date_folder(batch: Path, tmp_path: Path, campaign) -> None:
    root = tmp_path / "Email"
    root.mkdir()
    args = ["share", str(batch), str(root)] + ([] if campaign is None else [f"--campaign={campaign}"])
    assert main(args) == 0
    assert _files(root) and all(f.startswith("2026-12-21/") for f in _files(root))
    assert not any("staging" in f for f in _files(root))


@pytest.mark.parametrize("campaign", ["..\\evil", "a/b", 'x"y', "-dash", "A..B"])
def test_bad_campaign_names_refused(batch: Path, tmp_path: Path, campaign: str) -> None:
    root = tmp_path / "Email"
    root.mkdir()
    assert main(["share", str(batch), str(root), f"--campaign={campaign}"]) == 1
    assert _files(root) == set()
