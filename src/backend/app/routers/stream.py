import os
import asyncio
from typing import Optional
from fastapi import APIRouter, UploadFile, File, Form
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel
from app.core.stream_manager import (
    video_mgr,
    webcam_mgr,
    video_processing,
    webcam_processing,
    generate_mjpeg,
)
from app.core.config import config
from app.db import database as db

router = APIRouter()

class WebcamStartRequest(BaseModel):
    location_name: Optional[str] = ''

class VideoStartRequest(BaseModel):
    filename: str
    location_name: Optional[str] = ''

STREAM_HEADERS = {
    'Cache-Control': 'no-cache, no-store, must-revalidate, max-age=0',
    'Pragma': 'no-cache',
    'Expires': '0',
    'Connection': 'keep-alive',
}

class GracefulStreamingResponse(StreamingResponse):
    """
    StreamingResponse bắt sạch CancelledError khi server shutdown,
    loại bỏ 100% lỗi 'Exception in ASGI application' khi người dùng bấm Ctrl + C.
    """
    async def listen_for_disconnect(self, receive):
        try:
            await super().listen_for_disconnect(receive)
        except asyncio.CancelledError:
            pass

@router.get('/video_feed/video')
async def video_feed_video():
    return GracefulStreamingResponse(
        generate_mjpeg(video_mgr),
        media_type='multipart/x-mixed-replace; boundary=frame',
        headers=STREAM_HEADERS
    )

@router.get('/video_feed/webcam')
async def video_feed_webcam():
    return GracefulStreamingResponse(
        generate_mjpeg(webcam_mgr),
        media_type='multipart/x-mixed-replace; boundary=frame',
        headers=STREAM_HEADERS
    )


def _cleanup_old_uploads():
    """Xoa tat ca file cu trong thu muc uploads."""
    try:
        for f in os.listdir(config.UPLOAD_DIR):
            fp = os.path.join(config.UPLOAD_DIR, f)
            if os.path.isfile(fp):
                try:
                    os.remove(fp)
                except Exception:
                    pass
    except Exception:
        pass

@router.post('/start_video')
async def start_video(req: VideoStartRequest):
    """Kích hoạt xử lý video tức thì từ file đã tải sẵn trên server."""
    try:
        if not req.filename:
            return JSONResponse({'error': 'Chưa chọn file video'}, status_code=400)

        save_path = os.path.join(config.UPLOAD_DIR, req.filename)
        if not os.path.exists(save_path):
            return JSONResponse({'error': f'Không tìm thấy file: {req.filename}'}, status_code=404)

        # Dừng video cũ nếu đang chạy trước khi bắt đầu video mới (không ảnh hưởng webcam)
        if video_mgr.active:
            video_mgr.stop()

        loc_name = (req.location_name or '').strip() if req else ''
        if not loc_name:
            loc_name = req.filename if req and req.filename else 'Video'
        video_mgr.location_name = loc_name
        video_mgr.start('video', video_processing, save_path)
        return {'success': True, 'message': 'Bắt đầu xử lý video'}
    except Exception as e:
        print(f"❌ Start video error: {e}")
        return JSONResponse({'error': str(e)}, status_code=500)

@router.post('/upload_video')
async def upload_video(file: UploadFile = File(...), location_name: str = Form('')):
    try:
        if not file:
            return JSONResponse({'error': 'Không có file'}, status_code=400)

        # Dừng video cũ nếu đang chạy trước khi xử lý video mới (không ảnh hưởng webcam)
        if video_mgr.active:
            video_mgr.stop()

        clean_name = os.path.basename(file.filename)
        save_path = os.path.join(config.UPLOAD_DIR, clean_name)

        _cleanup_old_uploads()
        contents = await file.read()
        with open(save_path, "wb") as buffer:
            buffer.write(contents)

        loc_name = location_name.strip()
        if not loc_name:
            loc_name = clean_name
        video_mgr.location_name = loc_name
        video_mgr.start('video', video_processing, save_path)
        return {'success': True, 'message': 'Bắt đầu xử lý video', 'filename': clean_name}
    except Exception as e:
        print(f"❌ Video upload error: {e}")
        return JSONResponse({'error': str(e)}, status_code=500)

@router.post('/start_webcam')
async def start_webcam(req: WebcamStartRequest = None):
    try:
        # Bắt đầu webcam độc lập (không tắt video)
        if webcam_mgr.active:
            webcam_mgr.stop()

        loc_name = req.location_name.strip() if req and req.location_name else ''
        if not loc_name:
            saved_cam = db.get_setting('camera_name')
            if saved_cam and saved_cam.strip():
                loc_name = saved_cam.strip()
            elif webcam_mgr.location_name:
                loc_name = webcam_mgr.location_name.strip()
        webcam_mgr.location_name = loc_name
        webcam_mgr.start('webcam', webcam_processing)
        return {'success': True, 'message': 'Webcam đã bắt đầu'}
    except Exception as e:
        print(f"❌ Webcam start error: {e}")
        return JSONResponse({'error': str(e)}, status_code=500)

@router.post('/stop_video')
async def stop_video_route():
    video_mgr.stop()
    return {'success': True, 'message': 'Đã dừng video'}

@router.post('/stop_webcam')
async def stop_webcam_route():
    webcam_mgr.stop()
    return {'success': True, 'message': 'Đã dừng webcam'}

@router.post('/api/set_camera_name')
async def api_set_camera_name(data: dict):
    name = str(data.get('name') or data.get('camera_name') or '').strip()[:80]
    webcam_mgr.location_name = name
    db.set_setting('camera_name', name)
    return {'success': True, 'name': name}

@router.get('/api/stats')
async def api_stats():
    vs = video_mgr.get_stats()
    ws = webcam_mgr.get_stats()

    active_mgr_stats = ws if webcam_mgr.active else vs

    data = dict(active_mgr_stats)
    data['video_active'] = video_mgr.active
    data['webcam_active'] = webcam_mgr.active
    data['active'] = video_mgr.active or webcam_mgr.active

    data['fire_count'] = vs['fire_count'] + ws['fire_count']
    data['smoke_count'] = vs['smoke_count'] + ws['smoke_count']
    data['total_alerts'] = vs['total_alerts'] + ws['total_alerts']

    data['video_fire_count'] = vs['fire_count']
    data['video_smoke_count'] = vs['smoke_count']
    data['webcam_fire_count'] = ws['fire_count']
    data['webcam_smoke_count'] = ws['smoke_count']

    data['video_fps'] = round(vs.get('fps', 0.0), 1) if video_mgr.active else 0.0
    data['webcam_fps'] = round(ws.get('fps', 0.0), 1) if webcam_mgr.active else 0.0
    data['fps'] = data['video_fps'] if video_mgr.active else (data['webcam_fps'] if webcam_mgr.active else 0.0)

    data['mode'] = ws['mode'] if webcam_mgr.active else vs['mode']
    data['video_location'] = video_mgr.location_name
    data['webcam_location'] = webcam_mgr.location_name

    return JSONResponse(data, headers={'Cache-Control': 'no-store, no-cache, must-revalidate'})
