"""routers/clients.py — Client management (multi-tenant CA firm mode)."""
from fastapi import APIRouter, Request, HTTPException
from recon_db import (
    create_client, list_clients, get_client, update_client,
    toggle_client_active, get_client_runs, get_client_summary,
)
from ._deps import require_user

router = APIRouter(prefix="/api/clients", tags=["clients"])


@router.get("")
async def api_list_clients(request: Request, include_inactive: bool = False):
    user = require_user(request)
    company_id = user.get("company_id")
    if not company_id and user["role"] != "super_admin":
        raise HTTPException(status_code=400, detail="No company workspace found")
    clients = list_clients(company_id, include_inactive=include_inactive)
    return {"clients": clients, "total": len(clients)}


@router.post("")
async def api_create_client(request: Request):
    user = require_user(request)
    if user["role"] not in {"super_admin", "company_admin", "user"}:
        raise HTTPException(status_code=403, detail="No permission to create clients")
    company_id = user.get("company_id")
    if not company_id:
        raise HTTPException(status_code=400, detail="No company workspace found")
    data = await request.json()
    name = (data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Client name is required")
    result = create_client(
        name=name, company_id=company_id, created_by=user["id"],
        gstin=data.get("gstin", ""), pan=data.get("pan", ""),
        contact_name=data.get("contact_name", ""), contact_email=data.get("contact_email", ""),
        industry=data.get("industry", ""), notes=data.get("notes", ""),
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.get("/{client_id}")
async def api_get_client(client_id: int, request: Request):
    user       = require_user(request)
    company_id = user.get("company_id")
    client     = get_client(client_id, company_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return {"client": client, "summary": get_client_summary(client_id, company_id)}


@router.put("/{client_id}")
async def api_update_client(client_id: int, request: Request):
    user = require_user(request)
    if user["role"] not in {"super_admin", "company_admin", "user"}:
        raise HTTPException(status_code=403, detail="No permission")
    data   = await request.json()
    result = update_client(
        client_id=client_id, company_id=user.get("company_id"),
        name=data.get("name"), gstin=data.get("gstin"), pan=data.get("pan"),
        contact_name=data.get("contact_name"), contact_email=data.get("contact_email"),
        industry=data.get("industry"), notes=data.get("notes"),
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.patch("/{client_id}/toggle")
async def api_toggle_client(client_id: int, request: Request):
    user   = require_user(request)
    result = toggle_client_active(client_id, user.get("company_id"))
    if not result["ok"]:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.get("/{client_id}/runs")
async def api_client_runs(client_id: int, request: Request):
    user = require_user(request)
    return get_client_runs(client_id, user.get("company_id"))


@router.get("/{client_id}/summary")
async def api_client_summary(client_id: int, request: Request):
    user    = require_user(request)
    summary = get_client_summary(client_id, user.get("company_id"))
    if not summary:
        raise HTTPException(status_code=404, detail="Client not found")
    return summary
