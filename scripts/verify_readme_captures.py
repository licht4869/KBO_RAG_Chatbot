"""Validate screenshot provenance and README links without starting the app."""
import hashlib
import json
from pathlib import Path
import re
from urllib.error import URLError
from urllib.request import urlopen

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'verification/screenshots/latest-20261023'


def main():
    report = json.loads((OUT / 'manifest.json').read_text(encoding='utf-8'))
    assert not report['failures'], report['failures']
    entries = report['screenshots']
    assert len(entries) == 23
    assert len({entry['file'] for entry in entries}) == 23
    assert {p.name for p in OUT.glob('*.png')} == {entry['file'] for entry in entries}
    for entry in entries:
        path = OUT / entry['file']
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry['sha256'], path
        with Image.open(path) as image:
            assert list(image.size) == entry['pixels'], path
            image.verify()
    for name, expected in report['source_hashes'].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected, name
    text = (ROOT / 'README.md').read_text(encoding='utf-8')
    images = re.findall(r'!\[[^\]]*\]\(([^)]+)\)', text)
    assert len(images) == 23
    for name in images:
        assert (ROOT / name).is_file(), name
    assert sum('latest-20261023/' in name for name in images) == 22
    # The direct-name API profile is linked beside the selected-player image.
    current_links = set(re.findall(r'latest-20261023/([^()]+\.png)', text))
    assert current_links == {entry['file'] for entry in entries}
    assert '2026-10-22' in text  # Historical failure remains dated, not fabricated.
    states = {entry['file']: entry['visible_text'] for entry in entries}
    for name in ('03-analysis-progress.png', '03b-guide-during-generation.png'):
        assert 'AI 분석중' in states[name]
    assert '검색 데이터 준비가 완료되었습니다.' in states['12-index-ready.png']
    assert '위키백과' in states['13-wikipedia-source.png']
    assert 'PDF 13쪽' in states['14-pdf-source.png']
    assert report['capture_sessions_closed']
    try:
        urlopen(report['url'] + '/_stcore/health', timeout=1)
    except URLError:
        pass
    else:
        raise AssertionError('Capture server is still running')
    print('23 current PNGs and all README screenshot links verified; hashes match; capture server closed.')


if __name__ == '__main__':
    main()
