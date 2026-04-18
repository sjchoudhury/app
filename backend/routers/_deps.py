"""
_deps.py — shared FastAPI dependencies for all routers.
Import from here instead of duplicating across router files.
"""
from fastapi import Request, HTTPException
from typing import Optional, Dict
from recon_db import verify_session


def get_user(request: Request) -> Optional[Dict]:
    token = (
        request.cookies.get("recon_token")
        or request.headers.get("Authorization", "").replace("Bearer ", "").strip()
    )
    return verify_session(token) if token else None


def require_user(request: Request) -> Dict:
    user = get_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def require_admin(request: Request) -> Dict:
    user = require_user(request)
    if user.get("role") not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    return user
