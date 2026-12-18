import asyncio
from fastapi import APIRouter
from app.db import database as db
from app.core.stream_manager import telegram, detector, webcam_mgr
from app.core.config import config

router = APIRouter()

def _mask_token(token: str) -> str:
    """Ẩn Bot Token kiểu password, chỉ giữ vài ký tự cuối để nhận biết đã cấu hình."""
    if not token:
        return ''
    if len(token) <= 8:
        return '•' * len(token)
    return '••••••••••••' + token[-4:]


def apply_settings_from_db():
    """Tải và áp dụng toàn bộ cài đặt đã lưu trong CSDL vào hệ thống (Detector, Cooldown, Telegram, Camera Name)."""
    try:
        saved = db.get_all_settings()
        if saved:
            if 'conf_fire' in saved and saved['conf_fire']:
                detector.conf_fire = float(saved['conf_fire'])
            if 'conf_smoke' in saved and saved['conf_smoke']:
                detector.conf_smoke = float(saved['conf_smoke'])
            if 'iou_threshold' in saved and saved['iou_threshold']:
                detector.iou_threshold = float(saved['iou_threshold'])
            if 'alert_cooldown' in saved and saved['alert_cooldown']:
                cd = int(saved['alert_cooldown'])
                config.alert_cooldown = cd
                telegram.cooldown = cd
            if 'camera_name' in saved and saved['camera_name']:
                webcam_mgr.location_name = saved['camera_name'].strip()

        # Telegram: ưu tiên cấu hình từ DB (UI); chỉ fallback .env khi chưa quản lý qua UI
        ui_managed = (saved or {}).get('telegram_ui_managed') == '1'
        db_token = ((saved or {}).get('telegram_token') or '').strip()
        db_chat_id = ((saved or {}).get('telegram_chat_id') or '').strip()
        if ui_managed:
            telegram.configure(token=db_token, chat_id=db_chat_id)
        else:
            telegram.configure(
                token=db_token or config.TELEGRAM_BOT_TOKEN,
                chat_id=db_chat_id or config.TELEGRAM_CHAT_ID
            )

        print(f"[CONFIG] Đã nạp cài đặt từ DB: Fire={detector.conf_fire}, Smoke={detector.conf_smoke}, IoU={detector.iou_threshold}, Cooldown={config.alert_cooldown}s, Telegram={telegram.is_configured}, Cam='{webcam_mgr.location_name}'")
    except Exception as e:
        print(f"[WARN] Không thể nạp cài đặt từ DB: {e}")


@router.get('/api/db/settings')
async def get_settings():
    raw = db.get_all_settings()
    safe = {k: v for k, v in raw.items() if k != 'telegram_token'}
    eff_token = telegram.token or ''
    eff_chat_id = raw.get('telegram_chat_id') or telegram.chat_id or ''
    if raw.get('telegram_ui_managed') == '1':
        eff_chat_id = raw.get('telegram_chat_id', '')
    safe['telegram_chat_id'] = eff_chat_id
    safe['telegram_has_token'] = bool(eff_token)
    safe['telegram_token_masked'] = _mask_token(eff_token)
    safe['telegram_configured'] = telegram.is_configured
    safe['telegram_connected'] = telegram.is_connected
    return {'settings': safe}


@router.post('/api/db/settings')
async def save_setting(settings: dict):
    changes = []
    mapping = {
        'conf_fire': ('conf_fire', float, 0.1, 0.95),
        'conf_smoke': ('conf_smoke', float, 0.1, 0.95),
        'iou_threshold': ('iou_threshold', float, 0.1, 0.95),
        'alert_cooldown': ('alert_cooldown', int, 5, 300),
    }
    for key, (db_key, cast, lo, hi) in mapping.items():
        if key in settings:
            try:
                val = cast(settings[key])
                if lo <= val <= hi:
                    db.set_setting(db_key, str(val))
                    if key == 'conf_fire':
                        detector.conf_fire = val
                    elif key == 'conf_smoke':
                        detector.conf_smoke = val
                    elif key == 'iou_threshold':
                        detector.iou_threshold = val
                    elif key == 'alert_cooldown':
                        config.alert_cooldown = val
                        telegram.cooldown = val
                    changes.append(key)
            except Exception:
                pass

    if settings.get('clear_telegram_token'):
        db.set_setting('telegram_token', '')
        db.set_setting('telegram_ui_managed', '1')
        telegram.configure(token='')
        changes.append('telegram_token_cleared')
    elif 'telegram_token' in settings:
        tok = str(settings['telegram_token'] or '').strip()
        if tok:
            db.set_setting('telegram_token', tok)
            db.set_setting('telegram_ui_managed', '1')
            telegram.configure(token=tok)
            changes.append('telegram_token')

    if 'telegram_chat_id' in settings:
        cid = str(settings['telegram_chat_id'] or '').strip()
        db.set_setting('telegram_chat_id', cid)
        db.set_setting('telegram_ui_managed', '1')
        telegram.configure(chat_id=cid)
        changes.append('telegram_chat_id')

    if 'camera_name' in settings:
        name = str(settings['camera_name']).strip()[:80]
        db.set_setting('camera_name', name)
        webcam_mgr.location_name = name
        changes.append('camera_name')

    if any(k in changes for k in ('telegram_token', 'telegram_chat_id', 'telegram_token_cleared')):
        if telegram.is_configured:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, telegram.check_connection, 2.5)

    return {
        "success": True,
        "changes": changes,
        "telegram_has_token": bool(telegram.token),
        "telegram_token_masked": _mask_token(telegram.token),
        "telegram_configured": telegram.is_configured,
        "telegram_connected": telegram.is_connected,
    }
