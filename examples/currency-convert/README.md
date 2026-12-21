# Currency convert

Converts amounts to one currency, using a table of rates from a second input.

Connect your transactions to **rows** and a rates table (for example from a reference table or a
daily rates file) to **rates**.

## Inputs

| Input | Columns |
|---|---|
| rows | `amount`, `currency` (ISO code), and anything else, passed through |
| rates | `currency`, `rate`: units of the target currency per one unit of `currency` |

## Settings

| Setting | |
|---|---|
| Target currency | E.g. `EUR`. Empty: the pipeline variable **Reporting currency**, else `USD`. |
| When a rate is missing | **blank** (the default) leaves `amount_converted` empty and logs a warning; **fail** stops the run. |
| Decimal places | Rounding of the result; default 2. |

## Output

The rows' columns, plus `amount_converted` and `target_currency`.
