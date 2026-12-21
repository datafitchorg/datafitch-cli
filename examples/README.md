# Example plugins

Six complete plugins, each passing its own tests and the checks publishing adds. Each one shows
different parts of the plugin standard. Read them, run them, or copy one as the start of your own.

| Example | What it does | What it shows |
|---|---|---|
| [email-check](email-check) | Marks or drops rows with a malformed e-mail address. | A `columns` setting (a column picker), an `enum` setting, a test case that expects an error. Built step by step in the [walkthrough](../docs/walkthrough.md). |
| [dedupe-latest](dedupe-latest) | Keeps one row per key, the newest by a date or number. | Several `columns` settings, compound keys, comparing text as dates or numbers, an output that removes rows. |
| [currency-convert](currency-convert) | Converts amounts with a rates table. | **Two inputs**, a pipeline variable as a fallback (`ctx.variable`), warning versus failing on bad data, rounding. |
| [weather-enrich](weather-enrich) | Adds daily temperature and rainfall from a public API. | **Network access** through `ctx.http` to one declared host, batching calls, a second module (`src/weather.py`), answering from fixed data in tests. |
| [group-summary](group-summary) | One row per group with count, total and average. | An output with its **own fixed columns** (`outputs.schema.columns`), a `boolean` setting, explicit output types, an empty-input test. |
| [invoice-checks](invoice-checks) | Runs a set of checks on each invoice and lists the problems. | **A plugin in several files**: a package of check classes (`src/checks/`), an abstract base class, relative imports, modules importing each other, settings errors turned into clear messages. |

## Run them

```console
$ datafitch plugin test examples/email-check
$ datafitch plugin run examples/currency-convert \
    --input rows=examples/currency-convert/tests/fixtures/basic/inputs/rows.csv \
    --input rates=examples/currency-convert/tests/fixtures/basic/inputs/rates.csv \
    --set target=EUR
$ datafitch plugin run examples/weather-enrich \
    --input examples/weather-enrich/tests/fixtures/basic/inputs/rows.csv     # calls the real API
```

## Use one as a starting point

```console
$ cp -R examples/dedupe-latest my-dedupe
$ cd my-dedupe
```

Then, in `plugin.yaml`, change `id` to your own publisher and name (`acme.my-dedupe`) and `version`
to `1.0.0`, and reset `CHANGELOG.md`. The `example.` publisher is for these examples only.

## How they are kept working

The repository's test suite runs `datafitch plugin test --publish-checks` on every example, on every
supported Python version, so an example that stops passing fails CI.
