"""Write and read an example equity price with the configured database."""

# Connection config (server, database, backend, credentials if not using
# integrated auth) lives outside the repo at DB_CONNECTION_CONFIG_PATH,
# never committed to source control.
import pandas as pd

from util.db import UsEquitiesTable, get_sql_engine


def main() -> None:
    """Upsert an example price and print the latest rows."""
    engine = get_sql_engine()
    table = UsEquitiesTable(engine, create_if_missing=True)

    df = pd.DataFrame(
        [
            {
                "symbol": "AAPL",
                "exchange": "US",
                "date": "2026-07-15",
                "open": 193.50,
                "high": 196.00,
                "low": 193.10,
                "close": 195.12,
                "adjusted_close": 195.12,
                "volume": 52_314_000,
            },
        ]
    )

    table.upsert(df)
    print("Upsert completed")

    print(table.read(limit=5))


if __name__ == "__main__":
    main()
