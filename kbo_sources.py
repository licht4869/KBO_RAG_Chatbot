"""Readable evidence disclosure from stored facts, without additional LLM calls."""
import json
import re

from kbo_answer import declarative


POSITIONS = {'P': '투수', 'C': '포수', 'IF': '내야수', 'OF': '외야수'}
METRICS = {
    'ERA': ('평균자책점', ''), 'WHIP': ('이닝당 출루 허용', ''),
    'SO': ('탈삼진', '개'), 'SO/9': ('9이닝당 탈삼진', '개'),
    'BB/9': ('9이닝당 볼넷', '개'), 'K/BB': ('탈삼진과 볼넷의 비율', ''),
    'G': ('출전', '경기'), 'GS': ('선발 등판', '경기'),
    'AVG': ('타율', ''), 'OBP': ('출루율', ''), 'SLG': ('장타율', ''),
    'OPS': ('출루율과 장타율의 합', ''), 'HR': ('홈런', '개'),
    'RBI': ('타점', '점'), 'SB': ('도루', '개'), 'PA': ('타석', '회'),
}


def record_from_text(text):
    if isinstance(text, dict):
        return text
    try:
        record = json.loads(text or '')
        return record if isinstance(record, dict) else {}
    except (ValueError, TypeError):
        return {}


def text_items(value):
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [text for item in value for text in text_items(item)]
    if isinstance(value, dict):
        return text_items(value.get('description') or value.get('text') or value.get('summary'))
    return []


def rule_paragraphs(source):
    rule = source.get('rule') or record_from_text(source.get('text'))
    paragraphs = [declarative(text) for text in text_items(rule.get('description'))]
    exceptions = text_items(rule.get('exceptions'))
    if exceptions:
        paragraphs.append('함께 확인할 예외 조건도 있습니다. ' + ' '.join(declarative(text) for text in exceptions))
    clause = rule.get('official_clause')
    if clause:
        paragraphs.append(f'공식 규정의 {clause} 조항을 근거로 정리한 내용입니다.')
    status = rule.get('verification_status') or ''
    if 'conflict' in status:
        paragraphs.append('공식 자료 사이에 내용이 서로 다른 부분이 있습니다. 연결된 원문을 함께 확인할 필요가 있습니다.')
    if paragraphs:
        paragraphs.append('핵심 내용을 정리한 요약이므로 모든 예외를 담고 있지는 않습니다. 자세한 적용 조건은 원문에서 확인할 수 있습니다.')
    return paragraphs


def innings_text(value):
    if value is None:
        return None
    match = re.fullmatch(r'(\d+)\.([012])', str(value))
    if not match:
        return None
    whole, third = match.groups()
    return f'{whole}이닝' if third == '0' else f'{whole}와 {third}/3이닝'


def value_text(key, value):
    if isinstance(value, float):
        if key in ('AVG', 'OBP', 'SLG', 'OPS'):
            return f'{value:.3f}'
        return f'{value:.3f}'.rstrip('0').rstrip('.')
    return str(value)


def player_paragraphs(source):
    record = record_from_text(source.get('text'))
    profile, stats = record.get('profile') or {}, record.get('stats') or {}
    name = record.get('name') or record.get('name_ko') or '이 선수'
    paragraphs = []
    position = POSITIONS.get(profile.get('primary_position'))
    teams = [team['team_name'] for team in record.get('teams') or [] if team.get('team_name')]
    parts = []
    if position:
        parts.append(f'자료에 나온 포지션은 {position}입니다.')
    if teams:
        parts.append('수집된 자료에는 ' + ', '.join(teams) + ' 소속으로 표시되어 있습니다.')
    if parts:
        paragraphs.append(f'{name}의 프로필을 확인했습니다. ' + ' '.join(parts))
    body = []
    if profile.get('height_cm') is not None:
        body.append(f"키 {profile['height_cm']}cm")
    if profile.get('weight_kg') is not None:
        body.append(f"몸무게 {profile['weight_kg']}kg")
    if profile.get('throws_description'):
        body.append(profile['throws_description'])
    if body:
        paragraphs.append(', '.join(body) + ' 정보가 기록되어 있습니다.')
    pitcher = 'ERA' in stats or 'IP_display' in stats
    keys = ['ERA', 'WHIP', 'IP_display', 'SO', 'SO/9', 'BB/9', 'K/BB', 'G', 'GS'] if pitcher else [
        'AVG', 'OBP', 'SLG', 'OPS', 'HR', 'RBI', 'SB', 'PA', 'G']
    metrics, missing = [], []
    for key in keys:
        if key not in stats:
            continue
        label = '투구 이닝' if key == 'IP_display' else METRICS[key][0]
        if stats[key] is None:
            missing.append(label)
            continue
        if key == 'IP_display':
            value = innings_text(stats[key])
            if value:
                metrics.append('투구 이닝 ' + value)
        else:
            metrics.append(label + ' ' + value_text(key, stats[key]) + METRICS[key][1])
    if metrics:
        level = {'first_team': '1군', 'second_team': '2군'}.get(source.get('level'), '')
        paragraphs.append(f'아래 수치는 2026년 {level} 시즌 합계에서 확인한 기록입니다. 구단별로 나눈 성적은 아닙니다.')
        for start in range(0, len(metrics), 3):
            paragraphs.append(', '.join(metrics[start:start + 3]) + ' 기록이 담겨 있습니다.')
    if missing:
        paragraphs.append(', '.join(missing) + ' 항목은 아직 수집되지 않았습니다. 기록이 0이라는 뜻은 아닙니다.')
    if record.get('record_as_of'):
        paragraphs.append(f"수집 기준일은 {record['record_as_of']}입니다.")
    if stats:
        if record.get('stats_finalized') is True:
            paragraphs.append('제공된 자료에는 최종 확정 기록으로 표시되어 있습니다.')
        elif record.get('stats_finalized') is False:
            paragraphs.append('제공된 자료에는 아직 최종 확정되지 않은 기록으로 표시되어 있습니다.')
        else:
            paragraphs.append('기록의 최종 확정 여부는 확인되지 않았습니다.')
    return paragraphs


def source_paragraphs(source):
    """Legacy chat sources also work: their stored JSON is parsed, never dumped."""
    if source.get('kind') == 'metadata':
        paragraphs = player_paragraphs(source)
    elif source.get('kind') == 'rule':
        paragraphs = rule_paragraphs(source)
    else:
        text = source.get('answer_text') or source.get('text') or ''
        if isinstance(text, str) and text.lstrip().startswith(('{', '[')):
            record = record_from_text(text)
            text = '\n\n'.join(text_items(record.get('description') or record.get('summary') or record.get('content')))
        for redundant in (source.get('usage_notes'), source.get('license')):
            if redundant and isinstance(text, str):
                text = text.replace(redundant, '')
        lines = [line.strip() for line in str(text).splitlines()
                 if line.strip() and line.strip() != source.get('title')]
        sentences = re.split(r'(?<=[.!?])\s+', ' '.join(lines))
        paragraphs = [declarative(' '.join(sentences[i:i + 2])) for i in range(0, min(len(sentences), 8), 2)]
        if len(sentences) > 8:
            paragraphs.append('여기에는 확인에 필요한 발췌 내용을 표시했습니다. 이어지는 내용은 원문 페이지에서 볼 수 있습니다.')
    return [p for p in paragraphs if p.strip()] or ['이 자료는 답변의 출처로 연결되어 있습니다. 자세한 내용은 원문 페이지에서 확인할 수 있습니다.']
