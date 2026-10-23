"""Read the actual snapshot schema without mutating source JSON."""
import hashlib
import json
from collections import Counter

from kbo_config import ROOT


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class Dataset:
    def __init__(self, directory=None, collected_path=None):
        directory = directory or ROOT / 'dataset'
        self.warnings = []
        self.raw = {}
        for name in ('kbo_players', 'baseball_rules', 'external_documents'):
            try:
                self.raw[name] = json.loads((directory / f'{name}.json').read_text(encoding='utf-8-sig'))
            except (OSError, ValueError) as exc:
                self.raw[name] = [] if name == 'external_documents' else {}
                self.warnings.append(f'{name}: 파일 로딩 실패 ({type(exc).__name__})')
        for name, expected in (('kbo_players', dict), ('baseball_rules', dict), ('external_documents', list)):
            if not isinstance(self.raw[name], expected):
                self.warnings.append(f'{name}: 최상위 자료형 오류')
                self.raw[name] = expected()
        if collected_path:
            try:
                extra = json.loads(collected_path.read_text(encoding='utf-8'))['documents']
                self.raw['external_documents'].extend(extra)
            except (OSError, ValueError, KeyError, TypeError):
                self.warnings.append('추가 수집 문서를 읽을 수 없습니다.')
        self.metadata = self.raw['kbo_players'].get('metadata', {})
        self.players = self._unique(self.raw['kbo_players'].get('players', []), 'player_id')
        self.rules = self._unique(self.raw['baseball_rules'].get('rules', []), 'rule_id')
        self.documents = self._unique(self.raw['external_documents'], 'document_id')
        self.by_id = {p['player_id']: p for p in self.players}

    def _unique(self, rows, key):
        counts = Counter(str(r.get(key)) for r in rows if isinstance(r, dict))
        duplicate = {k for k, n in counts.items() if n > 1}
        if duplicate:
            self.warnings.append(f'{key} 중복 {len(duplicate)}개: 모호한 레코드 전부 제외')
        return [r for r in rows if isinstance(r, dict) and r.get(key)
                and str(r[key]) not in duplicate and r.get('season', 2026) == 2026]

    def report(self):
        return {'players': len(self.players), 'rules': len(self.rules), 'documents': len(self.documents),
                'minimum_100_shortfall': max(0, 100 - len(self.players)), 'warnings': self.warnings,
                'teams': dict(Counter(t['team_name'] for p in self.players for t in p.get('teams', []))),
                'positions': dict(Counter(p.get('position') or 'unknown' for p in self.players)),
                'record_as_of': self.metadata.get('record_as_of'),
                'limitations': self.metadata.get('limitations', [])}


def source_urls(player, level):
    rows = player.get('sources', {}).get(level, []) or []
    return list(dict.fromkeys(r['source_url'] for r in rows
                             if r.get('verified') is True and r.get('source_url')))


def player_text(player):
    # Build from authoritative fields, rather than trusting a stale prebuilt index_text.
    return dump({k: player.get(k) for k in ('player_id', 'name_ko', 'name_en', 'aliases',
                'profile', 'teams', 'position', 'season', 'record_as_of', 'verification_status')}) + '\n' + dump({
        level: {kind: player.get(level, {}).get(kind) for kind in ('pitching_stats', 'batting_stats')}
        for level in ('first_team', 'second_team')})


def external_text(doc):
    return '\n'.join(str(doc.get(k) or '') for k in ('title', 'content', 'summary', 'usage_notes'))


def fingerprint(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()
