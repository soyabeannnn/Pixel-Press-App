"""Image validation and processing. No Flask or AWS code, so it is easy to test."""
import io

from PIL import Image, ImageDraw, ImageFont, ImageOps

MAX_PIXELS = 24_000_000              # about 6000 x 4000
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


def open_checked(data):
    """Return (image, format). Trust the file's contents, never its extension."""
    try:
        img = Image.open(io.BytesIO(data), formats=list(FORMATS))   # reads the header only
    except Exception as exc:
        raise ValueError("Only JPEG, PNG and WebP images are supported") from exc
    # Some phones save JPEGs with an extra embedded picture, which Pillow calls MPO.
    fmt = "JPEG" if img.format == "MPO" else img.format
    if fmt not in FORMATS:
        raise ValueError("Only JPEG, PNG and WebP images are supported")
    if img.width * img.height > MAX_PIXELS:
        raise ValueError("Image dimensions are too large (the limit is 24 megapixels)")
    return img, fmt


def add_watermark(img, text):
    """Draw text in the bottom-right corner, touching only that corner to save memory."""
    margin = max(4, img.width // 50)
    size = max(14, img.width // 20)
    font = ImageFont.load_default(size=size)
    available = img.width - 2 * margin
    if font.getlength(text) > available:      # shrink long text so it is not cut off
        font = ImageFont.load_default(size=max(6, int(size * available / font.getlength(text))))
    style = {"font": font, "anchor": "rd", "stroke_width": max(1, int(font.size) // 16)}
    x, y = img.width - margin, img.height - margin
    left, top, right, bottom = ImageDraw.Draw(img).textbbox((x, y), text, **style)
    box = (max(0, int(left) - 1), max(0, int(top) - 1),
           min(img.width, int(right) + 2), min(img.height, int(bottom) + 2))
    if box[0] >= box[2] or box[1] >= box[3]:
        return
    corner = img.crop(box).convert("RGBA")
    layer = Image.new("RGBA", corner.size, (0, 0, 0, 0))
    # The dark outline keeps white text readable on white posters.
    ImageDraw.Draw(layer).text((x - box[0], y - box[1]), text, fill=(255, 255, 255, 190),
                               stroke_fill=(0, 0, 0, 130), **style)
    img.paste(Image.alpha_composite(corner, layer).convert(img.mode), box)


def process(data, width=None, quality=80, watermark=None, fmt=None):
    """Apply the operations and return (output bytes, file extension)."""
    img, source_format = open_checked(data)
    fmt = fmt or source_format
    if fmt not in FORMATS:
        raise ValueError("Unknown output format")
    profile = img.info.get("icc_profile") if img.mode in ("RGB", "RGBA") else None
    ImageOps.exif_transpose(img, in_place=True)     # respect phone rotation
    if img.mode.startswith("I"):                    # 16-bit greyscale PNG
        img = img.convert("I").point(lambda v: v * (1 / 256)).convert("L")
    mode = "RGBA" if img.has_transparency_data else "RGB"
    if img.mode != mode:
        img = img.convert(mode)
    if width and width < img.width:                 # never enlarge
        img = img.resize((width, max(1, round(img.height * width / img.width))),
                         Image.Resampling.LANCZOS)
    if watermark:
        add_watermark(img, watermark[:60])
    if fmt == "JPEG" and img.mode == "RGBA":        # JPEG has no transparency
        flat = Image.new("RGB", img.size, "white")
        flat.paste(img, mask=img.getchannel("A"))
        img = flat
    options = {} if fmt == "PNG" else {"quality": quality}
    if profile:                                     # keep colours correct on phone photos
        options["icc_profile"] = profile
    out = io.BytesIO()
    img.save(out, fmt, **options)
    return out.getvalue(), FORMATS[fmt]
