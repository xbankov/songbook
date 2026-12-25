from fastapi import APIRouter
from sqlalchemy import func, select

from app.dependencies import DbSession
from app.models.song import Song
from app.models.tag import Tag, song_tags
from app.schemas.song import TagCountOut

router = APIRouter(prefix="/api/tags", tags=["tags"])


@router.get("")
async def list_tags(db: DbSession) -> list[TagCountOut]:
    result = await db.execute(
        select(Tag.name, func.count(Song.id))
        .outerjoin(song_tags, song_tags.c.tag_id == Tag.id)
        .outerjoin(Song, (Song.id == song_tags.c.song_id) & Song.deleted_at.is_(None))
        .group_by(Tag.name)
        .order_by(Tag.name)
    )
    return [TagCountOut(name=name, count=count) for name, count in result.all()]
