import attachment_store
from html import escape

from records import MAX_FILE


def profile_image_picker(csrf, kind, content, *, on_profile=False):
    css, label = ('profile-banner', 'Đổi ảnh bìa') if kind == 'cover' else ('account-avatar', 'Đổi ảnh đại diện')
    surface = '<input type="hidden" name="surface" value="profile">' if on_profile else ''
    return f"""<form class="{css} profile-image-picker" data-profile-image-picker data-max-size="{MAX_FILE}"
method="post" action="/account/avatar" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{escape(csrf)}">
<input type="hidden" name="image_kind" value="{kind}">{surface}
<span class="profile-image-content" aria-hidden="true">{content}</span>
<input class="profile-image-input" type="file" name="attachment" aria-label="{label}" title="{label}"
accept="image/jpeg,image/png,.jpg,.jpeg,.png" required>
<noscript><button class="profile-image-save" type="submit">Lưu ảnh</button></noscript></form>"""


def initialize_avatars(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS account_avatars (
            username TEXT PRIMARY KEY REFERENCES users(username),
            mime TEXT NOT NULL,
            image BLOB NOT NULL
        )
    """)


def image_content(attachment, label, *, max_size=MAX_FILE):
    if not attachment:
        raise ValueError('Chọn một ảnh để tải lên.')
    _, image = attachment
    if not 0 < len(image) <= max_size:
        raise ValueError(f'{label} tối đa {max_size // (1024 * 1024)} MB.')
    if image.startswith(b'\x89PNG\r\n\x1a\n') and image[12:16] == b'IHDR' and image.endswith(b'IEND\xaeB\x60\x82'):
        mime = 'image/png'
    elif image.startswith(b'\xff\xd8\xff') and image.endswith(b'\xff\xd9'):
        mime = 'image/jpeg'
    else:
        raise ValueError('Chọn ảnh JPEG hoặc PNG hợp lệ.')
    return mime, image


def display_photo(attachment, label, edge):
    """Only for display photos. Never resize files attached to records."""
    mime, raw = image_content(attachment, label)
    if len(raw) < 256 * 1024:
        return mime, raw
    from io import BytesIO
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return mime, raw
    try:
        with Image.open(BytesIO(raw), formats=('PNG', 'JPEG')) as photo:
            if photo.width * photo.height > 20_000_000 or getattr(photo, 'is_animated', False):
                return mime, raw
            if max(photo.size) <= edge:
                return mime, raw
            photo.thumbnail((edge, edge))
            frame = ImageOps.exif_transpose(photo)
            output = BytesIO()
            frame.save(output, format='WEBP', quality=88, method=4)
            if output.tell() < len(raw):
                return 'image/webp', output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, KeyError):
        pass
    return mime, raw


def save_avatar(db, username, attachment):
    mime, image = display_photo(attachment, 'Ảnh đại diện', 800)
    with db:
        db.execute("""
            INSERT INTO account_avatars(username, mime, image) VALUES (?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET mime = excluded.mime, image = excluded.image
        """, (username, mime, attachment_store.put(db, image)))
