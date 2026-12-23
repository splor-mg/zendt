# Rules

A rule file is one JSON graph in the [JDM standard](https://docs.gorules.io/developers/jdm/standard). zendt does not author graphs. Write them in GoRules, then point the command at the files or at the GitHub folder that contains them.

## Names

The name you type in `apply`, in `--find`, and in a flow is the file stem: `student_discount.json` is `student_discount`.

The Zen key is the path of that file relative to the source, without `.json`, using `/` as the separator. In a flat folder the name and the key are the same. In a nested folder they differ.


**Example - Source is pointed at the "rules" folder:**

| file location | Name | Key |
| --- | --- | --- |
| rules/student_discount.json | student_discount | student_discount |
| rules/discounts/student_discount.json | student_discount | discounts/student_discount |


`apply` and flows select a rule by its name (or by `source_id/name`). A decision node inside a graph selects another graph by its key. The `content.key` of a decision node must be that relative path, not a source id.

`list` prints the reference you can paste into a command:

- `student_discount` when the source has no id (you passed a URL or a path).
- `source_one/student_discount` when the source comes from the config and has an id.

## Files that are not rules

A folder source is scanned for `.json` files. Two kinds of file are left out of `list` and `apply`:

- `zendt.json`, the zendt configuration file.
- Metadata files whose name is exactly `meta.json`, `_meta.json`, `metadata.json`, or `_metadata.json`.
- Changelog files whose name is exactly `changelog.json` or `_changelog.json`.

The check uses the file name, so `rules/DCAF/_meta.json` and `rules/DCAF/changelog.json` are skipped the same way as those files at the root of the source. A rule whose name only contains those words, such as `customer_meta.json`, is still listed.

## Two sources with the same name

Two different sources might have rules with the same stem (file name). The catalog keeps both. It does not pick a winner.

```text
source_one/student_discount
source_two/student_discount
```

Calling a rule in `apply` or `flow` using only its name is accepted when that stem appears once in the sources currently in use. When it appears more than once, resolution fails and the message names the qualified forms:

```text
student_discount is in source_one and source_two. Use source_one/student_discount.
```

`source_one/student_discount` selects that source. The source id in the prefix must be one of the sources in use. Using `source_two/student_discount` while `--source source_one` is active results in `Rule not found`, because the other source is not being used in the command.

`zendt apply student_discount -s source_one` can use the short name, because that command's catalog contains only `source_one`. `zendt flow` loads every source, so a short name in a flow must be unique across the whole file.

!!! warning

    Inside a source, there can be no duplicate names, including files in different subfolders. The same name is accepted only between different sources. To bypass that, you can set each folder from the same repo or root as different sources, providing them with different ids.

!!! note

    A source id cannot contain `/`. That character separates the id from the rule name.

## Graphs that call other graphs

A decision node calls another graph. zendt collects those calls from nodes whose `type` is `decisionNode`, using `content.key`.

```json
{
  "type": "decisionNode",
  "id": "child",
  "name": "child",
  "content": { "key": "discounts/student_discount" }
}
```

The called graph is loaded from the same source as the caller. Calls are followed until every reached graph has been read. Each graph is read once, including when two parents call it or when two graphs call each other. The loader compiles every loaded graph for that source and gives the engine a loader that returns them by key. The decision node then runs inside the Zen Engine. zendt does not implement the decision node itself.


## Special parameters: passthrough, hit policy, execution mode, output path and input field

A decision table or an expression node can set `passThrough`, `hitPolicy` (decision tables and switches), `executionMode`, `inputField` and `outputPath` [(see more in the official documentation)](https://docs.gorules.io/learn/authoring/decision-graphs). When zendt calls Zen Engine for rule evaluation, the engine reads each of those configurations and applies the rules accordingly, returning the `result` object. Each parameter set can generate the `result` in different data formats, and zendt transforms them into columns. See [Evaluation](evaluation.md) for how several rules share one table.

Depending on the shape of `result`, zendt maps the output into columns: a single object creates one column per field, while a list of objects (which may include `null` entries) or a nested list from a `collect` loop creates one column per field with the grouped values stored inside each cell. Returning `null` or `[]` adds no columns for that row, whereas returning a bare scalar or a list of non-objects halts execution. Input columns keep their original order, appearing ahead of the newly created rule columns.

`keep` is a zendt parameter, separate from the graph's `passThrough`. It defaults to true, so the tables below keep the input columns even when the node does not copy them. Pass `keep=false` or `--no-keep` to write only the fields the engine returned. See [Evaluation](evaluation.md).

The examples below use one small table, the rule that runs on it, and the table zendt writes with `keep` on. Each rule is a decision table unless the example says otherwise. `high` and `low` are the strings the output column is set to.

### Passthrough

`passThrough` decides whether the engine copies the input next to the fields the node creates. On a decision table and on an expression node the flag is the node's own. On a switch, each branch has its own flag. When the field is absent from the graph, the engine does not copy the input.

Passthrough off is useful inside a graph: intermediate fields from earlier nodes stay out of that node's result. zendt's `keep` then puts the original table columns back on the written table. With passthrough off and `keep` on, the result has the input columns plus the fields the matched row writes.

<div class="trio" markdown>

<div markdown>

**Input**

| year | amount |
| --- | --- |
| 2026 | 12 |
| 2026 | 4 |

</div>

<div markdown>

**Rule**

`passThrough` off. `hitPolicy` `first`. `executionMode` `single`.

| amount | band |
| --- | --- |
| >= 10 | high |
| < 10 | low |

</div>

<div markdown>

**Output**

| year | amount | band |
| --- | --- | --- |
| 2026 | 12 | high |
| 2026 | 4 | low |

</div>

</div>

With `--no-keep`, that same passthrough-off run writes only `band`. With passthrough on, `year` and `amount` come back from the engine in their original order, and `band` is appended.

<div class="trio" markdown>

<div markdown>

**Input**

| year | amount |
| --- | --- |
| 2026 | 12 |
| 2026 | 4 |

</div>

<div markdown>

**Rule**

`passThrough` on. `hitPolicy` `first`. `executionMode` `single`.

| amount | band |
| --- | --- |
| >= 10 | high |
| < 10 | low |

</div>

<div markdown>

**Output**

| year | amount | band |
| --- | --- | --- |
| 2026 | 12 | high |
| 2026 | 4 | low |

</div>

</div>

A row that matches nothing still keeps the input columns when `keep` is on. The new column is empty on that row. `amount` null matches neither `>= 10` nor `< 10`, so `band` is null and `amount` stays.

### Hit policy

`hitPolicy` is set on a decision table and on a switch. zendt does not choose the policy. `first` comes back as one object, so each output field is a column of single values. `collect` comes back as a list of objects, so each output field is a column of lists. A list entry that is null stays in that position.

`first` keeps the first matching row. Here `12` matches both `>= 10` and `>= 0`, and the first row wins.

<div class="trio" markdown>

<div markdown>

**Input**

| year | amount |
| --- | --- |
| 2026 | 12 |
| 2026 | 4 |

</div>

<div markdown>

**Rule**

`passThrough` off. `hitPolicy` `first`. `executionMode` `single`.

| amount | band |
| --- | --- |
| >= 10 | high |
| >= 0 | low |

</div>

<div markdown>

**Output**

| year | amount | band |
| --- | --- | --- |
| 2026 | 12 | high |
| 2026 | 4 | low |

</div>

</div>

`collect` keeps every matching row. The same `12` produces both values, in rule order. `collect` without an output path does not copy the input, even when `passThrough` is on. With `keep` on, `year` and `amount` still stay.

<div class="trio" markdown>

<div markdown>

**Input**

| year | amount |
| --- | --- |
| 2026 | 12 |
| 2026 | 4 |

</div>

<div markdown>

**Rule**

`passThrough` on. `hitPolicy` `collect`. `executionMode` `single`.

| amount | band |
| --- | --- |
| >= 10 | high |
| >= 0 | low |

</div>

<div markdown>

**Output**

| year | amount | band |
| --- | --- | --- |
| 2026 | 12 | [high, low] |
| 2026 | 4 | [low] |

</div>

</div>

A switch uses `hitPolicy` the same way, and the branch that runs is an expression node with its own passthrough. In this graph the `>= 10` branch writes `from_high = 1` and passes the input through, the `>= 0` branch writes `from_low = 2` and passes the input through, and the default branch writes `from_other = 3` without the input.

`first` runs only the first true branch. `12` takes the high branch, `4` takes the low branch, and null takes the default. A branch that did not run leaves its column empty. With `keep` on, `amount` stays on the null row even though the default branch does not pass the input through.

<div class="trio" markdown>

<div markdown>

**Input**

| amount |
| --- |
| 12 |
| 4 |
| null |

</div>

<div markdown>

**Rule**

`hitPolicy` `first`.

| When | Branch |
| --- | --- |
| amount >= 10 | from_high = 1, pass through |
| amount >= 0 | from_low = 2, pass through |
| otherwise | from_other = 3 |

</div>

<div markdown>

**Output**

| amount | from_high | from_low | from_other |
| --- | --- | --- | --- |
| 12 | 1 | null | null |
| 4 | null | 2 | null |
| null | null | null | 3 |

</div>

</div>

`collect` runs every true branch, including the default, and merges their fields into the same row.

<div class="trio" markdown>

<div markdown>

**Input**

| amount |
| --- |
| 12 |
| 4 |
| null |

</div>

<div markdown>

**Rule**

`hitPolicy` `collect`. Same branches as above.

| When | Branch |
| --- | --- |
| amount >= 10 | from_high = 1, pass through |
| amount >= 0 | from_low = 2, pass through |
| otherwise | from_other = 3 |

</div>

<div markdown>

**Output**

| amount | from_other | from_low | from_high |
| --- | --- | --- | --- |
| 12 | 3 | 2 | 1 |
| 4 | 3 | 2 | null |
| null | 3 | null | null |

</div>

</div>

The column order is the order the engine returned the fields, after the input columns are moved to the front. `amount` leads because it was on the input. The other names follow the merged object.

### Execution mode

`executionMode` `single` runs the node once, on the whole row. That is the mode of the examples above. `loop` runs the node once per element of an array. The array is the `inputField` below. Each element replaces the row as the context, so the fields the rule reads have to be inside the element. The parent row's other columns are not visible to the node.

The result of a loop is one row of the output table, not one row per element. zendt does not explode the array. With `first`, each element returns one object, and each output field becomes a list in the cell.

<div class="trio" markdown>

<div markdown>

**Input**

| items |
| --- |
| [{"amount": 12}, {"amount": 4}] |
| [{"amount": 3}] |

</div>

<div markdown>

**Rule**

`passThrough` off. `hitPolicy` `first`. `executionMode` `loop`. `inputField` `items`.

| amount | band |
| --- | --- |
| >= 10 | high |
| < 10 | low |

</div>

<div markdown>

**Output**

| items | band |
| --- | --- |
| [{"amount": 12}, {"amount": 4}] | [high, low] |
| [{"amount": 3}] | [low] |

</div>

</div>

Passthrough in a loop copies fields from the element, not from the parent row. `amount` in the output is a list of the amounts inside `items`. With `keep` on, the parent column `items` stays as well.

<div class="trio" markdown>

<div markdown>

**Input**

| items |
| --- |
| [{"amount": 12}, {"amount": 4}] |
| [{"amount": 3}] |

</div>

<div markdown>

**Rule**

`passThrough` on. `hitPolicy` `first`. `executionMode` `loop`. `inputField` `items`.

| amount | band |
| --- | --- |
| >= 10 | high |
| < 10 | low |

</div>

<div markdown>

**Output**

| items | amount | band |
| --- | --- | --- |
| [{"amount": 12}, {"amount": 4}] | [12, 4] | [high, low] |
| [{"amount": 3}] | [3] | [low] |

</div>

</div>

An element that matches nothing is null in that position: `[{"amount": 12}, {"amount": null}]` becomes `[high, null]`. An empty array, `[]`, adds no fields, so the cell is null when another row created the column.

`collect` inside a loop returns a list of matches for every element. A rule with two output fields still produces two columns. The cell is a list of lists: one inner list per element.

<div class="trio" markdown>

<div markdown>

**Input**

| items |
| --- |
| [{"amount": 12}, {"amount": 4}] |
| [{"amount": 3}] |

</div>

<div markdown>

**Rule**

`passThrough` off. `hitPolicy` `collect`. `executionMode` `loop`. `inputField` `items`.

| amount | band | code |
| --- | --- | --- |
| >= 10 | high | A |
| < 10 | low | B |

</div>

<div markdown>

**Output**

| items | band | code |
| --- | --- | --- |
| [{"amount": 12}, {"amount": 4}] | [["high"], ["low"]] | [["A"], ["B"]] |
| [{"amount": 3}] | [["low"]] | [["B"]] |

</div>

</div>

A loop over numbers has no object to name a column. With passthrough off, `[700, 25]` comes back as `[null, null]` and that row adds no column. With passthrough on, the engine returns the numbers themselves and zendt stops:

```text
Rule 'band' returned a non-object result on input row 1.
```

### Output path

`outputPath` makes the engine wrap the node output under that name. `result` is then an object, so zendt does not open the fields inside the wrapper. The path name is one column, and the cell holds the object or the list. A rule that would have created `band` and `code` creates `picked` instead.

Without an output path, the two fields are two columns. Input columns stay first.

<div class="trio" markdown>

<div markdown>

**Input**

| year | amount |
| --- | --- |
| 2026 | 12 |
| 2026 | 4 |

</div>

<div markdown>

**Rule**

`passThrough` on. `hitPolicy` `first`. `executionMode` `single`. No `outputPath`.

| amount | band | code |
| --- | --- | --- |
| >= 10 | high | A |
| < 10 | low | B |

</div>

<div markdown>

**Output**

| year | amount | band | code |
| --- | --- | --- | --- |
| 2026 | 12 | high | A |
| 2026 | 4 | low | B |

</div>

</div>

With `outputPath` set to `picked`, both fields stay inside that column.

<div class="trio" markdown>

<div markdown>

**Input**

| year | amount |
| --- | --- |
| 2026 | 12 |
| 2026 | 4 |

</div>

<div markdown>

**Rule**

`passThrough` on. `hitPolicy` `first`. `executionMode` `single`. `outputPath` `picked`.

| amount | band | code |
| --- | --- | --- |
| >= 10 | high | A |
| < 10 | low | B |

</div>

<div markdown>

**Output**

| year | amount | picked |
| --- | --- | --- |
| 2026 | 12 | {"band": "high", "code": "A"} |
| 2026 | 4 | {"band": "low", "code": "B"} |

</div>

</div>

`collect` with an output path is the case that does copy the input. The list of matches is the value of `picked`, and `year` and `amount` stay beside it: `12` becomes `picked` `[{"band": "high"}, {"band": "low"}]`. A loop with an output path works the same way. The list of per-element results sits in the one column named by the path.

When nothing matches, the engine omits the path. The cell is null if another row created the column.

### Input field

`inputField` is the name of the array `loop` walks. It has no effect on `single`. The node evaluates each element of that array and does not see the rest of the row. The two examples below share one input. Only the field name changes.

`inputField` `items` walks the `items` array.

<div class="trio" markdown>

<div markdown>

**Input**

| keep | items |
| --- | --- |
| [{"amount": 1}] | [{"amount": 12}, {"amount": 4}] |
| [{"amount": 12}] | [{"amount": 3}] |

</div>

<div markdown>

**Rule**

`passThrough` off. `hitPolicy` `first`. `executionMode` `loop`. `inputField` `items`.

| amount | band |
| --- | --- |
| >= 10 | high |
| < 10 | low |

</div>

<div markdown>

**Output**

| keep | items | band |
| --- | --- | --- |
| [{"amount": 1}] | [{"amount": 12}, {"amount": 4}] | [high, low] |
| [{"amount": 12}] | [{"amount": 3}] | [low] |

</div>

</div>

`inputField` `keep` walks the other array. `items` is ignored.

<div class="trio" markdown>

<div markdown>

**Input**

| keep | items |
| --- | --- |
| [{"amount": 1}] | [{"amount": 12}, {"amount": 4}] |
| [{"amount": 12}] | [{"amount": 3}] |

</div>

<div markdown>

**Rule**

`passThrough` off. `hitPolicy` `first`. `executionMode` `loop`. `inputField` `keep`.

| amount | band |
| --- | --- |
| >= 10 | high |
| < 10 | low |

</div>

<div markdown>

**Output**

| keep | items | band |
| --- | --- | --- |
| [{"amount": 1}] | [{"amount": 12}, {"amount": 4}] | [low] |
| [{"amount": 12}] | [{"amount": 3}] | [high] |

</div>

</div>
 