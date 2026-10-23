"""Validated query plan: LLM interprets language; Python resolves IDs and executes filters."""
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from kbo_stats import BATTING, PITCHING

METRICS = set(BATTING) | set(PITCHING) | {'IP', 'SO/9', 'BB/9', 'K/BB'}


class Condition(BaseModel):
    metric: str
    operator: Literal['lt', 'le', 'gt', 'ge', 'eq']
    value: float


class Query(BaseModel):
    intent: Literal['profile', 'stats', 'compare', 'analysis', 'search', 'rule', 'style', 'unknown'] = 'unknown'
    player_ids: list[str] = Field(default_factory=list)
    player_names: list[str] = Field(default_factory=list)
    team: str | None = None
    season: int = 2026
    level: Literal['first_team', 'second_team'] = 'first_team'
    position: Literal['P', 'C', 'IF', 'OF'] | None = None
    metrics: list[str] = Field(default_factory=list)
    comparison_type: str | None = None
    requires_external_context: bool = False
    followup: bool = False
    conditions: list[Condition] = Field(default_factory=list)
    sort_metric: str | None = None
    ascending: bool = True
    limit: int = Field(default=20, ge=1, le=100)


def parse_json(text):
    return json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', text.strip()))


def local_player_names(question, dataset):
    """Recognize explicit subjects in local-mode player lookup templates only."""
    match = re.match(r'^\s*([가-힣A-Za-z·.-]+(?:\s+[가-힣A-Za-z·.-]+)?)\s+선수(?:\s|[은는이가의를에?]|$)', question)
    if not match:
        match = re.match(r'^\s*([가-힣A-Za-z·.-]+(?:\s+[가-힣A-Za-z·.-]+)?)에\s*대해(?:서)?', question)
    if not match:
        match = re.match(
            r'^\s*(?:2026년\s*)?(.+?)(?:\s*선수(?:의)?\s*|의\s*|\s+)'
            r'(?:2026년\s*)?(?:성적|기록|정보|프로필|키|몸무게|신장|체중|투구|타격|연봉|구종|등번호|나이|생년월일|스타일|ERA|WHIP|OPS|비교|알려|조회|검색)',
            question, re.I)
    if not match:
        return []
    subject = match[1].strip()
    teams = {t['team_name'] for p in dataset.players for t in p.get('teams', [])}
    teams |= {team.split()[0] for team in teams}
    references = {'그', '이', '저', '그 선수', '이 선수', '저 선수', '선수', '선수들', '투수', '타자',
                  '둘', '둘 중', '그럼 둘 중', '그중', '이 중', '성적', '성적을', '기록', '기록을',
                  '키', '몸무게', '평균자책점', '탈삼진', '타율', 'ERA', 'WHIP', 'OPS',
                  '투구', '타격', '구종', '연봉', '등번호', '나이', '생년월일', '이력', '소속',
                  '장점', '스타일', '경력', '능력', '탈삼진 능력', '프로필', '정보', '기본 정보',
                  '시즌', '시즌 기록', '그선수', '이선수', '저선수'}
    references |= {reference + particle for reference in references for particle in ('과', '와')}
    if subject in {team + suffix for team in teams for suffix in ('', '에서', '의', ' 소속', ' 선수', ' 선수들')} or subject in references:
        return []
    for team in sorted(teams, key=len, reverse=True):
        subject = re.sub(r'^' + re.escape(team) + r'(?:의|에서|\s+소속)\s+', '', subject)
    names = re.split(r'(?:과|와|하고|이랑|랑)\s+|\s+(?:및|vs\.?)\s+|\s*,\s*', subject, flags=re.I)
    aliases = {name for p in dataset.players for name in [p['name_ko'], *(p.get('aliases') or [])]}
    names = [name if name in aliases else re.sub(r'[은는을를]$', '', name) for name in names]
    # Avoid treating filter expressions or numeric/statistical phrases as names.
    if not all(re.fullmatch(r'[가-힣A-Za-z·.-]+(?:\s+[가-힣A-Za-z·.-]+)?', name)
               and name not in references and name not in teams for name in names):
        return []
    return names


def interpret(question, dataset, model=None, previous=None, selected=None, resolved=None, prepared_plan=None):
    if any(int(y) != 2026 for y in re.findall(r'(?<!\d)(20\d{2})(?!\d)', question)):
        return Query(), [], '2026년 시즌만 조회할 수 있습니다.'
    plan = Query()
    if prepared_plan is not None:
        # Resume only the validated plan saved with this question, not a new model interpretation.
        plan = Query.model_validate(prepared_plan)
    elif model:
        prompt = (
            'KBO 질문을 JSON으로 분석한다. 통계나 답변을 만들지 않는다. '
            '모르는 선수 ID를 만들지 말고 이름을 추출한다. 이전 대상을 가리키는 말에만 followup=true. '
            '질문에 명시된 선수 이름은 데이터셋에 없거나 실제 선수인지 모르더라도 player_names에 모두 넣는다. '
            '알려진 다른 선수나 이전 질문의 선수로 이름을 바꾸지 않는다. '
            '새 질문에 이전 구단·조건을 임의로 적용하지 않는다. 명시된 수치 조건은 모두 conditions에 넣는다. '
            'ERA 미만=lt, 이상=ge. 낮은 ERA 정렬 ascending=true. 투수=P, 포수=C, 내야수=IF, 외야수=OF. '
            f'지표 목록={sorted(METRICS)}. Schema={json.dumps(Query.model_json_schema(), ensure_ascii=False)}'
        )
        messages = [{'role': 'system', 'content': prompt},
                    {'role': 'user', 'content': json.dumps({'question': question, 'previous': previous}, ensure_ascii=False)}]
        for attempt in range(2):
            result = model.invoke(messages)
            try:
                plan = Query.model_validate(parse_json(result.content))
                break
            except (ValueError, TypeError):
                if attempt == 1:
                    raise
                messages.append({'role': 'user', 'content':
                    '질문 분석 결과의 JSON 형식 또는 필드 값을 검증하지 못했어. schema의 허용값만 써서 다시 출력해. '
                    'intent 비교는 compare, 군 구분은 first_team 또는 second_team, player_ids는 문자열 배열이야.'})
    else:
        # Offline mode is intentionally limited; the normal path is schema-validated LLM parsing.
        plan.intent = 'compare' if any(w in question for w in ('비교', '누가', '중에서', '둘 중')) else 'stats'
        if any(w in question for w in ('규칙', 'ABS', '피치클락')):
            plan.intent = 'rule'
        elif any(w in question for w in ('스타일', '경력', '장점')):
            plan.intent = 'style'
        plan.level = 'second_team' if any(w in question for w in ('2군', '퓨처스')) else 'first_team'
        plan.followup = any(w in question for w in ('둘 중', '그럼', '그중', '이 중'))
        plan.requires_external_context = plan.intent in ('rule', 'style')
        for team in {t['team_name'] for p in dataset.players for t in p.get('teams', [])}:
            if team in question or team.split()[0] in question:
                plan.team = team
                plan.intent = 'search'
        for ko, code in (('투수', 'P'), ('포수', 'C'), ('내야수', 'IF'), ('외야수', 'OF')):
            if ko in question:
                plan.position = code
        for metric, number, op in re.findall(r'(ERA|WHIP|OPS|AVG|IP|PA)\s*(?:가|이)?\s*(\d+(?:\.\d+)?)\s*(미만|이하|이상|초과)', question, re.I):
            plan.conditions.append(Condition(metric=metric.upper(), value=float(number),
                                             operator={'미만': 'lt', '이하': 'le', '이상': 'ge', '초과': 'gt'}[op]))
            plan.intent = 'search'
        innings = re.search(r'(\d+)이닝\s*이상', question)
        if innings:
            plan.conditions.append(Condition(metric='IP', value=float(innings[1]), operator='ge'))
            plan.intent = 'search'
        appearances = re.search(r'(\d+)\s*타석\s*이상', question)
        if appearances:
            plan.conditions.append(Condition(metric='PA', value=float(appearances[1]), operator='ge'))
            plan.intent = 'search'
        if '가장 낮' in question or '가장 높' in question:
            plan.sort_metric = next((m for m in ('ERA', 'WHIP', 'OPS', 'AVG', 'SO') if m in question), None)
            plan.ascending = '가장 낮' in question
            plan.intent = 'search'
        limit = re.search(r'(\d+)명', question)
        if limit:
            plan.limit = min(100, max(1, int(limit[1])))
        if plan.intent != 'rule':
            plan.player_names = local_player_names(question, dataset)
        if plan.intent == 'stats' and any(word in question for word in ('프로필', '키', '몸무게', '신장', '체중', '생년월일')):
            plan.intent = 'profile'
    if plan.season != 2026:
        return plan, [], '2026년 시즌만 조회할 수 있습니다.'
    # Explicit rule terminology should not fall through to a generic document-title answer.
    if not plan.player_names and any(word in question.upper() for word in ('ABS', '피치클락', '규칙', '보크', '체크스윙')):
        plan.intent = 'rule'
        plan.requires_external_context = True
    if any(c.metric not in METRICS for c in plan.conditions) or (plan.sort_metric and plan.sort_metric not in METRICS):
        return plan, [], '지원하지 않는 통계 조건입니다. 어떤 지표를 조회하시겠습니까?'
    if plan.team and plan.team not in {t['team_name'] for p in dataset.players for t in p.get('teams', [])}:
        return plan, [], '현재 자료에서 구단을 확인할 수 없습니다. 어느 구단을 조회하시겠습니까?'
    # Never accept a model-generated ID unless its name was grounded in this question.
    found = []
    ambiguous = []
    hits = []
    for p in dataset.players:
        aliases = [p['name_ko'], *(p.get('aliases') or [])]
        for alias in aliases:
            if alias:
                hits.extend((match.start(), match.end(), alias, p['name_ko'])
                            for match in re.finditer(re.escape(alias), question))
    # Longer names take precedence: 김민수 must not also resolve to 김민.
    spans = []
    for hit in sorted(hits, key=lambda item: (-(item[1] - item[0]), item[0])):
        if not any(start <= hit[0] and hit[1] <= end and alias != hit[2] for start, end, alias, _ in spans):
            spans.append(hit)
    names = {name for name in plan.player_names
             if not any(name != alias and name in alias for _, _, alias, _ in spans)}
    names.update(hit[3] for hit in spans)
    for name in sorted(names, key=lambda n: (question.find(n) if n in question else len(question), n)):
        candidates = [p for p in dataset.players if name in [p['name_ko'], *(p.get('aliases') or [])]]
        if plan.team:
            candidates = [p for p in candidates if any(t['team_name'] == plan.team for t in p.get('teams', []))]
        resolved_id = (resolved or {}).get(name)
        if resolved_id and resolved_id not in {p['player_id'] for p in candidates}:
            return plan, [], '선택한 선수를 현재 후보에서 확인할 수 없습니다. 다시 질문해 주십시오.'
        chosen = [p for p in candidates if p['player_id'] == resolved_id] if resolved_id else [
            p for p in candidates if p['player_id'] in (selected or [])]
        if len(chosen) == 1:
            candidates = chosen
        if len(candidates) > 1:
            ambiguous.extend(candidates)
        elif candidates:
            found.append(candidates[0]['player_id'])
        else:
            return plan, [], '존재하지 않는 선수입니다.'
    if ambiguous:
        return plan, ambiguous, '동명이인 선수가 있습니다. 출생년도와 소속팀을 확인한 뒤 어느 선수를 조회하시겠습니까?'
    if not found and plan.followup and previous:
        found = previous.get('player_ids', [])
        if not any(w in question for w in ('1군', '2군', '퓨처스')):
            plan.level = previous.get('level', 'first_team')
    if not found and plan.intent not in ('search', 'rule'):
        found = selected or []
    plan.player_ids = list(dict.fromkeys(pid for pid in found if pid in dataset.by_id))
    if len(plan.player_ids) > 1 and plan.intent not in ('rule', 'style', 'search'):
        plan.intent = 'compare'
    plan.player_names = [dataset.by_id[pid]['name_ko'] for pid in plan.player_ids]
    return plan, [], None
