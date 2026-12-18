# FireWatch AI — Phát Hiện Khói Lửa Thời Gian Thực

<p align="center">
  <img src="Poster.png" alt="FireWatch AI Poster" width="760" />
</p>

<p align="center">
  <strong>Đồ án tốt nghiệp ngành CNTT — Trường Đại học Bình Dương (BDU)</strong><br>
  Sinh viên: <strong>Nghiêm Trung Hiếu</strong> (<code>22050017</code>) &nbsp;·&nbsp; GVHD: <strong>ThS. Huỳnh Quang Đức</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10-3776AB?logo=python&logoColor=white" alt="Python 3.10" />
  <img src="https://img.shields.io/badge/YOLO11n-Ultralytics-FF6F00" alt="YOLO11n" />
  <img src="https://img.shields.io/badge/ONNX_Runtime-1.17.1-005CED" alt="ONNX Runtime" />
  <img src="https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/OpenCV-4.9-5C3EE8?logo=opencv&logoColor=white" alt="OpenCV" />
  <img src="https://img.shields.io/badge/SQLite-WAL-003B57?logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Telegram-Bot_API-26A5E4?logo=telegram&logoColor=white" alt="Telegram Bot API" />
</p>

---

Đồ án xây dựng hệ thống web nhận diện khói (`smoke`) và lửa (`fire`) từ webcam hoặc video. Mô hình **YOLO11n** được xuất sang định dạng ONNX để chạy ở tốc độ **25–30 FPS** trên GPU cá nhân, đi kèm bộ lọc chuỗi khung hình liên tiếp nhằm tránh báo nhầm khi có tia sáng lóe qua. Khi phát hiện sự cố, hệ thống đẩy thông báo lên giao diện web, lưu ảnh hiện trường vào SQLite và gửi cảnh báo qua Telegram.

## Những gì hệ thống làm được

- **Giám sát qua Webcam & Video:** Nhận diện trực tiếp từ webcam hoặc video tải lên (`MP4`, `AVI`, `MOV`, `MKV` ≤ 200 MB), vẽ khung bao và độ tin cậy trực tiếp trên luồng MJPEG.
- **Lọc nhiễu & chia cấp độ cảnh báo:** Chỉ ghi nhận sự cố khi phát hiện liên tục từ **3 khung hình** và duy trì ít nhất **0,25 giây**. Chia 3 mức (`Cảnh giác` chỉ có khói, `Nguy hiểm` có lửa, `Khẩn cấp` có cả hai) kèm thời gian giãn cách gửi tin (tự động gửi ngay nếu mức độ tăng lên).
- **Thông báo tức thời & lưu lịch sử:** Đẩy sự kiện lên web qua WebSocket (`/ws/alerts`), lưu ảnh chụp hiện trường vào SQLite (`firewatch.db`) và gửi ảnh kèm thông tin nguồn phát về Telegram.
- **Theo dõi thống kê & chỉnh ngưỡng trực tiếp:** Trang Dashboard thống kê số cảnh báo theo tháng/khung giờ; trang Cài Đặt cho phép thay đổi ngưỡng tin cậy Lửa/Khói, IoU và thời gian chờ mà không cần khởi động lại server.

---

## Kết quả huấn luyện & thực nghiệm

Mô hình được huấn luyện trong 50 epoch trên GPU Tesla T4 với bộ dữ liệu [`smoke-fire-detection-yolo`](https://www.kaggle.com/datasets/sayedgamal99/smoke-fire-detection-yolo) (**21.527 ảnh**, trong đó có **9.838 ảnh nền** không chứa khói lửa để giảm báo nhầm).

| Mô hình | Tham số | GFLOPs | File `.onnx` | Precision (All) | Precision (Lửa) | Recall (All) | mAP50 (All) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| YOLOv8n | 3,13M | 8,6 | 12,2 MB | 76,8% | 71,6% | **70,6%** | 77,2% |
| **YOLO11n (Chọn)** | **2,60M** | **6,4** | **10,2 MB** | **79,4%** | **76,1%** | 70,3% | **77,6%** |

- **Trên ma trận nhầm lẫn:** Mô hình nhận đúng **96%** vùng khói và **95%** vùng lửa, tỷ lệ nhầm qua lại giữa hai lớp là **1%**.
- **Khi chạy thực tế:** Tốc độ ổn định ở mức **25–30 FPS** trên GPU RTX 3050 cho cả video và webcam HD `1280×720`.

<table>
  <tr>
    <td align="center" width="58%">
      <img src="runs/detect/fire_yolo11n/results.png" alt="Kết quả huấn luyện YOLO11n" /><br>
      <sub>Diễn biến huấn luyện 50 vòng của YOLO11n</sub>
    </td>
    <td align="center" width="42%">
      <img src="runs/detect/fire_yolo11n/confusion_matrix_normalized.png" alt="Ma trận nhầm lẫn YOLO11n" /><br>
      <sub>Ma trận nhầm lẫn chuẩn hóa trên tập kiểm định</sub>
    </td>
  </tr>
</table>

---

## Cài đặt và chạy chương trình

**Yêu cầu:** Windows 10/11 (64-bit), Python `3.10.x`, RAM từ 8 GB (có GPU NVIDIA hỗ trợ CUDA sẽ chạy nhanh hơn; nếu không có GPU hệ thống sẽ tự chuyển về CPU).

### 1. Cài đặt thư viện

Kiểm tra file trọng số đã có tại `src/backend/models/best.onnx`, sau đó mở PowerShell/CMD và chạy:

```powershell
cd src\backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

> Nếu máy không có GPU NVIDIA và muốn cài nhẹ hơn, đổi `onnxruntime-gpu==1.17.1` trong `src/backend/requirements.txt` thành `onnxruntime` (CPU) hoặc `onnxruntime-directml` (GPU trên Windows) trước khi chạy `pip install`.

### 2. Chạy ứng dụng

```powershell
python main.py
```

Mở trình duyệt tại **`http://127.0.0.1:8000`**. Khi không dùng nữa, nhấn `Ctrl + C` ở cửa sổ dòng lệnh để dừng.

### 3. Kết nối Telegram (nếu muốn nhận cảnh báo từ xa)

1. Nhắn `@BotFather` trên Telegram với lệnh `/newbot` để tạo bot và lấy **Bot Token**, sau đó bấm `/start` trong khung chat với bot vừa tạo.
2. Nhắn `/start` cho `@userinfobot` để lấy **Chat ID**.
3. Vào trang **Cài Đặt** trên giao diện web, nhập **Bot Token** và **Chat ID**, bấm **Lưu Cấu Hình Telegram** rồi bấm **Test Kết Nối Telegram** (hoặc điền sẵn trong `src/backend/.env`).

---

## Cấu trúc mã nguồn

```text
fire_detection/
├── dataset/            # data.yaml và link tải bộ dữ liệu gốc
├── notebook/           # Notebook huấn luyện YOLOv8n và YOLO11n trên Colab
├── runs/detect/        # Biểu đồ, trọng số và kết quả kiểm định của 2 mô hình
└── src/
    ├── backend/
    │   ├── app/
    │   │   ├── core/       # detector.py (ONNX), stream_manager.py, telegram_service.py, config.py
    │   │   ├── db/         # Khởi tạo và truy vấn SQLite (firewatch.db)
    │   │   ├── routers/    # API điều khiển luồng, lịch sử, thống kê và cài đặt
    │   │   └── main.py     # Khởi tạo FastAPI, WebSocket (/ws/alerts) và gắn frontend
    │   ├── models/         # Chứa file trọng số best.onnx
    │   ├── main.py         # File chạy server
    │   └── requirements.txt
    └── frontend/           # Giao diện web (HTML, CSS, JS, Chart.js)
```

<details>
<summary><strong>Xem danh sách các API chính của Backend</strong></summary>

| Phương thức | Endpoint | Chức năng |
| :--- | :--- | :--- |
| `WS` | `/ws/alerts` | Đẩy thông báo cảnh báo tức thời lên giao diện |
| `GET` | `/video_feed/video`, `/video_feed/webcam` | Stream MJPEG kèm khung nhận diện |
| `POST` | `/upload_video` | Tải tệp video lên server để xử lý |
| `POST` | `/start_video`, `/stop_video` | Bắt đầu / dừng luồng video |
| `POST` | `/start_webcam`, `/stop_webcam` | Bật / tắt luồng webcam |
| `GET` | `/api/stats` | Lấy FPS, số vùng lửa/khói và trạng thái hiện tại |
| `GET` | `/api/db/dashboard_stats` | Số liệu thống kê theo ngày, giờ, tháng |
| `GET` | `/api/db/alerts` | Lấy danh sách lịch sử cảnh báo (lọc, tìm kiếm, phân trang) |
| `GET` | `/api/alert_image/{filename}` | Trả về ảnh hiện trường của bản ghi cảnh báo |
| `DELETE` | `/api/db/alerts/{alert_id}` | Xóa một bản ghi lịch sử |
| `GET` / `POST` | `/api/db/settings` | Đọc và lưu ngưỡng nhận diện, cấu hình Telegram |
| `POST` | `/api/telegram/test` | Gửi tin nhắn thử tới Bot Telegram |

</details>
