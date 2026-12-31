from fastapi import Depends, Header, HTTPException
from supabase import Client, create_client
from .config import get_settings


def admin_client() -> Client:
    cfg = get_settings()
    if not cfg.supabase_url or not cfg.supabase_secret_key:
        raise HTTPException(503, "Supabase is not configured. Set backend Supabase environment variables.")
    return create_client(cfg.supabase_url, cfg.supabase_secret_key)


def current_user(authorization: str | None = Header(default=None)) -> dict:
    cfg = get_settings()
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Sign in to continue.")
    if not cfg.supabase_url or not cfg.supabase_publishable_key:
        raise HTTPException(503, "Supabase authentication is not configured.")
    token = authorization.split(" ", 1)[1]
    try:
        user = create_client(cfg.supabase_url, cfg.supabase_publishable_key).auth.get_user(token).user
    except Exception as exc:
        raise HTTPException(401, "Your session is invalid or has expired.") from exc
    if not user:
        raise HTTPException(401, "Your session is invalid or has expired.")
    return {"id": str(user.id), "email": user.email or ""}


def owned_row(table: str, row_id: str, user_id: str) -> dict:
    result = admin_client().table(table).select("*").eq("id", row_id).eq("user_id", user_id).maybe_single().execute()
    if not result.data:
        raise HTTPException(404, "The requested item was not found.")
    return result.data
