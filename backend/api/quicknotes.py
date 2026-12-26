"""Capture ideas without requiring a title."""
from pydantic import Field
from ..plugin_cards import Card, Stamp, workspace


class Note(Card):
    text: str = Field(min_length=1, max_length=4000)
    pinned: bool


class Saved(Stamp, Note):
    revision: int = Field(ge=1)


def group(pinned, progress, review, outcome, today):
    return 'pinned' if pinned else 'normal'


router, BACKUP, register = workspace('quicknotes', Note, Saved, group, ('pinned', 'normal'))
