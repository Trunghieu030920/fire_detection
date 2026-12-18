"""
TelegramService - Gửi cảnh báo phát hiện lửa và khói qua Telegram Bot API.
Hỗ trợ gửi text + ảnh, có cooldown chống spam.
"""

import time
import queue
import threading
import requests
import cv2
from app.core.config import config

class TelegramService:
    """Quản lý gửi cảnh báo qua Telegram với cooldown và HTTP keep-alive."""

    def __init__(self, cooldown=30):
        self.token = config.TELEGRAM_BOT_TOKEN
        self.chat_id = config.TELEGRAM_CHAT_ID
        self.cooldown = config.alert_cooldown
        self.last_alert_time = 0
        self.last_alert_type = None
        self._lock = threading.RLock()
        self._session_local = threading.local()
        self._connected = False
        self._last_check_time = 0.0
        self._check_interval = 20.0
        self._check_lock = threading.Lock()
        self._check_event = threading.Event()

        # Hàng đợi gửi tuần tự + 1 worker thread dùng chung kết nối HTTP keep-alive
        self._send_queue = queue.Queue(maxsize=20)
        self._worker = threading.Thread(target=self._send_worker, daemon=True)
        self._worker.start()

        # Worker nền kiểm tra kết nối thực tế tới Telegram Bot API định kỳ
        self._health_worker = threading.Thread(target=self._health_loop, daemon=True)
        self._health_worker.start()

        if self.token and self.chat_id:
            print(f"[INFO] Telegram: Bot configured (cooldown={self.cooldown}s)")

    def _get_session(self):
        """Mỗi thread dùng 1 requests.Session riêng để giữ kết nối TCP/TLS (keep-alive) an toàn."""
        sess = getattr(self._session_local, 'session', None)
        if sess is None:
            sess = requests.Session()
            self._session_local.session = sess
        return sess

    def _send_worker(self):
        """Worker nền nén ảnh nhẹ + gửi Telegram tuần tự qua kết nối keep-alive."""
        while True:
            item = self._send_queue.get()
            try:
                frame, caption, fire_count, smoke_count, token, chat_id = item
                # Thu nhỏ ảnh lớn (vd 1080p -> 1280px) để upload Telegram nhanh hơn gấp nhiều lần
                send_frame = frame
                h, w = send_frame.shape[:2]
                if w > 1280:
                    send_frame = cv2.resize(
                        send_frame, (1280, int(h * 1280 / w)), interpolation=cv2.INTER_LINEAR
                    )
                _, buffer = cv2.imencode('.jpg', send_frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                success, msg = self.send_photo(buffer.tobytes(), caption, token=token, chat_id=chat_id)
                if success:
                    print(f"[INFO] Telegram alert sent: {fire_count} fire, {smoke_count} smoke")
                else:
                    print(f"[ERROR] Telegram failed: {msg}")
            except Exception as e:
                print(f"[ERROR] Telegram worker exception: {e}")
            finally:
                self._send_queue.task_done()


    def _health_loop(self):
        """Kiểm tra định kỳ kết nối thực tế tới Telegram Bot API."""
        # Đợi ngắn để apply_settings_from_db() nạp xong cấu hình lúc khởi động
        self._check_event.wait(timeout=0.5)
        while True:
            self._check_event.clear()
            if self.is_configured:
                self.check_connection()
            self._check_event.wait(timeout=self._check_interval)

    def _set_connected(self, ok, expected_token, expected_chat_id):
        """Chỉ cập nhật trạng thái kết nối nếu cấu hình token/chat_id không thay đổi giữa chừng."""
        with self._lock:
            if self.token == expected_token and self.chat_id == expected_chat_id:
                self._connected = bool(ok)

    def check_connection(self, timeout=4):
        """Kiểm tra trực tiếp kết nối tới Telegram API (token + chat_id + mạng)."""
        with self._check_lock:
            with self._lock:
                tok = self.token
                cid = self.chat_id
                if not (tok and cid):
                    self._connected = False
                    return False

            ok = False
            try:
                url = f'https://api.telegram.org/bot{tok}/getChat'
                resp = self._get_session().get(url, params={'chat_id': cid}, timeout=timeout)
                if resp.status_code == 200:
                    ok = bool(resp.json().get('ok'))
            except Exception:
                ok = False

            self._set_connected(ok, tok, cid)
            self._last_check_time = time.time()
            return ok

    @property
    def is_configured(self):
        return bool(self.token and self.chat_id)

    @property
    def is_connected(self):
        return self.is_configured and self._connected

    def configure(self, token=None, chat_id=None):
        """Cập nhật Token và Chat ID runtime (từ cài đặt UI / DB) không cần restart server."""
        changed = False
        with self._lock:
            old_pair = (self.token, self.chat_id)
            if token is not None:
                self.token = str(token).strip()
            if chat_id is not None:
                self.chat_id = str(chat_id).strip()
            new_pair = (self.token, self.chat_id)
            changed = (new_pair != old_pair)
            if not (self.token and self.chat_id):
                self._connected = False
            elif changed:
                self._connected = False
            self.last_alert_time = 0
            if hasattr(self, 'last_alert_type'):
                self.last_alert_type = None
        if changed and self.is_configured:
            self._check_event.set()

    def _cooldown_remaining_unlocked(self, now=None):
        """Tính số giây cooldown còn lại khi caller đã giữ self._lock."""
        if self.last_alert_time == 0:
            return 0.0
        t = now if now is not None else time.time()
        rem = self.cooldown - (t - self.last_alert_time)
        return rem if rem > 0 else 0.0

    def cooldown_remaining(self, now=None):
        """Trả về số giây cooldown còn lại (>= 0)."""
        with self._lock:
            return self._cooldown_remaining_unlocked(now)

    def can_send(self, now=None):
        """Kiểm tra đã hết cooldown chưa."""
        with self._lock:
            return self._cooldown_remaining_unlocked(now) <= 0

    def reset_cooldown(self):
        """Reset cooldown để sẵn sàng gửi cảnh báo ngay khi xử lý video mới."""
        with self._lock:
            self.last_alert_time = 0
            if hasattr(self, 'last_alert_type'):
                self.last_alert_type = None

    def send_text(self, message):
        """Gửi tin nhắn text qua Telegram."""
        with self._lock:
            tok = self.token
            cid = self.chat_id
        if not (tok and cid):
            self._set_connected(False, tok, cid)
            return False, "Telegram chưa cấu hình"

        url = f'https://api.telegram.org/bot{tok}/sendMessage'
        payload = {
            'chat_id': cid,
            'text': message,
            'parse_mode': 'HTML'
        }

        try:
            resp = self._get_session().post(url, data=payload, timeout=10)
            if resp.status_code == 200:
                self._set_connected(True, tok, cid)
                return True, "Gửi thành công"
            else:
                if resp.status_code in (400, 401, 403, 404) or resp.status_code >= 500:
                    self._set_connected(False, tok, cid)
                return False, f"HTTP {resp.status_code}: {resp.text}"
        except requests.exceptions.RequestException as e:
            self._set_connected(False, tok, cid)
            return False, f"Lỗi kết nối mạng đến Telegram (Timeout/Bị chặn): {str(e)}"
        except Exception as e:
            self._set_connected(False, tok, cid)
            return False, str(e)


    def send_photo(self, image_bytes, caption="", token=None, chat_id=None):
        """Gửi ảnh qua Telegram (dùng Session keep-alive để giảm độ trễ TLS handshake)."""
        tok = token if token is not None else self.token
        cid = chat_id if chat_id is not None else self.chat_id
        if not (tok and cid):
            return False, "Telegram chưa cấu hình"

        url = f'https://api.telegram.org/bot{tok}/sendPhoto'
        files = {'photo': ('alert.jpg', image_bytes, 'image/jpeg')}
        data = {
            'chat_id': cid,
            'caption': caption,
            'parse_mode': 'HTML'
        }

        try:
            resp = self._get_session().post(url, files=files, data=data, timeout=15)
            if resp.status_code == 200:
                self._set_connected(True, tok, cid)
                return True, "Gửi ảnh thành công"
            else:
                if resp.status_code in (400, 401, 403, 404) or resp.status_code >= 500:
                    self._set_connected(False, tok, cid)
                return False, f"HTTP {resp.status_code}: {resp.text}"
        except requests.exceptions.RequestException as e:
            self._set_connected(False, tok, cid)
            return False, f"Lỗi mạng khi tải ảnh lên Telegram (Timeout/Bị chặn): {str(e)}"
        except Exception as e:
            self._set_connected(False, tok, cid)
            return False, str(e)

    def send_fire_alert(self, frame, fire_count, smoke_count, location_name="", alert_time=None):
        """
        Gửi cảnh báo qua Telegram.
        Hỗ trợ escalation bypass cooldown: nếu mức độ cao hơn lần trước → gửi ngay.
        Mức độ: smoke=1, fire=2, fire_and_smoke=3
        """
        if fire_count > 0 and smoke_count > 0:
            current_type = 'fire_and_smoke'
        elif fire_count > 0:
            current_type = 'fire'
        else:
            current_type = 'smoke'

        SEVERITY = {'smoke': 1, 'fire': 2, 'fire_and_smoke': 3}
        new_sev  = SEVERITY[current_type]
        now = alert_time if alert_time is not None else time.time()

        with self._lock:
            last_sev = SEVERITY.get(getattr(self, 'last_alert_type', None), 0)

            # Bypass cooldown nếu mức độ leo thang (cao hơn lần trước)
            escalated = new_sev > last_sev

            if not escalated and self._cooldown_remaining_unlocked(now) > 0:
                return False

            self.last_alert_time = now
            self.last_alert_type = current_type
            tok = self.token
            cid = self.chat_id

        # Tiêu đề cảnh báo
        if fire_count > 0 and smoke_count > 0:
            header = "🚨 <b>CẢNH BÁO: CÓ LỬA VÀ KHÓI!</b>"
        elif fire_count > 0:
            header = "🚨 <b>CẢNH BÁO: CÓ LỬA!</b>"
        else:
            header = "⚠️ <b>CẢNH BÁO: CÓ KHÓI!</b>"

        # Chỉ ghi các vùng thực sự phát hiện (> 0), không ghi 0 vùng
        counts_lines = []
        if fire_count > 0:
            counts_lines.append(f"🔥 Lửa: <b>{fire_count}</b> vùng")
        if smoke_count > 0:
            counts_lines.append(f"💨 Khói: <b>{smoke_count}</b> vùng")

        # Chuẩn hóa tên nguồn (chỉ để tên, không để cả tên luồng "Video: " hay "Webcam: ")
        raw_loc = str(location_name).strip() if location_name else ""
        for prefix in ("Video:", "Video :", "Webcam:", "Webcam :", "Camera:", "Camera :"):
            if raw_loc.startswith(prefix):
                raw_loc = raw_loc[len(prefix):].strip()
        # Nếu tên file upload có tiền tố timestamp ví dụ 1791811234_name.mp4 thì lấy name.mp4
        if raw_loc and '_' in raw_loc:
            parts = raw_loc.split('_', 1)
            if parts[0].isdigit() and len(parts[0]) >= 10:
                raw_loc = parts[1]

        clean_loc = raw_loc if raw_loc else "Camera"

        timestamp = time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now))
        counts_str = "\n".join(counts_lines)

        caption = (
            f"{header}\n\n"
            f"{counts_str}\n"
            f"⏰ Thời gian: {timestamp}\n\n"
            f"📍 Nguồn: <b>{clean_loc}</b>"
        )

        # Đẩy vào queue gửi nền (không encode JPEG trên luồng AI, giữ keep-alive giảm độ trễ mạng)
        if self._send_queue.full():
            try:
                self._send_queue.get_nowait()
                self._send_queue.task_done()
            except queue.Empty:
                pass
        self._send_queue.put_nowait((frame.copy(), caption, fire_count, smoke_count, tok, cid))

        return True

    def test_connection(self):
        """Test gửi tin nhắn thử."""
        message = (
            "✅ <b>Fire & Smoke AI - Kết nối thành công!</b>\n\n"
            f"⏰ {time.strftime('%H:%M:%S %d/%m/%Y')}\n"
            "🔥 Hệ thống giám sát đang hoạt động."
        )
        return self.send_text(message)
