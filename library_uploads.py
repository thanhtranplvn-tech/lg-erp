"""Short-lived, ordered uploads for the company library behind the ERP proxy."""
from contextlib import contextmanager, ExitStack
import json
import mmap
import re
from tempfile import TemporaryFile
from threading import Lock, Timer

from legal_documents import LIBRARY_BATCH_LIMIT, LEGAL_URL
from records import MAX_ATTACHMENTS

URL = LEGAL_URL + '/upload-part'
PART_SIZE = 8 * 1024**2
EXPIRED = 'Phiên tải tệp đã hết hạn hoặc bị gián đoạn. Hãy chọn và tải lại tệp.'


class Transfers:
    """One private temporary file per uploader. No filenames from the browser touch disk."""
    def __init__(self):
        self.lock = Lock()
        self.pending = {}

    def expire(self, actor, timer):
        with self.lock:
            item = self.pending.get(actor)
            if item and item[3] is timer:
                self.pending.pop(actor)[2].close()

    def append(self, actor, session, token, offset, data):
        if (not re.fullmatch('[a-f0-9]{32}',token) or not 0 < len(data) <= PART_SIZE
                or offset < 0 or offset + len(data) > LIBRARY_BATCH_LIMIT):
            raise ValueError('Phần tệp vượt giới hạn.')
        with self.lock:
            prev = self.pending.get(actor)
            if offset == 0:
                if prev:
                    self.pending.pop(actor)
                    prev[3].cancel()
                    prev[2].close()
                stream = TemporaryFile()
            else:
                if not prev or prev[:2] != (session,token) or prev[2].tell() != offset:
                    raise ValueError(EXPIRED)
                stream = prev[2]
                prev[3].cancel()
            try:
                stream.write(data)
                stream.flush()
                timer = Timer(15*60, lambda: self.expire(actor,timer))
                timer.daemon = True
                self.pending[actor] = (session,token,stream,timer)
                timer.start()
            except Exception:
                self.pending.pop(actor,None)
                stream.close()
                raise

    @contextmanager
    def take(self, actor, session, token, manifest):
        with self.lock:
            item = self.pending.get(actor)
            if not item or item[:2] != (session,token):
                raise ValueError(EXPIRED)
            self.pending.pop(actor)
            item[3].cancel()
        with item[2] as stream, ExitStack() as stack:
            try:
                entries = json.loads(manifest)
            except (ValueError, RecursionError):
                raise ValueError(EXPIRED) from None
            if not isinstance(entries,list) or not 1 <= len(entries) <= MAX_ATTACHMENTS:
                raise ValueError(EXPIRED)
            files = {'copies':[], 'originals':[]}
            mapping = stack.enter_context(mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ))
            offset = 0
            for entry in entries:
                if not isinstance(entry,list) or len(entry) != 3:
                    raise ValueError(EXPIRED)
                kind,name,size = entry
                if (kind not in ('copies','originals') or not isinstance(name,str) or not name
                        or len(name)>160 or any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF for c in name)
                        or type(size) is not int or not 0 < size <= len(mapping)-offset):
                    raise ValueError(EXPIRED)
                chunk = stack.enter_context(memoryview(mapping)[offset:offset+size])
                files[kind].append((name,chunk))
                offset += size
            if offset != len(mapping):
                raise ValueError(EXPIRED)
            yield files
