"""Fill the supplied static checklist PDF using the current README evidence."""
from collections import Counter
from datetime import date
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tools/pdf_authoring'))
from pypdf import PdfReader
import pypdfium2 as pdfium
import pymupdf
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor, white

SOURCE = ROOT / '2회차_셀프·상호_체크리스트.pdf'
OUTPUT = ROOT / 'output/pdf/2회차_셀프·상호_체크리스트_임주혁_셀프점검.pdf'
TMP = ROOT / 'tmp/pdfs'

# Evidence contains README section references only. Notes explain the scope or gap.
ROWS = [
    (1, '통과', ['데이터 범위와 확보 근거', '두 Vector DB 컬렉션과 메타데이터'],
     '선수 943건과 메타데이터 색인 943건 일치. 선수별 속성 텍스트 구성 확인.'),
    (2, '미확인', ['필수 기능 F2001~F2012', '검색·임베딩·운영 설정'],
     '해시 기반 중복 방지 테스트만 확인. 실제 API로 두 번 재색인한 전후 건수 증거 미확보.'),
    (3, '미확인', ['프롬프트 3종', '선택적 추가 문서 수집'],
     '동일 질문의 검색어와 선별·제외 문서 목록을 나란히 확인한 실행 증거 미확보.'),
    (4, '미확인', ['비기능 요구사항 NF2001~NF2007', 'NF2002'],
     '24시간 캐시 대역 검사만 확인. 실제 반복 수집 로그·시간 비교와 완료 검색어 영속 재사용 미확인.'),
    (5, '미확인', ['설정 선택 이유와 값 변경 결과'],
     '청킹 후보 1,291→1,862건 비교만 확인. 설정 변경 후 실제 색인 건수 비교 미실행.'),
    (6, '미확인', ['설정 선택 이유와 값 변경 결과'],
     '로컬 Top-k=1/5 근거 차이는 확인. 실제 임베딩 검색 Top-k 변경 비교는 미실행.'),
    (7, '통과', ['명세 4장 항목별 실행 결과', '그래프 구성 코드'],
     'retrieve·generate 두 노드와 시작-검색-생성-종료 순서 확인.'),
    (8, '통과', ['대화형 답변과 클릭형 근거', '실제 브라우저 캡처와 확인 범위'],
     '본문 각주와 인용 출처 목록 대조. 선수 기록·공식 웹·위키·PDF 유형 표시 확인.'),
    (9, '통과', ['대화형 답변과 클릭형 근거', '없는 선수·없는 사실 안내'],
     '없는 선수와 미수집 연봉 질문의 확인 불가 답변·인용 0 안내 확인.'),
    (10, '실패', ['필수 기능 F2001~F2012', 'F2009'],
     '선수 변경 시 후속 문맥만 초기화. 표시 대화는 세션 공용이므로 선수별 이력 분리 필요.'),
    (11, '통과', ['선수 선택과 조건 검색의 실제 화면', '비교 그래프와 최소 출장 조건'],
     '지원하는 구단·ERA 및 최소 이닝·타석 조건의 결과 확인. 미지원 조건·결과 후속 연결은 별도 보완.'),
    (12, '통과', ['도메인 특화 기능의 설계 이유', '비교 그래프와 최소 출장 조건'],
     '성적 비교·그래프·상세 기록표와 해당 선수의 인용 근거를 함께 확인.'),
    (13, '실패', ['필수 기능 F2001~F2012', 'F2012'],
     '진행·빈 색인 안내는 구현. 키 누락은 일반 오류로 처리되어 전용 안내 구분 보완 필요.'),
    (14, '해당없음', ['선택 도메인과 제공 기능'],
     '야구 정보 도메인으로 건강·금융 등 위험 판단 도메인 면책 항목은 적용하지 않음.'),
    (15, '해당없음', ['심화 기능 F2013~F2016', 'F2013'],
     '미선택. Streamlit 테마이며 독립 HTML·CSS·JavaScript 프론트엔드 구현은 아님.'),
    (16, '해당없음', ['심화 기능 F2013~F2016', 'F2014'],
     '미선택. similarity 검색 사용. MMR 적용 및 검색 결과 비교 미실행.'),
    (17, '해당없음', ['심화 기능 F2013~F2016', 'F2015'],
     '미선택. 동일 질문 5개 이상의 무근거/RAG 응답 쌍·품질 비교 기록 없음.'),
    (18, '해당없음', ['심화 기능 F2013~F2016', 'F2015'],
     '미선택. RAG 전후 품질 비교 실험을 수행하지 않아 비교 문서도 없음.'),
    (19, '통과', ['대화형 답변과 클릭형 근거', '실제 브라우저 캡처와 확인 범위'],
     '선수 기록·KBO 공식 자료·위키백과·PDF 유형과 원문 링크·PDF 쪽수 표시 확인.'),
    (20, '미확인', ['대표 질문 실행 기록', '비기능 요구사항 NF2001~NF2007'],
     '과거 API 시간 기록만 있음. 현재 버전의 첫 질문·두 번째 질문 분리 측정 미실행.'),
    (21, '미확인', ['비기능 요구사항 NF2001~NF2007', 'NF2003·NF2004'],
     '.env 제외·화면 비노출 구조는 확인. 제출물 전체 키 점검 및 모든 실제 장애 검증 미완료.'),
    (22, '통과', ['구현 소스코드', '소스 파일과 역할 표'],
     '데이터·수집·색인·질의·통계·생성·출처·작업·UI의 파일별 책임 분리 확인.'),
    (23, '통과', ['비기능 요구사항 NF2001~NF2007', 'NF2006'],
     '코드의 재시도·6.1초 간격과\nUser-Agent 연락처 확인.\n실제 제한 응답 검증은 별도.'),
    (24, '통과', ['데이터 범위와 확보 근거', '비기능 요구사항 NF2001~NF2007', 'NF2007'],
     '원문·라이선스·이용 안내·PDF 쪽수 기록 확인. KBO 자료의 공개 재배포 허가는 미확인.'),
    (25, '실패', ['요구사항 대조표', '남은 한계와 개선 방향'],
     '필수 일부 미충족·미확인 항목 잔존. 선택 심화 F2016의 단일/혼합 출처 품질 비교 미실행.'),
    (26, '미확인', ['실제 브라우저 캡처와 확인 범위', '남은 한계와 개선 방향'],
     '최신 기능 캡처 23개 확보. 재색인·검색어 선별·Top-k 변경 등 필수 증빙 일부 미확보.'),
    (27, '통과', ['제출 산출물 구성', '요구사항 대조표', '테스트 결과표'],
     '요구사항·설계·소스·검증 문서와 본 셀프 점검 PDF 포함. 상호 점검은 미작성.'),
]

# Keep references concise and avoid splitting requirement IDs across lines.
for index, row in enumerate(ROWS):
    number, status, refs, note = row
    if number in {7, 8, 9, 11, 12, 19, 20, 22, 24, 26, 27}:
        refs = refs[:1]
    refs = [ref.replace('비기능 요구사항 NF2001~NF2007',
                        '비기능 요구사항\nNF2001~NF2007') for ref in refs]
    ROWS[index] = number, status, refs, note


def positions(page, token):
    found = []
    def collect(text, cm, tm, font, size):
        if text.strip() == token:
            found.append((cm[0] * tm[4] + cm[2] * tm[5] + cm[4],
                          cm[1] * tm[4] + cm[3] * tm[5] + cm[5]))
    page.extract_text(visitor_text=collect)
    return found


def lines_for(text, font, size, width):
    lines = []
    for paragraph in text.split('\n'):
        line = ''
        for char in paragraph:
            if line and pdfmetrics.stringWidth(line + char, font, size) > width:
                lines.append(line.rstrip())
                line = ''
            line += char
        lines.append(line.rstrip())
    return lines


def write_cell(c, text, x, top, width, max_height=38):
    size = 7.0
    while True:
        lines = lines_for(text, 'Malgun', size, width)
        leading = size * 1.18
        if len(lines) * leading <= max_height:
            break
        size -= .1
        if size < 6.3:
            raise ValueError(f'Text does not fit: {text}')
    c.setFont('Malgun', size)
    c.setFillColor(HexColor('#253247'))
    for i, line in enumerate(lines):
        c.drawString(x, top - i * leading, line)


def tick(c, x, y):
    c.setStrokeColor(HexColor('#002561'))
    c.setLineWidth(.95)
    path = c.beginPath()
    path.moveTo(x + .4, y + 2.5)
    path.lineTo(x + 2.0, y + .6)
    path.lineTo(x + 5.1, y + 4.9)
    c.drawPath(path)


def main():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    pdfmetrics.registerFont(TTFont('Malgun', r'C:\Windows\Fonts\malgun.ttf'))
    pdfmetrics.registerFont(TTFont('MalgunBold', r'C:\Windows\Fonts\malgunbd.ttf'))
    reader = PdfReader(SOURCE)
    assert len(reader.pages) == 4 and not reader.get_fields()
    counter = Counter(row[1] for row in ROWS)
    assert counter == {'통과': 11, '실패': 3, '미확인': 8, '해당없음': 5}
    row_cursor = 0
    box_order = ['통과', '실패', '미확인', '해당없음']
    stream = BytesIO()
    c = canvas.Canvas(stream, pagesize=(float(reader.pages[0].mediabox.width), float(reader.pages[0].mediabox.height)))
    for index, page in enumerate(reader.pages):
        if index == 0:
            tick(c, 108.1, 487)
            c.setFont('MalgunBold', 8.5)
            c.setFillColor(HexColor('#002561'))
            c.drawString(110, 462.9, '임주혁')
            c.drawString(110, 438.8, '임주혁')
            c.setFont('Malgun', 8.5)
            c.drawString(110, 414.7, '2026-10-23')
        # The user requested README sections in the evidence column.
        header_y = 376.7 if index == 0 else 538.1
        c.setFillColor(HexColor('#E5E7EB'))
        c.rect(599, header_y - 3, 106, 14, fill=1, stroke=0)
        c.setFillColor(HexColor('#253247'))
        c.setFont('MalgunBold', 7.8)
        c.drawCentredString(651.9, header_y, '증빙 (README.md 참고)')
        for x, y in positions(page, '□ 통과'):
            number, status, refs, note = ROWS[row_cursor]
            tick(c, x, y - box_order.index(status) * 9.2)
            evidence = 'README.md\n' + '\n'.join(refs) + ' 참고'
            write_cell(c, evidence, 602.1, y + 4, 99.6)
            write_cell(c, note, 710, y + 4, 93.0)
            row_cursor += 1
        if index == 3:
            c.setFillColor(HexColor('#002561'))
            c.setFont('MalgunBold', 10)
            # Counts in the original summary grid; the original total is already 27.
            for x, value in zip([165.4, 283.1, 400.6, 518.3, 636.0], [11, 3, 8, 5, 0]):
                c.drawCentredString(x, 282.9, str(value))
        # Draw running labels last so the template's cell backgrounds cannot
        # obscure them when PDF viewers process merged page resources.
        c.setFillColor(white)
        c.rect(33, 564, 776, 17, fill=1, stroke=0)
        c.setFillColor(HexColor('#677184'))
        c.setFont('Malgun', 7.5)
        c.drawString(34, 569.8, '[SSAFY] AI 코어 프로젝트 2회차 — 셀프 · 상호 체크리스트')
        c.drawRightString(807.9, 569.8, '앱 작성자 임주혁   점검자 임주혁')
        c.showPage()
    c.save()
    # Form XObjects isolate overlay fonts/resources from the template fonts.
    document = pymupdf.open(SOURCE)
    overlay = pymupdf.open(stream=stream.getvalue(), filetype='pdf')
    for index, page in enumerate(document):
        page.show_pdf_page(page.rect, overlay, index, overlay=True)
    assert row_cursor == 27
    document.set_metadata({'title': '2회차 셀프 점검 체크리스트', 'author': '임주혁',
                           'subject': '셀프 점검만 작성. 상호 점검 피드백 미작성.'})
    document.save(OUTPUT, garbage=4, deflate=True)
    document.close()
    overlay.close()
    result = PdfReader(OUTPUT)
    text = '\n'.join(page.extract_text() for page in result.pages)
    assert len(result.pages) == 4
    assert text.count('임주혁') == 10
    assert text.count('README.md') >= 31
    doc = pdfium.PdfDocument(OUTPUT)
    for i, page in enumerate(doc):
        page.render(scale=2).to_pil().save(TMP / f'completed-{i+1}.png')
    audit = {'source': SOURCE.name, 'source_sha256': hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
             'output': str(OUTPUT.relative_to(ROOT)), 'self_only': True,
             'counts': dict(counter), 'blank': 0,
             'rows': [{'number': n, 'status': s, 'readme_sections': r, 'note': t} for n, s, r, t in ROWS]}
    (TMP / 'checklist-audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
    print(OUTPUT)
    print(dict(counter))


if __name__ == '__main__':
    main()
