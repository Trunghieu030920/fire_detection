import time
import threading
import queue
import cv2
import numpy as np
import os
import asyncio
import sys

# Kích hoạt độ phân giải timer 1ms trên Windows để frame pacing không bị trễ tick
if sys.platform == 'win32':
    try:
        import ctypes
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass

from collections import deque

from app.core.config import config
from app.core.detector import FireDetector
from app.core.telegram_service import TelegramService
from app.db import database as db

# Initialize instances
detector = FireDetector(config.MODEL_PATH, conf_fire=config.conf_fire, conf_smoke=config.conf_smoke, iou_threshold=config.iou)
telegram = TelegramService(cooldown=config.alert_cooldown)

class StreamManager:
    """Quản lý video/webcam stream và thống kê thời gian thực."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = False
        self.mode = None
        self.location_name = ''
        self.thread = None
        self._stop_event = threading.Event()
        self.fps = 0.0
        self.fire_count = 0
        self.smoke_count = 0
        self.total_alerts = 0
        self._frame_times = deque(maxlen=120)
        self.current_jpeg = None
        self.jpeg_frame_id = 0

        # ── Enhanced tracking ──
        self.total_frames = 0
        self.total_inference_time = 0.0
        self.avg_inference_ms = 0.0
        self.session_start_time = None
        self.total_fire_detections = 0
        self.total_smoke_detections = 0
        self.peak_fps = 0.0
        self.peak_fire = 0
        self.peak_smoke = 0

        # Interval peak
        self._interval_peak_fire = 0
        self._interval_peak_smoke = 0

        # Alert peak: peak count kể từ lần alert trước (dùng cho message, chính xác hơn raw count)
        self._alert_peak_fire = 0
        self._alert_peak_smoke = 0

        # Alert cooldown tracking - tách riêng per loại để lửa không bị chặn bởi cooldown của khói
        self.last_alert_time = 0          # cooldown chung (giữ cho tương thích)
        self.last_alert_type = ''  # smoke | fire | fire_and_smoke

        # Temporal verification tracking (chống chớp sáng và lọc sạch bụi/hơi nước)
        self._fire_streak = 0
        self._smoke_streak = 0
        self._fire_start_t = 0.0
        self._smoke_start_t = 0.0

        self.session_id = 0.0

        # Stream subscribers for Zero-Lag, Real-time 30 FPS MJPEG delivery
        self._stream_subscribers = set()
        self._stream_sub_lock = threading.Lock()

    def subscribe_stream(self, q, loop):
        with self._stream_sub_lock:
            self._stream_subscribers.add((q, loop))

    def unsubscribe_stream(self, q, loop):
        with self._stream_sub_lock:
            self._stream_subscribers.discard((q, loop))

    def start(self, mode, target_func, *args):
        self.stop()
        self._stop_event.clear()
        self.session_id = time.time()
        with self.lock:
            self.current_jpeg = None
            self.jpeg_frame_id = 0
        self.mode = mode
        self.active = True
        self.fire_count = 0
        self.smoke_count = 0
        self._frame_times.clear()
        self._interval_peak_fire = 0
        self._interval_peak_smoke = 0

        # Reset session stats
        self.total_frames = 0
        self.total_inference_time = 0.0
        self.avg_inference_ms = 0.0
        self.session_start_time = time.time()
        self.total_fire_detections = 0
        self.total_smoke_detections = 0
        self.peak_fps = 0.0
        self.peak_fire = 0
        self.peak_smoke = 0
        # Reset alert cooldown khi bắt đầu video mới để không bị chặn cảnh báo
        self.last_alert_time = 0
        self.last_alert_type = ''
        self._alert_peak_fire = 0
        self._alert_peak_smoke = 0
        telegram.reset_cooldown()

        # Reset temporal verification
        self._fire_streak = 0
        self._smoke_streak = 0
        self._fire_start_t = 0.0
        self._smoke_start_t = 0.0

        self.thread = threading.Thread(target=target_func, args=args, daemon=True)
        self.thread.start()

    def stop(self):
        self._stop_event.set()
        self.active = False
        with self._stream_sub_lock:
            self._stream_subscribers.clear()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.0)
        self.thread = None
        self.mode = None
        self.fps = 0.0
        with self.lock:
            self.current_jpeg = None
            self.jpeg_frame_id = 0

        self.fire_count = 0
        self.smoke_count = 0
        self._interval_peak_fire = 0
        self._interval_peak_smoke = 0
        self.last_alert_time = 0
        self.last_alert_type = ''
        self._alert_peak_fire = 0
        self._alert_peak_smoke = 0
        self._fire_streak = 0
        self._smoke_streak = 0
        self._fire_start_t = 0.0
        self._smoke_start_t = 0.0

    def update_temporal_streak(self, fire_count: int, smoke_count: int):
        """
        Giải thuật Asymmetric Leaky Temporal Accumulator (Chuẩn Bosch AVIOTEC & Hikvision):
        - Lửa & Khói: Cần duy trì >= 3 frames liên tiếp VÀ >= 0.25s (triệt tiêu chớp sáng, đèn flash, bụi thoáng qua).
        - Cơ chế Leaky Decay: Suy giảm dần thay vì reset tức thì để chống detector jitter / drop frame tạm thời.
        Trả về: (is_fire_confirmed: bool, is_smoke_confirmed: bool)
        """
        now = time.time()

        # 1. Xác thực Lửa (Fire Persistence)
        if fire_count > 0:
            if self._fire_streak == 0:
                self._fire_start_t = now
            self._fire_streak = min(20, self._fire_streak + 1)
        else:
            self._fire_streak = max(0, self._fire_streak - 1)
            if self._fire_streak == 0:
                self._fire_start_t = 0.0

        # 2. Xác thực Khói (Smoke Persistence)
        if smoke_count > 0:
            if self._smoke_streak == 0:
                self._smoke_start_t = now
            self._smoke_streak = min(30, self._smoke_streak + 1)
        else:
            self._smoke_streak = max(0, self._smoke_streak - 1)
            if self._smoke_streak == 0:
                self._smoke_start_t = 0.0

        # CHỈ XÁC NHẬN KHI KHUNG HÌNH HIỆN TẠI CÓ PHÁT HIỆN THỰC SỰ (> 0)
        # Cả Lửa và Khói đều lọc tối thiểu 3 frames & >= 0.25s
        is_fire_confirmed = (fire_count > 0) and (self._fire_streak >= 3) and (self._fire_start_t > 0 and (now - self._fire_start_t >= 0.25))
        is_smoke_confirmed = (smoke_count > 0) and (self._smoke_streak >= 3) and (self._smoke_start_t > 0 and (now - self._smoke_start_t >= 0.25))

        return is_fire_confirmed, is_smoke_confirmed

    def set_jpeg(self, jpeg_bytes):
        with self.lock:
            self.current_jpeg = jpeg_bytes
            self.jpeg_frame_id += 1

        with self._stream_sub_lock:
            if self._stream_subscribers:
                for q, loop in list(self._stream_subscribers):
                    try:
                        if q.full():
                            try:
                                q.get_nowait()
                            except Exception:
                                pass
                        loop.call_soon_threadsafe(q.put_nowait, jpeg_bytes)
                    except Exception:
                        pass

    def get_jpeg(self):
        with self.lock:
            return self.current_jpeg, self.jpeg_frame_id

    def should_stop(self):
        return self._stop_event.is_set()

    def update_fps(self):
        now = time.perf_counter()
        self._frame_times.append(now)
        # Giữ cửa sổ trượt 1.0 giây để phản ánh đúng FPS tức thời
        cutoff = now - 1.0
        while self._frame_times and self._frame_times[0] < cutoff:
            self._frame_times.popleft()

        count = len(self._frame_times)
        if count >= 3:
            duration = self._frame_times[-1] - self._frame_times[0]
            if duration >= 0.4:
                # Tự đo 100% thực tế từ số lượng frame trong cửa sổ trượt, không can thiệp hay gán cứng trần
                self.fps = round((count - 1) / duration, 1)
        elif count < 2:
            self.fps = 0.0

        if self.fps > self.peak_fps:
            self.peak_fps = self.fps

    def update_inference_time(self, inference_ms):
        self.total_frames += 1
        self.total_inference_time += inference_ms
        self.avg_inference_ms = self.total_inference_time / self.total_frames

    def add_alert(self, alert_type, message, image_path="", fire_count=0, smoke_count=0, source_mode=None, image_data=None):
        self.total_alerts += 1
        
        try:
            db.save_alert(
                loai_canh_bao=alert_type,
                noi_dung=message,
                so_vung_lua=fire_count,
                so_vung_khoi=smoke_count,
                nguon=source_mode if source_mode is not None else (self.mode or ''),
                anh_chup=image_data
            )

            
            # Broadcast WebSocket event với đầy đủ thông tin thời gian thực và nguồn giám sát
            source_label = (self.location_name or '').strip()
            if not source_label:
                source_label = 'Camera' if self.mode == 'webcam' else 'Video'

            event = {
                'type': 'alert',
                'message': message,
                'alert_type': alert_type,
                'fire_count': fire_count,
                'smoke_count': smoke_count,
                'time_str': time.strftime('%H:%M:%S'),
                'priority': 'critical' if alert_type in ('fire', 'fire_and_smoke') else 'warning',
                'source_mode': source_mode if source_mode is not None else (self.mode or ''),
                'location_name': source_label
            }
            try:
                from app.main import ws_manager
                ws_manager.broadcast_sync(event)
            except Exception as wse:
                print(f"[WARN] WebSocket broadcast error: {wse}")
                
        except Exception as e:
            print(f"[WARN] DB save_alert / WebSocket broadcast error: {e}")

    def get_stats(self):

        session_duration = 0
        if self.session_start_time:
            session_duration = round(time.time() - self.session_start_time, 1)

        reported_fire = max(self.fire_count, self._interval_peak_fire)
        reported_smoke = max(self.smoke_count, self._interval_peak_smoke)
        
        if self.active:
            self.total_fire_detections += reported_fire
            self.total_smoke_detections += reported_smoke

        self._interval_peak_fire = 0
        self._interval_peak_smoke = 0

        fps_val = round(self.fps, 1) if self.active else 0.0
        return {
            'fps': fps_val,
            'fire_count': self.fire_count if self.active else 0,
            'smoke_count': self.smoke_count if self.active else 0,
            'total_alerts': self.total_alerts,
            'mode': self.mode,
            'active': self.active,
            'telegram_configured': telegram.is_configured,
            'telegram_connected': telegram.is_connected,
            'telegram_ready': telegram.is_connected and telegram.can_send(),
            'telegram_cooldown_remaining': round(telegram.cooldown_remaining(), 1) if telegram.is_configured else 0.0,
            'using_gpu': detector.using_gpu,
            'provider': f"GPU ({detector.gpu_provider})" if detector.using_gpu else "CPU",
            'total_frames': self.total_frames,
            'avg_inference_ms': round(self.avg_inference_ms, 1),
            'session_duration': session_duration,
            'total_fire_detections': self.total_fire_detections,
            'total_smoke_detections': self.total_smoke_detections,
            'peak_fps': round(self.peak_fps, 1),
            'peak_fire': self.peak_fire,
            'peak_smoke': self.peak_smoke,
            'conf_threshold': detector.conf_fire,
            'conf_smoke': detector.conf_smoke,
            'alert_cooldown': telegram.cooldown
        }


video_mgr = StreamManager()
webcam_mgr = StreamManager()

def webcam_processing():
    """
    Xử lý Webcam thời gian thực (Decoupled High-FPS Real-time AI Pipeline).
    Đạt 100% tốc độ phần cứng camera (30 FPS), giữ nguyên 100% hình ảnh gốc mặc định từ camera,
    tách riêng luồng phân tích GPU CUDA ngầm (non-blocking) để không bao giờ bị tụt FPS.
    """
    # Mở camera với backend MSMF chuẩn Windows để hỗ trợ HD 1280x720 ở 30 FPS thực tế
    cap = cv2.VideoCapture(0, cv2.CAP_MSMF)
    if not cap.isOpened():
        cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)

    if not cap.isOpened():
        print("[ERROR] Khong the mo webcam")
        webcam_mgr.active = False
        return

    # Thiết lập độ phân giải chuẩn HD 1280x720 theo yêu cầu
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

    # Warmup cảm biến camera 10 frames để Media Foundation khóa độ phân giải HD 1280x720 và đạt chuẩn 30 FPS
    for _ in range(10):
        cap.read()

    # 1. Hàng đợi đệm frame từ camera cho luồng stream (tiếp nhận trọn vẹn cụm burst 4 frames của Windows MSMF)
    frame_q = queue.Queue(maxsize=10)
    # 2. Hộp chứa frame mới nhất cho AI Worker phân tích
    raw_latest = {'frame': None, 'lock': threading.Lock()}
    # 3. Hộp chứa kết quả detection từ AI Worker
    ai_box = {'dets': [], 'lock': threading.Lock()}
    # 4. Hàng đợi frame cho JPEG Encoder Worker độc lập (đảm bảo 100% khung hình được nén mà không bị ghi đè)
    jpeg_q = queue.Queue(maxsize=10)
    stop_cam = threading.Event()

    # Metrics phục vụ logging chi tiết chẩn đoán lỗi FPS
    cap_stats = {'frames': 0, 'read_times': []}
    proc_stats = {'frames': 0}
    jpeg_stats = {'frames': 0, 'enc_times': []}

    # LUỒNG 1: Dedicated Hardware Capture Thread
    # Đọc trực tiếp từ cảm biến camera với tốc độ phần cứng tối đa (~30 FPS)
    def capture_worker():
        while not stop_cam.is_set() and not webcam_mgr.should_stop():
            t0 = time.perf_counter()
            ret, f = cap.read()
            t_read = (time.perf_counter() - t0) * 1000
            cap_stats['read_times'].append(t_read)
            if ret and f is not None:
                cap_stats['frames'] += 1
                # Lật ngang (Horizontal Mirror) để hình ảnh tự nhiên như soi gương / Windows Camera Settings
                f = cv2.flip(f, 1)

                with raw_latest['lock']:
                    raw_latest['frame'] = f

                try:
                    frame_q.put_nowait(f)
                except queue.Full:
                    try:
                        frame_q.get_nowait()
                    except Exception:
                        pass
                    frame_q.put_nowait(f)
            else:
                time.sleep(0.001)

    # LUỒNG 2: Asynchronous AI Worker (GPU CUDA)
    # Phân tích ngầm định kỳ trên GPU CUDA, nhả GIL hoàn toàn cho camera đạt FPS tối đa thực tế
    def ai_worker():
        while not stop_cam.is_set() and not webcam_mgr.should_stop():
            curr_f = None
            with raw_latest['lock']:
                if raw_latest['frame'] is not None:
                    curr_f = raw_latest['frame'].copy()

            if curr_f is None:
                time.sleep(0.01)
                continue

            t_start = time.perf_counter()
            detections = detector.detect(curr_f)
            inf_ms = (time.perf_counter() - t_start) * 1000

            fire_count = sum(1 for d in detections if d['class_name'] == 'Fire')
            smoke_count = sum(1 for d in detections if d['class_name'] == 'Smoke')

            webcam_mgr.fire_count = fire_count
            webcam_mgr.smoke_count = smoke_count

            if fire_count > webcam_mgr._interval_peak_fire:
                webcam_mgr._interval_peak_fire = fire_count
            if smoke_count > webcam_mgr._interval_peak_smoke:
                webcam_mgr._interval_peak_smoke = smoke_count
            if fire_count > webcam_mgr._alert_peak_fire:
                webcam_mgr._alert_peak_fire = fire_count
            if smoke_count > webcam_mgr._alert_peak_smoke:
                webcam_mgr._alert_peak_smoke = smoke_count
            if fire_count > webcam_mgr.peak_fire:
                webcam_mgr.peak_fire = fire_count
            if smoke_count > webcam_mgr.peak_smoke:
                webcam_mgr.peak_smoke = smoke_count

            webcam_mgr.update_inference_time(inf_ms)

            # Xác thực chuỗi thời gian chống chớp sáng và lọc sạch bụi/hơi nước
            is_fire_confirmed, is_smoke_confirmed = webcam_mgr.update_temporal_streak(fire_count, smoke_count)

            # Xử lý cảnh báo (Alert DB, WebSocket, Telegram) - Chỉ kích hoạt khi ĐÃ ĐƯỢC XÁC THỰC
            if is_fire_confirmed or is_smoke_confirmed:
                now = time.time()
                # Severity-based cooldown (chuan he thong chuyen nghiep)
                # Level: smoke=1, fire=2, fire_and_smoke=3
                # Chi suppress canh bao co level BANG hoac THAP HON trong CD
                # Canh bao level CAO HON luon duoc phat ngay lap tuc
                if is_fire_confirmed and is_smoke_confirmed:
                    new_alert_type = "fire_and_smoke"
                elif is_fire_confirmed:
                    new_alert_type = "fire"
                else:
                    new_alert_type = "smoke"

                SEVERITY = {"smoke": 1, "fire": 2, "fire_and_smoke": 3}
                new_sev  = SEVERITY[new_alert_type]
                last_sev = SEVERITY.get(webcam_mgr.last_alert_type, 0)
                elapsed  = now - webcam_mgr.last_alert_time

                if elapsed >= config.alert_cooldown or webcam_mgr.last_alert_time == 0:
                    can_alert = True   # CD het, luon cho qua
                elif new_sev > last_sev:
                    can_alert = True   # Severity cao hon -> bypass CD
                else:
                    can_alert = False  # Cung cap do hoac thap hon -> cho CD

                if can_alert:
                    webcam_mgr.last_alert_time = now
                    webcam_mgr.last_alert_type = new_alert_type

                    annotated_alert = detector.draw_detections(curr_f, detections)
                    _, buffer = cv2.imencode('.jpg', annotated_alert, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    image_bytes = buffer.tobytes()
                    img_name = f"alert_img_{time.strftime('%Y%m%d_%H%M%S')}.jpg"

                    if is_fire_confirmed and is_smoke_confirmed:
                        alert_type = 'fire_and_smoke'
                        msg = f"Phát hiện {fire_count or 1} vùng lửa, {smoke_count or 1} vùng khói"
                    elif is_fire_confirmed:
                        alert_type = 'fire'
                        msg = f"Phát hiện {fire_count or 1} vùng lửa"
                    elif is_smoke_confirmed:
                        alert_type = 'smoke'
                        msg = f"Phát hiện {smoke_count or 1} vùng khói"
                    else:
                        continue

                    cam_name = (webcam_mgr.location_name or '').strip()
                    if not cam_name:
                        cam_name = 'Camera'

                    source_info = f"webcam:{cam_name}"

                    # Đẩy tin nhắn Telegram vào queue nền trước khi ghi SQLite để gửi tức thì, khớp cooldown
                    if telegram.is_configured:
                        display_loc = cam_name if cam_name else 'Camera'
                        telegram.send_fire_alert(annotated_alert, fire_count, smoke_count, location_name=display_loc, alert_time=now)

                    # Reset interval peak sau alert de dem lai cho lan sau
                    webcam_mgr._interval_peak_fire = 0
                    webcam_mgr._interval_peak_smoke = 0
                    webcam_mgr._alert_peak_fire = 0
                    webcam_mgr._alert_peak_smoke = 0
                    webcam_mgr.add_alert(alert_type, msg, img_name,
                                        fire_count=(fire_count or 1) if is_fire_confirmed else 0,
                                        smoke_count=(smoke_count or 1) if is_smoke_confirmed else 0,
                                        source_mode=source_info, image_data=image_bytes)

            with ai_box['lock']:
                ai_box['dets'] = detections

            # Nhịp quét AI tối ưu: 10 lần/giây (nghỉ 0.09s giữa các lần quét)
            # Độ trễ phát hiện cực nhạy (< 0.1s), đồng thời giải phóng hoàn toàn GPU CUDA & Python GIL
            # Giúp luồng hiển thị webcam đạt 100% tốc độ phần cứng 30 FPS mượt mà
            time.sleep(0.09)

    # LUỒNG 3: Dedicated JPEG Encoder Worker (Zero impact to display FPS)
    def jpeg_worker():
        while not stop_cam.is_set() and not webcam_mgr.should_stop():
            try:
                curr_f = jpeg_q.get(timeout=0.05)
            except queue.Empty:
                continue

            if curr_f is None:
                continue

            try:
                t0 = time.perf_counter()
                _, jpeg_buf = cv2.imencode('.jpg', curr_f)
                jpeg_stats['enc_times'].append((time.perf_counter() - t0) * 1000)
                jpeg_stats['frames'] += 1
                webcam_mgr.set_jpeg(jpeg_buf.tobytes())
            except Exception:
                pass

    # LUỒNG 4: Dedicated Diagnostics & Performance Logger (chỉ in console, không ghi file)
    def perf_logger():
        t_prev = time.perf_counter()
        while not stop_cam.is_set() and not webcam_mgr.should_stop():
            time.sleep(2.0)
            now = time.perf_counter()
            dt = now - t_prev
            t_prev = now
            if dt <= 0:
                continue

            hw_fps = cap_stats['frames'] / dt
            p_fps = proc_stats['frames'] / dt
            j_fps = jpeg_stats['frames'] / dt
            cap_stats['frames'] = 0
            proc_stats['frames'] = 0
            jpeg_stats['frames'] = 0

            r_arr = cap_stats['read_times']
            avg_r = sum(r_arr) / max(1, len(r_arr)) if r_arr else 0.0
            cap_stats['read_times'] = []

            e_arr = jpeg_stats['enc_times']
            avg_e = sum(e_arr) / max(1, len(e_arr)) if e_arr else 0.0
            jpeg_stats['enc_times'] = []

            log_msg = (
                f"[CAM_PERF] HW_Cap: {hw_fps:.1f} FPS (read: {avg_r:.1f}ms) | "
                f"Loop: {p_fps:.1f} FPS | "
                f"JPEG: {j_fps:.1f} FPS (enc: {avg_e:.1f}ms) | "
                f"Display_FPS: {webcam_mgr.fps:.1f} | "
                f"Q: {frame_q.qsize()}/10"
            )
            print(log_msg)

    t_cap = threading.Thread(target=capture_worker, daemon=True)
    t_ai = threading.Thread(target=ai_worker, daemon=True)
    t_jpeg = threading.Thread(target=jpeg_worker, daemon=True)
    t_log = threading.Thread(target=perf_logger, daemon=True)
    t_cap.start()
    t_ai.start()
    t_jpeg.start()
    t_log.start()

    backend_name = cap.getBackendName()
    print(f"[INFO] Webcam da mo ({backend_name} Decoupled Pipeline), dat FPS toi da thuc te...")

    # LUỒNG CHÍNH: Stream & Display Loop
    # Lấy từng frame tuần tự từ hàng đợi, vẽ bounding box và phát mượt mà đạt đúng 100% FPS camera
    while not webcam_mgr.should_stop():
        try:
            frame = frame_q.get(timeout=0.05)
        except queue.Empty:
            continue

        proc_stats['frames'] += 1

        with ai_box['lock']:
            current_dets = ai_box['dets']

        annotated = detector.draw_detections(frame, current_dets)
        webcam_mgr.update_fps()

        try:
            jpeg_q.put_nowait(annotated)
        except queue.Full:
            try:
                jpeg_q.get_nowait()
            except Exception:
                pass
            jpeg_q.put_nowait(annotated)

    stop_cam.set()
    t_cap.join(timeout=0.5)
    t_ai.join(timeout=0.5)
    t_jpeg.join(timeout=0.5)
    t_log.join(timeout=0.5)
    cap.release()
    webcam_mgr.fps = 0.0
    print("[INFO] Webcam da dung")


def video_processing(video_path):
    """
    Xử lý Video file (Decoupled High-FPS AI Pipeline).
    Tối ưu hóa đa luồng độc lập giữa giải mã phần cứng (Reader) và phân tích AI trên GPU (AI Worker),
    đảm bảo phát đúng 100% tốc độ thực tế (chuẩn 60 FPS cho video 60 FPS), FPS đo đạc thực tế mượt mà,
    không gán cứng FPS và phát hiện lửa/khói chuẩn xác.
    """
    # Sử dụng backend FFMPEG đa luồng giải mã độc lập, hoàn toàn không xung đột tài nguyên DirectX/GPU với CUDA ONNX
    norm_path = os.path.normpath(os.path.abspath(video_path))
    cap = cv2.VideoCapture(norm_path, cv2.CAP_FFMPEG)
    if not cap.isOpened():
        cap = cv2.VideoCapture(norm_path)

    if not cap.isOpened():
        print(f"[ERROR] Khong the mo video: {video_path}")
        video_mgr.active = False
        return

    # Lấy FPS gốc của video
    native_fps = cap.get(cv2.CAP_PROP_FPS)
    if not native_fps or np.isnan(native_fps) or native_fps <= 0 or native_fps > 120:
        native_fps = 30.0
    else:
        native_fps = float(native_fps)

    target_frame_time = 1.0 / native_fps
    backend_used = cap.getBackendName()
    print(f"[INFO] Xu ly video: {video_path} (FPS goc: {round(native_fps, 1)} | Backend: {backend_used})")

    # Queue đệm frame giữa Reader và Playback (180 frames ~ 3 giây đệm, hoàn toàn loại bỏ khựng hình)
    frame_q = queue.Queue(maxsize=180)
    stop_internal = threading.Event()

    # Dữ liệu đồng bộ giữa Playback và AI Worker
    ai_in = {'frame': None, 'new': False, 'lock': threading.Lock()}
    ai_out = {
        'detections': [],
        'fire_count': 0,
        'smoke_count': 0,
        'lock': threading.Lock()
    }
    # Dữ liệu đồng bộ cho JPEG Encoder Worker độc lập (zero impact to playback FPS)
    jpeg_in = {'frame': None, 'new': False, 'lock': threading.Lock()}

    read_times = []
    def reader_worker():
        while not stop_internal.is_set() and not video_mgr.should_stop():
            t0 = time.perf_counter()
            ret, frame = cap.read()
            t_read = (time.perf_counter() - t0) * 1000
            read_times.append(t_read)
            if not ret or video_mgr.should_stop():
                while not stop_internal.is_set():
                    try:
                        frame_q.put(None, timeout=0.02)
                        break
                    except queue.Full:
                        pass
                break

            # Nếu video có độ phân giải lớn hơn Full HD (như 2K, 4K), tối ưu kích thước về 1080p
            # Giảm 4x RAM, loại bỏ garbage collection lag, tăng tốc nén preview và giữ vững 60 FPS
            h, w = frame.shape[:2]
            if w > 1920:
                frame = cv2.resize(frame, (1920, int(h * 1920 / w)), interpolation=cv2.INTER_LINEAR)

            while not stop_internal.is_set() and not video_mgr.should_stop():
                try:
                    frame_q.put(frame, timeout=0.01)
                    break
                except queue.Full:
                    pass

    def ai_worker():
        while not stop_internal.is_set() and not video_mgr.should_stop():
            curr_f = None
            with ai_in['lock']:
                if ai_in['new']:
                    curr_f = ai_in['frame']
                    ai_in['new'] = False

            if curr_f is None:
                time.sleep(0.002)
                continue

            t_start = time.perf_counter()
            detections = detector.detect(curr_f)
            inf_ms = (time.perf_counter() - t_start) * 1000

            fire_count = sum(1 for d in detections if d['class_name'] == 'Fire')
            smoke_count = sum(1 for d in detections if d['class_name'] == 'Smoke')

            video_mgr.fire_count = fire_count
            video_mgr.smoke_count = smoke_count

            if fire_count > video_mgr._interval_peak_fire:
                video_mgr._interval_peak_fire = fire_count
            if smoke_count > video_mgr._interval_peak_smoke:
                video_mgr._interval_peak_smoke = smoke_count
            if fire_count > video_mgr._alert_peak_fire:
                video_mgr._alert_peak_fire = fire_count
            if smoke_count > video_mgr._alert_peak_smoke:
                video_mgr._alert_peak_smoke = smoke_count
            if fire_count > video_mgr.peak_fire:
                video_mgr.peak_fire = fire_count
            if smoke_count > video_mgr.peak_smoke:
                video_mgr.peak_smoke = smoke_count

            video_mgr.update_inference_time(inf_ms)

            # Xác thực chuỗi thời gian chống chớp sáng và lọc sạch bụi/hơi nước
            is_fire_confirmed, is_smoke_confirmed = video_mgr.update_temporal_streak(fire_count, smoke_count)

            with ai_out['lock']:
                ai_out['detections'] = detections
                ai_out['fire_count'] = fire_count
                ai_out['smoke_count'] = smoke_count

            try:
                # Xử lý cảnh báo (Alert DB, WebSocket, Telegram) - Chỉ kích hoạt khi ĐÃ ĐƯỢC XÁC THỰC
                if is_fire_confirmed or is_smoke_confirmed:
                    now = time.time()
                    # Severity-based cooldown (chuan he thong chuyen nghiep)
                    # Level: smoke=1, fire=2, fire_and_smoke=3
                    # Chi suppress canh bao co level BANG hoac THAP HON trong CD
                    # Canh bao level CAO HON luon duoc phat ngay lap tuc
                    if is_fire_confirmed and is_smoke_confirmed:
                        new_alert_type = "fire_and_smoke"
                    elif is_fire_confirmed:
                        new_alert_type = "fire"
                    else:
                        new_alert_type = "smoke"

                    SEVERITY = {"smoke": 1, "fire": 2, "fire_and_smoke": 3}
                    new_sev  = SEVERITY[new_alert_type]
                    last_sev = SEVERITY.get(video_mgr.last_alert_type, 0)
                    elapsed  = now - video_mgr.last_alert_time

                    if elapsed >= config.alert_cooldown or video_mgr.last_alert_time == 0:
                        can_alert = True   # CD het, luon cho qua
                    elif new_sev > last_sev:
                        can_alert = True   # Severity cao hon -> bypass CD
                    else:
                        can_alert = False  # Cung cap do hoac thap hon -> cho CD

                    if can_alert:
                        video_mgr.last_alert_time = now
                        video_mgr.last_alert_type = new_alert_type

                        annotated_alert = detector.draw_detections(curr_f, detections)
                        _, buffer = cv2.imencode('.jpg', annotated_alert, [cv2.IMWRITE_JPEG_QUALITY, 85])
                        image_bytes = buffer.tobytes()
                        img_name = f"alert_img_{time.strftime('%Y%m%d_%H%M%S')}.jpg"

                        if is_fire_confirmed and is_smoke_confirmed:
                            alert_type = 'fire_and_smoke'
                            msg = f"Phát hiện {fire_count or 1} vùng lửa, {smoke_count or 1} vùng khói"
                        elif is_fire_confirmed:
                            alert_type = 'fire'
                            msg = f"Phát hiện {fire_count or 1} vùng lửa"
                        elif is_smoke_confirmed:
                            alert_type = 'smoke'
                            msg = f"Phát hiện {smoke_count or 1} vùng khói"
                        else:
                            continue

                        cam_name = (video_mgr.location_name or '').strip()
                        if not cam_name:
                            cam_name = 'Video'
                        source_info = f"video:{cam_name}"

                        # Đẩy tin nhắn Telegram vào queue nền trước khi ghi SQLite để gửi tức thì, khớp cooldown
                        if telegram.is_configured:
                            display_loc = cam_name if cam_name else 'Video'
                            telegram.send_fire_alert(annotated_alert, fire_count, smoke_count, location_name=display_loc, alert_time=now)

                        # Reset interval peak va alert peak sau alert de dem lai cho lan sau
                        video_mgr._interval_peak_fire = 0
                        video_mgr._interval_peak_smoke = 0
                        video_mgr._alert_peak_fire = 0
                        video_mgr._alert_peak_smoke = 0
                        video_mgr.add_alert(alert_type, msg, img_name,
                                            fire_count=(fire_count or 1) if is_fire_confirmed else 0,
                                            smoke_count=(smoke_count or 1) if is_smoke_confirmed else 0,
                                            source_mode=source_info, image_data=image_bytes)

            except Exception as _alert_err:
                print(f"[ERROR] video ai_worker: {_alert_err}", flush=True)
                import traceback; traceback.print_exc()

    def jpeg_worker():
        while not stop_internal.is_set() and not video_mgr.should_stop():
            curr_f = None
            with jpeg_in['lock']:
                if jpeg_in['new']:
                    curr_f = jpeg_in['frame']
                    jpeg_in['new'] = False

            if curr_f is None:
                time.sleep(0.002)
                continue

            try:
                # Dùng chất lượng JPEG mặc định của OpenCV (95)
                _, jpeg_buf = cv2.imencode('.jpg', curr_f)
                video_mgr.set_jpeg(jpeg_buf.tobytes())
            except Exception:
                pass

    t_reader = threading.Thread(target=reader_worker, daemon=True)
    t_ai = threading.Thread(target=ai_worker, daemon=True)
    t_jpeg = threading.Thread(target=jpeg_worker, daemon=True)
    t_reader.start()
    t_ai.start()
    t_jpeg.start()

    # Pre-buffer: nạp sẵn 40 frames vào RAM (chờ tối đa 1.0s) để hàng đợi đệm luôn đủ đầy, không bao giờ bị trễ ở đầu video
    prebuffer_target = min(40, int(native_fps * 0.75))
    wait_prebuffer = time.perf_counter()
    while frame_q.qsize() < prebuffer_target and not video_mgr.should_stop():
        if not t_reader.is_alive() or (time.perf_counter() - wait_prebuffer > 1.0):
            break
        time.sleep(0.005)

    start_time = time.perf_counter()
    frame_idx = 0
    q_wait_times = []

    try:
        while not video_mgr.should_stop():
            try:
                t_q0 = time.perf_counter()
                frame = frame_q.get(timeout=0.2)
                q_wait_times.append((time.perf_counter() - t_q0) * 1000)
            except queue.Empty:
                if not t_reader.is_alive():
                    break
                continue

            if frame is None or video_mgr.should_stop():
                print("[INFO] Video da phat xong hoac duoc yeu cau dung")
                break

            frame_idx += 1

            # Đẩy frame mới nhất sang cho AI Worker (non-blocking)
            with ai_in['lock']:
                ai_in['frame'] = frame
                ai_in['new'] = True

            # Lấy kết quả AI mới nhất từ AI Worker
            with ai_out['lock']:
                current_dets = ai_out['detections']
                current_fire = ai_out['fire_count']
                current_smoke = ai_out['smoke_count']

            video_mgr.fire_count = current_fire
            video_mgr.smoke_count = current_smoke

            # Vẽ bounding boxes sắc nét (nhanh chóng, không tốn RAM nếu không có detection)
            annotated = detector.draw_detections(frame, current_dets)
            if video_mgr.should_stop():
                break

            video_mgr.update_fps()

            # Đẩy sang luồng JPEG Worker độc lập (non-blocking, hoàn toàn không ảnh hưởng nhịp độ playback)
            with jpeg_in['lock']:
                jpeg_in['frame'] = annotated
                jpeg_in['new'] = True

            # Drift-Free Inter-Frame Pacing: bám sát tuyệt đối nhịp độ gốc của video, không nuốt frame dồn dập
            target_time = start_time + frame_idx * target_frame_time
            now = time.perf_counter()
            rem = target_time - now
            if rem > 0.0015:
                time.sleep(rem - 0.0008)
                while time.perf_counter() < target_time:
                    if video_mgr.should_stop():
                        break
            elif rem < -0.015:
                # Nếu trễ hơn 15ms, resync ngay mốc hiện tại để KHÔNG BAO GIỜ vét cạn hàng đợi đệm trong RAM
                start_time = now - frame_idx * target_frame_time

            if frame_idx % 60 == 0:
                avg_r = sum(read_times[-60:]) / max(1, len(read_times[-60:]))
                avg_q = sum(q_wait_times[-60:]) / max(1, len(q_wait_times[-60:]))
                print(f"[PERF] Frames: {frame_idx} | FPS: {video_mgr.fps} | Q: {frame_q.qsize()} | cap.read: {avg_r:.1f}ms | q_wait: {avg_q:.1f}ms | AI: {video_mgr.avg_inference_ms:.1f}ms")
    finally:
        stop_internal.set()
        t_reader.join(timeout=0.5)
        t_ai.join(timeout=0.5)
        t_jpeg.join(timeout=0.5)
        cap.release()
        video_mgr.active = False
        video_mgr.mode = None
        video_mgr.fps = 0.0
        print(f"[INFO] Video processing hoan tat va da giai phong: {video_path}")


is_shutting_down = False

def shutdown_all_streams():
    """Dừng ngay lập tức toàn bộ stream và giải phóng tài nguyên khi server shutdown."""
    global is_shutting_down
    is_shutting_down = True
    video_mgr.stop()
    webcam_mgr.stop()

async def generate_mjpeg(mgr):
    """
    Async streaming MJPEG generator tốc độ cao (Event-Driven Subscriber Queue).
    Đảm bảo mỗi client nhận trọn vẹn 100% các khung hình (đạt 28-30 FPS thực tế),
    loại bỏ hoàn toàn polling loop asyncio.sleep bị nghẽn timer trên Windows.
    Thoát ngay lập tức khi client disconnect, phiên thay đổi hoặc server shutdown.
    """
    loop = asyncio.get_running_loop()
    client_q = asyncio.Queue(maxsize=15)
    mgr.subscribe_stream(client_q, loop)

    try:
        # Gửi ngay frame hiện tại (nếu có) để client hiển thị tức thì, không bị đen hình chờ đợi
        cur_jpeg, _ = mgr.get_jpeg()
        if cur_jpeg is not None:
            yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + cur_jpeg + b'\r\n')

        while mgr.active and not is_shutting_down:
            try:
                # Nhận frame JPEG tiếp theo từ hàng đợi sự kiện (Zero-Lag, non-polling)
                jpeg_bytes = await asyncio.wait_for(client_q.get(), timeout=0.5)
                yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + jpeg_bytes + b'\r\n')
            except asyncio.TimeoutError:
                if not mgr.active or is_shutting_down:
                    break
                continue
    except (GeneratorExit, asyncio.CancelledError):
        pass
    except Exception as e:
        print(f"[ERROR] Stream client exception: {e}")
    finally:
        mgr.unsubscribe_stream(client_q, loop)


