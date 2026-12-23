import json
from pathlib import Path

import pandas as pd
import pytest

from zendt.engine import evaluate
from zendt.errors import EngineError
from zendt.models import RuleEntry

RULES = Path(__file__).resolve().parent / 'sample_rules' / 'shapes'


@pytest.fixture(autouse=True)
def reset_engine():
    evaluate.close_pool()
    evaluate._WORKER_ENGINE = None
    evaluate._WORKER_COMPILED = None
    yield
    evaluate.close_pool()
    evaluate._WORKER_ENGINE = None
    evaluate._WORKER_COMPILED = None


def graph(name: str) -> dict:
    return json.loads((RULES / f'{name}.json').read_text(encoding='utf-8'))


def entry(name: str, key: str | None = None) -> RuleEntry:
    return RuleEntry(name, 'rules', f'/tmp/{name}.json', key or name)


def apply_rule(
    frame: pd.DataFrame,
    name: str,
    key: str | None = None,
    keep: bool = True,
):
    chosen = key or name
    return evaluate.evaluate_input(
        frame,
        [entry(name, chosen)],
        {'rules': {chosen: graph(name)}},
        keep=keep,
    )


def column_values(frame: pd.DataFrame, column: str):
    values = []
    for value in frame[column].tolist():
        if value is None or (isinstance(value, float) and pd.isna(value)):
            values.append(None)
            continue
        values.append(value)
    return values


def test_expression_single_on_flat_rows_and_a_wider_table():
    plain = apply_rule(pd.DataFrame({'amount': [3, 4]}), 'expr_single')
    echoed = apply_rule(
        pd.DataFrame({'year': [2026, 2026], 'amount': [3, 4]}),
        'expr_single_passthrough',
    )

    assert list(plain.columns) == ['amount', 'doubled']
    assert plain['amount'].tolist() == [3, 4]
    assert plain['doubled'].tolist() == [6, 8]
    assert list(echoed.columns) == ['year', 'amount', 'doubled']
    assert echoed['doubled'].tolist() == [6, 8]

    dropped = apply_rule(
        pd.DataFrame({'amount': [3, 4]}), 'expr_single', keep=False
    )
    assert list(dropped.columns) == ['doubled']
    assert dropped['doubled'].tolist() == [6, 8]


def test_expression_output_path_nests_the_value():
    plain = apply_rule(pd.DataFrame({'amount': [3]}), 'expr_output')
    echoed = apply_rule(
        pd.DataFrame({'amount': [3]}), 'expr_output_passthrough'
    )

    assert list(plain.columns) == ['amount', 'calc']
    assert plain['calc'].tolist() == [{'doubled': 6}]
    assert list(echoed.columns) == ['amount', 'calc']
    assert echoed['calc'].tolist() == [{'doubled': 6}]


def test_expression_loop_over_objects_and_an_empty_array():
    items = [
        [{'amount': 2}, {'amount': 6}],
        [],
    ]
    frame = pd.DataFrame({'label': ['a', 'b'], 'items': items})
    plain = apply_rule(frame, 'expr_loop')
    echoed = apply_rule(frame, 'expr_loop_passthrough')
    nested = apply_rule(frame, 'expr_loop_output')

    assert list(plain.columns) == ['label', 'items', 'doubled']
    assert column_values(plain, 'doubled') == [[4, 12], None]
    assert list(echoed.columns) == ['label', 'items', 'amount', 'doubled']
    assert column_values(echoed, 'amount') == [[2, 6], None]
    assert column_values(echoed, 'doubled') == [[4, 12], None]
    assert list(nested.columns) == ['label', 'items', 'rows']
    assert nested['rows'].tolist()[0] == [
        {'amount': 2, 'doubled': 4},
        {'amount': 6, 'doubled': 12},
    ]
    assert nested['rows'].tolist()[1] == []


def test_expression_rejects_a_null_amount():
    frame = pd.DataFrame({'amount': [3, None]})
    with pytest.raises(EngineError, match='row 2'):
        apply_rule(frame, 'expr_single')


def test_table_first_matches_and_leaves_null_rows_empty():
    frame = pd.DataFrame({'amount': [12, 4, None]})
    plain = apply_rule(frame, 'table_first')
    echoed = apply_rule(frame, 'table_first_passthrough')

    assert list(plain.columns) == ['amount', 'band']
    assert column_values(plain, 'amount') == [12, 4, None]
    assert column_values(plain, 'band') == ['high', 'low', None]
    assert list(echoed.columns) == ['amount', 'band']
    assert column_values(echoed, 'amount') == [12, 4, None]
    assert column_values(echoed, 'band') == ['high', 'low', None]


def test_table_first_output_path_omits_the_field_when_nothing_matches():
    frame = pd.DataFrame({'amount': [4, None]})
    result = apply_rule(frame, 'table_first_output')

    assert list(result.columns) == ['amount', 'picked']
    assert result['picked'].tolist()[0] == {'band': 'low'}
    assert pd.isna(result['picked'].tolist()[1])


def test_table_collect_returns_lists_and_an_empty_list_for_null():
    frame = pd.DataFrame({'amount': [12, None]})
    plain = apply_rule(frame, 'table_collect')
    echoed = apply_rule(frame, 'table_collect_passthrough')
    nested = apply_rule(pd.DataFrame({'amount': [4]}), 'table_collect_output')

    assert list(plain.columns) == ['amount', 'band']
    assert column_values(plain, 'band') == [['high'], None]
    assert list(echoed.columns) == ['amount', 'band']
    assert column_values(echoed, 'band') == [['high'], None]
    assert list(nested.columns) == ['amount', 'picked']
    assert nested['picked'].tolist() == [[{'band': 'low'}]]

    dropped = apply_rule(frame, 'table_collect_passthrough', keep=False)
    assert list(dropped.columns) == ['band']
    assert column_values(dropped, 'band') == [['high'], None]


def test_table_loop_first_preserves_a_null_element():
    items = [
        [{'amount': 12}, {'amount': 4}, {'amount': None}],
        [{'amount': None}],
    ]
    frame = pd.DataFrame({'items': items})
    plain = apply_rule(frame, 'table_loop_first')
    echoed = apply_rule(frame, 'table_loop_first_passthrough')

    assert list(plain.columns) == ['items', 'band']
    assert column_values(plain, 'band') == [
        ['high', 'low', None],
        None,
    ]
    assert list(echoed.columns) == ['items', 'amount', 'band']
    assert echoed['amount'].tolist() == [
        [12, 4, None],
        [None],
    ]
    assert column_values(echoed, 'band') == [
        ['high', 'low', None],
        None,
    ]


def test_table_loop_collect_and_output_path_keep_one_row_per_input():
    items = [[{'amount': 12}, {'amount': None}]]
    frame = pd.DataFrame({'items': items})
    collected = apply_rule(
        frame, 'table_loop_collect', key='shapes/table_loop_collect'
    )
    routed = apply_rule(frame, 'table_loop_output')

    assert list(collected.columns) == ['items', 'band', 'code']
    assert collected['band'].tolist() == [[['high'], []]]
    assert collected['code'].tolist() == [[['A'], []]]
    assert list(routed.columns) == ['items', 'rows']
    assert routed['rows'].tolist() == [[{'band': 'high'}, None]]
    assert len(collected) == len(frame)
    assert len(routed) == len(frame)


def test_switch_first_and_collect_on_matching_and_null_rows():
    frame = pd.DataFrame({'amount': [12, 4, None]})
    first = apply_rule(frame, 'switch_first')
    collect = apply_rule(frame, 'switch_collect')

    assert column_values(first, 'from_high') == [1, None, None]
    assert column_values(first, 'from_low') == [None, 2, None]
    assert column_values(first, 'from_other') == [None, None, 3]
    assert list(collect.columns)[0] == 'amount'
    assert column_values(collect, 'from_high') == [1, None, None]
    assert column_values(collect, 'from_low') == [2, 2, None]
    assert column_values(collect, 'from_other') == [3, 3, 3]
    assert column_values(collect, 'amount') == [12, 4, None]
