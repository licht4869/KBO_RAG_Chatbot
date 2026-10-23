"""Capture the real app through Playwright; never inject content or styles.

Run with the project Python after installing Playwright in .tools/browser_automation.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tools' / 'browser_automation'))
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright

OUT = ROOT / 'verification/screenshots/latest-20261023'
URL = 'http://127.0.0.1:8769'
REPORT = {
    'method': 'Real Streamlit UI, Playwright clicks/typing and native Chrome screenshots; no injected responses/styles or image edits',
    'url': URL, 'screenshots': [], 'failures': [],
    'source_hashes': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                      for name in ['app.py', 'ui.css', 'kbo_comparison.py', 'kbo_guide.py', 'assets/chatbot_guide.svg']},
    'notes': ['Local mode verifies UI and deterministic data handling, not live API quality.',
              'API mode may use the application built-in fallback; it does not prove LLM generation.',
              'Static loading screenshots do not demonstrate animation.'],
}


def write_report():
    (OUT / 'manifest.json').write_text(json.dumps(REPORT, ensure_ascii=False, indent=2), encoding='utf-8')


def shot(page, name, purpose, mode='local', question=None):
    if 'guide' in name:
        page.locator('[role="dialog"] img').wait_for(timeout=30000)
        page.wait_for_function('''() => [...document.querySelectorAll('[role="dialog"] img')].every(img => img.complete && img.naturalWidth > 0)''')
    page.wait_for_function('''() => ![...document.querySelectorAll('[data-testid="stSkeleton"]')].some(e => e.getClientRects().length)''', timeout=30000)
    page.evaluate('document.fonts.ready')
    page.wait_for_timeout(800)
    page.screenshot(path=str(OUT / name), animations='allow')
    REPORT['screenshots'] = [item for item in REPORT['screenshots'] if item['file'] != name]
    REPORT['screenshots'].append({
        'file': name, 'purpose': purpose, 'mode': mode, 'question': question,
        'captured_at': datetime.now(timezone(timedelta(hours=9))).isoformat(),
        'pixels': [page.viewport_size['width'], page.viewport_size['height']],
        'sha256': hashlib.sha256((OUT / name).read_bytes()).hexdigest(),
        'visible_text': page.locator('body').inner_text(),
        'visually_reviewed': False,
    })
    write_report()
    print('CAPTURED ' + name, flush=True)


def fresh(browser, offline=True, height=1200):
    page = browser.new_page(viewport={'width': 1600, 'height': height}, device_scale_factor=1)
    page.goto(URL)
    page.get_by_role('button', name='대화 지우기', exact=True).wait_for()
    page.get_by_text('데이터 및 실행 설정', exact=True).click()
    if offline:
        page.get_by_text('API 없이 로컬 조회', exact=True).click()
        page.wait_for_timeout(300)
    page.get_by_role('textbox', name='선수 성적, 비교, 야구 규칙에 대해 질문해 주세요').wait_for()
    page.wait_for_timeout(1000)
    return page


def ask(page, question, wait=True):
    field = page.get_by_role('textbox', name='선수 성적, 비교, 야구 규칙에 대해 질문해 주세요')
    field.fill(question)
    field.press('Enter')
    page.locator('[data-testid="stChatMessage"]').filter(has_text=question).first.wait_for(timeout=30000)
    if wait:
        # The app disables input until its real background task completes.
        page.locator('[data-testid="stChatMessage"]').last.get_by_text('AI 분석 결과', exact=True).wait_for(timeout=180000)
        field.wait_for(state='visible')
        from playwright.sync_api import expect
        expect(field).to_be_enabled(timeout=180000)
        page.wait_for_timeout(500)


def core(browser):
    page = fresh(browser)
    shot(page, '01-home.png', '첫 화면과 데이터 로딩 수')
    page.get_by_role('button', name='챗봇 사용 가이드', exact=True).click()
    page.get_by_role('dialog').wait_for()
    page.get_by_role('button', name='가이드 닫기', exact=True).wait_for()
    shot(page, '02-usage-guide.png', '사용 가이드 팝업')
    page.get_by_role('button', name='가이드 닫기', exact=True).click()
    page.get_by_role('dialog').wait_for(state='hidden')
    page.close()

    question = '류현진과 문동주의 성적을 비교해 줘'
    page = fresh(browser, height=2200)
    ask(page, question)
    shot(page, '04-player-comparison.png', '선수 비교 답변과 그래프', question=question)
    shot(page, '15-comparison-graphs.png', '두 선수의 지표별 비교 그래프', question=question)
    shot(page, '20-chart-spacing-comparison.png', '확대된 글자와 이름별 직접 수치', question=question)
    page.get_by_text('비교·검색 기록 자세히 보기', exact=True).click()
    page.get_by_role('table').first.scroll_into_view_if_needed()
    shot(page, '05-comparison-table.png', '펼친 상세 기록표', question=question)
    page.close()

    cases = [
        ('06-abs-rules.png', '2026년 KBO ABS 규칙을 설명해 줘', 'ABS 규칙 답변'),
        ('08-condition-search.png', '한화 이글스에서 ERA가 3.00 미만인 투수를 알려줘', '구단·ERA 조건 검색'),
        ('09-missing-player.png', '홍길동 선수의 키와 몸무게는?', '없는 선수 안내'),
        ('10-unavailable-fact.png', '류현진의 2026년 연봉은 얼마야?', '미수집 사실 안내'),
        ('21-chart-spacing-single.png', '류현진의 성적을 비교해 줘', '한 선수의 기록 그래프'),
    ]
    for name, question, purpose in cases:
        page = fresh(browser, height=1800 if name.startswith(('08', '21')) else 1300)
        ask(page, question)
        if name.startswith('08'):
            page.get_by_text('비교·검색 기록 자세히 보기', exact=True).click()
        shot(page, name, purpose, question=question)
        if name.startswith('06'):
            summaries = page.locator('[data-testid="stChatMessage"] [data-testid="stExpander"] summary')
            if summaries.count():
                summaries.first.click()
                shot(page, '07-source-disclosure.png', '규칙 출처 펼치기·원문 링크', question=question)
        page.close()

    for name, question, label, value in [
        ('16-minimum-innings.png', '류현진과 문동주의 성적을 비교해 줘', '투수 최소 투구 이닝', '100'),
        ('17-minimum-pa.png', '김도영과 구자욱의 2026년 타격 성적을 비교해 줘', '타자 최소 타석', '500'),
    ]:
        page = fresh(browser, height=1800)
        field = page.get_by_role('spinbutton', name=label, exact=True)
        field.fill(value)
        field.press('Enter')
        page.wait_for_timeout(300)
        ask(page, question)
        shot(page, name, '최소 출장 조건 적용', question=question)
        page.close()

    page = fresh(browser, height=1700)
    question = '양현종의 2026년 성적을 알려줘'
    ask(page, question)
    shot(page, '18-identity-options.png', '동명이인 실제 후보 버튼', question=question)
    page.get_by_role('button').filter(has_text='ID 77637').click()
    page.wait_for_timeout(1000)
    from playwright.sync_api import expect
    expect(page.get_by_role('textbox', name='선수 성적, 비교, 야구 규칙에 대해 질문해 주세요')).to_be_enabled(timeout=180000)
    shot(page, '19-identity-answer.png', '1988년생 KIA 양현종 선택 후 답변', question=question)
    page.close()

    page = fresh(browser)
    page.get_by_role('combobox').first.fill('류현진')
    page.get_by_role('option').filter(has_text='76715').click()
    page.keyboard.press('Escape')
    page.wait_for_timeout(1000)
    ask(page, '이 선수의 키와 몸무게는?')
    shot(page, '11-selected-player-profile.png', '선수 선택 후 프로필 답변', question='이 선수의 키와 몸무게는?')
    page.close()


def progress(browser):
    page = fresh(browser, offline=False, height=1800)
    question = '류현진의 키와 몸무게는?'
    ask(page, question, wait=False)
    page.get_by_text('AI 분석중', exact=True).wait_for(timeout=15000)
    shot(page, '03-analysis-progress.png', '실제 API 작업의 진행 안내', 'API', question)
    page.get_by_role('button', name='챗봇 사용 가이드', exact=True).click()
    page.get_by_role('dialog').wait_for()
    shot(page, '03b-guide-during-generation.png', '실제 생성 중 열린 사용 가이드', 'API', question)
    page.get_by_role('button', name='가이드 닫기', exact=True).click()
    from playwright.sync_api import expect
    expect(page.get_by_role('textbox', name='선수 성적, 비교, 야구 규칙에 대해 질문해 주세요')).to_be_enabled(timeout=180000)
    shot(page, '11-api-profile.png', '직접 이름을 입력한 실제 API 모드 응답', 'API', question)
    page.close()


def online(browser):
    progress(browser)
    for name, question in [
        ('14-pdf-source.png', '2026년 KBO 리그 규정의 팀 승률 규칙에서 무승부는 어떻게 처리하나요?'),
        ('13-wikipedia-source.png', '류현진은 어떤 선수인지 위키백과 소개를 바탕으로 알려줘'),
    ]:
        page = fresh(browser, offline=False, height=1700)
        ask(page, question)
        summaries = page.locator('[data-testid="stChatMessage"] [data-testid="stExpander"] summary')
        if name.startswith('14'):
            target = summaries.filter(has_text='2026 KBO 리그 규정')
            if target.count():
                target.first.click()
                target.first.scroll_into_view_if_needed()
        shot(page, name, '실제 검색·인용 결과(출처 유형은 화면 기준)', 'API', question)
        page.close()

    index_ready(browser)


def refresh(browser):
    progress(browser)
    page = fresh(browser, offline=False, height=1900)
    question = '류현진은 어떤 선수인지 위키백과 소개를 바탕으로 알려줘'
    ask(page, question)
    summaries = page.locator('[data-testid="stChatMessage"] [data-testid="stExpander"] summary')
    target = summaries.filter(has_text='류현진').last
    target.click()
    page.get_by_text('위키백과', exact=True).wait_for()
    target.scroll_into_view_if_needed()
    shot(page, '13-wikipedia-source.png', '실제로 인용된 위키백과 유형·원문 링크·근거 펼치기', 'API', question)
    page.close()


def index_ready(browser):
    page = fresh(browser, offline=False)
    page.get_by_role('button', name='검색 데이터 준비·갱신', exact=True).click()
    success = page.get_by_text('검색 데이터 준비가 완료되었습니다.', exact=True)
    success.wait_for(timeout=180000)
    success.scroll_into_view_if_needed()
    shot(page, '12-index-ready.png', '사이드바를 스크롤해 실제 색인 갱신 완료 안내 확인', 'API')
    page.close()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    log = (ROOT / 'tmp/readme-capture-server.log').open('w', encoding='utf-8')
    server = subprocess.Popen([
        sys.executable, '-m', 'streamlit', 'run', str(ROOT / 'app.py'),
        '--server.address', '127.0.0.1', '--server.port', '8769',
        '--server.headless', 'true', '--browser.gatherUsageStats', 'false',
    ], cwd=ROOT, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW,
        env={**os.environ, 'ANONYMIZED_TELEMETRY': 'False'})
    try:
        for _ in range(100):
            try:
                with urlopen(URL + '/_stcore/health', timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(.2)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True)
            REPORT['browser'] = browser.version
            phases = [('core', core), ('online', online)]
            if len(sys.argv) > 1:
                selected_phase = sys.argv[1]
                phases = [(n, f) for n, f in [*phases, ('progress', progress), ('refresh', refresh), ('index', index_ready)] if n == selected_phase]
                if (OUT / 'manifest.json').exists():
                    old = json.loads((OUT / 'manifest.json').read_text(encoding='utf-8'))
                    REPORT['screenshots'] = old.get('screenshots', [])
            for name, phase in phases:
                try:
                    phase(browser)
                except Exception as exc:
                    for i, context in enumerate(browser.contexts):
                        for j, page in enumerate(context.pages):
                            page.screenshot(path=str(ROOT / f'tmp/capture-error-{name}-{i}-{j}.png'))
                            (ROOT / f'tmp/capture-error-{name}-{i}-{j}.txt').write_text(page.locator('body').inner_text(), encoding='utf-8')
                    REPORT['failures'].append({'phase': name, 'error': str(exc)})
                    print('FAILED ' + name + ': ' + str(exc), flush=True)
                    write_report()
            browser.close()
    finally:
        from chatbot_launcher import stop_server
        stop_server(server)
        log.close()
        REPORT['capture_sessions_closed'] = True
        write_report()


if __name__ == '__main__':
    main()
