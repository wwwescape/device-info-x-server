import datetime

from pydantic import BaseModel


class FestivalOut(BaseModel):
    name: str
    date: datetime.date
    wishes: str
    # Relative to the API root, e.g. `festivals/icons/2027/diwali?v=...` (`v` changes with the
    # file, so the app can cache it). Null when there's no icon, and the app shows its own.
    icon_path: str | None = None


class FestivalListResponse(BaseModel):
    items: list[FestivalOut]
