"""organize_images.py upload: staging/<kind>/ to the staging FTP host (mocked, never live)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import organize_images as oi  # noqa: E402


class FakeFTP:
    def __init__(self, existing=(), short=None):
        self.cwd_to, self.stored, self.existing, self.short, self.quit_called = None, {}, set(existing), short, False

    def cwd(self, path):
        self.cwd_to = path

    def nlst(self):
        return sorted(self.existing)

    def storbinary(self, cmd, fh):
        self.stored[cmd.split(" ", 1)[1]] = fh.read()

    def size(self, name):
        return len(self.stored[name]) - (1 if name == self.short else 0)

    def quit(self):
        self.quit_called = True


def make_batch(tmp_path, kind_dir="2026-12-11"):
    optimized = tmp_path / kind_dir / "optimized"
    optimized.mkdir(parents=True)
    staging = tmp_path / kind_dir / "staging" / oi.detect_kind(optimized)
    staging.mkdir(parents=True)
    (staging / "Toys-1320x350.webp").write_bytes(b"webp")
    (staging / "Toys-900x525.png").write_bytes(b"png!")
    return optimized


def test_uploads_campaign_folder_and_reports_new_or_replaced(tmp_path, capsys):
    ftp = FakeFTP(existing={"/public_html/campaign/Toys-900x525.png"})
    kinds = []
    assert oi.upload(make_batch(tmp_path), "/public_html/{kind}/",
                     connect=lambda kind: kinds.append(kind) or ftp) == 2
    assert kinds == ["campaign"]
    assert ftp.cwd_to == "/public_html/campaign"
    assert ftp.stored == {"Toys-1320x350.webp": b"webp", "Toys-900x525.png": b"png!"}
    out = capsys.readouterr().out
    assert "new https://pinoyitsolution.com/campaign/Toys-1320x350.webp" in out
    assert "replaced https://pinoyitsolution.com/campaign/Toys-900x525.png" in out
    assert ftp.quit_called


def test_newsletter_batch_uses_newsletter_login_and_folder(tmp_path):
    ftp = FakeFTP()
    kinds = []
    oi.upload(make_batch(tmp_path, "2026-12-11-Newsletter"), "/public_html/{kind}",
              connect=lambda kind: kinds.append(kind) or ftp)
    assert kinds == ["newsletter"] and ftp.cwd_to == "/public_html/newsletter"


def test_per_user_home_folder(tmp_path):
    """Each FTP user starts in its own folder: --remote-dir /."""
    ftp = FakeFTP()
    oi.upload(make_batch(tmp_path), "/", connect=lambda kind: ftp)
    assert ftp.cwd_to == "/"


def test_dry_run_never_connects(tmp_path, capsys):
    def boom(kind):
        raise AssertionError("dry run connected")

    assert oi.upload(make_batch(tmp_path), "/public_html/{kind}", dry_run=True, connect=boom) == 2
    assert "put Toys-900x525.png -> https://pinoyitsolution.com/campaign/Toys-900x525.png" in capsys.readouterr().out


def test_size_mismatch_fails(tmp_path):
    ftp = FakeFTP(short="Toys-1320x350.webp")
    with pytest.raises(OSError, match="uploaded 3 bytes"):
        oi.upload(make_batch(tmp_path), "/public_html/{kind}", connect=lambda kind: ftp)
    assert ftp.quit_called


def test_old_staging_inside_optimized_is_not_used(tmp_path):
    """Staging moved out of optimized/ (2026-12-11): a leftover optimized/staging/ is ignored."""
    old = tmp_path / "optimized" / "staging" / "campaign"
    old.mkdir(parents=True)
    (old / "a.webp").write_bytes(b"x")
    with pytest.raises(FileNotFoundError, match=r"run stage first.*old layout"):
        oi.upload(tmp_path / "optimized", "/", connect=FakeFTP)


def test_missing_staging_folder(tmp_path):
    (tmp_path / "optimized").mkdir()
    with pytest.raises(FileNotFoundError, match="run stage first"):
        oi.upload(tmp_path / "optimized", "/public_html/{kind}", connect=FakeFTP)


FTP_KEYS = [f"STAGING_FTP_{p}{f}" for p in ("", "CAMPAIGN_", "NEWSLETTER_") for f in ("HOST", "USER", "PASSWORD")]


@pytest.fixture
def clean_env(monkeypatch):
    for k in FTP_KEYS:
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def test_per_kind_login_wins(clean_env):
    clean_env.setenv("STAGING_FTP_HOST", "h")
    clean_env.setenv("STAGING_FTP_USER", "shared")
    clean_env.setenv("STAGING_FTP_PASSWORD", "sp")
    clean_env.setenv("STAGING_FTP_NEWSLETTER_USER", "nl")
    clean_env.setenv("STAGING_FTP_NEWSLETTER_PASSWORD", "np")
    assert oi.ftp_login("newsletter") == ("h", "nl", "np", "STAGING_FTP_NEWSLETTER_USER")
    assert oi.ftp_login("campaign") == ("h", "shared", "sp", "STAGING_FTP_USER")


def test_per_kind_user_never_takes_shared_password(clean_env):
    clean_env.setenv("STAGING_FTP_HOST", "h")
    clean_env.setenv("STAGING_FTP_PASSWORD", "sp")
    clean_env.setenv("STAGING_FTP_CAMPAIGN_USER", "c")
    with pytest.raises(OSError, match="STAGING_FTP_CAMPAIGN_PASSWORD"):
        oi.ftp_login("campaign")


def test_missing_login_named(clean_env):
    with pytest.raises(OSError, match="STAGING_FTP_HOST, STAGING_FTP_USER, STAGING_FTP_PASSWORD"):
        oi.ftp_login("campaign")


class RecordingFTPS:
    """Stands in for ftplib.FTP_TLS; records calls, opens no connection."""
    made = []

    def __init__(self, timeout=None):
        self.calls = []
        RecordingFTPS.made.append(self)

    def connect(self, host, port):
        self.calls.append(("connect", host, port))

    def login(self, user, password):
        self.calls.append(("login", user))

    def prot_p(self):
        self.calls.append(("prot_p",))


def logged_in_env(clean_env):
    clean_env.setenv("STAGING_FTP_HOST", "h")
    clean_env.setenv("STAGING_FTP_USER", "u")
    clean_env.setenv("STAGING_FTP_PASSWORD", "p")
    clean_env.delenv("STAGING_FTP_PORT", raising=False)
    RecordingFTPS.made.clear()
    clean_env.setattr(oi.ftplib, "FTP_TLS", RecordingFTPS)
    clean_env.setattr(oi.ftplib, "FTP", None)  # plain FTP must never be used


def test_always_ftps_with_encrypted_transfers(clean_env):
    logged_in_env(clean_env)
    clean_env.delenv("STAGING_FTP_TLS", raising=False)
    oi.ftp_connect("campaign")
    assert RecordingFTPS.made[0].calls == [("connect", "h", 21), ("login", "u"), ("prot_p",)]


@pytest.mark.parametrize("value", ["0", "false", "no", "off", "OFF"])
def test_plain_ftp_is_refused_before_connecting(clean_env, value):
    logged_in_env(clean_env)
    clean_env.setenv("STAGING_FTP_TLS", value)
    with pytest.raises(RuntimeError, match="FTPS only"):
        oi.ftp_connect("campaign")
    assert RecordingFTPS.made == []  # nothing connected, no login sent


class DeletingFTP(FakeFTP):
    def delete(self, name):
        self.existing.discard(name)


def test_unstage_deletes_only_named_files(tmp_path, capsys):
    ftp = DeletingFTP(existing={"Toys.webp", "Toys.png", "Other.webp"})
    assert oi.unstage(make_batch(tmp_path), "/", ["Toys.webp", "Gone.webp"],
                      connect=lambda kind: ftp) == 1
    assert ftp.existing == {"Toys.png", "Other.webp"}
    out = capsys.readouterr().out
    assert "deleted https://pinoyitsolution.com/campaign/Toys.webp" in out
    assert "not on server: https://pinoyitsolution.com/campaign/Gone.webp" in out
    assert ftp.quit_called


@pytest.mark.parametrize("name", ["../x.webp", "a/b.webp", "*.webp", "..", ""])
def test_unstage_refuses_paths_and_wildcards(tmp_path, name):
    with pytest.raises(ValueError):
        oi.unstage(make_batch(tmp_path), "/", [name], connect=lambda kind: pytest.fail("connected"))


def test_unstage_dry_run_never_connects(tmp_path):
    assert oi.unstage(make_batch(tmp_path), "/", ["Toys.webp"], dry_run=True,
                      connect=lambda kind: pytest.fail("connected")) == 1
