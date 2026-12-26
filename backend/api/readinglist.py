"""Links are stored as text. Saving never makes an outbound request."""
from urllib.parse import urlsplit
from fastapi import HTTPException
from pydantic import Field, field_validator
from ..plugin_cards import Card, Stamp, workspace


class Link(Card):
    title: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=2048)
    progress: int = Field(ge=0, le=100)

    @field_validator('url')
    @classmethod
    def validate_url(cls, value):
        parts = urlsplit(value)
        if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None
                or '\\' in value or any(c.isspace() or ord(c)<32 for c in value) or parts.port == 0):
            raise ValueError('需要有效的网页链接')
        return parts._replace(scheme=parts.scheme, netloc=parts.netloc.lower(), path=parts.path or '/').geturl()


class Saved(Stamp, Link):
    revision: int = Field(ge=1)


def distinct(db, book, row):
    with db.transaction() as conn:
        if conn.execute("""SELECT 1 FROM records WHERE collection=? AND id<>?
                        AND json_extract(body,'$.url')=? AND json_extract(body,'$.archived')=0 LIMIT 1""",
                        (book,row['id'],row['url'])).fetchone():
            raise HTTPException(409, '阅读清单里已有此链接，请搜索后编辑原记录')


def group(pinned, progress, review, outcome, today):
    return 'done' if progress == 100 else 'reading' if progress else 'unread'


router, BACKUP, register = workspace('readinglist', Link, Saved, group, ('unread','reading','done'), validate=distinct)
