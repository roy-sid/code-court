import os

from alembic import context

from app.services.trial_store import SqlTrialStore, metadata

with SqlTrialStore(os.environ["DATABASE_URL"]).engine.connect() as connection:
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()
