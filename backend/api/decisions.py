"""Keep the original decision and the later outcome together."""
from datetime import date
from pydantic import Field, field_validator
from ..plugin_cards import Card, Stamp, workspace


class Decision(Card):
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=4000)
    alternatives: str = Field(max_length=1200)
    review: str = Field(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')
    outcome: str = Field(max_length=2000)

    @field_validator('review')
    @classmethod
    def valid_day(cls, value):
        if not 1900 <= date.fromisoformat(value).year <= 2099:
            raise ValueError('复查日期无效')
        return value


class Saved(Stamp, Decision):
    revision: int = Field(ge=1)


def group(pinned, progress, review, outcome, today):
    return 'reviewed' if outcome else 'due' if review <= today else 'planned'


router, BACKUP, register = workspace('decisions', Decision, Saved, group, ('due','planned','reviewed'))
