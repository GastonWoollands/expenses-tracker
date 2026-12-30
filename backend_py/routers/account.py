"""Connecting WhatsApp, and who has access."""

from datetime import datetime
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from auth.firebase_auth import get_admin, get_current_user
from models.user import User
from services.access_service import AccessService
from services.whatsapp_service import whatsapp_service

router = APIRouter(prefix="/api/v1", tags=["account"])


class WhatsAppStatus(BaseModel):
    connected: bool
    waiting_for_code: bool
    phone_ending: Optional[str] = None


class WhatsAppLink(BaseModel):
    message: str
    url: str
    expires_at: datetime


class Invitation(BaseModel):
    email: str


class Person(BaseModel):
    email: str
    is_admin: bool
    has_signed_in: bool
    whatsapp_connected: bool


@router.get("/whatsapp", response_model=WhatsAppStatus)
async def whatsapp_status(user: User = Depends(get_current_user)):
    phone = user.phone_number
    return WhatsAppStatus(
        connected=bool(phone),
        waiting_for_code=await AccessService().has_link_code(user.uid),
        phone_ending=phone[-2:] if phone else None,
    )


@router.post("/whatsapp/link", response_model=WhatsAppLink)
async def link_whatsapp(user: User = Depends(get_current_user)):
    """A message that connects the number it is sent from. Asking again gives the same code while it is valid."""
    code, expires_at = await AccessService().create_link_code(user.uid)
    message = f"Conectar Guita {code[:4]}-{code[4:]}"
    number = await whatsapp_service.client.display_number()
    return WhatsAppLink(message=message, url=f"https://wa.me/{number}?text={quote(message)}", expires_at=expires_at)


@router.get("/people", response_model=List[Person], dependencies=[Depends(get_admin)])
async def list_people():
    return await AccessService().people()


@router.post("/people", dependencies=[Depends(get_admin)])
async def invite_person(invitation: Invitation):
    try:
        return {"invited": await AccessService().invite(invitation.email)}
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_email")


@router.delete("/people/{email}", dependencies=[Depends(get_admin)])
async def remove_person(email: str):
    """They lose access; their expenses are kept."""
    if not await AccessService().revoke(email):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return {"removed": True}
