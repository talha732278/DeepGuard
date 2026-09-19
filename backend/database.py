import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# Defaults to a local SQLite file for dev (unchanged behavior — every
# existing test and local run keeps working exactly as before). Set
# DATABASE_URL to a real Postgres connection string (e.g. from Supabase)
# in production — this matters specifically for any host with an
# ephemeral filesystem (Hugging Face Spaces wipes local disk on every
# restart, so a local SQLite file there would lose all data on restart).
SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./app.db")

# check_same_thread is a SQLite-specific connect arg — passing it to a
# Postgres connection raises an error, so it's applied conditionally
# rather than unconditionally like before.
connect_args = {"check_same_thread": False} if SQLALCHEMY_DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()