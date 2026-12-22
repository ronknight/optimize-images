# Changelog

## [Unreleased]

### Added

#### 2026-12-21 - share: copy the batch to the artwork share
- `organize_images.py share <batch_dir> <share_root> --campaign NAME [--dry-run]`
  copies the batch, all but `staging/`, to `<share_root>/<batch>-<campaign>`
  (OmniCore banner-images step `copy-to-share`, share
  `\\10.0.4.121\...\Web-Artworks\Email`). Replaces same-name files, checks
  sizes, deletes nothing; refuses an unreachable share root and an empty or
  unsafe campaign name. Ends with `Shared folder: <dest>\optimized`, which
  MCC's Pipelines page shows. Tests in `tests/test_organize_share.py`.

### Changed

#### 2026-12-21 - --email-max-width; share without a campaign
- `app.py --email-max-width N`: with `--convert-to auto`, PNG output for
  email (email label/slot or unknown destination; not social media) is
  scaled down to N px wide. Exact sizes still win. Fixed: `--max-width` no
  longer rescales an image that is already its exact target size. Test
  `test_mail_width_cap_hits_mail_png_only`.
- `organize_images.py unstage <optimized_dir> NAME... --remote-dir DIR`:
  deletes only the named files from the staging FTP folder (FTPS; plain
  names only, no paths or wildcards). Mocked tests in
  `tests/test_organize_upload.py`.
- `organize_images.py share`: `--campaign` is optional; empty shares to
  `<share_root>/<batch folder>` (the date). Test
  `test_no_campaign_shares_to_the_date_folder`.

#### 2026-12-21 - sort files every PNG banner under Images\banners
- `organize_images.py sort_target`: any `.png` (not only `*900x525.png`) goes
  to `optimized/Images/banners/`, since OmniCore's banner-images now converts
  with `--convert-to auto` and email banners of any size stay PNG. Test
  `test_any_png_banner_is_a_banner_other_formats_stay`.

#### 2026-12-21 - sort files the 900x525 email PNG under Images\banners
- `organize_images.py sort_target`: `*900x525.png` (any case) now goes to
  `optimized/Images/banners/` like the other banners, instead of being left
  loose in `optimized/` (as Merry-Christmas-900x525.png was in batch 2026-12-21).
  Logo and newsletter rules still win. Test in `tests/test_organize_images.py`;
  README sort table updated.

### Fixed

#### 2026-12-16 - upload names a leftover old-layout staging folder
- `organize_images.py upload`: when `<batch>/staging/<kind>/` is missing but
  `optimized/staging/<kind>/` (layout before 2026-12-14) exists, the "run stage
  first" error now names it and says to move it. It is still never uploaded
  from. This is why banner-images `upload-staging` failed on 2026-12-14 for
  batch 2026-12-11 (staged under the old layout).
- `tests/test_organize_upload.py`: checks for the hint.

### Changed

#### 2026-12-11 - Staging moved out of optimized/
- `organize_images.py`: new `staging_dir()`; `stage` copies to and `upload` sends
  `<batch>/staging/<kind>/`, beside `optimized/` instead of inside it, so the
  optimized folder holds only the sorted output. A leftover
  `optimized/staging/` is ignored. CLI arguments unchanged.
- Tests updated, plus a test that the old location is not uploaded. README updated.

#### 2026-12-11 - Staging upload is FTPS only
- `organize_images.py` `ftp_connect`: always `ftplib.FTP_TLS` with `prot_p()`.
  The plain-FTP switch is gone; `STAGING_FTP_TLS=0` (or false/no/off) is refused
  with an error before any connection or login, so the FTP password is never
  sent unencrypted. `main` reports it as `Error: ...`, exit 1.
- `tests/test_organize_upload.py`: FTPS call order, and the refusal (nothing
  connected) for every off value. README updated.

### Added

#### 2026-12-11 - organize_images.py upload: FTP staging/<kind>/ to the staging host

- `organize_images.py upload <optimized_dir> --remote-dir <dir>`: FTPS (plain FTP
  with `STAGING_FTP_TLS=0`, removed the same day, see Changed) of `staging\campaign` or `staging\newsletter` into
  `--remote-dir` (`{kind}` filled in; `/` when each FTP user starts in its own
  folder), served as `https://pinoyitsolution.com/<kind>/`; replaces same-name
  files, checks each size, never creates the remote folder. Two FTP users:
  `STAGING_FTP_CAMPAIGN_USER/_PASSWORD` and `STAGING_FTP_NEWSLETTER_USER/_PASSWORD`,
  shared `STAGING_FTP_USER/_PASSWORD` as fallback (never mixed), host
  `STAGING_FTP_HOST`. `--dry-run` prints URLs without connecting.
- `tests/test_organize_upload.py`: mocked FTP only (campaign/newsletter login and
  folder, per-user home `/`, new vs replaced, dry run never connects, size
  mismatch, login fallback and no mixing, missing login).
- `README.md`: upload usage and settings.

#### 2026-12-10 - organize_images.py fetch: split originals into original-webp/original-png

- `organize_images.py fetch <source_dir> <batch_dir>`: copies images (source untouched);
  `--png-pattern` matches (default `*900x525.png`, campaign-email size, any case) go to
  `original-png\`, the rest to `original-webp\`. `--dry-run` supported.
- `tests/test_organize_images.py`: split, pattern override, dry run, missing source.
- `README.md`: fetch usage.

#### 2026-12-10 - Stage and sort optimized banners (organize_images.py)

- `organize_images.py`: `stage` copies every image in an optimized folder to
  `staging\campaign` or `staging\newsletter` (newsletter when the path says so);
  `sort` moves logos to `logo\`, newsletter images to `Images\newsletter\`,
  `*L.webp` to `Images\lp\` and other `.webp` to `Images\banners\`. `--dry-run`
  prints the plan. Run by OmniCore's `banner-images` workflow.
- `tests/test_organize_images.py`: campaign, newsletter, dry-run, missing folder.
- `README.md`: usage and sort rules.

#### 2026-10-21 - Keep social-media (SM) images as PNG in auto mode

- `app.py`: `select_output_format` returns PNG for an `SM` suffix right after
  dimensions (e.g. `940x788SM`) or a `social`/`social-media` label, ranked with
  email markers so a web label or desktop slot cannot turn it into WebP.
- `tests/test_format_selection.py`: cover SM suffix, lowercase, web-folder
  precedence, and the folder label.
- `README.md`: add the SM row to the format table and update the flowchart.

### Fixed

#### 2026-10-20 - Honor --width without --height

- `app.py`: `--width` alone was dropped with "Both --width and --height must be
  specified together. Ignoring size settings." It now scales each image
  proportionally to that width (new `scale_to_width`, upscale capped by
  `--max-upscale`), overriding subfolder/filename sizes. `--height` alone still
  warns and is ignored.
- `tests/test_format_selection.py`: cover width-only scaling, the upscale cap,
  and the CLI no longer ignoring `--width`.
- `README.md`: document width-only resizing.

### Added

#### 2026-10-16 - Select banner formats by Marketing Command Center destination

- `app.py`: add `--convert-to auto`. Email markers and shared email slots use
  PNG; landing-page markers (`L` suffix included) and desktop web slots use
  WebP. Unknown destinations use PNG, and GIF inputs keep the GIF pipeline.
- `app.py`: add `--dry-run` to preview output paths, dimensions, and selection
  reasons without image writes, TinyPNG requests, or an API key. Explicit format
  overrides and source-format preservation retain their existing behavior.
- `app.py`: ignore dates without discarding dimensions elsewhere in filenames.
- `tests/test_format_selection.py`: cover destination precedence, actual Pillow
  output formats, subdirectories, alpha retention, GIF frames, format overrides,
  and key-free CLI previews. `pyproject.toml` limits test discovery to `tests/`
  so archived source snapshots are not collected.
- `README.md`: document the rules, Black Friday command, and decision diagram.
  `.gitignore` excludes local source restore points under `archive/`.
