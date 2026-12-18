import os
import time
from pathlib import Path
from dotenv import load_dotenv


# Define base directory
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Load .env
load_dotenv(BASE_DIR / '.env')

# Paths
MODEL_PATH = str(BASE_DIR / 'models' / 'best.onnx')
DATA_DIR   = BASE_DIR / 'data'
UPLOAD_DIR = DATA_DIR / 'uploads'
DB_PATH    = str(DATA_DIR / 'firewatch.db')

# Ensure directories exist
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
(BASE_DIR / 'models').mkdir(parents=True, exist_ok=True)

class Settings:
    TELEGRAM_BOT_TOKEN: str = os.getenv('TELEGRAM_BOT_TOKEN', '')
    TELEGRAM_CHAT_ID: str = os.getenv('TELEGRAM_CHAT_ID', '')

    # Paths (gán từ module-level variables để dùng config.MODEL_PATH, config.UPLOAD_DIR, ...)
    MODEL_PATH     = MODEL_PATH
    DATA_DIR       = DATA_DIR
    UPLOAD_DIR     = UPLOAD_DIR
    DB_PATH        = DB_PATH

    # Detection defaults
    conf_fire: float = 0.4
    conf_smoke: float = 0.4
    iou: float = 0.45
    alert_cooldown: int = 30
    APP_START_TIME: float = time.time()

config = Settings()

