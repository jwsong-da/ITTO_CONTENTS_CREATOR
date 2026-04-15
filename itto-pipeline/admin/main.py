"""
ITTO Pipeline — FastAPI Admin UI エントリポイント.
バインド: 127.0.0.1:8080 のみ (0.0.0.0 禁止).
TLS は nginx が担当 — セッションクッキーは https_only=True.
"""
from fastapi import FastAPI, Request, Depends
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from config import settings
from admin.auth import router as auth_router, require_login
from admin.routes import keywords, api_keys, logs

app = FastAPI(title="ITTO Admin", docs_url=None, redoc_url=None)

# [SECURITY] セッション: 8時間 (デフォルト14日を上書き), HTTPS専用, SameSite=strict
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.ADMIN_SECRET_KEY,
    session_cookie="itto_session",
    https_only=True,
    same_site="strict",
    max_age=28800,
)

# ルーター登録
app.include_router(auth_router)
app.include_router(
    keywords.router, prefix="/keywords", dependencies=[Depends(require_login)]
)
app.include_router(
    api_keys.router, prefix="/api-keys", dependencies=[Depends(require_login)]
)
app.include_router(
    logs.router, prefix="/logs", dependencies=[Depends(require_login)]
)

templates = Jinja2Templates(directory="admin/templates")


@app.get("/")
async def root():
    return RedirectResponse("/keywords")
