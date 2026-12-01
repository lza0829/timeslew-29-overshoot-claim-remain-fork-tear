from __future__ import annotations
from fastapi import APIRouter, HTTPException
from app.db import db
from app.services import ov29_audit

router = APIRouter(tags=["超拧审计"])


@router.get("/超拧审计")
def audit_all():
    with db() as conn:
        return ov29_audit.audit(conn)


@router.get("/超拧审计/{ticket_id}")
def audit_one(ticket_id: int):
    with db() as conn:
        row = ov29_audit.ticket_view(conn, ticket_id)
        if row is None:
            raise HTTPException(404, "校时单不存在")
        return row
