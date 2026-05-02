from sqlalchemy import JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB as PostgresJSONB

UUID = Uuid
JSONB = JSON().with_variant(PostgresJSONB(), "postgresql")
