# util

SQL Server table utilities: pandas DataFrames in, validated and audit-stamped rows out.

## How a write flows

```
DataFrame
  -> reject audit_* columns        (backend-managed, never caller data)
  -> validate + coerce (pandera)   (schema derived from the table's columns, strict)
  -> normalize values              (BaseTable._prepare_df)
  -> reject duplicate primary keys
  -> staging #table + one MERGE    (TableType1.upsert)
```

## Package layout

```
src/util/
  config.py            .env loading and typed DB connection config (DbConfig)
  env.py               compatibility shim: importing it loads .env
  logging_config.py    configure_logging() for applications; the library never configures logging
  db/
    connection.py      build_url / create_db_engine / get_sql_engine
    validation.py      derive_schema + validate_frame (pandera)
    base.py            BaseTable: columns, audit columns, validation, reads
    table_type1.py     TableType1(BaseTable): staging table + MERGE upsert
    table_type2.py     TableType2(BaseTable): placeholder, upsert() not implemented yet
    tables/            concrete tables, one module each (columns live with the table)
                       (us_equities*, us_tickers, backtest_results)
```

- **`BaseTable`** owns everything shared: building the SQLAlchemy `Table` from `define_columns()`, deriving primary keys from `primary_key=True` columns, the four `audit_*` columns (`DATETIME2`), `_stamp_and_validate`, `_prepare_df`, `_audit_values`, `_create_table`, `read` and `read_date_range`. Subclasses declare their columns and implement `upsert()`.
- **`TableType1`** upserts through a session-scoped `#upsert_<table>` staging table (one executemany insert, `chunksize` rows at a time) and a single `MERGE ... WITH (HOLDLOCK)`. Only the DataFrame's columns are written: omitted columns keep their stored value on update and take their server default on insert.
- **Audit columns** are managed entirely by the backend. `audit_created_*` are set on insert, `audit_updated_*` stay `NULL` until a row's first update. Timestamps are UTC (`DATETIME2` stores no offset). Passing any `audit_*` column in a DataFrame raises `ValidationError`.
- **Validation** is derived from the table's columns (a column is required unless nullable or defaulted; unknown columns are rejected). A table can set `validation_schema` to a pandera `DataFrameSchema` to override it.

## Defining a table

```python
from sqlalchemy import Column, Date, Numeric, String

from util.db import TableType1


class PricesTable(TableType1):
    table_name = "prices"

    @classmethod
    def define_columns(cls) -> list[Column]:
        return [
            Column("symbol", String(32), primary_key=True),
            Column("date", Date, primary_key=True),
            Column("close", Numeric(12, 4), nullable=False),
        ]
```

`define_columns()` returns fresh `Column` objects on every call. String primary keys are stripped and uppercased, and Float/Numeric values are rounded to the column's scale before writing.

## Example

```python
import pandas as pd

from util.db import UsEquitiesTable, get_sql_engine

table = UsEquitiesTable(get_sql_engine(), create_if_missing=True)
table.upsert(pd.DataFrame([{"symbol": "AAPL", "exchange": "US", "date": "2026-07-15", ...}]))
table.read(limit=5)
```

Pass `connection=` to `upsert()` to join a caller-managed transaction. See `example.py` for a complete script.

## Connection config

Server/database settings (and credentials, if not using a trusted connection) are kept out of the repo in the JSON file at `DB_CONNECTION_CONFIG_PATH` (set in the gitignored `util/.env`):

```json
{
  "server": "<server[\\instance]>",
  "database": "<database name>",
  "trusted_connection": true,
  "trust_server_certificate": true
}
```

Only `server` and `database` are required. For SQL authentication set `"trusted_connection": false` plus `username` and `password`. `driver` applies to the pyodbc backend only.

### Choosing the driver

`backend` defaults to `"pyodbc"`. Set it to `"mssql-python"` to use that driver instead. In a local benchmark (SQL Server 2022 Express, 20k-row upserts) pyodbc with `fast_executemany=True` took about 0.7-0.9 s and mssql-python about 3.4 s.

The pyodbc connection enables `UseFMTONLY=Yes` so the SQL Server ODBC driver can
describe temporary staging-table parameters correctly during bulk inserts.

## Development

```
pip install -e ".[dev]"
pytest                                       # unit tests, no database needed
UTIL_RUN_INTEGRATION=1 pytest -m integration # real database, scratch table dropped afterwards
```

Set `UTIL_LOG_ROOT` to change where logs and upsert failure dumps are written (default `C:\logs`).

### Existing databases

For an existing `dbo.backtest_results`, run
[`scripts/add_backtest_attribution_columns.sql`](scripts/add_backtest_attribution_columns.sql)
before using the new result columns. Existing rows retain NULL for both columns;
`create_if_missing` does not alter an existing table.

New tables get `DATETIME2` audit timestamps. Tables created by the previous version have `datetimeoffset` audit columns; they keep working (new UTC values are stored with a +00:00 offset), but `create_if_missing` never alters existing tables. To convert one to `DATETIME2`, normalize to UTC first, because a plain `ALTER COLUMN` would keep the old local clock time and drop the offset:

```sql
UPDATE <table> SET audit_created_at = SWITCHOFFSET(audit_created_at, 0),
                   audit_updated_at = SWITCHOFFSET(audit_updated_at, 0);
ALTER TABLE <table> ALTER COLUMN audit_created_at DATETIME2 NOT NULL;
ALTER TABLE <table> ALTER COLUMN audit_updated_at DATETIME2 NULL;
```
