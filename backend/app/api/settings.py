from app.database import get_db
from app.models.settings import Settings
from app.schemas.settings import SettingsOut, SettingsUpdate
from app.services.settings import get_or_create_settings
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
async def get_settings(db: AsyncSession = Depends(get_db)) -> Settings:
    return await get_or_create_settings(db)


@router.put("", response_model=SettingsOut)
async def update_settings(
    body: SettingsUpdate, db: AsyncSession = Depends(get_db)
) -> Settings:
    settings = await get_or_create_settings(db)
    update_data = body.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        # The column is an integer.
        column_value = int(bool(value)) if field == "double_column" else value
        setattr(settings, field, column_value)
    await db.flush()
    await db.refresh(settings)
    return settings
