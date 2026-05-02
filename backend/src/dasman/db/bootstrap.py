from sqlalchemy import select

from dasman.db.base import Base
from dasman.db.models import Role  # noqa: F401 - imports model registry for metadata
from dasman.db.session import AsyncSessionLocal, engine

ROLE_NAMES = ("Admin", "Researcher", "Clinician", "Viewer")


async def bootstrap_desktop_database() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        for name in ROLE_NAMES:
            existing = await db.scalar(select(Role).where(Role.name == name))
            if existing is None:
                db.add(Role(name=name, description=f"{name} role"))
        await db.commit()
