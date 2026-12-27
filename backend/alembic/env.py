from alembic import context
from sqlalchemy import create_engine

from app.core.config import get_settings
from app.db.models import Base

url = get_settings().database_url
options = {"target_metadata": Base.metadata, "compare_type": True}

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(url).connect() as connection:
        context.configure(connection=connection, **options)
        with context.begin_transaction():
            context.run_migrations()
