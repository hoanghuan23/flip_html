"""Rank local character-media metadata and bound what a model sees."""
from collections import Counter
from itertools import islice
import json
from math import log1p
import re
import unicodedata

from .catalog import media_entries, media_files_available, preset_output_id, read_json


SHORTLIST_SIZE = 12
SEARCH_PREFIXES = {'preset': None, 'tu the': 'pose', 'chuyen dong': 'motion'}
SEARCH_START = re.compile(r'^(?:hay |vui long |giup (?:toi|minh) )?tim (?:lai |giup )?(preset|tu the|chuyen dong)\b')


def words(text):
    folded = unicodedata.normalize('NFKD', text.casefold()).replace('đ', 'd')
    folded = ''.join(char for char in folded if not unicodedata.combining(char))
    return re.findall(r'[^\W_]+', folded)


def terms(text):
    tokens = words(text)
    return tokens + [f'{left} {right}' for left, right in zip(tokens, tokens[1:])]


def rank_entries(text, entries):
    """Prefer distinctive words and adjacent pairs without ruling out synonyms."""
    if len(entries) < 2:
        return entries
    query = set(terms(text))
    frequency = Counter()
    documents = []
    for entry in entries:
        tokens = terms(entry['description'] + ' ' + (entry.get('name') or ''))
        hits = Counter(term for term in tokens if term in query)
        frequency.update(hits.keys())
        documents.append((entry, max(1, len(tokens)), hits))
    weights = {term: log1p((len(entries) - count + .5) / (count + .5))
               for term, count in frequency.items()}
    mean_length = sum(length for _, length, _ in documents) / len(documents)

    def rank(document):
        entry, length, hits = document
        # BM25 with k1=1.2 and b=.75.
        norm = 1.2 * (.25 + .75 * length / mean_length)
        score = sum(weights[term] * count * 2.2 / (count + norm) for term, count in hits.items())
        return -score, entry['id']

    return [entry for entry, _, _ in sorted(documents, key=rank)]


def choose_candidate(rules, wanted, choices, request):
    from ..agent.text_request import extract_json

    prompt = (rules + '\nREQUEST: ' + json.dumps(wanted, ensure_ascii=False)
              + '\nCANDIDATES: ' + json.dumps(choices, ensure_ascii=False))
    selected = extract_json(request(prompt)).get('id')
    return next((row for row in choices if row['id'] == selected), None)


def parse_search(text):
    text = unicodedata.normalize('NFC', text)
    matches = list(islice(re.finditer(r'[^\W_]+', text), 6))
    prefix = ' '.join(''.join(words(match.group())) for match in matches)
    matched = SEARCH_START.match(prefix)
    if not matched:
        return None
    end = matches[matched.group().count(' ')].end()
    return SEARCH_PREFIXES[matched[1]], text[end:].lstrip(' :–-').strip()


def search_library(root, kit_id, search, *, request):
    kind, text = search
    if not words(text):
        return 'Hãy thêm mô tả tư thế hoặc chuyển động bạn muốn tìm.'
    path = root / 'character_presets.json'
    if not path.is_file():
        return 'Chưa có tư thế hoặc chuyển động phù hợp trong thư viện của nhân vật này.'
    names_path = root.parent / 'outputs.json'
    names = read_json(names_path) if names_path.is_file() else {}
    candidates = []
    for row in media_entries(read_json(path)):
        if row.get('status') != 'review_passed' or (kind and row['kind'] != kind):
            continue
        output = preset_output_id(kit_id, row['id']) if row['kind'] == 'pose' else row['id']
        metadata = names.get(output, {})
        if metadata.get('hidden'):
            continue
        row['name'] = metadata.get('name') or row.get('name') or row['description'][:80]
        candidates.append(row)
    ranked = rank_entries(text, candidates)
    shortlist = list(islice((row for row in ranked if media_files_available(root, row)), SHORTLIST_SIZE))
    if shortlist:
        selected = choose_candidate(
            'Find the existing character pose or complete motion matching this library search. '
            'Compare the action, view, expression and requested props. Synonyms are allowed. '
            'Return JSON {"id": string|null}, using null if no candidate matches.',
            {'description': text, 'kind': kind},
            [{key: row.get(key) for key in ('id', 'name', 'kind', 'view', 'description')} for row in shortlist],
            request)
        if selected:
            label = 'chuyển động' if selected['kind'] == 'motion' else 'tư thế'
            return f'Tìm thấy {label} “{selected["name"]}” trong thư viện.'
    return 'Chưa tìm thấy tư thế hoặc chuyển động phù hợp trong thư viện của nhân vật này.'
