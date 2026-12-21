# Keep latest per key

Keeps one row per key: the latest (or earliest) by a date, timestamp or number column. Rows keep
their original order.

Use it on exports and change feeds that repeat a record every time it changes, before loading
into a table keyed on that record.

## Settings

| Setting | |
|---|---|
| Key columns | Rows with the same values in all of these are duplicates. |
| Order by | The column that says which duplicate is newest. Text that is all numbers or all dates is compared as numbers or dates. |
| Keep | **latest** (the default) or **earliest**. When two rows tie, the one further down (latest) or further up (earliest) wins. |

## Output

The input's columns, one row per key.
