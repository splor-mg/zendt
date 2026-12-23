# Evaluation

!!! note

    A rule result becomes columns only from the fields the engine returns. One rule can return several fields, and each field is a column. An object is one column per field. A list of objects, including a null in that list, becomes one column per field and the cell holds the list of values. A list of those lists, from a loop that collects matches, keeps one list per element: `[[{"band": "high"}], []]` becomes the column `band` with cell `[["high"], []]`. Null and `[]` add no columns for that row. A scalar, or a list that is not made of objects, fails.

`apply` and `flow` run each named rule on the original rows. Each rule appends columns that are new and overwrites columns it repeats. Input columns stay in their original order, ahead of the columns the rules created.

`keep` controls whether those input columns remain when a rule does not return them. The default is true: every column that arrived on the input stays on the result, even if a node has `passThrough` off. That is useful when passthrough is off so intermediate fields created inside the graph stay out of the output, while the original table columns should still be there. `keep=false` (`--no-keep` on the command line) keeps only the columns the rules returned. A column a rule overwrites keeps the rule's values either way.

## What each rule sees

Rule 2 does not see columns created by rule 1. Both rules receive the input table. That is deliberate: the output of one rule is not the input schema of the next. If a later rule needs a column from an earlier rule, that calculation has to live inside one graph, usually through a decision node that calls the other graph. See [Rules](rules.md).

The Zen Engine returns one result per input row. zendt reads `result` and writes those fields onto the table. With `keep` on, a column that no rule returns stays if it was on the input. With `keep` off, that column is absent.

- A field whose name is already on the table is overwritten in place. The column keeps its position. This includes columns from the original input and columns an earlier rule in this command already wrote.
- A field whose name is new is appended on the right, in the order the rule returned it.
- When more than one rule writes the same name, the last rule's values are kept. Earlier values for that name are discarded. A rule that returns `M` and `P` after an earlier rule already added `P` appends `M` and overwrites `P`.
- A rule that only repeats names already on the table adds no columns. It still overwrites those cells. The row count has to match.

A graph that echoes its input, including a decision node with `passThrough` that copies input fields next to new ones, writes those echoed fields over the current cells and appends only the new names.

## Failure of one row

Evaluation is row-oriented. If a row's result is unsuccessful, the command stops. The message names the rule, the input row number starting at 1, and the engine's error type and source when those fields exist:

```text
Rule 'x' failed on input row 2: NodeError: Failed to evaluate expression: "missing + 1"
```

Rows after the failing batch are not written. There is no partial output file from a failed command: the exception is raised before `write_output`.

The number of result rows must equal the number of input rows.

## Compilation

Graphs are compiled once per source and then reused for every row. In the single-process path, the engine is built again only when the next rule comes from a different source. Child graphs loaded for decision nodes are compiled in that same map, under their Zen keys, and the engine's loader returns them.

A value that is not a map of graphs, or a graph object without `nodes` and `edges`, fails before Zen is called. A graph Zen itself rejects fails.

## One process or several

The `apply` and `flow` commands use parallelism to provide results faster according to the input's size and the computer's processing capacity.

| Rows | Processes |
| --- | --- |
| Fewer than 10,000 | 1, in the current process |
| 10,000 or more | `min(CPU cores, 8)`, and never more processes than rows |

`os.cpu_count()` supplies the core count. If it is unavailable, the parallel path uses one process.

Within a process, rows are sent to `evaluate_batch` in batches of 20,000. The batch is released before the next one is built.

On the parallel path the table is split into about one slice per worker. Each worker then walks its slice in batches of 20,000. Workers are started with `spawn`, so each one imports a fresh interpreter, compiles the rules itself, and does not inherit the parent's engine. Numeric libraries in the worker are pinned to one thread (`OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS`) so the workers do not also multiply threads inside one core.

The parent keeps the full table. It copies each slice to a worker and receives back only the columns that the rule added, in input order. The pool is reused for the next rule when the worker count is the same and the compiled rule map is the same object. A different worker count closes it and starts another. A failure in a worker closes it. The pool is also closed when the process exits.

The parallel path and the single-process path return the same columns. Parallelism does not change rule order, or which value is kept when more than one rule writes the same name. Workers send back every field the rule produced, including names already on the table. The parent process applies the overwrite.

## Memory

The input table, the loaded graphs, and the result all live in the command's process. A table that does not fit in RAM fails while being read, before a worker count is chosen. Splitting the work across cores copies slices; it does not remove the parent copy.

This command is built for one machine and one table that pandas can hold. It does not distribute rows across a cluster. For big data, see [Go Rules official recommendations](https://docs.gorules.io/developers/integrations/aws-glue). 
