"""Initial catalog schema baseline.

Fresh databases are bootstrapped from the current ORM metadata. Existing
pre-Alembic catalogs are validated and stamped by schema.py instead.
Future revisions must contain explicit, immutable schema operations.
"""

from alembic import op

from photo_archive.infrastructure.database.catalog import Base

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    # A catalog contains user inventory and review history; never drop it implicitly.
    raise RuntimeError("The initial catalog migration is intentionally irreversible.")
