"""Two-node graph with grounded conversational answers and source disclosure."""
import operator
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from kbo_answer import compose, detail_table
from kbo_data import dump, external_text, source_urls
from kbo_external import keywords, select_documents
from kbo_query import interpret
from kbo_stats import values
from kbo_comparison import minimum_samples, sample_eligible


class State(TypedDict, total=False):
    question: str
    selected: list[str]
    previous: dict
    plan: dict
    rows: list[dict]
    sources: list[dict]
    answer: str
    notice: str
    diagnostics: dict
    details: str
    generation_mode: str
    minimums: dict
    resolved: dict
    prepared_plan: dict
    ambiguities: list[dict]
    sample_summary: dict


def cited_sources(answer, sources):
    # Show only sources explicitly cited by number in the rendered answer.
    ids = {int(n) for group in re.findall(r'\[근거\s*([\d,\s]+)\]', answer)
           for n in group.split(',') if n.strip().isdigit()}
    return [(i, s) for i, s in enumerate(sources, 1) if i in ids]


def footnote_marker(number):
    # Unicode superscripts also work in Streamlit expander labels, which do not
    # render HTML <sup>. Keep both the digits and closing parenthesis raised.
    return (str(number) + ')').translate(str.maketrans('0123456789)', '⁰¹²³⁴⁵⁶⁷⁸⁹⁾'))


def display_citations(text):
    """Show small raised markers without enabling HTML in model-generated text."""
    def footnotes(match):
        numbers = dict.fromkeys(int(n) for n in match[1].split(',') if n.strip().isdigit())
        return '\u2009'.join(footnote_marker(number) for number in numbers)
    return re.sub(r'[ \t]*\[근거\s*([\d,\s]+)\]', footnotes, text)


class Rag:
    def __init__(self, dataset, settings, model=None, index=None, progress=None):
        self.dataset, self.settings, self.model, self.index = dataset, settings, model, index
        self.progress = progress
        graph = StateGraph(State)
        graph.add_node('retrieve', self.retrieve)
        graph.add_node('generate', self.generate)
        graph.add_edge(START, 'retrieve')
        graph.add_edge('retrieve', 'generate')
        graph.add_edge('generate', END)
        self.graph = graph.compile()

    def report(self, message):
        if self.progress:
            self.progress(message)

    def retrieve(self, state):
        self.report('질문의 의미와 조회할 대상을 확인하고 있습니다.')
        question = state['question']
        plan, ambiguous, notice = interpret(question, self.dataset, self.model,
                    state.get('previous'), state.get('selected'), state.get('resolved'), state.get('prepared_plan'))
        if notice:
            choices = [{'name': p['name_ko'], 'id': p['player_id'], 'profile': p.get('profile'),
                        'teams': p.get('teams'), 'position': p.get('position')} for p in ambiguous]
            return {'plan': plan.model_dump(), 'notice': notice, 'ambiguities': choices,
                    'rows': [], 'sources': []}
        if any(w in question for w in ('이적', '구단별 분할', '팀별 성적')):
            return {'plan': plan.model_dump(), 'notice': '구단별 분할 성적·이적 이력이 미수집입니다. 시즌 합계를 구단별 성적으로 해석할 수 없습니다.',
                    'rows': [], 'sources': []}
        self.report('선수 기록과 규칙 자료를 살펴보고 있습니다.')
        players = [self.dataset.by_id[pid] for pid in plan.player_ids]
        if not players and plan.intent == 'search':
            players = self.dataset.players
        rows = []
        sources = []
        for p in players:
            if plan.team and not any(t['team_name'] == plan.team for t in p.get('teams', [])):
                continue
            if plan.position and p.get('position') != plan.position:
                continue
            stats, role = values(p, plan.level)
            operations = {'lt': operator.lt, 'le': operator.le, 'gt': operator.gt, 'ge': operator.ge, 'eq': operator.eq}
            if any(stats.get(c.metric) is None or not operations[c.operator](stats[c.metric], c.value)
                   for c in plan.conditions):
                continue
            if plan.sort_metric and stats.get(plan.sort_metric) is None:
                continue
            rows.append({'id': p['player_id'], 'name': p['name_ko'], 'stats': stats, 'role': role,
                         'profile': p.get('profile'), 'teams': p.get('teams'),
                         'record_as_of': p.get(plan.level, {}).get('record_as_of', p.get('record_as_of')),
                         'verification_status': p.get('verification_status'),
                         'stats_finalized': p.get('stats_finalized'), 'player': p})
        minimums = minimum_samples(state.get('minimums'))
        apply_minimums = plan.intent in ('compare', 'analysis', 'search', 'stats')
        sample_excluded = []
        if apply_minimums:
            sample_excluded = [row['name'] for row in rows if not sample_eligible(row, minimums)]
            rows = [row for row in rows if sample_eligible(row, minimums)]
        sample_summary = {**minimums, 'applied': apply_minimums, 'excluded_count': len(sample_excluded),
                          'excluded_names': sample_excluded if plan.player_ids else []}
        if apply_minimums and not rows and any(minimums.values()):
            return {'plan': plan.model_dump(), 'rows': [], 'sources': [], 'sample_summary': sample_summary,
                    'notice': '최소 출장 조건과 질문의 조건을 만족하는 수집 기록이 없습니다. 최소 투구 이닝·타석 조건을 낮추거나 다른 선수를 선택해 주십시오.'}
        if plan.sort_metric:
            rows.sort(key=lambda r: r['stats'][plan.sort_metric], reverse=not plan.ascending)
        if plan.intent == 'search':
            rows = rows[:plan.limit]
        for row in rows:
            p = row.pop('player')
            urls = source_urls(p, plan.level)
            sources.append({'title': p['name_ko'] + ' 2026 선수 메타데이터·기록',
                'url': p.get('profile_url') or '', 'urls': urls,
                'text': dump({k: row[k] for k in ('id', 'name', 'stats', 'profile', 'teams',
                                    'record_as_of', 'verification_status', 'stats_finalized')}),
                'kind': 'metadata', 'source_type': 'metadata', 'level': plan.level, 'player_id': p['player_id']})
            row['citation'] = len(sources)
        queries = []
        excluded = []
        vector_metadata, vector_external = [], []
        needs_context = plan.requires_external_context or plan.intent in ('rule', 'style', 'analysis', 'compare')
        if len(rows) == 1 and sample_excluded and plan.intent in ('compare', 'analysis'):
            needs_context = False
        if self.model and needs_context:
            self.report('관련 자료를 찾기 위한 검색어를 정리하고 있습니다.')
            queries = keywords(question, [self.dataset.by_id[pid] for pid in plan.player_ids], self.model)
        if self.index:
            self.report('질문과 관련된 문서를 찾고 있습니다.')
            vector_metadata, vector_external = self.index.search('\n'.join([question, *queries]), plan.player_ids)
        candidate_ids = {d.metadata.get('document_id') for d in vector_external}
        # Identity-linked documents always enter the candidate pool, even outside vector Top-k.
        candidates = [d for d in self.dataset.documents if d['document_id'] in candidate_ids or
                      (set(d.get('related_player_ids') or []) & set(plan.player_ids))]
        if plan.intent == 'rule':
            terms = [term for term in re.findall(r'[가-힣A-Za-z]{2,}', question)
                     if term not in ('KBO', '규칙', '설명', '설명해', '알려줘', '어떻게', '에서')]
            matched = []
            for rule in self.dataset.rules:
                score = sum(term.lower() in rule.get('index_text', '').lower() for term in terms)
                score += sum(3 for word in rule.get('keywords', []) if word.lower() in question.lower())
                if score:
                    matched.append((score, rule))
            matched.sort(key=lambda item: item[0], reverse=True)
            rule_ids = set()
            for _, rule in matched[:self.settings.top_k]:
                rule_ids.add(rule['rule_id'])
                sources.append({'title': rule['title_ko'], 'url': rule.get('source_url') or '',
                    'text': dump({k: rule.get(k) for k in ('description', 'exceptions', 'official_clause',
                         'source_locator', 'verification_status', 'explanation_scope')}),
                    'kind': 'rule', 'rule': rule,
                    'source_type': (rule.get('sources') or [{}])[0].get('source_type', 'official_web'),
                    'page_number': (rule.get('source_locator') or {}).get('page_number')})
            candidates.extend(d for d in self.dataset.documents if set(d.get('related_rule_ids') or []) & rule_ids)
        if needs_context:
            self.report('찾은 자료가 질문과 관련 있는지 확인하고 있습니다.')
            candidates = list({d['document_id']: d for d in candidates}.values())
            # Keep bounded prompt size. Direct links have priority over generic search hits.
            candidates.sort(key=lambda d: not bool(set(d.get('related_player_ids') or []) & set(plan.player_ids)))
            chosen, excluded = select_documents(question, candidates[:40], plan.player_ids, self.model)
            for d in chosen[:self.settings.top_k]:
                hits = [chunk for chunk in vector_external if chunk.metadata.get('document_id') == d['document_id']]
                # Use retrieved passages. For direct-linked bundled documents, use their grounded summary.
                passage = '\n\n'.join(chunk.page_content for chunk in hits) if hits else (d.get('summary') or d.get('content') or '')
                sources.append({'title': d['title'], 'url': d['source_url'], 'text': external_text(d),
                    'answer_text': passage, 'source_type': d.get('source_type', 'external'),
                    'kind': 'external', 'license': d.get('license'), 'usage_notes': d.get('usage_notes'),
                    'retrieved_at': d.get('retrieved_at'), 'page_number': d.get('page_number')})
        unique = []
        seen = set()
        # Metadata stays in row order so its citations remain stable.
        for s in sources:
            key = (s['url'], s['text'])
            if key not in seen:
                unique.append(s)
                seen.add(key)
        return {'plan': plan.model_dump(), 'rows': rows, 'sources': unique, 'notice': '', 'sample_summary': sample_summary,
                'diagnostics': {'queries': queries, 'excluded': excluded,
                    'metadata_vector_hits': len(vector_metadata), 'external_vector_hits': len(vector_external)}}

    def generate(self, state):
        if state.get('notice'):
            return {'answer': state['notice'], 'details': '', 'generation_mode': 'notice'}
        self.report('확인한 자료를 바탕으로 답변을 작성하고 있습니다.')
        if (state['plan']['intent'] in ('compare', 'analysis') and len(state['rows']) == 1
                and state.get('sample_summary', {}).get('excluded_count')):
            answer, _ = compose(state['question'], state['plan'], state['rows'], state['sources'])
            return {'answer': '최소 출장 조건을 충족한 선수가 1명이므로 선수 간 우열 비교는 할 수 없습니다. '
                              '조건을 충족한 선수의 기록을 안내합니다.\n\n' + answer,
                    'details': detail_table(state['plan'], state['rows']), 'generation_mode': 'sample_summary'}
        answer, mode = compose(state['question'], state['plan'], state['rows'], state['sources'],
                               self.model, progress=self.progress)
        details = detail_table(state['plan'], state['rows']) if mode != 'unanswered' else ''
        return {'answer': answer, 'details': details, 'generation_mode': mode}

    def ask(self, question, selected=None, previous=None, minimums=None, resolved=None, prepared_plan=None):
        state = {'question': question, 'selected': selected or [], 'previous': previous or {},
                 'minimums': minimum_samples(minimums), 'resolved': resolved or {}}
        if prepared_plan is not None:
            state['prepared_plan'] = prepared_plan
        return self.graph.invoke(state)
