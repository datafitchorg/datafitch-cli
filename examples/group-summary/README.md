# Group summary

One row per group, with how many rows it has and the total and average of a number column.

## Settings

| Setting | |
|---|---|
| Group by | One or more columns. With several, the group name joins their values: `EU / retail`. |
| Value column | The number column to add up. Values that are not numbers are left out, with a warning. |
| Add a grand total row | Adds a row named `(all)` covering every input row. |

## Output

Always the same four columns, whatever the input: `group_name`, `row_count`, `total`, `average`,
sorted by group name.
