# Input and output

`apply` and `flow` read one table, evaluate it, and write one table. The whole input is loaded into memory before evaluation starts.

## Input

`--input` / `-i` is a path. On `flow`, the flag replaces the flow's `input`. When both are omitted, the command reads stdin.

| Form | How it is read |
| --- | --- |
| `.csv` | CSV. The delimiter is detected from the header. |
| `.csv.gz` | Gzip-compressed CSV, with the same delimiter detection. |
| `.json` | One JSON object is one row. A JSON array of objects is one row per object. |
| `.xlsx` | The first sheet, through pandas and openpyxl. |
| Anything else | `InputError`: file format not supported. |

_OBS: Relative paths are resolved against the current directory._

### Delimiter

For CSV, the first line is inspected. The detector chooses `,` or `;`. If the line cannot be sniffed, the delimiter is `;` when that character is more common than `,`, and `,` otherwise. An empty sample uses `,`.

That choice is stored on the table and reused when the result is written as CSV or `.csv.gz`. JSON and Excel inputs are stored with delimiter `,`, which matters only if you later write CSV.

Values are not rewritten. A semicolon file that contains `1.234,56` is kept as text. zendt does not parse decimal commas into numbers.

### Stdin

Stdin is used when no input path was given. It expects either a JSON or a CSV stream.

- If the first non-space character is `[` or `{`, the stream is parsed as JSON.
- Otherwise the stream is parsed as CSV, with the same delimiter detection as a file.

```bash
cat customers.csv | zendt apply student_discount -s ./rules > customers-out.csv
```

## Pre-evaluation Input Transformations

Before the rules run, zendt rewrites values the Zen Engine cannot read. Datetime columns are restored after evaluation, so the written table keeps those columns in the form they arrived with. A column a rule repeats is still overwritten; the temporary type change of a datetime column is reversed. Columns the rule creates stay as the engine returned them.

Datetime columns are sent to the engine as ISO-8601 text, and a missing cell is sent as null. Zen rejects `Timestamp`, `NaT`, and Python `datetime`. The text is the same on Linux and Windows. Every resolution and timezone is included, so a column that arrives as `datetime64[us]` (typical of Excel) or `datetime64[ns]`, with or without a timezone, is converted either way. After the rules, zendt parses that column back to the dtype it had on input.

A column can also arrive as pandas `object`, with a different Python type in each cell: for example `0` in some rows and `datetime` in others. Pandas leaves that mix as `object`. When zendt builds each row for the engine, it converts the values JSON cannot carry: `datetime`, `date`, `Timestamp`, and `NaT`. A date becomes `2026-01-28T00:00:00`. `0` stays a number. Text, booleans, lists, and dictionaries stay as they are. After the rules, a mixed column the engine returned keeps those returned values. With `keep` on, a mixed column the engine did not return stays as it arrived.

## Output

`--output` / `-o` is a path. On `flow`, the flag replaces the flow's `output`.

| Form | What is written |
| --- | --- |
| `.csv` | CSV, using the delimiter detected on input, without the pandas index |
| `.csv.gz` | The same CSV, gzip-compressed |
| `.json` | A JSON array of objects, UTF-8, not escaped to ASCII |
| `.xlsx` | A workbook written by pandas through openpyxl. |
| Anything else | `InputError`: file format not supported |

When no output path was given:

- If stdout is a terminal, nothing is written. The table is not dumped into the terminal.
- If stdout is a pipe or a redirect, the full CSV is written to stdout with the input delimiter.

### Preview

`--printhead` / `-ph` prints the first five rows after a successful evaluation.

- On a terminal, the preview goes to stdout.
- When stdout is a pipe or a redirect, the preview goes to stderr, so the CSV on stdout is only the result.

`--printhead` does not change the file or the CSV stream. It is not a substitute for `--output`.

## What is not checked

zendt does not check that the table has the columns or types a rule expects. A missing field fails inside the rule, row by row, as an `EngineError`. If a rule depends on a specific shape, validate or reshape the table before the command, or describe that shape in the graph. See [Recommendations](recommendations.md).
