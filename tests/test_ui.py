from pathlib import Path
from threading import Event
import re

from streamlit.testing.v1 import AppTest

import kbo_jobs


def finish_answer(app):
    """AppTest does not schedule browser fragment timers; explicitly poll once."""
    job = app.session_state.filtered_state.get('answer_job')
    if job:
        job.future.result(timeout=30)
        app.run(timeout=30)
    assert not app.exception
    return app


def loading_headings(app):
    return [e for e in app.get('html') if 'AI 분석중' in e.proto.body]


def test_local_chat_and_selection_reset():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    assert not app.exception
    # Toggle labels are stable; do not rely on widget position.
    next(w for w in app.toggle if w.label == 'API 없이 로컬 조회').set_value(True).run()
    app.chat_input[0].set_value('류현진과 문동주 성적을 비교해 줘').run(timeout=30)
    finish_answer(app)
    assert not app.exception
    assert len(app.chat_message) == 2
    assert len(app.session_state['previous']['player_ids']) == 2
    app.chat_input[0].set_value('그럼 둘 중 탈삼진이 더 많은 선수는?').run(timeout=30)
    finish_answer(app)
    assert not app.exception and len(app.chat_message) == 4
    app.multiselect[0].set_value(['76715']).run()
    assert app.session_state['previous'] == {}
    app.chat_input[0].set_value('홍길동 선수의 키와 몸무게는?').run(timeout=30)
    finish_answer(app)
    assert app.session_state['messages'][-1]['content'] == '존재하지 않는 선수입니다.'
    assert app.session_state['previous'] == {}
    assert app.session_state['messages'][-1]['sources'] == []
    next(b for b in app.button if b.label == '대화 지우기').click().run()
    assert app.session_state['messages'] == []


def test_answer_sources_are_collapsed_and_survive_redraw():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    next(w for w in app.toggle if w.label == 'API 없이 로컬 조회').set_value(True).run()
    app.chat_input[0].set_value('2026년 KBO ABS 규칙을 설명해 줘').run(timeout=30)
    finish_answer(app)
    assert not app.exception
    sources = [e for e in app.expander if re.search(r'[⁰¹²³⁴⁵⁶⁷⁸⁹]+⁾$', e.label)]
    assert sources and all(not e.proto.expanded for e in sources)
    assert any(re.search(r'[⁰¹²³⁴⁵⁶⁷⁸⁹]+⁾', e.value) for e in app.markdown)
    assert all(not re.match(r'[⁰¹²³⁴⁵⁶⁷⁸⁹]', e.label) for e in sources)
    assert not any('[근거' in e.value for e in app.markdown)
    assert '피치클락' not in app.session_state['messages'][-1]['content']
    app.chat_input[0].set_value('류현진의 키와 몸무게는?').run(timeout=30)
    finish_answer(app)
    assert not app.exception and len(app.chat_message) == 4
    assert all(not e.proto.expanded for e in app.expander if re.search(r'[⁰¹²³⁴⁵⁶⁷⁸⁹]+⁾$', e.label))


def test_usage_guide_opens_and_closes_without_changing_the_chat():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    next(w for w in app.toggle if w.label == 'API 없이 로컬 조회').set_value(True).run()
    app.chat_input[0].set_value('류현진의 키와 몸무게는?').run(timeout=30)
    finish_answer(app)
    original = list(app.session_state['messages'])
    next(b for b in app.button if b.label == '챗봇 사용 가이드').click().run(timeout=30)
    assert not app.exception
    assert app.get('dialog')
    assert [tab.label for tab in app.tabs] == ['처음 사용하기', '질문 예시', '답변과 근거', '설정·종료']
    assert app.session_state['messages'] == original
    next(b for b in app.button if b.label == '가이드 닫기').click().run(timeout=30)
    assert not app.exception and app.session_state['messages'] == original
    assert not app.get('dialog')


def test_evidence_body_does_not_display_serialized_records():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    next(w for w in app.toggle if w.label == 'API 없이 로컬 조회').set_value(True).run()
    app.chat_input[0].set_value('2026년 KBO ABS 규칙을 설명해 줘').run(timeout=30)
    finish_answer(app)
    assert not app.exception
    assert any('볼·스트라이크' in p.value for p in app.markdown)
    assert not any('"description"' in p.value or '"verification_status"' in p.value for p in app.markdown)
    assert not app.text


def test_guide_keeps_inflight_answer_and_completion_has_no_status_box(monkeypatch):
    started, release = Event(), Event()
    calls = []

    def slow_answer(*args):
        calls.append(args)
        started.set()
        assert release.wait(15)
        return {'answer': '처리된 답변이에요.', 'sources': [], 'plan': {'player_ids': ['76715']}}

    monkeypatch.setattr(kbo_jobs, 'generate_answer', slow_answer)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    try:
        app.chat_input[0].set_value('류현진의 키와 몸무게는?').run(timeout=30)
        assert started.wait(3)
        job = app.session_state['answer_job']
        assert loading_headings(app)
        assert 'analysis-spinner' in loading_headings(app)[0].proto.body
        assert any('답변 순서를 기다리고 있습니다.' in e.proto.body for e in app.get('html'))
        job.progress.update('선수 기록과 규칙 자료를 살펴보고 있습니다.')
        app.run(timeout=30)
        assert any('선수 기록과 규칙 자료를 살펴보고 있습니다.' in e.proto.body for e in app.get('html'))
        assert app.chat_input[0].disabled
        assert not app.status and not app.get('spinner')

        next(b for b in app.button if b.label == '챗봇 사용 가이드').click().run(timeout=30)
        assert not app.exception and app.get('dialog')
        assert app.session_state['answer_job'] is job
        assert loading_headings(app)
        next(b for b in app.button if b.label == '가이드 닫기').click().run(timeout=30)
        assert not app.get('dialog') and loading_headings(app)
        assert app.session_state['answer_job'] is job

        # Completion while the guide is open must also preserve both the dialog and answer.
        next(b for b in app.button if b.label == '챗봇 사용 가이드').click().run(timeout=30)
        release.set()
        finish_answer(app)
        assert app.get('dialog')
        assert len(calls) == 1
        assert len(app.session_state['messages']) == 2
        assert app.session_state['messages'][-1]['content'] == '처리된 답변이에요.'
        assert not loading_headings(app) and not app.status
        assert not any('class="analysis-progress"' in e.proto.body for e in app.get('html'))
        assert not app.get('spinner') and not app.chat_input[0].disabled
        assert all(e.label != '답변 완료' for e in app.expander)
        next(b for b in app.button if b.label == '가이드 닫기').click().run(timeout=30)
        app.run(timeout=30)
        assert not app.exception and len(app.session_state['messages']) == 2
    finally:
        release.set()


def test_clearing_chat_discards_inflight_completion(monkeypatch):
    from concurrent.futures import Future

    future = Future()
    # Simulate an API call that is already running, so cancel() cannot stop it.
    future.set_running_or_notify_cancel()
    job = kbo_jobs.AnswerJob(future, ())
    monkeypatch.setattr(kbo_jobs, 'start_answer', lambda *args: job)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    app.chat_input[0].set_value('진행 중인 질문').run(timeout=30)
    assert loading_headings(app)
    next(b for b in app.button if b.label == '대화 지우기').click().run(timeout=30)
    future.set_result({'answer': '지워진 답변', 'sources': [], 'plan': {}})
    app.run(timeout=30)
    assert not app.exception
    assert app.session_state['messages'] == []
    assert not loading_headings(app) and not app.chat_input[0].disabled


def test_failed_answer_stops_loading_and_allows_retry(monkeypatch):
    from concurrent.futures import Future

    future = Future()
    monkeypatch.setattr(kbo_jobs, 'start_answer', lambda *args: kbo_jobs.AnswerJob(future, ()))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    app.chat_input[0].set_value('오류를 확인하는 질문').run(timeout=30)
    assert loading_headings(app)
    future.set_exception(TimeoutError('private provider response must not be shown'))
    app.run(timeout=30)
    assert not app.exception and app.error
    assert 'TimeoutError' in app.error[0].value and 'private' not in app.error[0].value
    assert not loading_headings(app) and not app.chat_input[0].disabled
    assert not app.status


def test_selection_change_during_generation_does_not_restore_old_context(monkeypatch):
    from concurrent.futures import Future

    future = Future()
    monkeypatch.setattr(kbo_jobs, 'start_answer', lambda *args: kbo_jobs.AnswerJob(future, ()))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    app.chat_input[0].set_value('류현진에 대해 알려줘').run(timeout=30)
    app.multiselect[0].set_value(['76715']).run(timeout=30)
    assert app.session_state['previous'] == {} and loading_headings(app)
    future.set_result({'answer': '이전 선택에 대한 답변', 'sources': [], 'plan': {'player_ids': ['68743']}})
    app.run(timeout=30)
    assert not app.exception and app.session_state['previous'] == {}
    assert app.session_state['messages'][-1]['content'] == '이전 선택에 대한 답변'


def test_sample_filters_and_graphs_survive_redraw_without_changing_past_answers():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    next(w for w in app.toggle if w.label == 'API 없이 로컬 조회').set_value(True).run()
    next(w for w in app.number_input if w.label == '투수 최소 투구 이닝').set_value(100).run()
    app.chat_input[0].set_value('류현진과 문동주 성적을 비교해 줘').run(timeout=30)
    finish_answer(app)
    message = app.session_state['messages'][-1]
    assert [r['name'] for r in message['rows']] == ['류현진']
    assert len(app.get('vega_lite_chart')) == 4
    assert any('문동주' in c.value and '제외' in c.value for c in app.caption)
    next(w for w in app.number_input if w.label == '투수 최소 투구 이닝').set_value(0).run()
    assert app.session_state['messages'][-1] == message
    next(b for b in app.button if b.label == '챗봇 사용 가이드').click().run()
    assert not app.exception and app.session_state['messages'][-1] == message


def test_identity_buttons_resume_original_question_with_the_selected_id():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    next(w for w in app.toggle if w.label == 'API 없이 로컬 조회').set_value(True).run()
    app.chat_input[0].set_value('이주형과 류현진의 2026년 성적을 비교해 줘').run(timeout=30)
    finish_answer(app)
    candidates = [b for b in app.button if b.key and b.key.startswith('identity_')]
    assert len(candidates) == 3
    assert all('년생' in b.label and ('히어로즈' in b.label or '랜더스' in b.label) for b in candidates)
    selected = next(b for b in candidates if '50167' in b.label)
    next(b for b in app.button if b.label == '챗봇 사용 가이드').click().run()
    assert len([b for b in app.button if b.key and b.key.startswith('identity_')]) == 3
    next(b for b in app.button if b.label == '가이드 닫기').click().run()
    next(b for b in app.button if b.key == selected.key).click().run(timeout=30)
    finish_answer(app)
    messages = app.session_state['messages']
    assert len([m for m in messages if m['role'] == 'user']) == 1
    assert {r['id'] for r in messages[-1]['rows']} == {'50167', '76715'}
    assert app.session_state['previous']['player_ids'] == messages[-1]['plan']['player_ids']
    assert not [b for b in app.button if b.key and b.key.startswith('identity_')]
    app.chat_input[0].set_value('그럼 둘 중 탈삼진을 비교해 줘').run(timeout=30)
    finish_answer(app)
    assert set(app.session_state['messages'][-1]['plan']['player_ids']) == {'50167', '76715'}


def test_multiple_ambiguous_names_and_new_question_invalidate_old_choices():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
    next(w for w in app.toggle if w.label == 'API 없이 로컬 조회').set_value(True).run()
    app.chat_input[0].set_value('이주형과 김민수의 성적을 비교해 줘').run(timeout=30)
    finish_answer(app)
    candidates = [b for b in app.button if b.key and b.key.startswith('identity_')]
    assert len(candidates) == 3
    candidates[0].click().run(timeout=30)
    assert not app.session_state.filtered_state.get('answer_job')
    candidates = [b for b in app.button if b.key and b.key.startswith('identity_')]
    assert len(candidates) == 3 and all('김민수' in b.label for b in candidates)
    candidates[0].click().run(timeout=30)
    finish_answer(app)
    assert len(app.session_state['messages'][-1]['rows']) == 2
    app.chat_input[0].set_value('이주형의 성적은?').run(timeout=30)
    finish_answer(app)
    assert [b for b in app.button if b.key and b.key.startswith('identity_')]
    app.chat_input[0].set_value('홍길동 선수 성적은?').run(timeout=30)
    finish_answer(app)
    assert not [b for b in app.button if b.key and b.key.startswith('identity_')]
    assert app.session_state['messages'][-1]['content'] == '존재하지 않는 선수입니다.'
