from alembic import context
from sqlalchemy import create_engine

from database.connection import local_url
from database.models import Base

with create_engine(local_url()).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
