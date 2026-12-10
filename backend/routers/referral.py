# v1.1 invites: the friend's claim, both sides' status, and the public
# landing page the invite link opens.
import asyncio

from fastapi import APIRouter, Form, Header, HTTPException, Query
from fastapi.responses import Response

import dependencies
import referral

router = APIRouter()


@router.get("/shadow/referral")
async def referral_get(
    authorization: str | None = Header(None),
    x_shadow_device: str = Header(""),
) -> dict:
    dependencies.require_token(authorization)
    device = dependencies._require_device(x_shadow_device)
    return await asyncio.to_thread(referral.status, device)


@router.post("/shadow/referral/claim")
async def referral_claim(
    name: str = Form(...),
    authorization: str | None = Header(None),
    x_shadow_device: str = Header(""),
) -> dict:
    dependencies.require_token(authorization)
    device = dependencies._require_device(x_shadow_device)
    return await asyncio.to_thread(referral.claim, device, name)


@router.get("/shadow/i/{name}")
def referral_landing(name: str, l: str = Query("")) -> Response:  # noqa: E741
    """Public: no token and no device, like the privacy page."""
    html = referral.landing_html(name, l if isinstance(l, str) else "")
    if html is None:
        raise HTTPException(404, "no such invite")
    return Response(html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
