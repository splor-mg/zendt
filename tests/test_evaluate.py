from datetime import date, datetime

import pandas as pd
import pytest

from zendt.engine import evaluate
from zendt.errors import EngineError
from zendt.models import RuleEntry


def score_graph(
    column: str,
    expression: str = 'amount + 1',
    passthrough: bool = False,
) -> dict:
    return fields_graph({column: expression}, passthrough)


def fields_graph(fields: dict[str, str], passthrough: bool = False) -> dict:
    return {
        'nodes': [
            {'id': 'input', 'name': 'Request', 'type': 'inputNode'},
            {
                'id': 'expr',
                'name': 'score',
                'type': 'expressionNode',
                'content': {
                    'expressions': [
                        {'id': f'e{i}', 'key': key, 'value': value}
                        for i, (key, value) in enumerate(fields.items())
                    ],
                    'passThrough': passthrough,
                    'executionMode': 'single',
                    'inputField': None,
                    'outputPath': None,
                },
            },
            {'id': 'output', 'name': 'Response', 'type': 'outputNode'},
        ],
        'edges': [
            {'id': 'e1', 'sourceId': 'input', 'targetId': 'expr'},
            {'id': 'e2', 'sourceId': 'expr', 'targetId': 'output'},
        ],
    }


def identity_graph() -> dict:
    return {
        'nodes': [
            {'id': 'input', 'name': 'Request', 'type': 'inputNode'},
            {'id': 'output', 'name': 'Response', 'type': 'outputNode'},
        ],
        'edges': [{'id': 'e1', 'sourceId': 'input', 'targetId': 'output'}],
    }


def entry(
    name: str, source_id: str = 'rules', key: str | None = None
) -> RuleEntry:
    return RuleEntry(name, source_id, f'/tmp/{name}.json', key or name)


@pytest.fixture(autouse=True)
def reset_engine():
    evaluate.close_pool()
    evaluate._WORKER_ENGINE = None
    evaluate._WORKER_COMPILED = None
    yield
    evaluate.close_pool()
    evaluate._WORKER_ENGINE = None
    evaluate._WORKER_COMPILED = None


def test_evaluate_input_appends_new_columns_and_keeps_the_delimiter():
    frame = pd.DataFrame({'amount': [1, 2]})
    frame.attrs['delimiter'] = ';'
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': score_graph('scored')}},
    )

    assert list(result.columns) == ['amount', 'scored']
    assert result['amount'].tolist() == [1, 2]
    assert result['scored'].tolist() == [2, 3]
    assert result.attrs['delimiter'] == ';'


def test_a_later_rule_reads_the_original_input():
    frame = pd.DataFrame({'amount': [10]})
    with pytest.raises(EngineError, match='row 1'):
        evaluate.evaluate_input(
            frame,
            [entry('first'), entry('second')],
            {
                'rules': {
                    'first': score_graph('scored'),
                    'second': score_graph('again', 'scored + 1'),
                }
            },
        )


def test_a_rule_overwrites_columns_already_on_the_input():
    frame = pd.DataFrame({'amount': [4, 5], 'keep': [1, 1]})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {
            'rules': {
                'flag': fields_graph(
                    {
                        'amount': 'amount + 1',
                        'scored': 'amount + 10',
                    },
                    passthrough=True,
                )
            }
        },
    )
    assert list(result.columns) == ['amount', 'keep', 'scored']
    assert result['amount'].tolist() == [5, 6]
    assert result['keep'].tolist() == [1, 1]
    assert result['scored'].tolist() == [14, 15]


def test_a_later_rule_overwrites_columns_from_an_earlier_rule():
    frame = pd.DataFrame({'amount': [1]})
    result = evaluate.evaluate_input(
        frame,
        [entry('first'), entry('second')],
        {
            'rules': {
                'first': fields_graph({'P': 'amount + 1', 'Q': 'amount + 2'}),
                'second': fields_graph({'M': 'amount + 3', 'P': 'amount + 4'}),
            }
        },
    )
    assert list(result.columns) == ['amount', 'P', 'Q', 'M']
    assert result['amount'].tolist() == [1]
    assert result['P'].tolist() == [5]
    assert result['Q'].tolist() == [3]
    assert result['M'].tolist() == [4]


def test_echoed_input_columns_are_not_duplicated():
    frame = pd.DataFrame({'amount': [4, 5]})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': identity_graph()}},
    )
    assert list(result.columns) == ['amount']
    assert result['amount'].tolist() == [4, 5]


def test_rules_from_two_sources_are_compiled_separately():
    frame = pd.DataFrame({'amount': [1]})
    result = evaluate.evaluate_input(
        frame,
        [entry('a', 'one', 'a'), entry('b', 'two', 'b')],
        {
            'one': {'a': score_graph('from_a')},
            'two': {'b': score_graph('from_b', 'amount + 2')},
        },
    )
    assert result['from_a'].tolist() == [2]
    assert result['from_b'].tolist() == [3]


def test_missing_loaded_source():
    frame = pd.DataFrame({'amount': [1]})
    with pytest.raises(EngineError, match='no loaded source'):
        evaluate.evaluate_input(frame, [entry('flag')], {})


def test_empty_input_stays_empty():
    frame = pd.DataFrame({'amount': pd.Series(dtype='int64')})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': score_graph('scored')}},
    )
    assert list(result.columns) == ['amount']
    assert len(result) == 0


def test_row_failure_names_the_input_row():
    frame = pd.DataFrame({'amount': [1, 2]})
    with pytest.raises(EngineError, match='row 1'):
        evaluate.evaluate_input(
            frame,
            [entry('flag')],
            {'rules': {'flag': score_graph('scored', 'missing + 1')}},
        )


def test_batches_walk_the_table_in_order():
    frame = pd.DataFrame({'amount': [1, 2, 3]})
    evaluate.init_engine({'flag': score_graph('scored')})
    added = evaluate.evaluate_batches(frame, 'flag', batch_size=1)
    assert added['scored'].tolist() == [2, 3, 4]


def test_engine_must_be_initialized_and_batch_size_positive():
    frame = pd.DataFrame({'amount': [1]})
    with pytest.raises(EngineError, match='not initialized'):
        evaluate.evaluate_batches(frame, 'flag')
    evaluate.init_engine({'flag': score_graph('scored')})
    with pytest.raises(EngineError, match='Batch size'):
        evaluate.evaluate_batches(frame, 'flag', batch_size=0)


def test_init_engine_rejects_a_map_that_is_not_jdm():
    with pytest.raises(EngineError, match='map of zen key'):
        evaluate.init_engine(['nope'])
    with pytest.raises(EngineError, match='Cannot compile'):
        evaluate.init_engine({'flag': {'foo': 1}})


def test_init_engine_reports_a_zen_compile_error():
    with pytest.raises(EngineError, match='could not be compiled'):
        evaluate.init_engine({
            'flag': {'nodes': [{'type': 'nope'}], 'edges': []}
        })


def test_resolve_n_jobs_stays_single_process_below_the_threshold(monkeypatch):
    monkeypatch.setattr(evaluate.os, 'cpu_count', lambda: 16)
    assert evaluate.resolve_n_jobs(evaluate.PARALLEL_MIN_ROWS - 1) == 1
    assert (
        evaluate.resolve_n_jobs(evaluate.PARALLEL_MIN_ROWS)
        == evaluate.DEFAULT_MAX_JOBS
    )


def test_resolve_n_jobs_never_exceeds_the_machine(monkeypatch):
    monkeypatch.setattr(evaluate.os, 'cpu_count', lambda: 2)
    assert evaluate.resolve_n_jobs(evaluate.PARALLEL_MIN_ROWS) == 2
    monkeypatch.setattr(evaluate.os, 'cpu_count', lambda: None)
    assert evaluate.resolve_n_jobs(evaluate.PARALLEL_MIN_ROWS) == 1


def test_parallel_evaluation_keeps_nullable_integers(monkeypatch):
    monkeypatch.setattr(evaluate, 'resolve_n_jobs', lambda n_rows: 2)
    frame = pd.DataFrame({'amount': pd.Series([1, 2, 3, 4], dtype='Int64')})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': score_graph('scored')}},
    )
    assert result['scored'].tolist() == [2, 3, 4, 5]
    evaluate.close_pool()


def test_parallel_evaluation_overwrites_repeated_columns(monkeypatch):
    monkeypatch.setattr(evaluate, 'resolve_n_jobs', lambda n_rows: 2)
    frame = pd.DataFrame({'amount': [1, 2, 3, 4], 'keep': [9, 9, 9, 9]})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {
            'rules': {
                'flag': fields_graph(
                    {
                        'amount': 'amount + 1',
                        'scored': 'amount + 10',
                    },
                    passthrough=True,
                )
            }
        },
    )
    assert list(result.columns) == ['amount', 'keep', 'scored']
    assert result['amount'].tolist() == [2, 3, 4, 5]
    assert result['keep'].tolist() == [9, 9, 9, 9]
    assert result['scored'].tolist() == [11, 12, 13, 14]
    evaluate.close_pool()


def test_parallel_evaluation_keeps_row_order(monkeypatch):
    monkeypatch.setattr(evaluate, 'resolve_n_jobs', lambda n_rows: 2)
    frame = pd.DataFrame({'amount': [1, 2, 3, 4]})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': score_graph('scored')}},
    )
    assert result['scored'].tolist() == [2, 3, 4, 5]
    evaluate.close_pool()


def test_parallel_failure_closes_the_pool(monkeypatch):
    monkeypatch.setattr(evaluate, 'resolve_n_jobs', lambda n_rows: 2)
    frame = pd.DataFrame({'amount': [1, 2, 3, 4]})
    with pytest.raises(EngineError, match='row'):
        evaluate.evaluate_input(
            frame,
            [entry('flag')],
            {'rules': {'flag': score_graph('scored', 'missing + 1')}},
        )
    assert evaluate._POOL is None


def test_row_result_and_failure_detail():
    assert (
        evaluate.failure_detail({
            'error': {'type': 'NodeError', 'source': 'boom'}
        })
        == 'NodeError: boom'
    )
    assert evaluate.failure_detail({'error': 'plain'}) == 'plain'
    assert evaluate.failure_detail(None) == 'evaluation failed'
    assert (
        evaluate.row_result(
            {'success': True, 'data': {'result': None}}, 'flag', 1
        )
        == {}
    )
    assert (
        evaluate.row_result(
            {'success': True, 'data': {'result': []}}, 'flag', 1
        )
        == {}
    )
    assert evaluate.row_result(
        {'success': True, 'data': {'result': [{'band': 'high'}, None]}},
        'flag',
        1,
    ) == {'band': ['high', None]}
    assert evaluate.row_result(
        {
            'success': True,
            'data': {
                'result': [
                    [{'band': 'high', 'code': 'A'}],
                    [],
                ]
            },
        },
        'shapes/table_loop_collect',
        1,
    ) == {'band': [['high'], []], 'code': [['A'], []]}
    with pytest.raises(EngineError, match='non-object'):
        evaluate.row_result(
            {'success': True, 'data': {'result': [1, None]}},
            'shapes/flag',
            2,
        )
    with pytest.raises(EngineError, match='non-object'):
        evaluate.row_result(
            {'success': True, 'data': {'result': 4}}, 'shapes/flag', 2
        )
    with pytest.raises(EngineError, match='row 3'):
        evaluate.row_result({'success': False, 'error': 'nope'}, 'flag', 3)


def test_datetime_columns_come_back_after_the_rules():
    when = pd.Series(
        [pd.Timestamp('2024-01-15 10:30:00'), pd.NaT],
        dtype='datetime64[us]',
    )
    aware = pd.Series([
        pd.Timestamp('2024-01-15 10:30:00', tz='UTC'),
        pd.NaT,
    ])
    frame = pd.DataFrame({'amount': [1, 2], 'when': when, 'aware': aware})
    original = frame.copy()
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': score_graph('scored', passthrough=True)}},
    )

    assert result['scored'].tolist() == [2, 3]
    assert result['when'].equals(original['when'])
    assert result['aware'].equals(original['aware'])
    assert frame['when'].equals(original['when'])
    assert pd.api.types.is_datetime64_any_dtype(frame['when'])


def test_echoed_datetime_columns_come_back_as_datetime():
    when = pd.Series(
        [pd.Timestamp('2024-01-15 10:30:00.123456'), pd.NaT],
        dtype='datetime64[us]',
    )
    frame = pd.DataFrame({'amount': [4, 5], 'when': when})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': identity_graph()}},
    )

    assert list(result.columns) == ['amount', 'when']
    assert result['amount'].tolist() == [4, 5]
    assert result['when'].equals(frame['when'])


def test_parallel_evaluation_restores_datetime_columns(monkeypatch):
    monkeypatch.setattr(evaluate, 'resolve_n_jobs', lambda n_rows: 2)
    when = pd.Series(
        [
            pd.Timestamp('2024-01-01'),
            pd.NaT,
            pd.Timestamp('2024-03-01'),
            pd.Timestamp('2024-04-01'),
        ],
        dtype='datetime64[us]',
    )
    frame = pd.DataFrame({'amount': [1, 2, 3, 4], 'when': when})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': score_graph('scored', passthrough=True)}},
    )

    assert result['scored'].tolist() == [2, 3, 4, 5]
    assert result['when'].equals(frame['when'])
    evaluate.close_pool()


def test_mixed_object_dates_are_sent_as_iso_text():
    frame = pd.DataFrame({
        'amount': [1, 2, 3, 4],
        'data_registro_decreto': [
            0,
            datetime(2026, 1, 28),
            date(2026, 2, 1),
            pd.NaT,
        ],
    })
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': identity_graph()}},
    )

    values = result['data_registro_decreto'].tolist()
    assert result['amount'].tolist() == [1, 2, 3, 4]
    assert values[:3] == [
        0,
        '2026-01-28T00:00:00',
        '2026-02-01T00:00:00',
    ]
    assert pd.isna(values[3])


def test_parallel_evaluation_accepts_mixed_object_dates(monkeypatch):
    monkeypatch.setattr(evaluate, 'resolve_n_jobs', lambda n_rows: 2)
    frame = pd.DataFrame({
        'amount': [1, 2, 3, 4],
        'data_registro_decreto': [
            0,
            datetime(2026, 1, 28),
            0,
            datetime(2026, 2, 1),
        ],
    })
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': score_graph('scored', passthrough=True)}},
    )

    assert result['scored'].tolist() == [2, 3, 4, 5]
    assert result['data_registro_decreto'].tolist() == [
        0,
        '2026-01-28T00:00:00',
        0,
        '2026-02-01T00:00:00',
    ]
    evaluate.close_pool()


def test_keep_false_drops_input_columns_the_rule_did_not_return():
    frame = pd.DataFrame({'amount': [1, 2], 'year': [2026, 2026]})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': score_graph('scored')}},
        keep=False,
    )

    assert list(result.columns) == ['scored']
    assert result['scored'].tolist() == [2, 3]


def test_keep_true_restores_input_columns_and_keeps_rule_overwrites():
    frame = pd.DataFrame({'amount': [4, 5], 'year': [2026, 2026]})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {
            'rules': {
                'flag': fields_graph({
                    'amount': 'amount + 1',
                    'scored': 'amount + 10',
                })
            }
        },
        keep=True,
    )

    assert list(result.columns) == ['amount', 'year', 'scored']
    assert result['amount'].tolist() == [5, 6]
    assert result['year'].tolist() == [2026, 2026]
    assert result['scored'].tolist() == [14, 15]


def test_keep_true_preserves_datetime_columns_passthrough_off():
    when = pd.Series(
        [pd.Timestamp('2024-01-15 10:30:00'), pd.NaT],
        dtype='datetime64[us]',
    )
    frame = pd.DataFrame({'amount': [1, 2], 'when': when})
    result = evaluate.evaluate_input(
        frame,
        [entry('flag')],
        {'rules': {'flag': score_graph('scored')}},
        keep=True,
    )

    assert list(result.columns) == ['amount', 'when', 'scored']
    assert result['scored'].tolist() == [2, 3]
    assert result['when'].equals(frame['when'])


def test_returned_row_count_must_match(monkeypatch):
    frame = pd.DataFrame({'amount': [1, 2]})

    def short(df, key, batch_size=evaluate.DEFAULT_BATCH_SIZE):
        return pd.DataFrame({'scored': [1]})

    monkeypatch.setattr(evaluate, 'evaluate_batches', short)
    with pytest.raises(EngineError, match='returned 1 rows'):
        evaluate.evaluate_input(
            frame, [entry('flag')], {'rules': {'flag': score_graph('scored')}}
        )
