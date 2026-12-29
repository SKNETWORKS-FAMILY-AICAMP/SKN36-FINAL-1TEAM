"""Optional read-only PostgreSQL audit. No discovery, writes, or secret output.

There is no FastMoss database: the team keeps the collected JSON and a flattened CSV. The product
step compares those two. This audit runs only if a DSN is supplied later.
"""

import os


def audit_database():
    dsn = os.environ.get("FITCH_DATABASE_URL")
    if not dsn:
        return {
            "status": "NOT_APPLICABLE",
            "reason": "No FastMoss database exists; the delivered CSV is compared instead",
        }
    try:
        import psycopg
        from psycopg import sql
    except ImportError:
        return {"status": "BLOCKED", "reason": "optional psycopg unavailable"}
    try:
        with psycopg.connect(
            dsn,
            connect_timeout=5,
            options="-c default_transaction_read_only=on -c statement_timeout=10000",
        ) as conn:
            with conn.cursor() as cur:
                cur.execute("SHOW transaction_read_only")
                if cur.fetchone()[0] != "on":
                    return {"status": "BLOCKED", "reason": "read-only setting not confirmed"}
                cur.execute(
                    "SELECT table_schema,table_name,column_name,data_type "
                    "FROM information_schema.columns WHERE table_schema='public' "
                    "ORDER BY table_name,ordinal_position"
                )
                catalog = cur.fetchall()
                tables = {}
                for schema, table, column, datatype in catalog:
                    if not any(term in table.lower() for term in ["fastmoss", "product", "review"]):
                        continue
                    tables.setdefault((schema, table), []).append(
                        {"column": column, "type": datatype}
                    )
                result = []
                for (schema, table), columns in tables.items():
                    cur.execute(
                        sql.SQL("SELECT count(*) FROM {}.{}").format(
                            sql.Identifier(schema), sql.Identifier(table)
                        )
                    )
                    result.append(
                        {
                            "schema": schema,
                            "table": table,
                            "columns": columns,
                            "rows": cur.fetchone()[0],
                        }
                    )
                conn.rollback()
                return {
                    "status": "WARNING",
                    "read_only": True,
                    "tables": result,
                    "reason": "Catalog/count only; semantic raw-row comparison required",
                }
    except Exception as exc:
        # Driver exceptions may echo connection strings. Only expose the class name.
        return {"status": "BLOCKED", "reason": type(exc).__name__}
