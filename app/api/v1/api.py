from fastapi import APIRouter

from app.api.v1.routers import (
    assets,
    auth,
    calendar,
    calls,
    chat_background,
    devices,
    festivals,
    gifs,
    health,
    location,
    locker,
    media,
    messages,
    notepad,
    pairing,
    period,
    presence,
    releases,
    scheduled_messages,
    site,
    turn,
    users,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(pairing.router)
api_router.include_router(messages.router)
api_router.include_router(media.router)
api_router.include_router(users.router)
api_router.include_router(devices.router)
api_router.include_router(calendar.router)
api_router.include_router(period.router)
api_router.include_router(locker.router)
api_router.include_router(turn.router)
api_router.include_router(presence.router)
api_router.include_router(releases.router)
api_router.include_router(location.router)
api_router.include_router(notepad.router)
api_router.include_router(chat_background.router)
api_router.include_router(scheduled_messages.router)
api_router.include_router(calls.router)
api_router.include_router(gifs.router)
api_router.include_router(assets.router)
api_router.include_router(site.router)
api_router.include_router(festivals.router)
