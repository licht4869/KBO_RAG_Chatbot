"""Sample eligibility and chart data use the same verified Python statistics."""
import math
from collections import Counter
from html import escape

import altair as alt
import streamlit as st

from kbo_stats import LOWER_BETTER


def minimum_samples(options=None):
    options = options or {}
    innings = float(options.get('min_innings', 0))
    pa = int(options.get('min_pa', 0))
    if not math.isfinite(innings) or innings < 0 or pa < 0:
        raise ValueError('최소 출장 조건은 0 이상이어야 합니다.')
    return {'min_innings': innings, 'min_pa': pa}


def sample_eligible(row, minimums):
    if row['role'] not in ('pitcher', 'batter'):
        return not any(minimums.values())
    metric, threshold = ('IP', minimums['min_innings']) if row['role'] == 'pitcher' else ('PA', minimums['min_pa'])
    if threshold == 0:
        return True
    value = row['stats'].get(metric)
    return value is not None and value >= threshold


def player_label(player):
    name = player.get('name_ko') or player.get('name')
    birth = str((player.get('profile') or {}).get('birth_date') or '')
    year = birth[:4] + '년생' if birth else '출생년도 미확인'
    teams = ', '.join(t['team_name'] for t in player.get('teams') or []) or '소속팀 미확인'
    return f'{name} · {year} · {teams}'


def chart_records(rows, metric):
    """Never plot missing values as zero; preserve IDs when names collide."""
    records = []
    names = Counter(row['name'] for row in rows)
    for row in rows:
        value = row['stats'].get(metric)
        if value is None:
            continue
        sample = (f"{row['stats'].get('IP_display', '미수집')}이닝 (야구식 표기)"
                  if row['role'] == 'pitcher' else f"{row['stats'].get('PA', '미수집')}타석")
        label = row['name']
        if names[label] > 1:
            birth = (row.get('profile') or {}).get('birth_date') or '생년월일 미확인'
            label += f" · {birth} · ID {row['id']}"
        records.append({'선수': player_label(row) + f" · {row['id']}", '이름': label, '기록': value,
                        '표본': sample, '기준일': row.get('record_as_of') or '미확인'})
    return records


def metric_value(metric, value):
    if metric == 'IP':
        whole, remainder = divmod(round(value * 3), 3)
        fraction = ('', '⅓', '⅔')[remainder]
        return (str(whole) if whole or not fraction else '') + fraction + '이닝'
    if metric in ('HR', 'PA'):
        return f'{value:,.0f}'
    return f'{value:.3f}' if metric in ('AVG', 'OPS') else f'{value:.2f}'


def render_comparison(rows, plan):
    if plan.get('intent') not in ('compare', 'analysis', 'search') or not rows:
        return
    st.markdown('**선수 기록 비교 그래프**')
    st.caption('2026년 ' + ('2군' if plan.get('level') == 'second_team' else '1군')
               + ' · 수집 기준일의 시즌 합계입니다. 그래프 위에 마우스를 올리면 선수와 표본을 확인할 수 있습니다.')
    if len(rows) == 1:
        st.caption('조건에 맞는 선수가 1명입니다. 다른 선수와의 비교는 제공하지 않습니다.')
    for role, title, metrics in (
        ('pitcher', '투수', ('ERA', 'WHIP', 'SO/9', 'IP')),
        ('batter', '타자', ('AVG', 'OPS', 'HR', 'PA')),
    ):
        group = [row for row in rows if row['role'] == role]
        if not group:
            continue
        if len(group) > 20:
            st.caption(f'{title} 그래프는 결과 순서의 앞 20명을 표시합니다. 전체 기록은 상세 표에서 확인할 수 있습니다.')
            group = group[:20]
        st.markdown(f'**{title} 지표**')
        columns = st.columns(2)
        for index, metric in enumerate(metrics):
            with columns[index % 2]:
                records = chart_records(group, metric)
                if not records:
                    st.caption(f'{metric}: 수집된 기록이 없습니다.')
                    continue
                direction = '낮을수록 좋은 비율 지표' if metric in LOWER_BETTER else (
                    '출전 표본' if metric in ('IP', 'PA') else '높을수록 큰 기록')
                st.markdown(f'**{metric}** · {direction}')
                # Keep a true zero baseline and leave headroom after the longest bar.
                upper = max(record['기록'] for record in records) * 1.3 or 1
                chart = alt.Chart(alt.Data(values=records)).mark_bar(size=20, cornerRadiusEnd=4).encode(
                    x=alt.X('기록:Q', title=None,
                            scale=alt.Scale(domain=[0, upper], nice=True, zero=True),
                            axis=alt.Axis(tickCount=4, labelOverlap=True, labelFontSize=13,
                                          format='.3~f', gridColor='#E7EDF6', domain=False, ticks=False)),
                    y=alt.Y('이름:N', sort=None, title=None,
                            axis=alt.Axis(labelLimit=180, labelFontSize=13, labelPadding=12,
                                          domain=False, ticks=False)),
                    color=alt.Color('선수:N', legend=None, scale=alt.Scale(range=['#002561', '#ED1C24', '#5176A3', '#A6BBD5'])),
                    tooltip=[alt.Tooltip('선수:N'), alt.Tooltip('기록:Q', format='.3f'), '표본:N', '기준일:N'],
                ).properties(height=max(150, len(records) * 46), padding={'top': 15, 'bottom': 10, 'left': 8, 'right': 20})
                chart = chart.configure_view(stroke=None)
                st.altair_chart(chart, width='stretch')
                labels = []
                for record in records:
                    name = f'<span>{escape(record["이름"])}</span>' if len(records) > 1 else ''
                    labels.append(f'<div class="comparison-value-row">{name}'
                                  f'<strong>{escape(metric)} : {escape(metric_value(metric, record["기록"]))}</strong></div>')
                st.html('<div class="comparison-values">' + ''.join(labels) + '</div>')
    st.caption('지표별 단위가 달라 각각의 축으로 표시합니다. IP 그래프의 0.333은 ⅓이닝이며, '
               '원본의 야구식 표기 0.1과 같습니다. 투수·타자는 별도로 표시하며 종합 점수나 순위를 만들지 않습니다.')
