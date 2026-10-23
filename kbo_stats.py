"""Deterministic statistics. Null is never converted to zero."""
import re

from kbo_data import source_urls

PITCHING = {'ERA': 'era', 'WHIP': 'whip', 'SO': 'strikeouts', 'BB': 'walks', 'W': 'wins',
            'L': 'losses', 'SV': 'saves', 'HLD': 'holds', 'GS': 'starts',
            'HR': 'home_runs_allowed', 'ER': 'earned_runs', 'G': 'games'}
BATTING = {'AVG': 'batting_average', 'OBP': 'on_base_percentage', 'SLG': 'slugging_percentage',
           'OPS': 'ops', 'H': 'hits', 'HR': 'home_runs', 'RBI': 'rbi', 'R': 'runs',
           'SB': 'stolen_bases', 'BB': 'walks', 'SO': 'strikeouts', 'PA': 'plate_appearances', 'G': 'games'}
LOWER_BETTER = {'ERA', 'WHIP', 'BB/9'}


def innings_outs(value):
    """Parse baseball notation, e.g. 6.1 = 19 outs, never 6.1 decimal innings."""
    if value is None:
        return None
    text = str(value).strip()
    match = re.fullmatch(r'(\d+)(?:\.(0|1|2))?', text)
    if not match:
        raise ValueError(f'유효하지 않은 야구 이닝: {value}')
    return int(match[1]) * 3 + int(match[2] or 0)


def values(player, level='first_team'):
    if player.get('season') != 2026 or level not in ('first_team', 'second_team'):
        return {}, None
    block = player.get(level) or {}
    # Source URLs must exist for the selected level, not just the player profile.
    if not source_urls(player, level):
        return {}, None
    pitching = block.get('pitching_stats')
    stats = pitching if pitching is not None else block.get('batting_stats')
    if not stats:
        return {}, None
    mapping = PITCHING if pitching is not None else BATTING
    result = {k: stats.get(v) for k, v in mapping.items()}
    if pitching is not None:
        outs = stats.get('innings_outs')
        if outs is None:
            outs = innings_outs(stats.get('innings_baseball'))
        result['IP'] = outs / 3 if outs is not None else None
        result['IP_display'] = f'{outs // 3}.{outs % 3}' if outs is not None else None
        so, bb = result['SO'], result['BB']
        result['SO/9'] = so * 27 / outs if so is not None and outs else None
        result['BB/9'] = bb * 27 / outs if bb is not None and outs else None
        result['K/BB'] = so / bb if so is not None and bb else None
    elif result['OPS'] is None and result['OBP'] is not None and result['SLG'] is not None:
        result['OPS'] = result['OBP'] + result['SLG']
    return result, 'pitcher' if pitching is not None else 'batter'


def compare(rows):
    """No invented composite score. Describe separate rate and counting metrics."""
    if len(rows) < 2:
        return []
    roles = {r['role'] for r in rows}
    if len(roles) != 1 or None in roles:
        return ['투수·타자 또는 기록 미수집 선수가 섞여 있어 종합 우열 판단을 보류합니다.']
    metrics = ('ERA', 'WHIP', 'SO/9', 'BB/9', 'K/BB') if 'pitcher' in roles else ('AVG', 'OBP', 'SLG', 'OPS', 'SB')
    notes = []
    for metric in metrics:
        if all(r['stats'].get(metric) is not None for r in rows):
            best = (min if metric in LOWER_BETTER else max)(r['stats'][metric] for r in rows)
            winners = [r['name'] for r in rows if r['stats'][metric] == best]
            notes.append(f"{metric}: {', '.join(winners)} {'낮음' if metric in LOWER_BETTER else '높음'} ({best:.3f}).")
    if 'pitcher' in roles and all(all(r['stats'].get(m) is not None for m in ('ERA', 'WHIP', 'SO/9', 'IP')) for r in rows):
        leaders = [r for r in rows if all(
            all((r['stats'][m] <= other['stats'][m] if m in LOWER_BETTER else r['stats'][m] >= other['stats'][m])
                for m in ('ERA', 'WHIP', 'SO/9', 'IP')) for other in rows)]
        if len(leaders) == 1:
            notes.append(f"관측된 ERA·WHIP·SO/9·투구량을 함께 보면 {leaders[0]['name']}이 지표상 우위입니다. "
                         '이는 해당 스냅샷 성과에 대한 평가이며 선수의 절대 기량을 단정하지 않습니다.')
    notes.append('누적 기록과 비율 지표를 함께 보아야 하며 임의의 종합 점수로 우열을 단정하지 않습니다.')
    if 'pitcher' in roles:
        for r in rows:
            s = r['stats']
            display = lambda key: '미수집' if s.get(key) is None else str(s[key])
            notes.append(f"{r['name']}: IP {display('IP_display')}, G {display('G')}, GS {display('GS')}.")
        notes.append('GS·G·IP로 선발/불펜 역할과 표본을 확인하세요. 승패는 팀 지원의 영향을 받는 보조 지표입니다.')
    else:
        notes.append('PA·G가 다르면 누적 성적을 그대로 비교하기 어렵습니다. 적은 타석의 비율은 불안정합니다.')
    notes.append('역할·표본·기준일이 다르거나 일부 지표가 없으면 종합 우열 판단을 보류합니다.')
    return notes
