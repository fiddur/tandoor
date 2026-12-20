from io import BytesIO

from PIL import Image

from cookbook.helper.image_processing import rescale_image_jpeg, strip_image_meta


def oriented_jpeg():
    image = Image.new('RGB', (20, 10))
    exif = image.getexif()
    exif[0x0112] = 6

    image_bytes = BytesIO()
    image.save(image_bytes, 'JPEG', exif=exif)
    image_bytes.seek(0)
    return image_bytes


def test_rescale_image_jpeg_applies_exif_orientation():
    result = rescale_image_jpeg(oriented_jpeg(), base_width=10)

    with Image.open(result) as image:
        assert image.size == (10, 20)
        assert image.getexif().get(0x0112) is None


def test_strip_image_meta_applies_exif_orientation():
    result = strip_image_meta(Image.open(oriented_jpeg()), 'JPEG')

    with Image.open(result) as image:
        assert image.size == (10, 20)
        assert image.getexif().get(0x0112) is None


# --- handle_image / normalize_image: photos straight from phones (issue #10) ---

import pytest  # noqa: E402
from pillow_heif import register_heif_opener  # noqa: E402

from cookbook.helper import image_processing  # noqa: E402
from cookbook.helper.image_processing import ImageProcessingError, handle_image, normalize_image  # noqa: E402

register_heif_opener()

GPS_IFD = 0x8825
ORIENTATION = 0x0112


def exif_with_gps_and_orientation(image, orientation=6):
    exif = image.getexif()
    exif[ORIENTATION] = orientation
    exif[0x010F] = 'PhoneMaker'  # Make
    gps = exif.get_ifd(GPS_IFD)
    gps[1] = 'N'
    gps[2] = (59.0, 19.0, 0.0)
    return exif


def encode(image, file_format, **kwargs):
    image_bytes = BytesIO()
    image.save(image_bytes, file_format, **kwargs)
    image_bytes.seek(0)
    return image_bytes


def assert_clean(result):
    with Image.open(result) as image:
        exif = image.getexif()
        assert ORIENTATION not in exif
        assert not exif.get_ifd(GPS_IFD)
        assert 0x010F not in exif
        assert 'xmp' not in image.info


def test_handle_image_converts_mpo_ultra_hdr_to_jpeg():
    primary = Image.new('RGB', (40, 20), 'blue')
    gain_map = Image.new('RGB', (10, 5), 'white')
    mpo = encode(primary, 'MPO', save_all=True, append_images=[gain_map], exif=exif_with_gps_and_orientation(primary))
    assert Image.open(mpo).format == 'MPO'
    mpo.seek(0)

    result, extension = handle_image(None, mpo)

    assert extension == '.jpeg'
    with Image.open(result) as image:
        assert image.format == 'JPEG'
        assert getattr(image, 'n_frames', 1) == 1
        assert image.size == (20, 40)  # orientation applied
    result.seek(0)
    assert_clean(result)


def test_handle_image_converts_heic_to_jpeg():
    source = Image.new('RGB', (40, 20), 'green')
    heic = encode(source, 'HEIF', exif=exif_with_gps_and_orientation(source, orientation=1))

    result, extension = handle_image(None, heic)

    assert extension == '.jpeg'
    with Image.open(result) as image:
        assert image.format == 'JPEG'
        assert image.size == (40, 20)
    result.seek(0)
    assert_clean(result)


def test_handle_image_converts_heic_with_alpha_to_jpeg():
    heic = encode(Image.new('RGBA', (8, 8), (255, 0, 0, 128)), 'HEIF')

    result, extension = handle_image(None, heic)

    assert extension == '.jpeg'
    assert Image.open(result).mode == 'RGB'


def test_handle_image_scales_down_50_megapixel_photo():
    photo = encode(Image.new('RGB', (8160, 6120), 'orange'), 'JPEG')

    result, extension = handle_image(None, photo)

    assert extension == '.jpeg'
    with Image.open(result) as image:
        assert max(image.size) <= image_processing.MAX_IMAGE_SIDE
        assert image.size[0] / image.size[1] == pytest.approx(8160 / 6120, rel=0.01)


def test_handle_image_scales_large_files_to_display_width():
    noise = Image.effect_noise((2000, 1000), 100).convert('RGB')
    photo = encode(noise, 'JPEG', quality=95)
    assert photo.getbuffer().nbytes > image_processing.COMPRESS_ABOVE_BYTES

    result, _ = handle_image(None, photo)

    assert Image.open(result).size == (image_processing.MAX_IMAGE_WIDTH, 510)


def test_handle_image_does_not_upscale_small_images():
    result, _ = handle_image(None, encode(Image.new('RGB', (300, 200), 'red'), 'JPEG'))

    assert Image.open(result).size == (300, 200)


@pytest.mark.parametrize('file_format, extension', [('JPEG', '.jpeg'), ('PNG', '.png'), ('WEBP', '.webp'), ('GIF', '.gif')])
def test_handle_image_keeps_common_formats(file_format, extension):
    source = Image.new('RGB', (30, 10), 'red')
    kwargs = {} if file_format == 'GIF' else {'exif': exif_with_gps_and_orientation(source, orientation=1)}

    result, result_extension = handle_image(None, encode(source, file_format, **kwargs))

    assert result_extension == extension
    with Image.open(result) as image:
        assert image.format == file_format
        assert image.size == (30, 10)
    result.seek(0)
    assert_clean(result)


def test_handle_image_keeps_animated_gif():
    frames = [Image.new('RGB', (10, 10), color) for color in ('red', 'green', 'blue')]
    gif = encode(frames[0], 'GIF', save_all=True, append_images=frames[1:])

    result, extension = handle_image(None, gif)

    assert extension == '.gif'
    assert Image.open(result).n_frames == 3


def test_handle_image_rejects_non_images():
    assert handle_image(None, BytesIO(b'<html>not an image</html>')) == (None, None)
    with pytest.raises(ImageProcessingError, match='Unsupported image type'):
        normalize_image(BytesIO(b'<html>not an image</html>'))


def test_handle_image_rejects_decompression_bombs(monkeypatch):
    monkeypatch.setattr(Image, 'MAX_IMAGE_PIXELS', 1000)
    bomb = encode(Image.new('RGB', (100, 100), 'red'), 'PNG')  # 10 000 px > 2 * MAX_IMAGE_PIXELS

    with pytest.raises(ImageProcessingError, match='too large'):
        normalize_image(bomb)


def test_handle_image_rejects_huge_non_jpeg(monkeypatch):
    monkeypatch.setattr(image_processing, 'MAX_DECODE_PIXELS', 1000)

    with pytest.raises(ImageProcessingError, match='too large'):
        normalize_image(encode(Image.new('RGB', (100, 100), 'red'), 'PNG'))


def test_handle_image_decodes_large_jpeg_at_reduced_size(monkeypatch):
    monkeypatch.setattr(image_processing, 'MAX_DECODE_PIXELS', 30_000_000)  # less than the 50 MP source
    photo = encode(Image.new('RGB', (8160, 6120), 'orange'), 'JPEG')

    result, _ = handle_image(None, photo)

    assert Image.open(result).size == (image_processing.MAX_IMAGE_WIDTH, 765)
