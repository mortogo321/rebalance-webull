"""Prepares the database for all services: python -m app.migrate"""

from pathlib import Path

import psycopg
from psycopg.sql import SQL, Identifier, Literal
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

FILES = Path(__file__).parent.parent / "migrations"


class MigrationSettings(BaseSettings):
    """Only this script knows the password of the administrator, and those of all services."""

    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "rebalance"
    POSTGRES_PASSWORD: SecretStr

    AUTH_DB_PASSWORD: SecretStr
    REST_DB_PASSWORD: SecretStr
    API_DB_PASSWORD: SecretStr


def create_users(connection: psycopg.Connection, settings: MigrationSettings) -> None:
    """Give each service a user of its own. A new password in .env works after the next start."""
    users = {
        # GoTrue, which keeps its tables in the schema auth
        "auth": (SQL("LOGIN"), settings.AUTH_DB_PASSWORD),
        # PostgREST. It has no rights, but turns into "authenticated" when a token is valid.
        "rest": (SQL("LOGIN NOINHERIT"), settings.REST_DB_PASSWORD),
        # Works for all users, so row level security does not apply
        "api": (SQL("LOGIN BYPASSRLS"), settings.API_DB_PASSWORD),
        "authenticated": (SQL("NOLOGIN"), None),
    }
    known = {name for (name,) in connection.execute("SELECT rolname FROM pg_roles")}
    for name, (options, password) in users.items():
        if name not in known:
            connection.execute(SQL("CREATE ROLE {}").format(Identifier(name)))
        secret = Literal(password.get_secret_value() if password else None)
        connection.execute(
            SQL("ALTER ROLE {} {} PASSWORD {}").format(Identifier(name), options, secret)
        )
    connection.execute("GRANT authenticated TO rest")
    connection.execute("CREATE SCHEMA IF NOT EXISTS auth AUTHORIZATION auth")
    connection.execute("ALTER ROLE auth SET search_path = auth")


def migrate(settings: MigrationSettings) -> list[str]:
    """Run the files that this database does not have yet, and return their names."""
    new_files = []
    with psycopg.connect(
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        dbname=settings.POSTGRES_DB,
        user="postgres",
        password=settings.POSTGRES_PASSWORD.get_secret_value(),
        autocommit=True,
    ) as connection:
        # Lets one after the other do this. The lock ends with the connection.
        connection.execute("SELECT pg_advisory_lock(1)")
        create_users(connection, settings)
        connection.execute("CREATE SCHEMA IF NOT EXISTS private")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS private.migrations"
            " (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {name for (name,) in connection.execute("SELECT name FROM private.migrations")}
        for file in sorted(FILES.glob("*.sql")):
            if file.name in done:
                continue
            # All of a file or nothing
            with connection.transaction():
                connection.execute(file.read_bytes())
                connection.execute("INSERT INTO private.migrations VALUES (%s)", (file.name,))
            new_files.append(file.name)
        # A running PostgREST does not know new tables before it hears this
        connection.execute("NOTIFY pgrst, 'reload schema'")
    return new_files


if __name__ == "__main__":
    names = migrate(MigrationSettings())
    print(f"New migrations: {', '.join(names) or 'none'}")
