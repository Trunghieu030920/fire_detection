from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn, asyncio, json
from pathlib import Path

# Import routers
from app.routers import stream, alerts, settings
from app.db.database import init_db
from app.core.config import config

from contextlib import asynccontextmanager

# WebSocket Connection Manager
class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []
        self.loop = None

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active:
            self.active.remove(ws)

    async def close_all(self):
        """Đóng tất cả kết nối WebSocket khi server shutdown để tránh treo tiến trình."""
        for ws in list(self.active):
            try:
                await ws.close(code=1001, reason="Server shutdown")
            except Exception:
                pass
        self.active.clear()

    async def broadcast(self, data: dict):
        msg = json.dumps(data)
        for ws in list(self.active):
            try:
                await ws.send_text(msg)
            except Exception:
                self.disconnect(ws)

    def broadcast_sync(self, data: dict):
        """Cho phép các background thread (video/webcam processing) broadcast sự kiện an toàn."""
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(data), self.loop)

ws_manager = ConnectionManager()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Khởi tạo CSDL, nạp cài đặt đã lưu và thiết lập event loop
    init_db()
    from app.routers.settings import apply_settings_from_db
    apply_settings_from_db()
    ws_manager.loop = asyncio.get_running_loop()
    yield
    # 2. Dọn dẹp tài nguyên khi tắt server (Ctrl+C thoát ngay lập tức)
    print("\n[INFO] Server dang tat, giai phong tat ca stream va ket noi...")
    from app.core.stream_manager import shutdown_all_streams
    shutdown_all_streams()
    await ws_manager.close_all()

app = FastAPI(title='FireWatch AI', lifespan=lifespan)

# CORS
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])

@app.websocket('/ws/alerts')
async def websocket_endpoint(ws: WebSocket):
    await ws_manager.connect(ws)
    try:
        while True:
            await ws.receive_text()  # keep alive
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        ws_manager.disconnect(ws)

# Include routers
app.include_router(stream.router)
app.include_router(alerts.router)
app.include_router(settings.router)

# Mount frontend tĩnh
# app/main.py → app/ → backend/ → src/ → src/frontend/
FRONTEND_DIR = Path(__file__).parent.parent.parent / 'frontend'
print(f"[INFO] Frontend dir: {FRONTEND_DIR} (exists={FRONTEND_DIR.exists()})")
if FRONTEND_DIR.exists():
    # Serve static sub-folders
    app.mount('/css',    StaticFiles(directory=str(FRONTEND_DIR / 'css')),    name='css')
    app.mount('/js',     StaticFiles(directory=str(FRONTEND_DIR / 'js')),     name='js')
    app.mount('/assets', StaticFiles(directory=str(FRONTEND_DIR / 'assets')), name='assets')

    @app.get('/')
    async def root():
        return FileResponse(str(FRONTEND_DIR / 'index.html'))

    @app.get('/favicon.ico', include_in_schema=False)
    async def favicon():
        ico = FRONTEND_DIR / 'assets' / 'favicon.ico'
        if ico.exists():
            return FileResponse(str(ico))
        from fastapi.responses import Response
        return Response(status_code=204)
else:
    print(f"[WARN] Frontend directory not found: {FRONTEND_DIR}")


if __name__ == '__main__':
    uvicorn.run('app.main:app', host='127.0.0.1', port=8000, reload=False)

