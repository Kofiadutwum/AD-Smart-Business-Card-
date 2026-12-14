"""Small helpers shared by every app."""

import hashlib
import io
import re
import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.utils.translation import gettext as _

# A broken image library (the host's virus scanner once deleted a Pillow file) must only stop
# picture uploads, never the whole site, so these imports are allowed to fail.
try:
    from PIL import Image, ImageOps, UnidentifiedImageError
except ImportError:
    Image = ImageOps = UnidentifiedImageError = None
try:
    from pillow_heif import register_heif_opener
except ImportError:
    register_heif_opener = None

# --------------------------------------------------------------------------
# Money. Amounts are integers of pesewas everywhere; floats lose pennies.
# --------------------------------------------------------------------------


def format_ghs(minor):
    """12345 -> 'GHS 123.45' (NFR-09)."""
    amount = Decimal(int(minor or 0)) / 100
    return f"GHS {amount:,.2f}"


def rate_value(rate):
    """GHS per USD from an ExchangeRate or a plain number; None when there is none."""
    if not rate:
        return None
    return Decimal(str(getattr(rate, "ghs_per_usd", rate)))


def to_usd(minor, rate):
    """Unrounded dollars for a cedi amount (pesewas) at ``rate``; None without a rate."""
    ghs_per_usd = rate_value(rate)
    if not ghs_per_usd:
        return None
    return Decimal(int(minor or 0)) / 100 / ghs_per_usd


def format_dollars(value):
    """'$9' for whole dollars, else '$8.64'."""
    value = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if value == value.to_integral():
        return f"${value:,.0f}"
    return f"${value:,.2f}"


def format_usd(minor, rate):
    """Approximate dollars for a cedi amount; empty when there is no rate (CUR-01)."""
    value = to_usd(minor, rate)
    return format_dollars(value) if value is not None else ""


def usd_total(amounts):
    """Dollars for (minor, rate) pairs, each at its own rate, added up. None if any
    amount has no rate, so a total is never partly converted."""
    total = Decimal(0)
    for minor, rate in amounts:
        if not minor:
            continue
        value = to_usd(minor, rate)
        if value is None:
            return None
        total += value
    return total


def format_money(minor, rate):
    """'$12.96 (GHS 150.00)' for plain text such as emails, button labels and
    messages; the cedi amount alone without a rate."""
    dollars = format_usd(minor, rate)
    return f"{dollars} ({format_ghs(minor)})" if dollars else format_ghs(minor)


def ghs_to_minor(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def percent_of(minor, percent):
    return int(
        (Decimal(int(minor)) * Decimal(str(percent)) / Decimal(100)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


# --------------------------------------------------------------------------
# Phone numbers
# --------------------------------------------------------------------------

GH_LOCAL = re.compile(r"^0\d{9}$")
# US, Canada and the Caribbean (Jamaica is 876) typed without the +1: ten digits, or eleven with the 1.
# Ghana never clashes: its local numbers start with 0 and are checked first.
NORTH_AMERICA = re.compile(r"^1?[2-9]\d{2}[2-9]\d{6}$")


def normalise_phone(raw):
    """Return an E.164 number or raise ValidationError.

    Ghanaian formats (024 412 3456, 233244123456, +233 24 412 3456) become
    +233244123456, and North American ones (876 555 1234, 1 876 555 1234) become +18765551234.
    Any other country must be written with its + prefix.
    """
    if not raw:
        raise ValidationError(_("Enter a phone number."))
    text = str(raw).strip()
    plus = text.startswith("+") or text.startswith("00")
    digits = re.sub(r"\D", "", text)
    if text.startswith("00"):
        digits = digits[2:]
    if not plus and GH_LOCAL.match(digits):
        return "+233" + digits[1:]
    if digits.startswith("233"):
        if len(digits) != 12:
            raise ValidationError(_("A Ghanaian number has 10 digits, for example 024 412 3456."))
        return "+" + digits
    if not plus and NORTH_AMERICA.match(digits):
        return "+1" + digits[-10:]
    if plus and 7 <= len(digits) <= 15:
        return "+" + digits
    raise ValidationError(
        _("Enter a Ghanaian number such as 024 412 3456, or an international number starting with +.")
    )


def display_phone(e164):
    """+233244123456 -> '+233 24 412 3456', +18765551234 -> '+1 876 555 1234'. Other numbers are left alone."""
    if e164 and e164.startswith("+233") and len(e164) == 13:
        rest = e164[4:]
        return f"+233 {rest[:2]} {rest[2:5]} {rest[5:]}"
    if e164 and e164.startswith("+1") and len(e164) == 12:
        return f"+1 {e164[2:5]} {e164[5:8]} {e164[8:]}"
    return e164 or ""


def whatsapp_digits(e164):
    return re.sub(r"\D", "", e164 or "")


def keep_name(instance, filename):
    """upload_to that keeps the folder/name the app already chose."""
    return filename


# --------------------------------------------------------------------------
# Uploads (SEC-07, NFR-02)
# --------------------------------------------------------------------------

if register_heif_opener:
    register_heif_opener()  # iPhone HEIC and AVIF pictures then open like any other
if Image:
    Image.MAX_IMAGE_PIXELS = 40_000_000  # Pillow warns past this and refuses at twice this, so a small file cannot fill the memory

# Print files are kept exactly as sent, so only types a printer reads (see validate_design_file).
RASTER_TYPES = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
# Pictures are always saved again as WebP, so any type Pillow can read is fine. MPO is a phone's JPEG.
PICTURE_FORMATS = {"JPEG", "MPO", "PNG", "WEBP", "HEIF", "AVIF", "GIF", "BMP", "TIFF"}
PICTURE_ACCEPT = "image/*,.heic,.heif,.avif"  # what the file picker offers
PICTURE_BYTES = 35 * 1024  # every saved picture is squeezed down to this, so pages open fast on mobile data


def _webp_within(image, limit):
    """WebP bytes of ``image`` no bigger than ``limit``: lower the quality first, then the picture size."""
    while True:
        for quality in (80, 65, 50, 40):
            out = io.BytesIO()
            image.save(out, format="WEBP", quality=quality, method=4)
            if out.tell() <= limit:
                return out.getvalue()
        if max(image.size) <= 64:  # shortcut: cannot happen for a real limit, stops a runaway loop
            return out.getvalue()
        # File size follows the pixel count, so aim a little under the limit instead of shrinking in small steps.
        scale = min(0.9, max(0.5, (limit / out.tell()) ** 0.5 * 0.95))
        image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))), Image.LANCZOS)


def small_picture(url, width):
    """A narrower copy of a Cloudinary picture, made and kept by Cloudinary; any other URL is left alone."""
    if not url.startswith("https://res.cloudinary.com/"):
        return url
    return url.replace("/image/upload/", f"/image/upload/c_limit,w_{int(width)},q_auto/", 1)


def process_image(upload, *, folder, max_px=800, max_bytes=None, ratio=None):
    """Validate an uploaded picture and return a resized WebP ContentFile of at most PICTURE_BYTES.

    Pillow must be able to decode it (JPEG, PNG, WebP, HEIC, AVIF, GIF, BMP or TIFF); the file name and
    the browser's content type are not trusted. ``max_bytes`` limits the upload.
    ``ratio`` is a (width, height) shape: a picture of another shape is cropped to it from the middle
    (the browser's crop box normally did it already).
    """
    max_bytes = max_bytes or settings.MAX_IMAGE_UPLOAD_BYTES
    if upload.size > max_bytes:
        raise ValidationError(_("That image is larger than %(mb)d MB.") % {"mb": max_bytes // (1024 * 1024)})
    try:
        image = Image.open(upload)
        image_format = image.format
        image.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ValidationError(_("Upload a picture such as a JPG, PNG, HEIC or WebP file."))
    if image_format not in PICTURE_FORMATS:
        raise ValidationError(_("Upload a picture such as a JPG, PNG, HEIC or WebP file."))

    image = ImageOps.exif_transpose(image)
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
    if ratio:
        want = ratio[0] / ratio[1]
        if abs(image.width / image.height - want) > 0.01:  # already the right shape (cropped in the browser): leave it
            if image.width / image.height > want:
                width = round(image.height * want)
                left = (image.width - width) // 2
                image = image.crop((left, 0, left + width, image.height))
            else:
                height = round(image.width / want)
                top = (image.height - height) // 2
                image = image.crop((0, top, image.width, top + height))
    image.thumbnail((max_px, max_px), Image.LANCZOS)
    return ContentFile(_webp_within(image, PICTURE_BYTES), name=f"{folder}/{uuid.uuid4().hex}.webp")


SVG_ALLOWED_TAGS = {
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
    "defs", "lineargradient", "radialgradient", "stop", "clippath", "mask", "title",
    "desc", "text", "tspan", "use", "symbol",
}


def sanitise_svg(data):
    """Strip scripts, event handlers and external references from an SVG."""
    from defusedxml import ElementTree as SafeET

    try:
        root = SafeET.fromstring(data)
    except Exception:
        raise ValidationError(_("That SVG file could not be read."))

    def local(tag):
        return tag.rsplit("}", 1)[-1].lower()

    if local(root.tag) != "svg":
        raise ValidationError(_("That file is not an SVG image."))

    def clean(element):
        for child in list(element):
            if local(child.tag) not in SVG_ALLOWED_TAGS:
                element.remove(child)
                continue
            clean(child)
        for attr in list(element.attrib):
            name = local(attr)
            value = element.attrib[attr].strip().lower()
            if name.startswith("on") or name == "style" and "url(" in value:
                del element.attrib[attr]
            elif name == "href" and not value.startswith("#"):
                del element.attrib[attr]

    clean(root)
    from xml.etree import ElementTree as ET

    return ET.tostring(root, encoding="utf-8")


def validate_design_file(upload, *, folder):
    """Logos and reference designs for printing: JPG, PNG, WebP, SVG or PDF up to 10 MB.

    Raster files are kept at full resolution because they are going to print.
    """
    if upload.size > settings.MAX_DESIGN_UPLOAD_BYTES:
        raise ValidationError(_("Design files can be up to 10 MB."))
    head = upload.read(2048)
    upload.seek(0)
    if head.startswith(b"%PDF"):
        return ContentFile(upload.read(), name=f"{folder}/{uuid.uuid4().hex}.pdf")
    if b"<svg" in head.lower() or head.lstrip().startswith(b"<?xml"):
        return ContentFile(sanitise_svg(upload.read()), name=f"{folder}/{uuid.uuid4().hex}.svg")
    try:
        image = Image.open(upload)
        image_format = image.format
        image.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValidationError(_("Upload a JPG, PNG, WebP, SVG or PDF file."))
    if image_format not in RASTER_TYPES:
        raise ValidationError(_("Upload a JPG, PNG, WebP, SVG or PDF file."))
    upload.seek(0)
    return ContentFile(upload.read(), name=f"{folder}/{uuid.uuid4().hex}.{RASTER_TYPES[image_format]}")


# --------------------------------------------------------------------------
# Visitors and rate limits
# --------------------------------------------------------------------------


def client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "")


def visitor_hash(request):
    """A salted digest of IP + user agent (ANL-01).

    Enough to tell a repeat scan from a fresh one; not enough to identify a
    person. Ghana's Data Protection Act treats an IP address as personal
    data, so the raw address is never stored.
    """
    raw = "|".join(
        [client_ip(request), request.META.get("HTTP_USER_AGENT", ""), settings.ANALYTICS_SALT]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def rate_limited(key, limit, window_seconds):
    """Count one hit against ``key``; True once the limit is exceeded (SEC-04)."""
    cache_key = f"rl:{key}"
    added = cache.add(cache_key, 1, window_seconds)
    if added:
        return False
    try:
        count = cache.incr(cache_key)
    except ValueError:
        cache.set(cache_key, 1, window_seconds)
        return False
    return count > limit


def clear_rate_limit(key):
    cache.delete(f"rl:{key}")


def safe_next(target):
    """Only follow a relative URL on this site."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None
