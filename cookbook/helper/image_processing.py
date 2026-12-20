import os
from io import BytesIO

from django.utils.translation import gettext as _
from PIL import Image, ImageOps

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()  # lets Pillow open HEIC/HEIF photos from iPhones and Samsung phones
except ImportError:  # pragma: no cover
    pass


def rescale_image_jpeg(image_object, base_width=1020):
    img = ImageOps.exif_transpose(Image.open(image_object))
    icc_profile = img.info.get('icc_profile')  # remember color profile to not mess up colors
    width_percent = (base_width / float(img.size[0]))
    height = int((float(img.size[1]) * float(width_percent)))

    img = img.resize((base_width, height), Image.LANCZOS)
    img_bytes = BytesIO()
    img.save(img_bytes, 'JPEG', quality=90, optimize=True, icc_profile=icc_profile)

    return img_bytes


def rescale_image_png(image_object, base_width=1020):
    image_object = ImageOps.exif_transpose(Image.open(image_object))
    wpercent = (base_width / float(image_object.size[0]))
    hsize = int((float(image_object.size[1]) * float(wpercent)))
    img = image_object.resize((base_width, hsize), Image.LANCZOS)

    im_io = BytesIO()
    img.save(im_io, 'PNG', quality=90)
    return im_io


def rescale_image_webp(image_object, base_width=1020):
    image_object = ImageOps.exif_transpose(Image.open(image_object))
    wpercent = (base_width / float(image_object.size[0]))
    hsize = int((float(image_object.size[1]) * float(wpercent)))
    img = image_object.resize((base_width, hsize), Image.LANCZOS)

    im_io = BytesIO()
    img.save(im_io, 'WEBP', quality=90)
    return im_io


def rescale_image_gif(image_object, base_width=1020):
    image_object = Image.open(image_object)
    im_io = BytesIO()

    if getattr(image_object, "is_animated", False):
        image_object.save(im_io, 'GIF', save_all=True)
    else:
        wpercent = (base_width / float(image_object.size[0]))
        hsize = int((float(image_object.size[1]) * float(wpercent)))
        img = image_object.convert('RGBA').resize((base_width, hsize), Image.LANCZOS).convert('P', dither=Image.NONE)
        img.save(im_io, 'GIF')
    return im_io


def get_filetype(name):
    try:
        return os.path.splitext(name)[1]
    except Exception:
        return '.jpeg'


def is_file_type_allowed(filename, image_only=False):
    is_file_allowed = False
    allowed_file_types = ['.pdf', '.docx', '.xlsx', '.css', '.mp4', '.mov']
    allowed_image_types = ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.heif', '.mpo']
    check_list = allowed_image_types
    if not image_only:
        check_list += allowed_file_types

    for file_type in check_list:
        if filename.lower().endswith(file_type):
            is_file_allowed = True

    return is_file_allowed


def strip_image_meta(image_object, file_format):
    if file_format == 'GIF':
        im_io = BytesIO()
        if getattr(image_object, "is_animated", False):
            image_object.save(im_io, file_format, save_all=True)
        else:
            image_object.save(im_io, file_format)
        return im_io

    image_object = ImageOps.exif_transpose(image_object)
    data = list(image_object.getdata())
    image_without_exif = Image.new(image_object.mode, image_object.size)
    image_without_exif.putdata(data)

    im_io = BytesIO()
    image_without_exif.save(im_io, file_format)
    return im_io


# Formats Pillow may report for an uploaded image, and the format it is stored as.
# MPO is a JPEG with extra frames (Android Ultra HDR gain maps, many cameras) and HEIF comes from iPhones and Samsung
# phones; both are converted to an ordinary JPEG.
ALLOWED_IMAGE_FORMATS = {'JPEG': 'JPEG', 'MPO': 'JPEG', 'HEIF': 'JPEG', 'PNG': 'PNG', 'WEBP': 'WEBP', 'GIF': 'GIF'}
FORMAT_EXTENSIONS = {'JPEG': '.jpeg', 'PNG': '.png', 'WEBP': '.webp', 'GIF': '.gif'}

MAX_IMAGE_WIDTH = 1020  # images are scaled down to this width when they are larger than COMPRESS_ABOVE_BYTES
COMPRESS_ABOVE_BYTES = 500_000
MAX_IMAGE_SIDE = 2400  # no stored image is larger than this on its long side, whatever its file size
MAX_DECODE_PIXELS = 100_000_000  # refuse to decode anything bigger (memory); JPEGs are measured after draft scaling


class ImageProcessingError(Exception):
    """The uploaded file can't be used as an image. The message is meant for the user."""


def _open_image(image_object):
    image_object.seek(0)
    try:
        img = Image.open(image_object)
        file_format = img.format
        if file_format not in ALLOWED_IMAGE_FORMATS:
            raise ImageProcessingError(_('Unsupported image type.'))
        # JPEGs can be decoded at 1/2, 1/4 or 1/8 size directly, which keeps memory low for 50+ MP phone photos
        img.draft(None, (MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        if img.width * img.height > MAX_DECODE_PIXELS:
            raise ImageProcessingError(_('The image is too large.'))
        img.load()  # decodes the (first) frame
    except ImageProcessingError:
        raise
    except Image.DecompressionBombError:
        raise ImageProcessingError(_('The image is too large.'))
    except Exception:
        raise ImageProcessingError(_('Unsupported image type.'))
    return img, file_format


def _target_size(width, height, file_size):
    scale = 1.0
    if file_size > COMPRESS_ABOVE_BYTES and width > MAX_IMAGE_WIDTH:
        scale = MAX_IMAGE_WIDTH / width
    if max(width, height) * scale > MAX_IMAGE_SIDE:
        scale = MAX_IMAGE_SIDE / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def _file_size(image_object):
    size = getattr(image_object, 'size', None)
    if isinstance(size, int):
        return size
    image_object.seek(0, os.SEEK_END)
    size = image_object.tell()
    image_object.seek(0)
    return size


def normalize_image(image_object):
    """
    Turns an uploaded image into one that is safe and sensible to store and serve.

    Phone formats (Ultra HDR/MPO JPEG, HEIC) become JPEG, the EXIF orientation is applied, all metadata except the
    colour profile (EXIF, GPS location, XMP) is dropped and large images are scaled down instead of being rejected.

    :return: (BytesIO with the stored image, file extension)
    :raises ImageProcessingError: with a message for the user when the file can't be used
    """
    img, file_format = _open_image(image_object)
    file_size = _file_size(image_object)
    output_format = ALLOWED_IMAGE_FORMATS[file_format]

    if output_format == 'GIF':
        image_object.seek(0)
        if file_size > COMPRESS_ABOVE_BYTES or getattr(img, 'is_animated', False):
            return rescale_image_gif(image_object), FORMAT_EXTENSIONS['GIF']
        return strip_image_meta(img, 'GIF'), FORMAT_EXTENSIONS['GIF']

    icc_profile = img.info.get('icc_profile')  # keep the colour profile so colours don't shift
    img = ImageOps.exif_transpose(img)

    size = _target_size(img.width, img.height, file_size)
    if size != img.size:
        img = img.resize(size, Image.LANCZOS)

    save_args = {'icc_profile': icc_profile} if icc_profile else {}
    if output_format == 'JPEG':
        if img.mode not in ('RGB', 'L'):
            if img.mode == 'CMYK':
                save_args.pop('icc_profile', None)  # a CMYK profile doesn't describe the converted RGB pixels
            img = img.convert('RGB')
        save_args.update(quality=90, optimize=True)
    elif output_format == 'WEBP':
        save_args.update(quality=90)

    # Pillow only writes EXIF/XMP when they are passed to save(), so the stored file carries none of it
    img_bytes = BytesIO()
    img.save(img_bytes, output_format, **save_args)
    img_bytes.seek(0)
    return img_bytes, FORMAT_EXTENSIONS[output_format]


def handle_image(request, image_object):
    """
    :return: (BytesIO with the stored image, file extension), or (None, None) if the file can't be used as an image
    """
    try:
        return normalize_image(image_object)
    except ImageProcessingError:
        return None, None
