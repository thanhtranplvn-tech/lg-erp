MAX_AVATAR = 2 * 1024 * 1024


def initialize_avatars(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS account_avatars (
            username TEXT PRIMARY KEY REFERENCES users(username),
            mime TEXT NOT NULL,
            image BLOB NOT NULL
        )
    """)


def image_content(attachment, label):
    if not attachment:
        raise ValueError('Chọn một ảnh để tải lên.')
    _, image = attachment
    if not 0 < len(image) <= MAX_AVATAR:
        raise ValueError(f'{label} tối đa 2 MB.')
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
