# Email check

Marks each row whose e-mail address is malformed, or drops those rows.

An address is valid when it has one `@`, something before it, and a domain with a dot:
`ana@example.com` passes; `ana@example`, `ana.example.com` and empty cells do not. It does not check
that the mailbox exists.

## Settings

| Setting | |
|---|---|
| E-mail column | The column with the addresses. |
| Rows with a bad address | **flag** keeps every row and sets `valid_email`; **drop** removes the bad rows. |

## Output

The input's columns, plus `valid_email` (true or false).
