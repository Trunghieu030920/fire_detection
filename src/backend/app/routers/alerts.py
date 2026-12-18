import os
import time
import asyncio
from typing import Optional, List
from fastapi import APIRouter, Query, HTTPException
from pydantic import BaseModel
from fastapi.responses import FileResponse
from app.db import database as db
from app.core.config import config
from app.core.stream_manager import video_mgr, webcam_mgr, detector, telegram

router = APIRouter()

@router.get('/api/db/alerts')
async def api_db_alerts(
    page: int = 1,
    limit: int = 20,
    type: str = Query('all'),
    priority: str = Query('all'),
    search: Optional[str] = Query(None)
):
    """Lấy danh sách alerts từ DB kèm phân trang."""
    offset = (page - 1) * limit
    alert_type = type if type != 'all' else None
    pri = priority if priority != 'all' else None
    kw = search.strip() if search and search.strip() else None

    alerts = db.get_alerts(limit=limit, offset=offset, alert_type=alert_type, priority=pri, search=kw)
    total = db.count_alerts(alert_type=alert_type, priority=pri, search=kw)
    return {
        'alerts': alerts,
        'total': total,
        'page': page,
        'limit': limit,
        'pages': max(1, (total + limit - 1) // limit)
    }

@router.delete('/api/db/alerts/{alert_id}')
async def delete_alert(alert_id: int):
    """Xóa cảnh báo theo ID."""
    ok = db.delete_alert(alert_id)
    return {"success": ok}


class BatchDeleteBody(BaseModel):
    ids: List[int]

@router.post('/api/db/alerts/batch_delete')
async def batch_delete_alerts(body: BatchDeleteBody):
    """Xóa nhiều cảnh báo theo danh sách ID."""
    deleted = db.delete_alerts_batch(body.ids)
    return {"success": True, "deleted": deleted}


@router.delete('/api/db/alerts')
async def delete_all_alerts():
    """Xóa toàn bộ cảnh báo trong DB."""
    deleted = db.delete_all_alerts()
    return {"success": True, "deleted": deleted}

@router.get('/api/db/dashboard_stats')
async def api_db_dashboard_stats(
    period: str = 'current_month',
    year: int = None,
    month: int = None
):
    """Thống kê tổng hợp cho trang Dashboard với bộ lọc theo tháng."""
    import datetime
    now = datetime.datetime.now()
    # Xác định year/month từ period hoặc tham số truyền vào
    if period == 'current_month':
        sel_year, sel_month = now.year, now.month
    elif period == 'prev_month':
        if now.month == 1:
            sel_year, sel_month = now.year - 1, 12
        else:
            sel_year, sel_month = now.year, now.month - 1
    elif period == 'custom_month' and year and month:
        sel_year, sel_month = year, month
    else:
        sel_year, sel_month = now.year, now.month

    # Các period dựa trên tháng (current_month / prev_month / custom_month)
    month_based = period in ('current_month', 'prev_month', 'custom_month')

    if month_based:
        stats       = db.get_alert_stats_by_month(sel_year, sel_month)
        severity    = db.get_severity_breakdown_by_month(sel_year, sel_month)
        monthly_cmp = db.get_monthly_comparison(sel_year, sel_month)
        monthly_dist= db.get_monthly_hour_distribution(sel_year, sel_month)
        monthly     = db.get_alerts_by_month(sel_year)
    elif period == 'current_year':
        start = f"{now.year}-01-01"
        end   = f"{now.year + 1}-01-01"
        stats       = db.get_alert_stats_for_period(start, end)
        severity    = db.get_severity_breakdown_for_period(start, end)
        monthly_dist= db.get_hour_distribution_for_period(start, end)
        monthly_cmp = db.get_summary_for_period(start, end, label=f"Năm {now.year}", prev_label=f"Năm {now.year - 1}")
        monthly     = db.get_alerts_by_month(now.year)
    else:  # all_time
        stats       = db.get_alert_stats_for_period()
        severity    = db.get_severity_breakdown_for_period()
        monthly_dist= db.get_hour_distribution_for_period()
        monthly_cmp = db.get_summary_for_period(label="Tất Cả", prev_label="")
        monthly     = db.get_alerts_by_month(now.year)
    active_mgr = webcam_mgr if webcam_mgr.active else video_mgr
    return {
        'alert_stats': stats,
        'monthly': monthly,
        'monthly_distribution': monthly_dist,
        'severity': severity,
        'monthly_comparison': monthly_cmp,
        'system': {
            'using_gpu': detector.using_gpu,
            'provider': detector.gpu_provider,
            'model_input': list(detector.input_shape) if hasattr(detector, 'input_shape') else [],
            'uptime': round(time.time() - config.APP_START_TIME, 1),
            'active': video_mgr.active or webcam_mgr.active,
            'mode': active_mgr.mode,
        }
    }

from fastapi.responses import Response

IMAGE_CACHE_HEADERS = {
    'Cache-Control': 'public, max-age=86400, immutable',
    'Pragma': 'cache'
}

@router.get('/api/alert_image/{filename:path}')
async def serve_alert_image(filename: str):
    """Phục vụ ảnh cảnh báo đọc trực tiếp từ SQLite BLOB (kèm Cache-Control để trình duyệt tải tức thì)."""
    # 1. Đọc trực tiếp từ SQLite BLOB
    img_data = db.get_alert_image_bytes(filename)
    if img_data:
        return Response(content=img_data, media_type='image/jpeg', headers=IMAGE_CACHE_HEADERS)

    # Fallback: tim file vat ly trong uploads (neu con file roi cu)
    img_path = os.path.join(config.UPLOAD_DIR, filename)
    if os.path.exists(img_path):
        return FileResponse(img_path, media_type='image/jpeg', headers=IMAGE_CACHE_HEADERS)

    raise HTTPException(status_code=404, detail="Alert image not found")


@router.post('/api/telegram/test')
async def test_telegram():
    """Kiểm tra kết nối Telegram bot."""
    loop = asyncio.get_running_loop()
    success, message = await loop.run_in_executor(None, telegram.test_connection)
    return {'success': success, 'message': message, 'telegram_connected': telegram.is_connected}

