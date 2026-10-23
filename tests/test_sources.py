import json

from kbo_config import Settings
from kbo_data import Dataset
from kbo_rag import Rag
from kbo_sources import source_paragraphs


def test_rule_source_displays_sentences_without_json_keys():
    source = {'kind': 'rule', 'text': json.dumps({
        'description': '시스템이 볼·스트라이크 판정을 심판에게 전달한다.',
        'exceptions': [], 'official_clause': None, 'verification_status': 'verified_2026_official_source'})}
    text = '\n'.join(source_paragraphs(source))
    assert '심판에게 전달합니다' in text
    assert '모든 예외' in text
    assert all(key not in text for key in ('description', 'exceptions', 'verification_status', 'null', '{'))


def test_player_evidence_preserves_numbers_zero_and_missing():
    source = {'kind': 'metadata', 'level': 'first_team', 'text': json.dumps({
        'name': '검토용 선수', 'profile': {'primary_position': 'P', 'height_cm': 190, 'weight_kg': 113},
        'teams': [{'team_name': '검토 구단'}],
        'stats': {'ERA': 0.0, 'WHIP': None, 'IP_display': '6.1', 'SO': 0},
        'record_as_of': '2026-10-21', 'stats_finalized': None})}
    text = '\n'.join(source_paragraphs(source))
    assert '190cm' in text and '113kg' in text and '6와 1/3이닝' in text
    assert '평균자책점 0' in text and '탈삼진 0개' in text
    assert '아직 수집되지 않았습니다' in text and '최종 확정 여부는 확인되지 않았습니다' in text
    assert all(key not in text for key in ('height_cm', 'record_as_of', 'stats_finalized', 'None', '{'))


def test_malformed_or_unrecognized_structured_evidence_is_not_dumped():
    text = '\n'.join(source_paragraphs({'kind': 'external', 'text': '{"internal_key":null}'}))
    assert '원문 페이지' in text and 'internal_key' not in text and '{' not in text


def test_external_source_is_natural_text_and_does_not_repeat_usage_notes():
    source = {'kind': 'external', 'title': '소개',
              'text': '소개\n야구 선수로 활동한다.\n내부 이용 안내', 'usage_notes': '내부 이용 안내'}
    text = '\n'.join(source_paragraphs(source))
    assert '야구 선수로 활동합니다.' in text and '내부 이용 안내' not in text


def test_actual_rule_and_player_sources_are_readable():
    rag = Rag(Dataset(), Settings())
    for question in ('KBO ABS 규칙을 설명해 줘', '류현진의 키와 몸무게는?'):
        state = rag.ask(question)
        for source in state['sources']:
            paragraphs = source_paragraphs(source)
            assert paragraphs and all(isinstance(p, str) and p.strip() for p in paragraphs)
            assert not any(p.lstrip().startswith('{') for p in paragraphs)
