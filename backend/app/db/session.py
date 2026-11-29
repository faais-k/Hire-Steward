from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker


def make_session_factory(database_url: str) -> sessionmaker[Session]:
    url = make_url(database_url)
    connect_args = {"check_same_thread": False, "autocommit": False} if url.get_backend_name() == "sqlite" else {}
    engine = create_engine(
        url, pool_pre_ping=True, connect_args=connect_args, hide_parameters=True
    )
    return sessionmaker(bind=engine, expire_on_commit=False)
