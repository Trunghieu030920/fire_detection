-- ============================================================
-- FireWatch AI — Script tạo CSDL
-- File: src/backend/data/schema.sql
-- Chạy: sqlite3 firewatch.db < schema.sql
-- ============================================================

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- ── Bảng cảnh báo ────────────────────────────────────────────
-- Mỗi hàng là một sự kiện phát hiện lửa hoặc khói.
-- Ảnh gắn kèm lưu trực tiếp dưới dạng BLOB trong anh_chup.
CREATE TABLE IF NOT EXISTS canh_bao (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    thoi_gian       TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime')),
    loai_canh_bao   TEXT NOT NULL,                   -- 'fire' | 'smoke' | 'fire_and_smoke'
    muc_do          TEXT NOT NULL DEFAULT 'warning', -- 'warning' | 'critical' | 'emergency'
    noi_dung        TEXT NOT NULL,
    so_vung_lua     INTEGER DEFAULT 0,
    so_vung_khoi    INTEGER DEFAULT 0,
    nguon           TEXT DEFAULT '',                 -- 'webcam' | 'video'
    anh_chup        BLOB
);

-- ── Bảng cài đặt ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS cai_dat (
    ten_cau_hinh    TEXT PRIMARY KEY,
    gia_tri         TEXT,
    cap_nhat        TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime'))
);

-- ── Chỉ mục ──────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_canh_bao_thoi_gian ON canh_bao(thoi_gian DESC);

-- ── Dữ liệu mặc định cho cai_dat ─────────────────────────────
INSERT OR IGNORE INTO cai_dat(ten_cau_hinh, gia_tri) VALUES
    ('conf_fire',        '0.4'),
    ('conf_smoke',       '0.4'),
    ('iou_threshold',    '0.45'),
    ('alert_cooldown',   '30'),
    ('telegram_token',   ''),
    ('telegram_chat_id', '');
