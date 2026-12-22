import os
import io
import re
import sys
import argparse
import tinify
from PIL import Image, ImageChops
from dotenv import load_dotenv
from log_handler import CompressionLogger

# The progress output uses non-ASCII characters, which raise UnicodeEncodeError
# on the default Windows console codepage (cp1252). Because those prints happen
# after the file is written, an encoding failure would otherwise be reported as
# a failed compression.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding='utf-8', errors='replace')
    except (AttributeError, ValueError):
        pass  # Not a reconfigurable stream (e.g. redirected/wrapped output).

# Load environment variables from .env file
load_dotenv()

# Retrieve the TinyPNG API key from environment variables
TINIFY_API_KEY = os.getenv("TINIFY_API_KEY")

# Set the API key for tinify
tinify.key = TINIFY_API_KEY

# Initialize the compression logger
logger = CompressionLogger()

def parse_dimensions_from_text(text):
    """
    Extract dimensions from text (filename or folder name). Supports multiple formats:
    - image_800x600.png
    - photo-1920x1080.jpg
    - file.800-600.png
    - image_800_600.jpg
    - img(800x600).png
    - img[800x600].png
    - 1518x1518 (folder names)
    - 400x400 (folder names)
    
    Returns: tuple (width, height) or None if no dimensions found
    """
    # Remove file extension to avoid issues
    text_clean = os.path.splitext(text)[0]
    
    # Exclude date patterns (YYYY-MM-DD, MM-DD, YYYYMMDD, etc.)
    # This prevents "2026-05-08" or "05-08" from being parsed as dimensions
    # Ignore the date itself, not dimensions elsewhere in the same filename.
    text_clean = re.sub(
        r'(?<!\d)(?:\d{4}[-_]\d{2}[-_]\d{2}|\d{2}[-_]\d{2}(?:[-_]\d{2,4})?)(?!\d)',
        '', text_clean,
    )
    
    # Pattern to match dimension formats: WIDTHxHEIGHT or WIDTH-HEIGHT or WIDTH_HEIGHT
    # Supports delimiters: x, X, -, _, within various contexts
    # Prioritize 'x' or 'X' over '-' or '_' to avoid date-like patterns
    patterns = [
        r'^(\d{3,5})[xX](\d{3,5})$',                           # Exact match with 'x': "1518x1518"
        r'[_\.\(\[\s\-](\d{3,5})[xX](\d{3,5})[_\)\]\s\-]?',    # "800x600" with delimiters (including hyphen)
        r'^(\d{3,5})[_\-](\d{3,5})$',                           # Exact match with '-' or '_': "800-600" (min 3 digits each)
        r'[_\.\(\[\s\-](\d{3,5})[_\-](\d{3,5})[_\)\]\s\-]?',   # "800-600" or "800_600" with delimiters (including hyphen)
    ]
    
    for pattern in patterns:
        match = re.search(pattern, text_clean)
        if match:
            try:
                width = int(match.group(1))
                height = int(match.group(2))
                # Validate dimensions are reasonable (between 8 and 16000 pixels)
                # Minimum 8x8 to avoid tiny dimensions from date mismatches
                if 8 <= width <= 16000 and 8 <= height <= 16000:
                    return (width, height)
            except (ValueError, AttributeError):
                continue
    
    return None

def parse_dimensions_from_filename(filename):
    """
    Extract dimensions from filename. Wrapper for backward compatibility.
    
    Returns: tuple (width, height) or None if no dimensions found
    """
    return parse_dimensions_from_text(filename)

def parse_dimensions_from_folder_path(folder_path):
    """
    Extract dimensions from folder path by checking each folder level.
    Looks for patterns like "1518x1518" or "400x400" in folder names.
    
    Args:
        folder_path: Full path to check for dimension patterns
        
    Returns: tuple (width, height) or None if no dimensions found
    """
    # Split path into components and check each one
    path_parts = os.path.normpath(folder_path).split(os.sep)
    
    # Check from most specific (deepest) to least specific
    for part in reversed(path_parts):
        if part:  # Skip empty parts
            dimensions = parse_dimensions_from_text(part)
            if dimensions:
                return dimensions
    
    return None

def is_image_file(filename):
    """
    Check if a file is an image based on its extension.
    Feel free to expand this list to include other formats.
    """
    valid_extensions = [".png", ".jpg", ".jpeg", ".webp", ".gif"]
    ext = os.path.splitext(filename)[1].lower()
    return ext in valid_extensions

def select_output_format(src_path: str | os.PathLike[str]) -> tuple[str, str]:
    """Choose a banner format by destination, returning format and reason.

    MCC's Campaigns tool uses PNG email heroes and department/showcase banners;
    its Landing Pages tool uses browser assets. A 900x525 banner can serve either
    destination, so explicit email/web labels and E/L suffixes outrank size.
    Social-media assets (SM suffix or social label) always stay PNG.
    Unknown destinations use PNG; GIFs retain their existing animation pipeline.
    """
    path = os.fspath(src_path).replace('\\', '/')
    filename = path.rsplit('/', 1)[-1]
    stem, extension = os.path.splitext(filename)
    if extension.lower() == '.gif':
        return 'gif', 'GIF retained (animation-compatible output)'

    email_label = re.search(
        r'(?:^|[/_.\s-])(?:emails?|e-mails?|mailchimp|newsletters?)(?=$|[/_.\s-])',
        path, re.IGNORECASE,
    )
    if email_label or re.search(r'\d{3,5}x\d{3,5}E(?:$|[_.\s-])', stem, re.IGNORECASE):
        return 'png', 'email destination (label or E suffix)'

    # Social-media uploads stay PNG; SM suffix or label outranks web markers.
    social_label = re.search(
        r'(?:^|[/_.\s-])(?:social(?:[\s_-]*media)?)(?=$|[/_.\s-])',
        path, re.IGNORECASE,
    )
    if social_label or re.search(r'\d{3,5}x\d{3,5}SM(?:$|[_.\s-])', stem, re.IGNORECASE):
        return 'png', 'social-media destination (label or SM suffix)'

    web_label = re.search(
        r'(?:^|[/_.\s-])(?:web|website|landing(?:[\s_-]*pages?)?|desktop|tablet|mobile)(?=$|[/_.\s-])',
        path, re.IGNORECASE,
    )
    if web_label or re.search(r'\d{3,5}x\d{3,5}L(?:$|[_.\s-])', stem, re.IGNORECASE):
        return 'webp', 'landing-page destination (label or L suffix)'

    # Classify the asset's intended slot, not a CLI resize override.
    dimensions = (parse_dimensions_from_filename(filename)
                  or parse_dimensions_from_folder_path(os.path.dirname(path)))
    if dimensions is None:
        with Image.open(src_path) as image:
            dimensions = image.size

    if dimensions in {(900, 525), (1320, 350), (520, 400)}:
        return 'png', f'{dimensions[0]}x{dimensions[1]} email/shared banner slot'
    if dimensions in {(1600, 500), (1920, 500)}:
        return 'webp', f'{dimensions[0]}x{dimensions[1]} desktop web banner slot'
    return 'png', 'destination unknown; PNG compatibility fallback'


def has_alpha(img):
    """Return True if the image carries transparency information."""
    return img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)


# A border is only considered "blank" when every channel is at least this
# bright. Anything darker or more saturated is treated as artwork, not padding.
WHITE_BORDER_THRESHOLD = 240


def is_blank_border_color(color):
    """
    Return True when `color` looks like empty padding (near-white) rather than
    part of the artwork. Guards trim_borders against eating a full-bleed design
    whose corner pixel happens to be a solid brand color.
    """
    if isinstance(color, (int, float)):  # grayscale
        return color >= WHITE_BORDER_THRESHOLD
    # Ignore any alpha component; only the color channels decide.
    return all(channel >= WHITE_BORDER_THRESHOLD for channel in color[:3])


def trim_borders(img):
    """
    Remove uniform surrounding whitespace/border from an image so that a logo
    fills its own bounding box. Uses the alpha channel when present, otherwise
    the top-left corner pixel -- but only when that corner is actually blank
    (near-white). A colored corner means the image bleeds to its edges, so it
    is left untouched.

    Returns a (possibly) cropped copy of the image.
    """
    if has_alpha(img):
        # Trim based on the transparent region.
        alpha = img.convert('RGBA').getchannel('A')
        bbox = alpha.getbbox()
        if bbox:
            return img.crop(bbox)
        return img

    # Trim based on the background color sampled from the top-left corner.
    rgb = img.convert('RGB')
    bg_color = rgb.getpixel((0, 0))
    if not is_blank_border_color(bg_color):
        # Full-bleed artwork: cropping here would delete real content.
        return img

    background = Image.new('RGB', img.size, bg_color)
    diff = ImageChops.difference(rgb, background)
    bbox = diff.getbbox()
    if bbox:
        return img.crop(bbox)
    return img


def fit_with_padding(img, target_dimensions, max_upscale=2.0):
    """
    Resize an image to fit within target_dimensions while preserving its aspect
    ratio, then center it on a canvas of exactly target_dimensions (padding with
    transparency for images with alpha, otherwise white). This avoids the
    stretching that occurs when forcing an exact width x height.

    Args:
        img: The source Pillow image.
        target_dimensions: Tuple (width, height) of the final canvas.
        max_upscale: Maximum upscale factor. A value of 2.0 means the image is
            never scaled to more than twice its original size. Pass None to
            disable the cap.

    Returns: A new image of size target_dimensions.
    """
    target_w, target_h = target_dimensions
    w, h = img.size

    # Scale to fit inside the target box, preserving aspect ratio.
    scale = min(target_w / w, target_h / h)
    if max_upscale is not None:
        scale = min(scale, max_upscale)

    new_w = max(1, round(w * scale))
    new_h = max(1, round(h * scale))
    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

    # Build the padded canvas.
    if has_alpha(img):
        canvas = Image.new('RGBA', (target_w, target_h), (0, 0, 0, 0))
        resized = resized.convert('RGBA')
        offset = ((target_w - new_w) // 2, (target_h - new_h) // 2)
        canvas.paste(resized, offset, resized)
    else:
        canvas = Image.new('RGB', (target_w, target_h), (255, 255, 255))
        if resized.mode != 'RGB':
            resized = resized.convert('RGB')
        offset = ((target_w - new_w) // 2, (target_h - new_h) // 2)
        canvas.paste(resized, offset)

    return canvas


def scale_to_max_width(img, max_width):
    """
    Scale an image down to max_width if it's wider than that, preserving aspect
    ratio. Unlike fit_with_padding, this never pads onto a fixed canvas and
    never upscales -- an image already at or under max_width is returned as-is.

    Args:
        img: The source Pillow image.
        max_width: The widest the image is allowed to be, in pixels.

    Returns: The original image, or a proportionally resized copy.
    """
    w, h = img.size
    if w <= max_width:
        return img

    scale = max_width / w
    new_w = max_width
    new_h = max(1, round(h * scale))
    return img.resize((new_w, new_h), Image.Resampling.LANCZOS)


def scale_to_width(img, width, max_upscale=2.0):
    """
    Scale an image proportionally to exactly `width` pixels wide (height follows
    the aspect ratio). No padding. Upscaling is capped at max_upscale, so a
    small source may end up narrower than `width`.

    Args:
        img: PIL Image object
        width: Desired output width in pixels.
        max_upscale: Maximum upscale factor (None = uncapped).

    Returns: The original image, or a proportionally resized copy.
    """
    w, h = img.size
    scale = width / w
    if max_upscale is not None:
        scale = min(scale, max_upscale)
    new_w = max(1, round(w * scale))
    new_h = max(1, round(h * scale))
    if (new_w, new_h) == (w, h):
        return img
    return img.resize((new_w, new_h), Image.Resampling.LANCZOS)


def lossless_compress_in_memory(src_path, target_dimensions=None, target_dpi=None, convert_to=None, max_upscale=2.0, trim=True, max_width=None, target_width=None):
    """
    Open the image with Pillow, optionally resize based on target dimensions,
    do (mostly) lossless compression in memory, and return the resulting bytes.
    This helps reduce file size before sending to Tinify.

    Args:
        src_path: Path to the source image
        target_dimensions: Optional tuple (width, height) to resize image to
        target_dpi: Optional DPI value to set for the image
        convert_to: Optional target format string (e.g., 'png', 'jpeg', 'webp')
        max_upscale: Maximum upscale factor when resizing (2.0 = never more than 2x)
        trim: When True, trim uniform borders/whitespace before resizing
        target_width: Optional exact width (from --width alone); used only when
            target_dimensions is unset. Proportional, no padding, upscale
            capped by max_upscale.
        max_width: Optional cap in pixels; used only when target_dimensions is
            not set (an exact target always wins). Scales down proportionally,
            never pads, never upscales.
    """
    # Map of common format names to Pillow format strings
    FORMAT_MAP = {
        'png': 'PNG',
        'jpg': 'JPEG',
        'jpeg': 'JPEG',
        'webp': 'WEBP',
        'gif': 'GIF',
    }

    # Read the image
    with Image.open(src_path) as img:
        # Pillow identifies format from the file itself,
        # which can differ from the extension in rare cases.
        img_format = img.format

        # An image that already matches the requested dimensions is left
        # geometrically untouched -- no trim, no resize, no padding.
        already_target_size = bool(target_dimensions) and img.size == tuple(target_dimensions)
        if already_target_size:
            print(f"  Already {img.size[0]}x{img.size[1]}; skipping trim/resize")
            target_dimensions = None

        # Trim surrounding whitespace/border so the subject fills its own
        # bounding box before any aspect-preserving resize.
        if trim and not already_target_size:
            img = trim_borders(img)

        # Override format if conversion requested
        if convert_to:
            img_format = FORMAT_MAP.get(convert_to.lower(), convert_to.upper())
            # Converting to a non-RGBA format from RGBA (e.g., PNG->JPEG) needs mode conversion
            if img_format == 'JPEG' and img.mode in ('RGBA', 'P', 'LA'):
                img = img.convert('RGB')
            # Converting to PNG/WEBP from non-alpha mode is fine as-is

        # Apply resizing if target dimensions provided. Preserve the aspect
        # ratio (fit + center-pad) instead of stretching, and cap upscaling.
        if target_dimensions:
            target_width, target_height = target_dimensions
            img = fit_with_padding(img, target_dimensions, max_upscale=max_upscale)
            print(f"  Resized to fit {target_width}x{target_height} "
                  f"(aspect preserved, max upscale {max_upscale}x)")
        elif target_width:
            # --width without --height: proportional scale to that width.
            before = img.size
            img = scale_to_width(img, target_width, max_upscale=max_upscale)
            print(f"  Scaled to width {target_width}px "
                  f"({before[0]}x{before[1]} -> {img.size[0]}x{img.size[1]}, "
                  f"aspect preserved, max upscale {max_upscale}x)")
        elif max_width and not already_target_size:
            # No exact target for this file -- fall back to a proportional
            # width cap instead of leaving the image at its original size.
            before_w = img.size[0]
            img = scale_to_max_width(img, max_width)
            if img.size[0] != before_w:
                print(f"  Scaled down to max width {max_width}px "
                      f"({before_w}px -> {img.size[0]}px, aspect preserved, no upscale)")
            else:
                print(f"  Already <= {max_width}px wide; left untouched")
        
        # Set DPI if specified
        if target_dpi:
            print(f"  Setting DPI to: {target_dpi}")

        # Prepare an in-memory buffer
        buffer = io.BytesIO()

        # Special handling for GIF files to preserve animation
        if img_format == "GIF" and 'duration' in img.info:
            # Save all frames for animated GIFs
            frames = []
            try:
                while True:
                    frames.append(img.copy())
                    img.seek(img.tell() + 1)
            except EOFError:
                pass
            
            # Reset position
            img.seek(0)
            
            # Save the animated GIF with optimization
            frames[0].save(
                buffer,
                format='GIF',
                save_all=True,
                append_images=frames[1:],
                optimize=True,
                duration=img.info['duration'],
                loop=img.info.get('loop', 0)
            )
        elif img_format == "GIF":
            # For static GIFs, just optimize
            img.save(buffer, format="GIF", optimize=True)
        # For JPEG, we can minimize quality loss by using quality=100 + optimize
        # For PNG, we can use optimize=True which is lossless
        # For other formats, just save them in their original format if possible
        elif img_format == "JPEG":
            save_kwargs = {"format": "JPEG", "quality": 100, "optimize": True}
            if target_dpi:
                save_kwargs["dpi"] = (target_dpi, target_dpi)
            img.save(buffer, **save_kwargs)
        elif img_format == "PNG":
            # Pillow's "optimize=True" for PNG is typically lossless
            save_kwargs = {"format": "PNG", "optimize": True}
            if target_dpi:
                save_kwargs["dpi"] = (target_dpi, target_dpi)
            img.save(buffer, **save_kwargs)
        elif img_format == "WEBP":
            # If you want to keep WebP, Pillow can do lossless webp
            # "lossless=True" is possible from Pillow 9.0 onwards
            # fallback to a good default if older Pillow version
            save_kwargs = {"format": "WEBP", "quality": 100, "method": 6}
            if target_dpi:
                save_kwargs["dpi"] = (target_dpi, target_dpi)
            try:
                save_kwargs["lossless"] = True
                img.save(buffer, **save_kwargs)
            except TypeError:
                # For older Pillow versions, just do the default
                del save_kwargs["lossless"]
                img.save(buffer, **save_kwargs)
        else:
            # If it's some other format, attempt saving in the same format
            # or default to PNG as a fallback
            try:
                save_kwargs = {"format": img_format}
                if target_dpi:
                    save_kwargs["dpi"] = (target_dpi, target_dpi)
                img.save(buffer, **save_kwargs)
            except ValueError:
                # If Pillow doesn't support the original format for saving,
                # fallback to PNG
                save_kwargs = {"format": "PNG", "optimize": True}
                if target_dpi:
                    save_kwargs["dpi"] = (target_dpi, target_dpi)
                img.save(buffer, **save_kwargs)

        # Get the compressed bytes
        return buffer.getvalue()

def compress_images(input_folder, output_folder, target_size=None, target_dpi=None, convert_to=None, max_upscale=2.0, trim=True, max_width=None, dry_run=False, target_width=None, email_max_width=None):
    """
    Recursively find and compress images from input_folder,
    then save them to output_folder, preserving subdirectories.

    Args:
        input_folder: Path to input folder containing images
        output_folder: Path to output folder for compressed images
        target_size: Optional tuple (width, height) to resize all images to
        target_dpi: Optional DPI value to set for all images
        convert_to: Optional fixed format, or 'auto' for destination-based selection
        max_width: Optional proportional width cap applied to files that don't
            resolve an exact target_dimensions (see lossless_compress_in_memory)
        dry_run: Preview output paths and formats without writing images or
            calling Tinify
        target_width: Optional command-line width (--width without --height);
            scales every image proportionally to it, overriding subfolder and
            filename dimensions
        email_max_width: Optional width cap for files that --convert-to auto
            sends to email (PNG for an email label/slot or an unknown
            destination; not social-media files). Like max_width, it never
            overrides an exact size; the smaller of the two caps wins.
    """
    total_processed = 0
    total_successful = 0
    
    for root, dirs, files in os.walk(input_folder):
        for file in files:
            if is_image_file(file):
                # Build the full source (input) path
                src_path = os.path.join(root, file)

                # Calculate the relative path to preserve the folder structure
                relative_path = os.path.relpath(src_path, input_folder)

                total_processed += 1
                
                try:
                    output_format = convert_to
                    format_reason = None
                    if convert_to and convert_to.lower() == 'auto':
                        output_format, format_reason = select_output_format(src_path)

                    dest_path = os.path.join(output_folder, relative_path)
                    if output_format:
                        ext_map = {'png': '.png', 'jpg': '.jpg', 'jpeg': '.jpg', 'webp': '.webp', 'gif': '.gif'}
                        new_ext = ext_map.get(output_format.lower(), '.' + output_format.lower())
                        dest_path = os.path.splitext(dest_path)[0] + new_ext

                    print(f"{'Would compress' if dry_run else 'Compressing'}: {src_path} -> {dest_path}")
                    if format_reason:
                        print(f"  Auto format: {output_format.upper()} -- {format_reason}")

                    # Get original file size
                    original_size = os.path.getsize(src_path)
                    
                    # Determine target dimensions with priority:
                    # 1. Command line target_size (highest priority)
                    # 2. Subfolder name dimensions
                    # 3. Filename dimensions (lowest priority)
                    target_dimensions = target_size
                    dimension_source = "command line"
                    
                    if not target_dimensions and target_width:
                        print(f"  Target width: {target_width}px (from command line, proportional)")
                    elif not target_dimensions:
                        # Try to get dimensions from folder path
                        folder_dimensions = parse_dimensions_from_folder_path(root)
                        if folder_dimensions:
                            target_dimensions = folder_dimensions
                            dimension_source = "subfolder"
                    
                    if not target_dimensions and not target_width:
                        # Fallback to filename parsing
                        filename_dimensions = parse_dimensions_from_filename(file)
                        if filename_dimensions:
                            target_dimensions = filename_dimensions
                            dimension_source = "filename"
                    
                    if target_dimensions:
                        print(f"  Target dimensions: {target_dimensions[0]}x{target_dimensions[1]} (from {dimension_source})")

                    file_max_width = max_width
                    if (email_max_width and format_reason and output_format == 'png'
                            and not format_reason.startswith('social')):
                        file_max_width = min(max_width or email_max_width, email_max_width)
                        if not target_dimensions and not target_width:
                            print(f"  Email max width: {file_max_width}px")

                    if dry_run:
                        total_successful += 1
                        continue

                    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                    
                    # 1) First do a lossless in-memory compression (with optional resizing, DPI, and format conversion)
                    precompressed_data = lossless_compress_in_memory(src_path, target_dimensions, target_dpi, output_format, max_upscale, trim, file_max_width, target_width)

                    # 2) Then pass that data to Tinify -- except GIFs, which the
                    # Tinify API does not accept (it only supports PNG/JPEG/WebP).
                    # For GIF output, Pillow's own optimization above is the final step.
                    is_gif_output = output_format.lower() == 'gif' if output_format else src_path.lower().endswith('.gif')
                    if is_gif_output:
                        with open(dest_path, 'wb') as f:
                            f.write(precompressed_data)
                    else:
                        source = tinify.from_buffer(precompressed_data)
                        source.to_file(dest_path)
                    
                    # Get compressed file size
                    compressed_size = os.path.getsize(dest_path)
                    
                    # Log the successful compression
                    log_result = logger.log_compression(
                        filename=relative_path,
                        original_size=original_size,
                        compressed_size=compressed_size
                    )
                    
                    # Print compression results
                    savings_pct = log_result['savings']
                    print(f"Compressed {relative_path}: {log_result['original_size']:.2f}KB → {log_result['compressed_size']:.2f}KB ({savings_pct:.2f}% saved)")
                    
                    total_successful += 1

                except tinify.errors.AccountError as e:
                    error_msg = f"Account Error: {e.message}"
                    print(error_msg)
                    print("Verify your API key and account limits.")
                    logger.log_error(relative_path, error_msg)
                    
                except tinify.errors.ClientError as e:
                    error_msg = f"Client Error: {e.message}"
                    print(error_msg)
                    print("Check source image and request options.")
                    logger.log_error(relative_path, error_msg)
                    
                except tinify.errors.ServerError as e:
                    error_msg = f"Server Error: {e.message}"
                    print(error_msg)
                    print("Temporary issue with the Tinify API.")
                    logger.log_error(relative_path, error_msg)
                    
                except tinify.errors.ConnectionError as e:
                    error_msg = f"Connection Error: {e.message}"
                    print(error_msg)
                    print("A network connection error occurred.")
                    logger.log_error(relative_path, error_msg)
                    
                except Exception as e:
                    error_msg = f"An unexpected error occurred: {e}"
                    print(error_msg)
                    logger.log_error(relative_path, error_msg)
    
    return total_processed, total_successful

def parse_size_argument(size_str):
    """
    Parse size argument in format "WIDTHxHEIGHT" (e.g., "800x600")
    Returns tuple (width, height) or None if invalid
    """
    if not size_str:
        return None
    
    try:
        if 'x' in size_str.lower():
            width, height = size_str.lower().split('x')
            return (int(width), int(height))
        elif '-' in size_str:
            width, height = size_str.split('-')
            return (int(width), int(height))
    except (ValueError, IndexError):
        pass
    
    print(f"Warning: Invalid size format '{size_str}'. Expected format: WIDTHxHEIGHT (e.g., 800x600)")
    return None

def main():
    parser = argparse.ArgumentParser(description='Compress and optimize images using TinyPNG API')
    parser.add_argument('input_folder', nargs='?', help='Input folder containing images to compress')
    parser.add_argument('output_folder', nargs='?', help='Output folder for compressed images')
    parser.add_argument('--size', '-s', help='Target size in format WIDTHxHEIGHT (e.g., 800x600)')
    parser.add_argument('--dpi', '-d', type=int, help='Target DPI for images (e.g., 72, 300)')
    parser.add_argument('--convert-to', '-c', choices=['auto', 'png', 'jpg', 'jpeg', 'webp', 'gif'], help='Target format; auto chooses PNG for email/shared/unknown banners and WebP for labeled web banners. Explicit formats force every image to that format; omitted keeps the source format')
    parser.add_argument('--dry-run', action='store_true', help='Preview output names, sizes, and auto-format reasons without writing images or calling Tinify (no API key required)')
    parser.add_argument('--width', '-w', type=int, help='Target width in pixels. With --height: exact fit + pad. Alone: scale proportionally to this width (upscale capped by --max-upscale), overriding subfolder/filename sizes')
    parser.add_argument('--height', type=int, help='Target height in pixels')
    parser.add_argument('--max-width', '-mw', type=int, help='Scale images down to this width if wider, preserving aspect ratio (no padding, never upscales). Only applies to files that do not resolve an exact --size/--width+--height, subfolder, or filename target, which always take priority')
    parser.add_argument('--email-max-width', type=int, help='With --convert-to auto: scale PNG output for email (email label/slot or unknown destination; not social media) down to this width if wider, e.g. 900. Exact sizes still take priority')
    parser.add_argument('--max-upscale', type=float, default=2.0, help='Maximum upscale factor when resizing (default: 2.0; 1.0 = never enlarge)')
    parser.add_argument('--no-trim', dest='trim', action='store_false', help='Disable trimming of surrounding whitespace/border before resizing')
    
    args = parser.parse_args()

    if not args.dry_run and not TINIFY_API_KEY:
        parser.error('TINIFY_API_KEY is not set in the environment variables.')
    
    # Get input and output folders
    if args.input_folder and args.output_folder:
        input_folder = args.input_folder
        output_folder = args.output_folder
    else:
        # Fallback to interactive mode if not provided
        input_folder = input("Enter the input folder path: ").strip()
        output_folder = input("Enter the output folder path: ").strip()
    
    # Validate input folder
    if not os.path.isdir(input_folder):
        print("Error: The specified input folder does not exist.")
        return
    
    # Parse size arguments
    target_size = None
    target_width = None
    if args.size:
        target_size = parse_size_argument(args.size)
    elif args.width and args.height:
        target_size = (args.width, args.height)
    elif args.width:
        target_width = args.width
    elif args.height:
        print("Warning: --height requires --width. Ignoring --height.")
    
    # Validate DPI
    target_dpi = args.dpi
    if target_dpi and (target_dpi < 1 or target_dpi > 3000):
        print("Warning: DPI should be between 1 and 3000. Using default DPI.")
        target_dpi = None
    
    # Print settings
    print(f"Input folder: {input_folder}")
    print(f"Output folder: {output_folder}")
    if target_size:
        print(f"Target size: {target_size[0]}x{target_size[1]} (command line override)")
    elif target_width:
        print(f"Target width: {target_width}px (command line override, proportional height)")
    else:
        print("Target size: Auto-detect from subfolders/filenames")
    print(f"Resize mode: fit + center-pad (aspect preserved), max upscale {args.max_upscale}x")
    if args.max_width:
        print(f"Max width fallback: {args.max_width}px (proportional, no padding, no upscale; "
              f"applies only where no exact size is resolved above)")
    print(f"Trim borders: {'enabled' if args.trim else 'disabled'}")
    if target_dpi:
        print(f"Target DPI: {target_dpi}")
    if args.convert_to:
        print(f"Convert to: {args.convert_to.upper()}")
    print("Size detection priority: Command line > Subfolder name > Filename")
    print("-" * 50)
    
    # Create output folder if it doesn't exist
    if not args.dry_run:
        os.makedirs(output_folder, exist_ok=True)
    
    # Start compression
    total_processed, total_successful = compress_images(input_folder, output_folder, target_size, target_dpi, args.convert_to, args.max_upscale, args.trim, args.max_width, args.dry_run, target_width, args.email_max_width)
    print("-" * 50)
    print('Dry run completed (no images written or Tinify calls).' if args.dry_run else 'Image compression process completed.')
    print(f"Files processed: {total_processed}")
    print(f"{'Planned images' if args.dry_run else 'Successfully compressed'}: {total_successful}")
    if total_processed > 0:
        success_rate = (total_successful / total_processed) * 100
        print(f"Success rate: {success_rate:.1f}%")

if __name__ == "__main__":
    main()
