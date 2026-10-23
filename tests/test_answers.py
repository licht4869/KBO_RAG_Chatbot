import json
import re
from types import SimpleNamespace

import pytest

from kbo_answer import Answer, compose, evidence_context, validate_answer
from kbo_config import Settings
from kbo_data import Dataset
from kbo_rag import Rag, cited_sources, display_citations, footnote_marker


@pytest.fixture(scope='module')
def data():
    return Dataset()


class Reply:
    def __init__(self, result):
        self.result, self.calls = result, 0
    def invoke(self, messages):
        self.calls += 1
        return SimpleNamespace(content=json.dumps(self.result))


def test_rule_answer_is_paragraphs_not_a_document_dump(data):
    state = Rag(data, Settings()).ask('2026년 KBO ABS 규칙을 설명해 줘')
    assert 'ABS' in state['answer']
    assert '1군 정규시즌 스냅샷' not in state['answer']
    assert '피치클락' not in state['answer']
    assert len(state['answer']) < 700
    assert not state['details']
    assert all('source_type' in s for s in state['sources'])


def test_profile_is_answered_without_unrequested_stats(data):
    state = Rag(data, Settings()).ask('류현진의 키와 몸무게는?')
    assert '190cm' in state['answer'] and '113kg' in state['answer']
    assert 'WHIP' not in state['answer'] and '| 선수 |' not in state['answer']


def test_generated_paragraph_and_citations(data):
    state = Rag(data, Settings()).retrieve({'question': '류현진 키와 몸무게'})
    model = Reply({'answerable': True, 'paragraphs': [
        {'text': '류현진의 키는 190cm, 몸무게는 113kg입니다.', 'citations': [1]}]})
    text, mode = compose(state['question'] if 'question' in state else '류현진 키와 몸무게',
                         state['plan'], state['rows'], state['sources'], model)
    assert mode == 'llm_paragraphs' and text.endswith('[근거 1]') and model.calls == 1


def test_unsupported_number_is_rejected_and_not_displayed(data):
    state = Rag(data, Settings()).retrieve({'question': '류현진 키와 몸무게'})
    model = Reply({'answerable': True, 'paragraphs': [
        {'text': '류현진의 키는 9999cm입니다.', 'citations': [1]}]})
    text, mode = compose('류현진 키와 몸무게', state['plan'], state['rows'], state['sources'], model)
    assert mode == 'local_summary' and '9999' not in text and model.calls == 2


def test_unanswered_question_does_not_substitute_unrequested_profile(data):
    state = Rag(data, Settings()).retrieve({'question': '류현진의 연봉은 얼마야?'})
    model = Reply({'answerable': False, 'paragraphs': [
        {'text': '연봉은 없어요.', 'citations': []}]})
    text, mode = compose('류현진의 연봉은 얼마야?', state['plan'], state['rows'], state['sources'], model)
    assert mode == 'unanswered' and '확인할 수 없습니다' in text
    assert '190' not in text and '연봉은 없어요' not in text


def test_comparison_summary_and_table_are_separate(data):
    state = Rag(data, Settings()).ask('류현진과 문동주의 성적 비교')
    assert '| 선수 |' not in state['answer'] and '| 선수 |' in state['details']
    assert '3.880' in state['details'] and 'SO/9' in state['details']


def test_paragraph_numbers_must_exist_in_the_cited_source():
    sources = [{'kind': 'external', 'title': '신장', 'text': '신장 190cm'},
               {'kind': 'external', 'title': '몸무게', 'text': '체중 113kg'}]
    answer = Answer.model_validate({'answerable': True, 'paragraphs': [
        {'text': '체중은 113kg입니다.', 'citations': [1]}]})
    with pytest.raises(ValueError):
        validate_answer(answer, sources, [evidence_context(s) for s in sources])


def test_duplicate_inline_citation_is_normalized_but_unknown_one_is_rejected():
    sources = [{'kind': 'external', 'title': 'ABS', 'text': '볼·스트라이크 판정'}]
    context = [evidence_context(s) for s in sources]
    answer = Answer.model_validate({'answerable': True, 'paragraphs': [
        {'text': '볼·스트라이크를 판정합니다. [근거 1]', 'citations': [1]}]})
    validate_answer(answer, sources, context)
    assert answer.paragraphs[0].text == '볼·스트라이크를 판정합니다.'
    answer.paragraphs[0].text = '판정합니다. [근거 2]'
    with pytest.raises(ValueError):
        validate_answer(answer, sources, context)


def test_correct_baseball_fraction_is_not_rejected(data):
    state = Rag(data, Settings()).retrieve({'question': '류현진 성적'})
    context = [evidence_context(s) for s in state['sources']]
    answer = Answer.model_validate({'answerable': True, 'paragraphs': [
        {'text': '류현진은 134⅔이닝을 던졌습니다.', 'citations': [1]}]})
    validate_answer(answer, state['sources'], context)
    assert context[0]['innings_human'] == '134와 2/3이닝'


def test_query_schema_error_is_retried_once(data):
    from kbo_query import interpret
    class QueryModel:
        calls = 0
        def invoke(self, messages):
            self.calls += 1
            result = {'intent': 'invalid'} if self.calls == 1 else {'intent': 'profile', 'player_names': ['류현진']}
            return SimpleNamespace(content=json.dumps(result))
    model = QueryModel()
    plan, _, notice = interpret('류현진의 키는?', data, model=model)
    assert model.calls == 2 and plan.player_names == ['류현진'] and notice is None


def test_footnotes_preserve_grouped_source_ids_and_statistics():
    text = 'ERA는 3.88입니다. [근거 2, 1, 2]\n\n| 선수 | 1.16 | [근거 1] |'
    displayed = display_citations(text)
    assert displayed == 'ERA는 3.88입니다.²⁾\u2009¹⁾\n\n| 선수 | 1.16 |¹⁾ |'
    assert footnote_marker(10) == '¹⁰⁾'
    assert cited_sources(text, ['first', 'second', 'unused']) == [(1, 'first'), (2, 'second')]


@pytest.mark.parametrize('text', [
    '볼·스트라이크를 판정해요.',
    '볼·스트라이크를 판정해요. 판정 시스템입니다.',
    '볼·스트라이크를 판정합니다. 무엇이 궁금한가요?',
    '무엇이 궁금한가?',
])
def test_informal_or_nonformal_question_endings_are_rejected(text):
    source = {'kind': 'external', 'title': 'ABS', 'text': '볼·스트라이크 판정'}
    answer = Answer.model_validate({'answerable': True, 'paragraphs': [{'text': text, 'citations': [1]}]})
    with pytest.raises(ValueError, match='평서문'):
        validate_answer(answer, [source], [evidence_context(source)])


def test_formal_question_and_actual_validation_progress(data):
    state = Rag(data, Settings()).retrieve({'question': '류현진 키와 몸무게'})
    model = Reply({'answerable': True, 'paragraphs': [
        {'text': '류현진의 키는 190cm입니다. 어떤 정보가 더 궁금하십니까?', 'citations': [1]}]})
    progress = []
    text, mode = compose('류현진 키와 몸무게', state['plan'], state['rows'], state['sources'],
                         model, progress=progress.append)
    assert mode == 'llm_paragraphs' and '궁금하십니까?' in text
    assert progress == ['확인한 자료를 바탕으로 답변을 작성하고 있습니다.',
                        '답변의 수치와 각주, 문체를 확인하고 있습니다.']


@pytest.mark.parametrize('question', [
    '류현진의 키와 몸무게는?', '류현진과 문동주의 성적 비교', 'KBO ABS 규칙을 설명해 줘',
    '한화 이글스에서 ERA가 3.00 미만인 투수를 알려줘', '류현진의 투구 스타일은?',
    '류현진의 연봉은 얼마야?', '알 수 없는 질문',
])
def test_local_answer_styles_and_workflow_progress(data, question):
    progress = []
    state = Rag(data, Settings(), progress=progress.append).ask(question)
    answer = re.sub(r'\s*\[근거\s*[\d,\s]+\]', '', state['answer'])
    assert not re.search(r'요[.!?](?:\s|$)', answer)
    assert answer.endswith(('다.', '까?'))
    assert progress[0] == '질문의 의미와 조회할 대상을 확인하고 있습니다.'
    assert progress[-1] == '확인한 자료를 바탕으로 답변을 작성하고 있습니다.'
