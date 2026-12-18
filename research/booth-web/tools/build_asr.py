"""Produce static Vosk packs without sending model files from the workstation."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
from pathlib import Path
import tarfile
import time
from urllib.request import urlopen
from zipfile import ZipFile


PACKS = [
    ('vn-0.4', 'vi-04', 'efe5c8494212110471a79befc48c79da679e5b1fc52a4ffb500222ff86d622e5'),
    ('en-us-0.15', 'en-015', '30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498'),
]


def download(url, digest):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=45) as source:
                data = source.read(45000000)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('Unexpected Vosk archive digest')
            return data
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def build(pack):
    source, name, digest = pack
    destination = Path('public/asr') / (name + '.tar.gz')
    slug = 'vosk-model-small-' + source
    url = 'https://alphacephei.com/vosk/models/' + slug + '.zip'
    data = download(url, digest)
    with ZipFile(BytesIO(data)) as archive, tarfile.open(
        destination, 'w:gz', format=tarfile.USTAR_FORMAT, compresslevel=9
    ) as output:
        for entry in sorted(archive.infolist(), key=lambda item: item.filename):
            if not entry.filename.startswith(slug + '/') or '..' in entry.filename:
                raise ValueError('Unexpected model directory')
            path = 'model/' + entry.filename[len(slug) + 1:]
            item = tarfile.TarInfo(path)
            if entry.is_dir():
                item.type = tarfile.DIRTYPE
                item.mode = 0o755
                output.addfile(item)
            else:
                item.size = entry.file_size
                with archive.open(entry) as stream:
                    output.addfile(item, stream)
    print('Verified and packed', name, destination.stat().st_size, flush=True)


if __name__ == '__main__':
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(build, PACKS))
