"""
Module quan ly CSDL — SQLite luu tru ben vung cho FireWatch AI.

Cau truc bang:
  • canh_bao  — Luu toan bo canh bao phat hien lua/khoi, kem anh BLOB.
  • cai_dat   — Cau hinh he thong dang key-value (nguong phat hien, telegram...).
"""

import sqlite3
import time
import datetime
import threading
from app.core.config import DB_PATH

_local = threading.local()


def get_conn() -> sqlite3.Connection:
    """Tra ve SQLite connection cho thread hien tai, tao moi neu chua co."""
    if not hasattr(_local, 'conn') or _local.conn is None:
        conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA cache_size=-4000")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA mmap_size=67108864")
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn
    return _local.conn


def _vacuum_if_needed(conn: sqlite3.Connection, min_free_bytes: int = 524288):
    """Thu hoi dung luong file CSDL (VACUUM + truncate WAL) khi trang trong vuot nguong."""
    try:
        free_pages = conn.execute("PRAGMA freelist_count").fetchone()[0]
        if free_pages <= 0:
            return
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        if free_pages * page_size >= min_free_bytes:
            conn.execute("VACUUM")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception:
        pass


def _rebuild_canh_bao(cur, select_expr: str):
    """
    Tao lai bang canh_bao voi schema chuan.
    select_expr: menh de SELECT day du tu bang cu.
    """
    cur.executescript(f"""
        CREATE TABLE canh_bao_new (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            thoi_gian       TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime')),
            loai_canh_bao   TEXT NOT NULL,
            muc_do          TEXT NOT NULL DEFAULT 'warning',
            noi_dung        TEXT NOT NULL,
            so_vung_lua     INTEGER DEFAULT 0,
            so_vung_khoi    INTEGER DEFAULT 0,
            nguon           TEXT DEFAULT '',
            anh_chup        BLOB
        );
        INSERT INTO canh_bao_new
            (id, thoi_gian, loai_canh_bao, muc_do, noi_dung,
             so_vung_lua, so_vung_khoi, nguon, anh_chup)
        {select_expr};
        DROP TABLE canh_bao;
        ALTER TABLE canh_bao_new RENAME TO canh_bao;
        CREATE INDEX IF NOT EXISTS idx_canh_bao_thoi_gian ON canh_bao(thoi_gian DESC);
    """)


def init_db():
    """
    Khoi tao schema CSDL. Chi goi mot lan khi ung dung khoi dong.
    Tu dong migration neu gap schema phien ban cu.
    """
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # ── Bang cai_dat ──────────────────────────────────────────────────────────
    existing_caidat_cols = [r[1] for r in cur.execute("PRAGMA table_info(cai_dat)").fetchall()]
    if not existing_caidat_cols:
        cur.execute("""
            CREATE TABLE cai_dat (
                ten_cau_hinh    TEXT PRIMARY KEY,
                gia_tri         TEXT,
                cap_nhat        TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime'))
            )
        """)
    elif 'ten_cau_hinh' not in existing_caidat_cols:
        old_key = 'khoa'        if 'khoa'        in existing_caidat_cols else 'setting_key'
        old_val = 'gia_tri'     if 'gia_tri'     in existing_caidat_cols else 'setting_value'
        cur.executescript(f"""
            CREATE TABLE cai_dat_new (
                ten_cau_hinh    TEXT PRIMARY KEY,
                gia_tri         TEXT,
                cap_nhat        TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime'))
            );
            INSERT INTO cai_dat_new(ten_cau_hinh, gia_tri, cap_nhat)
            SELECT {old_key}, {old_val}, cap_nhat FROM cai_dat;
            DROP TABLE cai_dat;
            ALTER TABLE cai_dat_new RENAME TO cai_dat;
        """)
        print("[DB] Migration cai_dat: doi ten cot thanh ten_cau_hinh/gia_tri")
    conn.commit()

    # ── Bang canh_bao ─────────────────────────────────────────────────────────
    existing_cols = [r[1] for r in cur.execute("PRAGMA table_info(canh_bao)").fetchall()]

    if not existing_cols:
        # Chua co bang -> tao moi
        cur.executescript("""
            CREATE TABLE canh_bao (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                thoi_gian       TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime')),
                loai_canh_bao   TEXT NOT NULL,
                muc_do          TEXT NOT NULL DEFAULT 'warning',
                noi_dung        TEXT NOT NULL,
                so_vung_lua     INTEGER DEFAULT 0,
                so_vung_khoi    INTEGER DEFAULT 0,
                nguon           TEXT DEFAULT '',
                anh_chup        BLOB
            );
            CREATE INDEX IF NOT EXISTS idx_canh_bao_thoi_gian ON canh_bao(thoi_gian DESC);
        """)
    elif 'anh_chup' not in existing_cols:
        # Schema cu -> xac dinh ten cot tuong ung va rebuild
        ts_col      = next((c for c in ('thoi_gian','ghi_nhan_luc','created_at') if c in existing_cols),
                           "strftime('%Y-%m-%dT%H:%M:%S','now','localtime')")
        lua_col     = next((c for c in ('so_vung_lua','so_lua','fire_count')   if c in existing_cols), '0')
        khoi_col    = next((c for c in ('so_vung_khoi','so_khoi','smoke_count') if c in existing_cols), '0')
        nguon_col   = next((c for c in ('nguon','nguon_stream','source_mode')  if c in existing_cols), "''")
        anh_col     = next((c for c in ('anh_chup','du_lieu_anh','image_data') if c in existing_cols), 'NULL')

        _rebuild_canh_bao(cur, f"""
            SELECT id,
                   COALESCE({ts_col}, strftime('%Y-%m-%dT%H:%M:%S','now','localtime')),
                   loai_canh_bao, muc_do, noi_dung,
                   {lua_col}, {khoi_col}, {nguon_col}, {anh_col}
            FROM canh_bao
        """)
        print("[DB] Migration canh_bao: cap nhat sang schema moi nhat")
    else:
        cur.execute("CREATE INDEX IF NOT EXISTS idx_canh_bao_thoi_gian ON canh_bao(thoi_gian DESC)")
    conn.commit()

    # ── Migration tu bang cu (alerts, settings) ───────────────────────────────
    tables = [r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()]

    try:
        if 'alerts' in tables:
            cnt = cur.execute("SELECT COUNT(*) FROM canh_bao").fetchone()[0]
            if cnt == 0:
                cur.execute("""
                    INSERT INTO canh_bao
                        (id, thoi_gian, loai_canh_bao, muc_do, noi_dung,
                         so_vung_lua, so_vung_khoi, nguon, anh_chup)
                    SELECT id,
                           COALESCE(created_at, strftime('%Y-%m-%dT%H:%M:%S','now','localtime')),
                           alert_type, priority, message,
                           fire_count, smoke_count, source_mode, image_data
                    FROM alerts
                """)
                print("[DB] Migration: chuyen du lieu tu bang alerts -> canh_bao")
    except Exception as e:
        print(f"[DB] Migration alerts->canh_bao: {e}")

    try:
        if 'settings' in tables:
            cur.execute("""
                INSERT OR IGNORE INTO cai_dat(ten_cau_hinh, gia_tri, cap_nhat)
                SELECT key, value, updated_at FROM settings
            """)
    except Exception as e:
        print(f"[DB] Migration settings->cai_dat: {e}")

    defaults = [
        ('conf_fire',        '0.4'),
        ('conf_smoke',       '0.4'),
        ('iou_threshold',    '0.45'),
        ('alert_cooldown',   '30'),
        ('telegram_token',   ''),
        ('telegram_chat_id', ''),
    ]
    cur.executemany(
        "INSERT OR IGNORE INTO cai_dat(ten_cau_hinh, gia_tri) VALUES (?,?)",
        defaults
    )

    tables_now = [r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()]
    for old_table in ('alerts', 'detection_history', 'settings'):
        if old_table in tables_now:
            cur.execute(f"DROP TABLE IF EXISTS {old_table}")
            print(f"[DB] Da xoa bang cu: {old_table}")

    conn.commit()
    _vacuum_if_needed(conn)
    conn.close()
    print(f"[DB] Da khoi tao CSDL: {DB_PATH}")


# ── Canh bao ──────────────────────────────────────────────────────────────────

def save_alert(loai_canh_bao: str, noi_dung: str, so_vung_lua: int = 0,
               so_vung_khoi: int = 0, nguon: str = '',
               anh_chup: bytes = None) -> int:
    """
    Luu mot canh bao vao CSDL kem anh BLOB.

    Tham so:
        loai_canh_bao — 'fire' | 'smoke' | 'fire_and_smoke'
        noi_dung      — Mo ta chi tiet canh bao
        so_vung_lua   — So vung lua phat hien trong khung hinh
        so_vung_khoi  — So vung khoi phat hien trong khung hinh
        nguon         — 'webcam' | 'video'
        anh_chup      — Du lieu anh JPEG dang bytes

    Tra ve id ban ghi vua them.
    """
    if loai_canh_bao == 'fire_and_smoke':
        muc_do = 'emergency'
    elif loai_canh_bao == 'fire':
        muc_do = 'critical'
    else:
        muc_do = 'warning'
    thoi_gian = time.strftime('%Y-%m-%dT%H:%M:%S')

    conn = get_conn()
    cur = conn.execute(
        """INSERT INTO canh_bao
               (thoi_gian, loai_canh_bao, muc_do, noi_dung,
                so_vung_lua, so_vung_khoi, nguon, anh_chup)
           VALUES (?,?,?,?,?,?,?,?)""",
        (thoi_gian, loai_canh_bao, muc_do, noi_dung,
         so_vung_lua, so_vung_khoi, nguon, anh_chup)
    )
    conn.commit()
    return cur.lastrowid


def get_alert_image_bytes(target: str) -> bytes:
    """Lay du lieu anh (bytes) tu CSDL theo id. Tra ve None neu khong tim thay."""
    conn = get_conn()
    if target and str(target).isdigit():
        row = conn.execute(
            "SELECT anh_chup FROM canh_bao WHERE id = ?", (int(target),)
        ).fetchone()
        return row['anh_chup'] if row else None
    return None


def _build_search_conditions(search: str):
    """
    Xây dựng điều kiện tìm kiếm mở rộng:
    - Mapping từ khóa tiếng Việt sang giá trị DB:
        * "lửa", "lua", "lửa & khói"   -> loai_canh_bao IN ('fire','fire_and_smoke')
        * "khói", "khoi"               -> loai_canh_bao IN ('smoke','fire_and_smoke')
        * "nguy hiểm", "nguy"          -> muc_do = 'critical'
        * "cảnh giác", "cảnh", "canh"  -> muc_do = 'warning'
        * "video"                      -> nguon LIKE 'video%'
        * "camera", "webcam", "cam"    -> nguon LIKE 'webcam%' OR 'camera%'
    - Từ khóa khác: tìm LIKE trong noi_dung, nguon, ngày (dd/mm/YYYY)
    Trả về: (conditions_list, params_list)
    """
    s = search.strip().lower()
    extra_conditions = []
    extra_params = []

    # Loại cảnh báo (tiếng Việt)
    if s in ('lửa', 'lua', 'lửa & khói', 'lua & khoi'):
        extra_conditions.append("loai_canh_bao IN ('fire', 'fire_and_smoke')")
    elif s in ('khói', 'khoi'):
        extra_conditions.append("loai_canh_bao IN ('smoke', 'fire_and_smoke')")
    # Mức độ (tiếng Việt)
    elif s in ('nguy hiểm', 'nguy hiem', 'nguy', 'critical'):
        extra_conditions.append("muc_do = 'critical'")
    elif s in ('cảnh giác', 'canh giac', 'cảnh', 'canh', 'warning'):
        extra_conditions.append("muc_do = 'warning'")
    elif s in ('khẩn cấp', 'khan cap', 'khẩn', 'khan', 'emergency'):
        extra_conditions.append("muc_do = 'emergency'")
    # Nguồn
    elif s == 'video':
        extra_conditions.append("nguon LIKE 'video%'")
    elif s in ('camera', 'webcam', 'cam'):
        extra_conditions.append("(nguon LIKE 'webcam%' OR nguon LIKE 'camera%')")
    else:
        # Tìm LIKE tổng quát trong: nội dung, nguồn, ngày (dd/mm/YYYY) — không tìm theo giờ
        like_val = f'%{search.strip()}%'
        extra_conditions.append(
            "(noi_dung LIKE ? OR nguon LIKE ?"
            " OR strftime('%d/%m/%Y', thoi_gian) LIKE ?)"
        )
        extra_params += [like_val, like_val, like_val]

    return extra_conditions, extra_params


def get_alerts(limit: int = 100, offset: int = 0,
               alert_type: str = None, priority: str = None,
               search: str = None) -> list:
    """
    Lay danh sach canh bao (khong tra anh_chup de toi uu toc do).

    Key tra ve giu nguyen ten cu de frontend khong can sua:
        id, created_at, date_str, time_str, alert_type, priority,
        message, fire_count, smoke_count, image_path, source_mode
    """
    conn = get_conn()
    conditions = []
    params = []

    if alert_type and alert_type != 'all':
        conditions.append("loai_canh_bao = ?")
        params.append(alert_type)
    if priority and priority != 'all':
        conditions.append("muc_do = ?")
        params.append(priority)
    if search:
        s_conds, s_params = _build_search_conditions(search)
        conditions.extend(s_conds)
        params.extend(s_params)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    params += [limit, offset]

    rows = conn.execute(
        f"""SELECT
                id,
                thoi_gian                           AS created_at,
                strftime('%d/%m/%Y', thoi_gian)     AS date_str,
                strftime('%H:%M:%S', thoi_gian)     AS time_str,
                loai_canh_bao                       AS alert_type,
                muc_do                              AS priority,
                noi_dung                            AS message,
                so_vung_lua                         AS fire_count,
                so_vung_khoi                        AS smoke_count,
                CAST(id AS TEXT)                    AS image_path,
                nguon                               AS source_mode
            FROM canh_bao {where}
            ORDER BY id DESC LIMIT ? OFFSET ?""",
        params
    ).fetchall()
    return [dict(r) for r in rows]


def count_alerts(alert_type: str = None, priority: str = None, search: str = None) -> int:
    """Dem tong so canh bao theo dieu kien loc (dung cho phan trang)."""
    conn = get_conn()
    conditions = []
    params = []

    if alert_type and alert_type != 'all':
        conditions.append("loai_canh_bao = ?")
        params.append(alert_type)
    if priority and priority != 'all':
        conditions.append("muc_do = ?")
        params.append(priority)
    if search:
        s_conds, s_params = _build_search_conditions(search)
        conditions.extend(s_conds)
        params.extend(s_params)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    row = conn.execute(f"SELECT COUNT(*) FROM canh_bao {where}", params).fetchone()
    return row[0] if row else 0


def delete_alert(alert_id: int) -> bool:
    """Xoa mot canh bao theo id. Tra ve True neu thanh cong."""
    conn = get_conn()
    cur = conn.execute("DELETE FROM canh_bao WHERE id = ?", (alert_id,))
    conn.commit()
    deleted = cur.rowcount > 0
    if deleted:
        _vacuum_if_needed(conn)
    return deleted


def delete_alerts_batch(ids: list) -> int:
    """Xoa nhieu canh bao theo danh sach id. Tra ve so ban ghi da xoa."""
    if not ids:
        return 0
    placeholders = ','.join('?' * len(ids))
    conn = get_conn()
    cur = conn.execute(f"DELETE FROM canh_bao WHERE id IN ({placeholders})", ids)
    conn.commit()
    if cur.rowcount > 0:
        _vacuum_if_needed(conn)
    return cur.rowcount


def delete_all_alerts() -> int:
    """Xoa toan bo canh bao. Tra ve so ban ghi da xoa."""
    conn = get_conn()
    cur = conn.execute("DELETE FROM canh_bao")
    conn.commit()
    if cur.rowcount > 0:
        _vacuum_if_needed(conn, min_free_bytes=1)
    return cur.rowcount


def get_alerts_by_month(year: int = None) -> list:
    """Lay so luong canh bao theo tung thang trong nam (dung cho bieu do xu huong)."""
    if year is None:
        year = datetime.datetime.now().year
    conn = get_conn()
    rows = conn.execute("""
        SELECT strftime('%m', thoi_gian)                                                   AS month,
               COUNT(*)                                                                    AS total,
               SUM(CASE WHEN loai_canh_bao IN ('fire','fire_and_smoke') THEN 1 ELSE 0 END) AS fire,
               SUM(CASE WHEN loai_canh_bao = 'smoke' THEN 1 ELSE 0 END)                    AS smoke
        FROM canh_bao
        WHERE strftime('%Y', thoi_gian) = ?
        GROUP BY month
        ORDER BY month ASC
    """, (str(year),)).fetchall()
    return [dict(r) for r in rows]


def get_monthly_hour_distribution(year: int = None, month: int = None) -> list:
    """Lay phan bo canh bao theo khung gio trong thang chi dinh (mac dinh: thang nay)."""
    now = datetime.datetime.now()
    y = year or now.year
    m = month or now.month
    cur_start = f"{y}-{m:02d}-01"
    if m == 12:
        nx_y, nx_m = y + 1, 1
    else:
        nx_y, nx_m = y, m + 1
    cur_end = f"{nx_y}-{nx_m:02d}-01"
    conn = get_conn()
    rows = conn.execute("""
        SELECT strftime('%H', thoi_gian)                                                    AS hour,
               COUNT(*)                                                                     AS total,
               SUM(CASE WHEN loai_canh_bao IN ('fire','fire_and_smoke') THEN 1 ELSE 0 END) AS fire,
               SUM(CASE WHEN loai_canh_bao = 'smoke' THEN 1 ELSE 0 END)                    AS smoke
        FROM canh_bao
        WHERE thoi_gian >= ? AND thoi_gian < ?
        GROUP BY hour
        ORDER BY hour ASC
    """, (cur_start, cur_end)).fetchall()
    return [dict(r) for r in rows]


def get_monthly_comparison(year: int = None, month: int = None) -> dict:
    """So sanh thang duoc chon vs thang truoc do cho card Tong Quan Thang."""
    now = datetime.datetime.now()
    sel_year  = year  or now.year
    sel_month = month or now.month

    # Khoang thoi gian thang duoc chon
    cur_start = f"{sel_year}-{sel_month:02d}-01"
    if sel_month == 12:
        nx_y, nx_m = sel_year + 1, 1
    else:
        nx_y, nx_m = sel_year, sel_month + 1
    cur_end = f"{nx_y}-{nx_m:02d}-01"

    # Khoang thoi gian thang truoc do
    if sel_month == 1:
        pv_y, pv_m = sel_year - 1, 12
    else:
        pv_y, pv_m = sel_year, sel_month - 1
    pv_start = f"{pv_y}-{pv_m:02d}-01"
    pv_end   = cur_start

    conn = get_conn()

    def _stats(start, end):
        r = conn.execute("""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN loai_canh_bao IN ('fire','fire_and_smoke') THEN 1 ELSE 0 END) AS fire,
                   SUM(CASE WHEN loai_canh_bao = 'smoke' THEN 1 ELSE 0 END) AS smoke,
                   COUNT(DISTINCT date(thoi_gian)) AS active_days
            FROM canh_bao WHERE thoi_gian >= ? AND thoi_gian < ?
        """, (start, end)).fetchone()
        return dict(r) if r else {'total': 0, 'fire': 0, 'smoke': 0, 'active_days': 0}

    cur  = _stats(cur_start, cur_end)
    prev = _stats(pv_start,  pv_end)

    # Neu la thang hien tai thi tinh days_elapsed theo ngay hom nay, cac thang cu thi lay toan bo
    is_current = (sel_year == now.year and sel_month == now.month)
    days_elapsed = now.day if is_current else (datetime.datetime(nx_y, nx_m, 1) - datetime.datetime(sel_year, sel_month, 1)).days
    avg_per_day  = round(cur['total'] / max(days_elapsed, 1), 1)

    # Muc do chu yeu thang duoc chon
    sev_row = conn.execute("""
        SELECT muc_do, COUNT(*) AS cnt FROM canh_bao
        WHERE thoi_gian >= ? AND thoi_gian < ?
        GROUP BY muc_do ORDER BY cnt DESC LIMIT 1
    """, (cur_start, cur_end)).fetchone()
    dominant = dict(sev_row)['muc_do'] if sev_row else None

    # Gio cao diem thang duoc chon
    peak_row = conn.execute("""
        SELECT strftime('%H', thoi_gian) AS hour, COUNT(*) AS cnt
        FROM canh_bao WHERE thoi_gian >= ? AND thoi_gian < ?
        GROUP BY hour ORDER BY cnt DESC LIMIT 1
    """, (cur_start, cur_end)).fetchone()
    peak_hour = int(dict(peak_row)['hour']) if peak_row else None

    return {
        'current_month': cur,
        'prev_month':    prev,
        'avg_per_day':   avg_per_day,
        'dominant_severity': dominant,
        'peak_hour':     peak_hour,
        'month_name':    f"{sel_month:02d}/{sel_year}",
        'prev_month_name': f"{pv_m:02d}/{pv_y}",
    }


def get_alert_stats_for_period(start: str = None, end: str = None) -> dict:
    """Thong ke canh bao theo khoang thoi gian tuy y (None = khong gioi han)."""
    conn = get_conn()
    where, params = '', []
    if start and end:
        where, params = 'WHERE thoi_gian >= ? AND thoi_gian < ?', [start, end]
    elif start:
        where, params = 'WHERE thoi_gian >= ?', [start]
    row = conn.execute(f"""
        SELECT
            COUNT(*)                                                                     AS total,
            SUM(CASE WHEN loai_canh_bao IN ('fire','fire_and_smoke') THEN 1 ELSE 0 END) AS fire_alerts,
            SUM(CASE WHEN loai_canh_bao = 'smoke' THEN 1 ELSE 0 END)                    AS smoke_alerts,
            MAX(thoi_gian)                                                               AS last_alert_at
        FROM canh_bao {where}
    """, params).fetchone()
    return dict(row) if row else {}


def get_severity_breakdown_for_period(start: str = None, end: str = None) -> dict:
    """Phan loai muc do theo khoang thoi gian tuy y."""
    conn = get_conn()
    where, params = '', []
    if start and end:
        where, params = 'WHERE thoi_gian >= ? AND thoi_gian < ?', [start, end]
    elif start:
        where, params = 'WHERE thoi_gian >= ?', [start]
    rows = conn.execute(f"""
        SELECT muc_do, COUNT(*) AS cnt,
               SUM(CASE WHEN loai_canh_bao IN ('fire','fire_and_smoke') THEN 1 ELSE 0 END) AS fire,
               SUM(CASE WHEN loai_canh_bao = 'smoke' THEN 1 ELSE 0 END) AS smoke
        FROM canh_bao {where} GROUP BY muc_do
    """, params).fetchall()
    result = {'warning': 0, 'critical': 0, 'emergency': 0, 'fire': 0, 'smoke': 0}
    for r in rows:
        d = dict(r); md = d.get('muc_do', '')
        result[md] = result.get(md, 0) + d['cnt']
        result['fire']  += d.get('fire', 0)
        result['smoke'] += d.get('smoke', 0)
    return result


def get_hour_distribution_for_period(start: str = None, end: str = None) -> list:
    """Phan bo theo gio trong khoang thoi gian tuy y."""
    conn = get_conn()
    where, params = '', []
    if start and end:
        where, params = 'WHERE thoi_gian >= ? AND thoi_gian < ?', [start, end]
    elif start:
        where, params = 'WHERE thoi_gian >= ?', [start]
    rows = conn.execute(f"""
        SELECT strftime('%H', thoi_gian) AS hour,
               COUNT(*) AS total,
               SUM(CASE WHEN loai_canh_bao IN ('fire','fire_and_smoke') THEN 1 ELSE 0 END) AS fire,
               SUM(CASE WHEN loai_canh_bao = 'smoke' THEN 1 ELSE 0 END) AS smoke
        FROM canh_bao {where} GROUP BY hour ORDER BY hour ASC
    """, params).fetchall()
    return [dict(r) for r in rows]


def get_summary_for_period(start: str = None, end: str = None, label: str = '', prev_label: str = '') -> dict:
    """Tong hop nhanh cho period bat ky (thay the get_monthly_comparison khi xem nam/all)."""
    conn = get_conn()
    where, params = '', []
    if start and end:
        where, params = 'WHERE thoi_gian >= ? AND thoi_gian < ?', [start, end]
    elif start:
        where, params = 'WHERE thoi_gian >= ?', [start]
    cur = conn.execute(f"""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN loai_canh_bao IN ('fire','fire_and_smoke') THEN 1 ELSE 0 END) AS fire,
               SUM(CASE WHEN loai_canh_bao = 'smoke' THEN 1 ELSE 0 END) AS smoke,
               COUNT(DISTINCT date(thoi_gian)) AS active_days
        FROM canh_bao {where}
    """, params).fetchone()
    cur = dict(cur) if cur else {'total': 0, 'fire': 0, 'smoke': 0, 'active_days': 0}
    peak_row = conn.execute(f"""
        SELECT strftime('%H', thoi_gian) AS hour, COUNT(*) AS cnt
        FROM canh_bao {where} GROUP BY hour ORDER BY cnt DESC LIMIT 1
    """, params).fetchone()
    peak_hour = int(dict(peak_row)['hour']) if peak_row else None
    # Tính prev period (nếu có start/end → tính khoảng tương ứng trước đó)
    prev_total = 0
    if start and end:
        import datetime as _dt
        s = _dt.datetime.fromisoformat(start)
        e = _dt.datetime.fromisoformat(end)
        delta_days = (e - s).days
        prev_start = (s - _dt.timedelta(days=delta_days)).strftime('%Y-%m-%d')
        prev_end   = s.strftime('%Y-%m-%d')
        prev_row = conn.execute("""
            SELECT COUNT(*) AS total FROM canh_bao
            WHERE thoi_gian >= ? AND thoi_gian < ?
        """, (prev_start, prev_end)).fetchone()
        prev_total = dict(prev_row)['total'] if prev_row else 0
    return {
        'current_month': cur,
        'prev_month': {'total': prev_total},
        'avg_per_day': 0,
        'dominant_severity': None,
        'peak_hour': peak_hour,
        'month_name': label,
        'prev_month_name': prev_label,
    }

def get_alert_stats_by_month(year: int, month: int) -> dict:
    """Thong ke canh bao theo thang va nam cu the."""
    if month == 12:
        nx_y, nx_m = year + 1, 1
    else:
        nx_y, nx_m = year, month + 1
    start = f"{year}-{month:02d}-01"
    end   = f"{nx_y}-{nx_m:02d}-01"
    conn  = get_conn()
    row = conn.execute("""
        SELECT
            COUNT(*)                                                                     AS total,
            SUM(CASE WHEN loai_canh_bao IN ('fire','fire_and_smoke') THEN 1 ELSE 0 END) AS fire_alerts,
            SUM(CASE WHEN loai_canh_bao = 'smoke' THEN 1 ELSE 0 END)                    AS smoke_alerts,
            MAX(thoi_gian)                                                               AS last_alert_at
        FROM canh_bao
        WHERE thoi_gian >= ? AND thoi_gian < ?
    """, (start, end)).fetchone()
    return dict(row) if row else {}


def get_severity_breakdown_by_month(year: int, month: int) -> dict:
    """Phan loai muc do canh bao theo thang va nam cu the."""
    if month == 12:
        nx_y, nx_m = year + 1, 1
    else:
        nx_y, nx_m = year, month + 1
    start = f"{year}-{month:02d}-01"
    end   = f"{nx_y}-{nx_m:02d}-01"
    conn  = get_conn()
    rows = conn.execute("""
        SELECT muc_do,
               COUNT(*) AS cnt,
               SUM(CASE WHEN loai_canh_bao IN ('fire','fire_and_smoke') THEN 1 ELSE 0 END) AS fire,
               SUM(CASE WHEN loai_canh_bao = 'smoke' THEN 1 ELSE 0 END) AS smoke
        FROM canh_bao
        WHERE thoi_gian >= ? AND thoi_gian < ?
        GROUP BY muc_do
    """, (start, end)).fetchall()
    result = {'warning': 0, 'critical': 0, 'emergency': 0, 'fire': 0, 'smoke': 0}
    for r in rows:
        d = dict(r)
        md = d.get('muc_do', '')
        result[md] = result.get(md, 0) + d['cnt']
        result['fire']  += d.get('fire', 0)
        result['smoke'] += d.get('smoke', 0)
    return result


# ── Cai dat ───────────────────────────────────────────────────────────────────

def get_setting(key: str, default=None):
    """Lay gia tri mot cai dat theo ten_cau_hinh. Tra ve chuoi, hoac default neu khong co."""
    conn = get_conn()
    row = conn.execute("SELECT gia_tri FROM cai_dat WHERE ten_cau_hinh=?", (key,)).fetchone()
    return row['gia_tri'] if row else default


def set_setting(key: str, value: str):
    """Cap nhat hoac tao moi mot cai dat (upsert)."""
    conn = get_conn()
    conn.execute(
        """INSERT INTO cai_dat(ten_cau_hinh, gia_tri, cap_nhat)
           VALUES(?,?,strftime('%Y-%m-%dT%H:%M:%S','now','localtime'))
           ON CONFLICT(ten_cau_hinh) DO UPDATE SET
               gia_tri  = excluded.gia_tri,
               cap_nhat = excluded.cap_nhat""",
        (key, str(value))
    )
    conn.commit()


save_setting = set_setting


def get_all_settings() -> dict:
    """Lay tat ca cai dat duoi dang dict {ten_cau_hinh: gia_tri}."""
    conn = get_conn()
    rows = conn.execute("SELECT ten_cau_hinh, gia_tri FROM cai_dat").fetchall()
    return {r['ten_cau_hinh']: r['gia_tri'] for r in rows}
