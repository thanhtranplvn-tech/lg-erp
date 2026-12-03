from html import escape


MAX_AVATAR = 2 * 1024 * 1024


def profile_image_picker(csrf, kind, content, *, on_profile=False):
    css, label = ('profile-banner', 'Đổi ảnh bìa') if kind == 'cover' else ('account-avatar', 'Đổi ảnh đại diện')
    surface = '<input type="hidden" name="surface" value="profile">' if on_profile else ''
    return f"""<form class="{css} profile-image-picker" data-profile-image-picker data-max-size="{MAX_AVATAR}"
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


def image_content(attachment, label, *, max_size=MAX_AVATAR):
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


def save_avatar(db, username, attachment):
    mime, image = image_content(attachment, 'Ảnh đại diện')
    with db:
        db.execute("""
            INSERT INTO account_avatars(username, mime, image) VALUES (?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET mime = excluded.mime, image = excluded.image
        """, (username, mime, image))
