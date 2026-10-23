"""KBO Streamlit UI: player selection, session context, progress, and cited sources."""
from html import escape
from copy import deepcopy

import streamlit as st

from kbo_config import ROOT
from kbo_data import Dataset
from kbo_jobs import SearchIndexNotReady, resources, start_answer
from kbo_rag import cited_sources, display_citations, footnote_marker
from kbo_guide import show_guide
from kbo_sources import source_paragraphs
from kbo_comparison import player_label, render_comparison

st.set_page_config(page_title='KBO AI Chatbot · 2026', page_icon='⚾', layout='wide')
st.html('<style>' + (ROOT / 'ui.css').read_text(encoding='utf-8') + '</style>')
st.html('''
    <header class="kbo-hero">
        <div class="kbo-brand-row">
            <div class="kbo-brand">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
                    <rect x="4" y="7" width="16" height="13" rx="4"/>
                    <path d="M12 3v4M1 12v4m22-4v4M8 16h8"/>
                    <circle cx="8.5" cy="12" r=".8" fill="currentColor"/>
                    <circle cx="15.5" cy="12" r=".8" fill="currentColor"/>
                </svg>
                <h1>KBO AI Chatbot</h1>
            </div>
            <span class="season-badge">2026 SEASON</span>
        </div>
        <p class="hero-description">기록으로 비교하고, 근거로 답합니다.</p>
        <p class="hero-caption">선수 정보부터 시즌 성적 비교, 야구 규칙까지 물어보세요.</p>
    </header>
''')


@st.cache_resource(show_spinner=False)
def dataset(collected=False, revision=0):
    return Dataset(collected_path=ROOT / '.cache' / 'collected_documents.json' if collected else None)


def render_sources(answer, sources):
    used = cited_sources(answer, sources)
    if not used:
        st.caption('이 답변에는 연결할 수 있는 출처가 없습니다.')
        return
    st.caption('각주 번호가 붙은 제목을 누르면 출처와 수집된 내용을 확인할 수 있습니다.')
    labels = {'metadata': '선수 기록', 'rule': '야구 규칙', 'official_web': 'KBO 공식 자료', 'wikipedia': '위키백과', 'pdf': 'PDF'}
    for number, source in used:
        with st.expander(f"{source['title']} {footnote_marker(number)}", expanded=False):
            st.caption(labels.get(source.get('source_type') or source.get('kind'), '외부 자료'))
            page = source.get('page_number')
            if page:
                st.caption(f'PDF {page}쪽')
            for i, url in enumerate(dict.fromkeys([source['url'], *source.get('urls', [])]), 1):
                if url:
                    st.link_button('원문 페이지 열기' if i == 1 else f'기록 원문 {i} 열기', url)
            st.caption('수집된 내용을 읽기 쉬운 문장으로 정리했습니다. 원문 전체는 위 링크에서 확인할 수 있습니다.')
            for paragraph in source_paragraphs(source):
                st.markdown(paragraph)
            if source.get('license'):
                st.caption(source['license'])
            if source.get('usage_notes'):
                st.caption(source['usage_notes'])


def render_answer(answer, sources, details='', rows=None, plan=None, sample_summary=None):
    if sample_summary and sample_summary.get('applied') and (sample_summary['min_innings'] or sample_summary['min_pa']):
        st.caption(f"적용 조건: 투수 {sample_summary['min_innings']:g}이닝 이상 · 타자 {sample_summary['min_pa']}타석 이상 "
                   f"(0은 제한 없음) · 다른 질문 조건을 통과한 선수 중 {sample_summary['excluded_count']}명 제외")
        if sample_summary.get('excluded_names'):
            st.caption('최소 출장 조건으로 제외: ' + ', '.join(sample_summary['excluded_names']))
    st.markdown(display_citations(answer))
    render_comparison(rows or [], plan or {})
    if details:
        with st.expander('비교·검색 기록 자세히 보기', expanded=False):
            st.markdown(display_citations(details))
    render_sources(answer + '\n' + details, sources)


def message_heading(role, loading=False):
    if role == 'assistant':
        if loading:
            st.html('<div class="answer-heading" role="status" aria-live="polite">'
                    '<span>AI 분석중</span><span class="analysis-spinner" aria-hidden="true"></span></div>')
        else:
            st.html('<div class="answer-heading">AI 분석 결과</div>')
    else:
        st.html('<span class="question-kind">나의 질문</span>')


def ask_example(question):
    st.session_state.pending_question = question


def choose_player(message_index, name, player_id):
    if st.session_state.get('answer_job'):
        return
    choice = st.session_state.messages[message_index]['clarification']
    if not choice['active'] or not any(p['name'] == name and p['id'] == player_id for p in choice['candidates']):
        return
    choice['resolved'][name] = player_id
    if {p['name'] for p in choice['candidates']} - choice['resolved'].keys():
        return
    request = choice['request']
    options = deepcopy(request.get('options') or {})
    options.update(resolved=choice['resolved'], prepared_plan=choice['plan'])
    choice['active'] = False
    st.session_state.answer_job = start_answer(choice['dataset'], request['online'], request['question'],
                                              request['selected'], request['previous'], options)


def render_choices(index, choice):
    for name, pid in choice['resolved'].items():
        player = next(p for p in choice['candidates'] if p['id'] == pid)
        st.caption('선택한 선수: ' + player_label(player))
    if not choice['active']:
        return
    remaining = [p for p in choice['candidates'] if p['name'] not in choice['resolved']]
    if not remaining:
        return
    name = remaining[0]['name']
    st.markdown(f'**어느 {name} 선수를 조회하시겠습니까?**')
    st.caption('소속팀은 수집 기준일의 정보입니다. 선택하면 원래 질문과 최소 출장 조건으로 답변을 생성합니다.')
    for player in remaining:
        if player['name'] != name:
            continue
        birth = (player.get('profile') or {}).get('birth_date') or '생년월일 미확인'
        if st.button(player_label(player) + f" · {birth} · ID {player['id']}",
                  key=f"identity_{index}_{player['id']}", width='stretch',
                  disabled=bool(st.session_state.get('answer_job'))):
            choose_player(index, name, player['id'])
            st.rerun()


with st.sidebar:
    st.html('<div class="sidebar-brand">선수 &amp; 데이터</div>')
    player_controls = st.container()
    with st.expander('데이터 및 실행 설정'):
        use_collected = st.toggle('추가 수집 문서 포함', value=False)
        offline = st.toggle('API 없이 로컬 조회', value=False)
        index_requested = st.button('검색 데이터 준비·갱신', disabled=offline, width='stretch')
        st.caption('처음 사용할 때 검색 데이터를 준비해 주세요. 로컬 조회는 API를 사용하지 않습니다.')
    if st.button('챗봇 사용 가이드', key='open_chatbot_guide', width='stretch'):
        st.session_state.guide_open = True
    with st.expander('최소 출장 조건', expanded=True):
        min_innings = st.number_input('투수 최소 투구 이닝', min_value=0, max_value=1000, value=0, step=10,
                                      help='일반 이닝 수입니다. 50은 50이닝 이상을 뜻합니다. 야구식 50.1 표기를 입력하는 칸이 아닙니다.')
        min_pa = st.number_input('타자 최소 타석', min_value=0, max_value=2000, value=0, step=50)
        st.caption('0은 제한 없음입니다. 성적 조회·비교·검색의 새 질문부터 적용하며, 프로필·규칙에는 적용하지 않습니다.')
collection_path = ROOT / '.cache' / 'collected_documents.json'
data = dataset(use_collected, collection_path.stat().st_mtime if use_collected and collection_path.exists() else 0)
with player_controls:
    st.header('어떤 선수가 궁금한가요?')
    selected = st.multiselect('선수 선택 (이름을 직접 질문해도 됩니다)', list(data.by_id),
        format_func=lambda pid: f"{data.by_id[pid]['name_ko']} · "
          f"{', '.join(t['team_name'] for t in data.by_id[pid]['teams'])} · "
          f"{data.by_id[pid]['profile'].get('birth_date')} · {pid}", key='players')
    signature = tuple(sorted(selected))
    if st.session_state.get('selection_signature') != signature:
        st.session_state.previous = {}
        st.session_state.selection_signature = signature
    if st.button('대화 지우기', width='stretch'):
        job = st.session_state.pop('answer_job', None)
        if job:
            job.future.cancel()
        st.session_state.messages = []
        st.session_state.previous = {}
        st.session_state.pop('pending_question', None)
    st.html(f'<div class="data-summary">선수 <strong>{len(data.players):,}</strong>명 · '
            f'규칙 <strong>{len(data.rules):,}</strong>건<br>'
            f'함께 확인할 외부 문서 <strong>{len(data.documents):,}</strong>건</div>')
with st.sidebar:
    if index_requested:
        try:
            with st.spinner('검색 데이터를 준비하고 있습니다. 잠시만 기다려 주십시오.'):
                _, _, index = resources(True)
                _ = index.build(data)
            st.success('검색 데이터 준비가 완료되었습니다.')
        except Exception as exc:
            st.error(f'색인 실패 ({type(exc).__name__}). 키·모델·네트워크 설정을 확인하세요.')

for warning in data.warnings:
    st.warning(warning)
if not data.players:
    st.warning('선수 데이터를 읽을 수 없습니다. dataset 파일을 확인하세요.')
record_date = escape(str(data.metadata.get('record_as_of') or '미확인'))
st.html(f'<div class="snapshot-note"><strong>기록 기준 {record_date}</strong> · '
        '수집 시점의 기록이며 최종 확정·구단별 분할 성적은 확인되지 않았습니다.</div>')
st.session_state.setdefault('messages', [])
st.session_state.setdefault('previous', {})
pending_question = st.session_state.pop('pending_question', None)
question = st.chat_input('선수 성적, 비교, 야구 규칙에 대해 질문해 주세요',
                         disabled=bool(st.session_state.get('answer_job'))) or pending_question
if not st.session_state.messages and not question:
    with st.container(key='welcome'):
        st.html('''<div class="answer-heading">AI 분석 결과</div>
            <p class="welcome-title">궁금한 선수와 기록을 물어보세요.</p>
            <p class="welcome-description">평균자책점, WHIP, 탈삼진, 투구 이닝을 함께 비교하고<br>
            답변에 사용한 기록과 출처를 확인할 수 있습니다.</p>''')
        left, right = st.columns(2)
        with left:
            st.button('류현진과 문동주 성적 비교', width='stretch', on_click=ask_example,
                      args=('류현진과 문동주의 2026년 성적을 비교해 줘',))
        with right:
            st.button('KBO ABS 규칙 알아보기', width='stretch', on_click=ask_example,
                      args=('2026년 KBO ABS 규칙을 설명해 줘',))
if question and not st.session_state.get('answer_job'):
    for message in st.session_state.messages:
        if message.get('clarification'):
            message['clarification']['active'] = False
    st.session_state.messages.append({'role': 'user', 'content': question})
    st.session_state.answer_job = start_answer(data, not offline, question, selected, st.session_state.previous,
                                              {'minimums': {'min_innings': min_innings, 'min_pa': min_pa}})
    # Redraw the input as disabled and register polling for this pending job.
    st.rerun()


@st.fragment(run_every=0.5 if st.session_state.get('answer_job') else None)
def conversation():
    job = st.session_state.get('answer_job')
    if job and job.future.done():
        try:
            state = job.future.result()
            message = {'role': 'assistant', 'content': state['answer'],
                       'sources': state['sources'], 'details': state.get('details', ''),
                       'rows': state.get('rows', []) if state.get('generation_mode') != 'unanswered' else [],
                       'plan': state.get('plan', {}),
                       'sample_summary': state.get('sample_summary')}
            if state.get('ambiguities'):
                message['clarification'] = {'active': True, 'candidates': state['ambiguities'],
                    'resolved': {}, 'plan': state['plan'], 'request': job.request,
                    'dataset': job.request.get('data', data)}
            if not state.get('notice') and job.selection_signature == st.session_state.selection_signature:
                st.session_state.previous = state['plan']
        except SearchIndexNotReady:
            message = {'role': 'assistant', 'error': True,
                       'content': '검색 데이터가 준비되지 않았습니다. 사이드바의 데이터 및 실행 설정에서 준비·갱신을 실행할 수 있습니다.'}
        except Exception as exc:
            message = {'role': 'assistant', 'error': True,
                       'content': f'처리하지 못했습니다 ({type(exc).__name__}). API 설정과 네트워크 상태를 확인한 뒤 다시 질문할 수 있습니다.'}
        st.session_state.messages.append(message)
        del st.session_state.answer_job
        # Re-enable input and stop polling. guide_open preserves an open dialog.
        st.rerun()

    for index, message in enumerate(st.session_state.messages):
        with st.chat_message(message['role']):
            message_heading(message['role'])
            if message.get('error'):
                st.error(message['content'])
            elif message['role'] == 'assistant':
                if message.get('clarification'):
                    st.markdown(message['content'])
                    render_choices(index, message['clarification'])
                else:
                    render_answer(message['content'], message.get('sources', []), message.get('details', ''),
                                  message.get('rows'), message.get('plan'), message.get('sample_summary'))
            else:
                st.markdown(message['content'])
    if job:
        with st.chat_message('assistant'):
            message_heading('assistant', loading=True)
            st.html('<p class="analysis-progress" role="status" aria-live="polite">'
                    f'<span class="analysis-progress-text">{escape(job.progress.message)}</span></p>')


conversation()
if st.session_state.get('guide_open'):
    show_guide()
