import os

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

Base = declarative_base()

user = os.getenv("MYSQL_USER", "my_app_user")
password = os.getenv("MYSQL_PASSWORD", "my_app_password")
host = os.getenv("MYSQL_HOST", "db")
port = os.getenv("MYSQL_PORT", "3306")
db = os.getenv("MYSQL_DATABASE", "my_app_db")

DATABASE_URL = os.getenv(
    "DATABASE_URL", f"mysql+aiomysql://{user}:{password}@{host}:{port}/{db}"
)

# SQL logging is opt-in, for local debugging only. Even then hide_parameters keeps
# the bound values (usernames, emails, password hashes, message bodies) out of the
# logs, and out of the text of database errors: logs carry IDs, never personal data.
SQL_ECHO = os.getenv("SQL_ECHO", "").lower() in ("1", "true", "yes")

engine = create_async_engine(DATABASE_URL, echo=SQL_ECHO, hide_parameters=True)

async_session = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    class_=AsyncSession,
)


async def get_session():
    async with async_session() as session:
        yield session


async def init_db():
    """Create the tables the database lacks. The database and its user already
    exist: MariaDB creates them on first start (docker/mariadb/initdb), and the
    backend never holds the root password (#373)."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
