"""Entry point: chạy `python main.py` từ thư mục src/backend/"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import uvicorn

if __name__ == '__main__':
    print("[INFO] Server dang khoi dong...")
    print("[INFO] Truy cap giao dien ung dung tai: http://127.0.0.1:8000")
    try:
        uvicorn.run('app.main:app', host='127.0.0.1', port=8000, reload=False, workers=1, timeout_graceful_shutdown=1)
    except KeyboardInterrupt:
        print("\n[INFO] Da dung server thanh cong.")

