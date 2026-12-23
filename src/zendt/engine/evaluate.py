import atexit
import json
import math
import os
from multiprocessing import get_context

import pandas as pd
import zen

from zendt.engine.input import (
    post_process_input,
    pre_process_input,
    records_for_engine,
)
from zendt.errors import EngineError

DEFAULT_BATCH_SIZE = 20_000
DEFAULT_MAX_JOBS = 8
PARALLEL_MIN_ROWS = 10_000

_WORKER_ENGINE = None
_WORKER_COMPILED = None
_POOL = None
_POOL_SIZE = None
_POOL_RULES = None


def init_engine(rules_content):
    """Compile one source's `{zen key: JDM}` map.

    Keep the engine in this process.
    """
    global _WORKER_ENGINE, _WORKER_COMPILED
    if not isinstance(rules_content, dict):
        raise EngineError('Engine rules must be a map of zen key to JDM.')

    compiled = {}
    for key, body in rules_content.items():
        if (
            not isinstance(body, dict)
            or 'nodes' not in body
            or 'edges' not in body
        ):
            raise EngineError(
                f"Cannot compile '{key}'. Pass one source's JDM map, "
                'not the map of sources.'
            )
        try:
            compiled[key] = zen.ZenDecisionContent(json.dumps(body))
        except Exception as exc:
            raise EngineError(
                f"Rule '{key}' could not be compiled: {exc}"
            ) from exc

    def loader(rule_key):
        return _WORKER_COMPILED[rule_key]

    _WORKER_COMPILED = compiled
    _WORKER_ENGINE = zen.ZenEngine({'loader': loader})


def init_worker(rules_content):
    """Compile rules inside a spawned worker.

    Pin numeric libraries to one thread.
    """
    os.environ.setdefault('OMP_NUM_THREADS', '1')
    os.environ.setdefault('MKL_NUM_THREADS', '1')
    os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
    init_engine(rules_content)


def close_pool():
    """Close the worker pool, if this process owns one."""
    global _POOL, _POOL_SIZE, _POOL_RULES
    if _POOL is not None:
        _POOL.close()
        _POOL.join()
        _POOL = None
        _POOL_SIZE = None
        _POOL_RULES = None


atexit.register(close_pool)


def get_pool(n_jobs, rules_content):
    """Reuse the pool for an unchanged worker count and rule map."""
    global _POOL, _POOL_SIZE, _POOL_RULES
    if (
        _POOL is not None
        and _POOL_SIZE == n_jobs
        and _POOL_RULES is rules_content
    ):
        return _POOL
    close_pool()
    ctx = get_context('spawn')
    _POOL = ctx.Pool(
        processes=n_jobs,
        initializer=init_worker,
        initargs=(rules_content,),
    )
    _POOL_SIZE = n_jobs
    _POOL_RULES = rules_content
    return _POOL


def resolve_n_jobs(n_rows):
    """One process below PARALLEL_MIN_ROWS rows.

    Otherwise up to DEFAULT_MAX_JOBS, and never more cores than the
    machine has.
    """
    cpu = os.cpu_count() or 1
    if n_rows < PARALLEL_MIN_ROWS:
        return 1
    return max(1, min(cpu, DEFAULT_MAX_JOBS))


def failure_detail(result):
    error = result.get('error') if isinstance(result, dict) else None
    if isinstance(error, dict):
        kind = error.get('type') or 'Error'
        source = (
            error.get('source') or error.get('message') or json.dumps(error)
        )
        return f'{kind}: {source}'
    if error:
        return str(error)
    return 'evaluation failed'


def field_names(items):
    return list(
        dict.fromkeys(
            name for item in items if isinstance(item, dict) for name in item
        )
    )


def columns_from_matches(matches):
    return {
        name: [
            item.get(name) if isinstance(item, dict) else None
            for item in matches
        ]
        for name in field_names(matches)
    }


def columns_from_groups(groups):
    names = field_names(
        item for group in groups if isinstance(group, list) for item in group
    )
    return {
        name: [
            [
                item.get(name) if isinstance(item, dict) else None
                for item in group
            ]
            if isinstance(group, list)
            else None
            for group in groups
        ]
        for name in names
    }


def row_result(result, key, row_number):
    if (
        not isinstance(result, dict)
        or result.get('success') is False
        or 'data' not in result
    ):
        detail = failure_detail(result)
        raise EngineError(
            f"Rule '{key}' failed on input row {row_number}: {detail}"
        )
    data = result['data']
    row = data.get('result') if isinstance(data, dict) else None
    if isinstance(row, dict):
        return row
    if row is None:
        return {}
    if isinstance(row, list) and all(
        isinstance(item, (dict, type(None))) for item in row
    ):
        return columns_from_matches(row)
    if isinstance(row, list) and all(
        item is None
        or (
            isinstance(item, list)
            and all(isinstance(inner, (dict, type(None))) for inner in item)
        )
        for item in row
    ):
        return columns_from_groups(row)
    raise EngineError(
        f"Rule '{key}' returned a non-object result on input row {row_number}."
    )


def merge_rule_columns(table, produced):
    """Overwrite columns this rule repeated and append the rest.

    A repeated column stays where it is. The rule's values replace the
    cells already there, whether those cells came from the input or from
    an earlier rule. New columns are appended in the order the rule
    returned them. When several rules write the same name, the last
    write is the one that remains.
    """
    if len(produced.columns) == 0:
        return table
    fresh = [
        column for column in produced.columns if column not in table.columns
    ]
    for column in produced.columns:
        if column not in table.columns:
            continue
        replacement = produced[column].reset_index(drop=True)
        replacement.index = table.index
        table[column] = replacement
    if not fresh:
        return table
    return pd.concat([table, produced.loc[:, fresh]], axis=1)


def evaluate_batches(df, key, batch_size=DEFAULT_BATCH_SIZE):
    """Evaluate `key` in this process.

    The engine must already be compiled with `init_engine`.
    """
    if _WORKER_ENGINE is None:
        raise EngineError('Engine is not initialized.')
    if batch_size < 1:
        raise EngineError('Batch size must be at least 1.')

    out_chunks = []
    n = len(df)
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        batch = df.iloc[start:end]
        rows = records_for_engine(batch)
        requests = [{'key': key, 'context': row} for row in rows]
        try:
            results = _WORKER_ENGINE.evaluate_batch(requests)
        except EngineError:
            raise
        except Exception as exc:
            raise EngineError(
                f"Rule '{key}' failed during evaluation: {exc}"
            ) from exc
        out_chunks.append(
            pd.DataFrame([
                row_result(result, key, start + offset + 1)
                for offset, result in enumerate(results)
            ])
        )
        del rows, requests, results

    if not out_chunks:
        return pd.DataFrame()
    return pd.concat(out_chunks, ignore_index=True)


def eval_chunk(job):
    """Evaluate one slice in a worker.

    Return every column the rule produced, including names already on
    the input. The parent overwrites those and appends the new ones.
    """
    key, chunk, batch_size = job
    out = evaluate_batches(chunk, key, batch_size)
    payload = {col: out[col].copy() for col in out.columns}
    return len(chunk), payload


def evaluate_parallel(
    df, key, n_jobs, rules_content, batch_size=DEFAULT_BATCH_SIZE
):
    """Split the table across workers.

    Returns every column the rule produced, in input order.
    """
    n = len(df)
    if n == 0:
        return pd.DataFrame()
    workers = max(1, min(int(n_jobs), n))
    chunk_size = math.ceil(n / workers)
    jobs = [
        (key, df.iloc[start : start + chunk_size].copy(), batch_size)
        for start in range(0, n, chunk_size)
    ]
    pool = get_pool(len(jobs), rules_content)
    try:
        parts = pool.map(eval_chunk, jobs)
    except EngineError:
        close_pool()
        raise
    except Exception as exc:
        close_pool()
        raise EngineError(
            f"Rule '{key}' failed during evaluation: {exc}"
        ) from exc
    if not parts:
        return pd.DataFrame()
    frames = []
    for n_rows, payload in parts:
        if payload:
            frames.append(pd.DataFrame(payload))
        else:
            frames.append(pd.DataFrame(index=range(n_rows)))
    return pd.concat(frames, ignore_index=True)


def restore_missing_input_columns(result, original):
    """Put back input columns the rules did not return.

    Values come from the table as it arrived, so a datetime column that
    never went through the engine keeps its dtype. A column a rule did
    return stays as the rule wrote it.
    """
    original_rows = original.reset_index(drop=True)
    for column in original_rows.columns:
        if column in result.columns:
            continue
        series = original_rows[column].reset_index(drop=True)
        series.index = result.index
        result[column] = series
    return result


def evaluate_input(input_data, entries, loaded_rules, keep=True):
    """Run each rule on the original rows.

    Append columns the rule created. Overwrite a column it repeats.

    ``keep`` defaults to true: every input column stays in the result,
    even when a node left ``passThrough`` off and the engine did not
    return that column. Intermediate fields the graph created and then
    dropped stay dropped. ``keep=False`` keeps only the columns the
    rules returned.

    The CLI chooses the worker count. One worker stays in this process, because
    spawning a pool for it costs more than it saves. Each rule sees the input
    table, so a later rule does not read columns produced by an earlier one.
    A later rule can still replace those columns in the result: the last
    rule to write a name is the one that remains.

    Datetime columns are ISO-8601 text while the engine runs, then restored
    to the dtype they arrived with. The text form is the same on Linux and
    Windows, and the dtype map stays in this process, so spawned workers do
    not need it. Each row also converts any remaining ``datetime``,
    ``date``, ``Timestamp``, or ``NaT`` cell, including values inside an
    object column that mixes dates with other types.
    """
    n_jobs = resolve_n_jobs(len(input_data))
    engine_input = input_data.reset_index(drop=True).copy()
    datetime_columns = pre_process_input(engine_input)
    active_source = object()

    final_table = pd.DataFrame(index=engine_input.index)
    for entry in entries:
        try:
            rules_content = loaded_rules[entry.source_id]
        except KeyError:
            raise EngineError(
                f"Rule '{entry.ref}' has no loaded source."
            ) from None

        if n_jobs == 1:
            if active_source != entry.source_id:
                init_engine(rules_content)
                active_source = entry.source_id
            produced = evaluate_batches(engine_input, entry.key)
        else:
            produced = evaluate_parallel(
                engine_input, entry.key, n_jobs, rules_content
            )

        if len(produced) != len(engine_input):
            raise EngineError(
                f"Rule '{entry.ref}' returned {len(produced)} rows "
                f'for {len(engine_input)} input rows.'
            )
        final_table = merge_rule_columns(
            final_table, produced.reset_index(drop=True)
        )

    final_table = post_process_input(final_table, datetime_columns)
    if keep:
        final_table = restore_missing_input_columns(final_table, input_data)

    original = [
        column
        for column in engine_input.columns
        if column in final_table.columns
    ]
    created = [
        column
        for column in final_table.columns
        if column not in engine_input.columns
    ]
    final_table = final_table.loc[:, original + created]
    final_table.attrs['delimiter'] = input_data.attrs.get('delimiter', ',')
    return final_table
