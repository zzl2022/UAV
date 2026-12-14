from scripts.generate_display_rules import BOOK_PATH, merge_rules, read_json


def test_summary_does_not_pass_a_map_when_only_one_source_passes():
    first = {'id': 'a', 'holdoutPassed': ['m', 'n'], 'perMapEvidence': [
        {'mapId': key, 'eligible': True, 'pass': True} for key in ['m', 'n', 'p', 'q']]}
    second = {'id': 'b', 'holdoutPassed': ['m'], 'perMapEvidence': [
        {'mapId': 'm', 'eligible': True, 'pass': False},
        {'mapId': 'n', 'eligible': True, 'pass': True},
        {'mapId': 'p', 'eligible': False, 'pass': False}]}
    for sources in ([first, second], [second, first]):
        result = merge_rules(sources, {})
        assert result['supportingMaps'] == ['n']
        assert result['holdoutPassed'] == []
        assert result['counterexampleMaps'] == ['m']
        assert {r['mapId']: r['pass'] for r in result['perMapEvidence']} == {
            'm': False, 'n': True, 'p': False, 'q': None}


def test_published_map_counts_can_be_reproduced_from_their_sources():
    book = read_json(BOOK_PATH)
    sources = {rule['id']: rule for rule in book['acceptedRules']}
    for rule in book['displayRules']:
        if rule.get('sourceRuleIds'):
            row = merge_rules([sources[ref] for ref in rule['sourceRuleIds']], {})
            for field in ['validatedMapCount', 'supportingMaps', 'counterexampleMaps', 'holdoutPassed', 'perMapEvidence']:
                assert row[field] == rule[field], (rule['id'], field)
