from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .models import Base
from truetoken.settings import settings


engine = None
SessionLocal = sessionmaker(autoflush=False, autocommit=False, expire_on_commit=False)


def configure_engine(database_url=None):
    global engine
    engine = create_engine(database_url or settings.DATABASE_URL, future=True)
    SessionLocal.configure(bind=engine)
    return engine


def init_db():
    if engine is None:
        configure_engine()
    Base.metadata.create_all(bind=engine)


configure_engine()


@contextmanager
def db_session():
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
