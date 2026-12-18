/**
 * FireWatch AI — Client Application
 * Fixes: Chart.js animation defaults, lazy chart init, polling stability,
 *        Vietnamese diacritics, DocumentFragment rendering, AbortController
 */

'use strict';

/* ── Helpers ─────────────────────────────────────────────────────────────── */
const $ = (sel, ctx = document) => ctx.querySelector(sel);
const $$ = (sel, ctx = document) => [...ctx.querySelectorAll(sel)];

function debounce(fn, ms) {
    let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
/** Chỉ ghi DOM khi value thực sự thay đổi */
function setText(el, val) {
    if (el && el.textContent !== String(val)) el.textContent = val;
}

const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/* ── DOM cache (query một lần duy nhất lúc boot) ─────────────────────────── */
const EL = {};
function cacheDOM() {
    [
        'sysStatusDot','sysStatusText',
        'hwText',
        'fpsText','lmFire','lmSmoke','lmAlerts',
        'kpiAlertsTotal','kpiFireTotal','kpiSmokeTotal','kpiAlertsSub','kpiFireCard',
        'navAlertCount','navLiveBadge',
        'monitorPanel','detOverlays',
        'feedImg','idleState','ctrlVideo','ctrlWebcam',
        'tgStatusText','tgCooldown','tgDot',
        'tgTokenInput','tgChatIdInput','btnToggleTgToken','btnClearTgToken','btnSaveTelegram',
        'liveClock','monitorClock','logScroll','logCount','recentAlertsList','tickerList',
        'logBody','logChevron','toastWrap',
        'confFireSlider','confSmokeSlider','iouSlider','cooldownSlider',
        'confFireValue','confSmokeValue','iouValue','cooldownValue',
        'historySearch','historyLevelFilter',
        'historyTableBody','historyTotal','pageInfo','btnPrevPage','btnNextPage',
        'imgModal','modalImg','modalCaption','btnModalClose',
        'chartDaily','chartMonthly','chartSeverity',
        
        'dashPeriodLabel','dashMonthPicker','dashMonthInput',
        'dashMonthName','dashMonthTotal','dashMonthDelta','dashMonthBadge','dashMonthPeak',
        'monitorSubtitle','btnStartCam','btnProcessVid',
        'btnStopVideo','btnStopCam',
        'uploadZone','videoInput','fileSelected','selectedFileName',
        'btnHistoryRefresh',
        'btnSaveDetection','btnTestTg',
        'btnRefreshDash','btnLogScroll','btnLogClear','logToggle',
        'btnDeleteSelected','multiSelectToolbar',
    ].forEach(id => { EL[id] = document.getElementById(id); });
}

/* ═══════════════════════════════════════════════════════════════════════════
   TOAST
═══════════════════════════════════════════════════════════════════════════ */
const Toast = {
    _icons: { success:'check_circle', error:'error', warning:'warning', info:'info' },
    show(msg, type = 'info', ms = 2400) {
        if (!EL.toastWrap) return;
        // Giới hạn tối đa 2 thông báo cùng lúc để không chiếm diện tích màn hình
        while (EL.toastWrap.children.length >= 2) {
            EL.toastWrap.lastElementChild?.remove();
        }
        const el = document.createElement('div');
        el.className = `toast ${type}`;
        el.role = 'alert';
        el.innerHTML = `<span class="material-symbols-outlined">${this._icons[type]||'info'}</span><span style="flex:1">${msg}</span><span class="material-symbols-outlined" style="font-size:16px;opacity:0.6">close</span>`;
        // Cho phép bấm vào để đóng thông báo ngay lập tức
        el.addEventListener('click', () => {
            el.classList.add('toast-fade');
            setTimeout(() => el.remove(), 150);
        });
        EL.toastWrap.prepend(el);
        setTimeout(() => {
            if (el.parentNode) {
                el.classList.add('toast-fade');
                el.addEventListener('animationend', () => el.remove(), { once: true });
                setTimeout(() => el.remove(), 250); // Fallback
            }
        }, ms);
    }
};

/* ═══════════════════════════════════════════════════════════════════════════
   LOG — batch vào DocumentFragment, tối đa 200 entries
═══════════════════════════════════════════════════════════════════════════ */
const Log = {
    entries: [], filter: 'all', autoScroll: true, maxEntries: 200,
    _LABELS: { sys:'SYS', detect:'DETECT', alert:'ALERT', error:'ERROR', config:'CONFIG' },
    _raf: null,

    add(type, msg) {
        const time = new Date().toLocaleTimeString('vi-VN', { hour12: false });
        this._push(time, type, msg);
    },

    // Ghi log với timestamp chính xác từ DB (đồng bộ với Lịch Sử & Telegram)
    addWithTime(type, time, msg) {
        this._push(time || new Date().toLocaleTimeString('vi-VN', { hour12: false }), type, msg);
    },

    _push(time, type, msg) {
        if (type === 'config') return;
        this.entries.push({ time, type, msg });
        if (this.entries.length > this.maxEntries) this.entries.shift();
        if (this.filter === 'all' || this.filter === type) {
            if (!this._raf) this._raf = requestAnimationFrame(() => { this._flush(); this._raf = null; });
        }
        this._updateCount();
    },

    _makeEl(e) {
        const div = document.createElement('div');
        div.className = `log-entry log-${e.type}`;
        div.innerHTML = `<span class="log-time">${e.time}</span><span class="log-type">${this._LABELS[e.type]||e.type}</span><span class="log-msg">${e.msg}</span>`;
        return div;
    },

    _flush() {
        const el = EL.logScroll; if (!el) return;
        const e = this.entries[this.entries.length - 1];
        el.appendChild(this._makeEl(e));
        while (el.childElementCount > 120) el.removeChild(el.firstChild);
        if (this.autoScroll) el.scrollTop = el.scrollHeight;
    },

    setFilter(f) {
        this.filter = f;
        const el = EL.logScroll; if (!el) return;
        const frag = document.createDocumentFragment();
        this.entries.filter(e => f === 'all' || e.type === f).forEach(e => frag.appendChild(this._makeEl(e)));
        el.innerHTML = '';
        el.appendChild(frag);
        if (this.autoScroll) el.scrollTop = el.scrollHeight;
        this._updateCount();
    },

    clear() { this.entries = []; if (EL.logScroll) EL.logScroll.innerHTML = ''; this._updateCount(); this.add('sys', 'Log đã xóa'); },
    toggleAutoScroll() { this.autoScroll = !this.autoScroll; EL.btnLogScroll?.classList.toggle('active', this.autoScroll); },
    _updateCount() { setText(EL.logCount, `${this.entries.length} entries`); }
};

/* ═══════════════════════════════════════════════════════════════════════════
   SPA ROUTER
═══════════════════════════════════════════════════════════════════════════ */
const App = {
    current: 'dashboard',
    _navEls: [], _pageEls: [],
    // Số cảnh báo đã xem lần cuối vào trang Lịch Sử (persist qua localStorage)
    _lastSeenTotal: (() => { try { return parseInt(localStorage.getItem('fw_lastSeenTotal') || '0', 10) || 0; } catch { return 0; } })(),

    navigate(page, force = false) {
        if (!force && this.current === page) return;
        // Xóa focus còn kẹt trên mục menu cũ khi chuyển trang (tránh viền :focus-visible sai vị trí khi dùng phím tắt)
        const activeEl = document.activeElement;
        if (activeEl?.classList?.contains('nav-item') && activeEl.dataset.page !== page) {
            activeEl.blur();
        }
        this.current = page;
        try {
            localStorage.setItem('firewatch_active_page', page);
            if (location.hash !== `#${page}`) location.hash = page;
        } catch {}

        this._navEls.forEach(el => {
            const on = el.dataset.page === page;
            el.classList.toggle('active', on);
            el.setAttribute('aria-selected', on);
        });
        this._pageEls.forEach(el => el.classList.toggle('active', el.dataset.page === page));

        // Chỉ tải dữ liệu khi tab đó CHƯA TỪNG được nạp (Lazy Load 1 lần duy nhất)
        // Khi đã có dữ liệu rồi thì chuyển tab TỨC THÌ 0ms, không xóa bảng, không hiện spinner, không giật màn hình
        requestAnimationFrame(() => {
            if (page === 'dashboard') {
                Dashboard.init();   // an toàn: guard _initialized tránh duplicate listener
                // Reset về "Tháng Này" mỗi khi quay về Dashboard
                Dashboard._period   = 'current_month';
                Dashboard._selYear  = null;
                Dashboard._selMonth = null;
                document.querySelectorAll('.dash-period').forEach(b => {
                    b.classList.toggle('active', b.dataset.period === 'current_month');
                });
                const picker = document.getElementById('dashMonthPicker');
                if (picker) picker.style.display = 'none';
                if (EL.dashPeriodLabel) EL.dashPeriodLabel.textContent = Dashboard._getPeriodLabel('current_month');
                Dashboard.load(true);
            } else if (page === 'history') {
                // Hủy multi-select nếu đang dở khi quay lại từ trang khác
                if (History._multiSelect) History._exitMultiSelect();
                // Đánh dấu "đã xem tới đây" → badge = 0
                const curTotal = parseInt(EL.kpiAlertsTotal?.textContent || '0', 10) || 0;
                App._lastSeenTotal = curTotal;
                try { localStorage.setItem('fw_lastSeenTotal', curTotal); } catch {}
                setText(EL.navAlertCount, '');
                if (EL.navAlertCount) EL.navAlertCount.classList.add('hidden');
                if (!History._hasLoaded) History.load(1, true);
                else History.load(1, false);
            }
            else if (page === 'settings') Settings.load(true);
        });
    },

    _initialized: false,

    init() {
        // Guard: chỉ gắn event listener 1 lần, tránh duplicate khi gọi nhiều lần
        if (this._initialized) return;
        this._initialized = true;

        this._navEls  = $$('.nav-item');
        this._pageEls = $$('.page');
        this._navEls.forEach(el => {
            el.addEventListener('click', () => { el.blur(); this.navigate(el.dataset.page); });
            el.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); this.navigate(el.dataset.page); } });
        });
        // Nút refresh dashboard
        EL.btnRefreshDash?.addEventListener('click', () => Dashboard.load(true));

        // Khôi phục trang trước đó khi reload (F5 / Ctrl + F5)
        const validPages = ['dashboard', 'monitor', 'history', 'settings'];
        const hashPage = (location.hash || '').replace('#', '').trim();
        let savedPage = 'dashboard';
        try {
            savedPage = hashPage || localStorage.getItem('firewatch_active_page') || 'dashboard';
        } catch {}
        const targetPage = validPages.includes(savedPage) ? savedPage : 'dashboard';

        this.current = targetPage;
        this.navigate(targetPage, true);

        // Lắng nghe Back/Forward của trình duyệt
        window.addEventListener('hashchange', () => {
            const p = (location.hash || '').replace('#', '').trim();
            if (validPages.includes(p) && p !== this.current) {
                this.navigate(p);
            }
        });
    }
};

/* ── Clock (RAF-based, không dùng setInterval) ────────────────────────── */
function startClock() {
    let last = '';
    (function tick() {
        const d = new Date();
        const now = d.toLocaleDateString('vi-VN') + ' ' + d.toLocaleTimeString('vi-VN', { hour12: false });
        if (now !== last) {
            if (EL.liveClock) EL.liveClock.textContent = now;
            if (EL.monitorClock) EL.monitorClock.textContent = now;
            last = now;
        }
        requestAnimationFrame(tick);
    })();
}

/* ═══════════════════════════════════════════════════════════════════════════
   CHART FACTORY — Fix Chart.js 4.x animation defaults
═══════════════════════════════════════════════════════════════════════════ */
const ChartFactory = {
    G: 'rgba(255,255,255,0.04)',   // grid color

    /**
     * CRITICAL: Không được gán Chart.defaults.animation = false (object thay thế hoàn toàn)
     * vì sẽ phá vỡ animation plugin internal state → lỗi "this._fn is not a function".
     * Thay vào đó chỉ sửa các property con.
     */
    apply() {
        Chart.defaults.font.family = "'Fira Code', 'JetBrains Mono', monospace";
        Chart.defaults.font.size   = 11;
        Chart.defaults.color       = '#94A3B8';
        // Legend defaults — donut chart tự set display:false per-chart
        Chart.defaults.plugins.legend.labels.boxWidth = 10;
        Chart.defaults.plugins.legend.labels.usePointStyle = true;
        Chart.defaults.plugins.legend.labels.pointStyleWidth = 8;

        // FIX: Sửa duration thay vì replace cả object
        if (prefersReducedMotion) {
            Chart.defaults.animation.duration = 0;
        } else {
            Chart.defaults.animation.duration = 400;
        }
        // FIX: Không set tooltip.animation = false (gây lỗi)
        // Để nguyên tooltip animation mặc định
    },

    /** Hủy chart cũ, trả về instance mới */
    destroy(inst) { try { inst?.destroy(); } catch {} return null; }
};

/* ═══════════════════════════════════════════════════════════════════════════
   STATS POLLING — Adaptive rate, AbortController, dirty DOM check
═══════════════════════════════════════════════════════════════════════════ */
const Stats = {
    data: {},
    _prev: {},
    _prevOnline: null,
    _lastAlertCount: 0,
    _lastFire: -1, _lastSmoke: -1,
    _timer: null,
    _rate: 2000,      // Bắt đầu 2s
    _fastRate: 300,   // Khi stream active - cap nhat nhanh
    _idleRate: 3000,  // Khi idle
    _prevActive: null,
    _fetchLock: false, // Timeout-based lock, không boolean
    _tgCooldownUntil: 0,
    _tgCdTimer: null,

    async fetch() {
        if (this._fetchLock) return;
        this._fetchLock = true;
        const ctrl = new AbortController();
        // Tự động timeout sau 4s
        const timeout = setTimeout(() => { ctrl.abort(); this._fetchLock = false; }, 4000);
        try {
            const res = await fetch('/api/stats', { signal: ctrl.signal, cache: 'no-store' });
            clearTimeout(timeout);
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            this.data = await res.json();
            this._onOnline(true);
            this._updateUI();
        } catch (e) {
            clearTimeout(timeout);
            if (e.name !== 'AbortError') this._onOnline(false);
        } finally {
            this._fetchLock = false;
        }
    },

    _setOnline(ok) { this._onOnline(ok); },

    _onOnline(ok) {
        if (ok === this._prevOnline) return;
        this._prevOnline = ok;
        if (EL.sysStatusDot) EL.sysStatusDot.className = `status-dot ${ok ? 'online' : 'offline'}`;
        setText(EL.sysStatusText, ok ? 'Đang hoạt động' : 'Mất kết nối');
        Log.add(ok ? 'sys' : 'error', ok ? 'Kết nối server thành công' : 'Mất kết nối server');
        if (!ok) {
            this._stopTgCooldownTimer();
            if (EL.tgDot) EL.tgDot.className = 'tg-status-dot off';
            if (EL.tgStatusText) {
                EL.tgStatusText.textContent = 'Mất kết nối';
                EL.tgStatusText.style.color = 'var(--danger)';
            }
            this._resetLiveUI();
        }
    },

    _stopTgCooldownTimer() {
        if (this._tgCdTimer) {
            clearInterval(this._tgCdTimer);
            this._tgCdTimer = null;
        }
        this._tgCooldownUntil = 0;
    },

    _renderTgCooldownTick() {
        const remMs = this._tgCooldownUntil - Date.now();
        if (remMs <= 0) {
            this._stopTgCooldownTimer();
            if (this._prevOnline && EL.tgStatusText && this._prev.tg === 'cooldown') {
                EL.tgStatusText.textContent = 'Sẵn sàng';
                EL.tgStatusText.style.color = 'var(--success)';
                this._prev.tg = 'ready';
            }
            return;
        }
        const sec = Math.ceil(remMs / 1000);
        const txt = `Cooldown (${sec}s)`;
        if (EL.tgStatusText && EL.tgStatusText.textContent !== txt) {
            EL.tgStatusText.textContent = txt;
            EL.tgStatusText.style.color = 'var(--warning)';
        }
    },

    _resetLiveUI() {
        setText(EL.fpsText, '0 FPS');
        EL.navLiveBadge?.classList.add('hidden');
        setText(EL.lmFire, 0);
        setText(EL.lmSmoke, 0);
        EL.monitorPanel?.classList.remove('fire-active', 'smoke-active');
        EL.kpiFireCard?.classList.remove('fire-glow');
        EL.detOverlays?.classList.add('hidden');
        this._prev = {};
    },

    _updateUI() {
        const d = this.data, p = this._prev;
        const active = d.active === true;
        const fire  = active ? (d.fire_count  || 0) : 0;
        const smoke = active ? (d.smoke_count || 0) : 0;

        // Luồng đang hiển thị trên Monitor tab
        const curMode = Monitor.mode; // 'video' hoặc 'webcam'
        const displayActive = curMode === 'video' ? (d.video_active === true) : (d.webcam_active === true);
        const displayFire  = curMode === 'video'
            ? (d.video_fire_count  || 0)
            : (d.webcam_fire_count  || 0);
        const displaySmoke = curMode === 'video'
            ? (d.video_smoke_count || 0)
            : (d.webcam_smoke_count || 0);

        // FPS: Đo thực tế từ pipeline (không gán cứng)
        const rawFps = curMode === 'video' ? (d.video_fps ?? d.fps ?? 0) : (d.webcam_fps ?? d.fps ?? 0);
        const displayFps = displayActive ? (rawFps > 0 ? (rawFps % 1 === 0 ? rawFps : rawFps.toFixed(1)) : 0) : 0;

        // Đồng bộ trạng thái controls và feed của Monitor với backend
        if (typeof Monitor !== 'undefined') {
            Monitor.syncWithBackend(d);
        }

        // Chỉ ghi khi thay đổi
        if (d.provider !== p.prov) {
            setText(EL.hwText, d.provider || 'CPU');   // sidebar footer
            p.prov = d.provider;
        }
        if (d.session_duration !== p.uptime) {
            p.uptime = d.session_duration;
        }
        const fpsStr = `${displayFps} FPS`;
        if (fpsStr !== p.fps) { setText(EL.fpsText, fpsStr); p.fps = fpsStr; }

        // Telegram (Settings page): chấm xanh chỉ sáng khi đã cấu hình VÀ kết nối Telegram thực tế OK
        const tgCfg = d.telegram_configured === true;
        const tgConn = tgCfg && (d.telegram_connected === true);
        const remSecRaw = tgConn ? Math.max(0, Number(d.telegram_cooldown_remaining) || 0) : 0;
        const tgState = !tgCfg ? 'unconfigured' : (!tgConn ? 'disconnected' : (remSecRaw > 0 ? 'cooldown' : 'ready'));

        if (tgState === 'cooldown') {
            const targetUntil = Date.now() + remSecRaw * 1000;
            if (!this._tgCdTimer || Math.abs(targetUntil - this._tgCooldownUntil) > 1200) {
                this._tgCooldownUntil = targetUntil;
            }
            if (!this._tgCdTimer) {
                this._tgCdTimer = setInterval(() => this._renderTgCooldownTick(), 250);
            }
            if (EL.tgDot && p.tgDot !== 'on') {
                EL.tgDot.className = 'tg-status-dot on';
                p.tgDot = 'on';
            }
            p.tg = 'cooldown';
            this._renderTgCooldownTick();
        } else {
            this._stopTgCooldownTimer();
            const dotCls = tgConn ? 'on' : 'off';
            if (EL.tgDot && p.tgDot !== dotCls) {
                EL.tgDot.className = `tg-status-dot ${dotCls}`;
                p.tgDot = dotCls;
            }
            if (tgState !== p.tg) {
                const lbl = tgState === 'ready' ? 'Sẵn sàng' : (tgState === 'disconnected' ? 'Mất kết nối' : 'Chưa cấu hình');
                const col = tgState === 'ready' ? 'var(--success)' : (tgState === 'disconnected' ? 'var(--danger)' : 'var(--color-muted-fg)');
                if (EL.tgStatusText) { EL.tgStatusText.textContent = lbl; EL.tgStatusText.style.color = col; }
                p.tg = tgState;
            }
        }

        const curFire  = displayActive ? displayFire : 0;
        const curSmoke = displayActive ? displaySmoke : 0;
        if (curFire  !== p.fire)  { setText(EL.lmFire, curFire);   p.fire  = curFire; }
        if (curSmoke !== p.smoke) { setText(EL.lmSmoke, curSmoke); p.smoke = curSmoke; }
        // navAlertCount: số cảnh báo chưa xem = total_alerts - _lastSeenTotal
        // Chỉ reset khi user vào trang Lịch Sử, không reset theo phiên giám sát
        {
            const ta = d.total_alerts || 0;
            p.ta = ta;
            // Nếu total_alerts giảm xuống dưới lastSeenTotal (user xóa alerts),
            // tự điều chỉnh lastSeenTotal = ta để badge hoạt động đúng với lần sau
            if (ta < App._lastSeenTotal) {
                App._lastSeenTotal = ta;
                try { localStorage.setItem('fw_lastSeenTotal', ta); } catch {}
            }
            const unread = Math.max(0, ta - App._lastSeenTotal);
            if (unread !== p.navCount) {
                setText(EL.navAlertCount, unread || '');
                if (EL.navAlertCount) EL.navAlertCount.classList.toggle('hidden', unread === 0);
                p.navCount = unread;
            }
        }

        // lmAlerts: so canh bao phien — giu nguyen sau khi stream dung, reset khi bat dau phien moi
        const sessionCount = Monitor._sessionAlertCount || 0;
        if (sessionCount !== p.sessCount) {
            setText(EL.lmAlerts, sessionCount);
            p.sessCount = sessionCount;
        }

        if (d.alert_cooldown !== p.cd) { setText(EL.tgCooldown, `${d.alert_cooldown||30}s`); p.cd = d.alert_cooldown; }

        // CSS effects — chỉ dùng counts của MODE đang hiển thị (không lẫn luồng kia)
        if (EL.monitorPanel) {
            const fa = displayActive && displayFire  > 0;
            const sa = displayActive && displaySmoke > 0 && displayFire === 0;
            if (fa !== p.fa) { EL.monitorPanel.classList.toggle('fire-active',  fa); p.fa = fa; }
            if (sa !== p.sa) { EL.monitorPanel.classList.toggle('smoke-active', sa); p.sa = sa; }
        }
        if (EL.kpiFireCard) {
            const glow = active && fire > 0;
            if (glow !== p.glow) { EL.kpiFireCard.classList.toggle('fire-glow', glow); p.glow = glow; }
        }
        if (EL.detOverlays) {
            const show = displayActive && (displayFire > 0 || displaySmoke > 0);
            if (show !== p.det) { EL.detOverlays.classList.toggle('hidden', !show); p.det = show; }
        }
        if (EL.navLiveBadge && active !== p.liveB) { EL.navLiveBadge.classList.toggle('hidden', !active); p.liveB = active; }

        // Detection log — 1s/lần khi stream active, chỉ log khi có phát hiện > 0
        const now = Date.now();
        if (displayActive && (now - (this._lastLogTime || 0) >= 1000)) {
            this._lastLogTime = now;
            if (displayFire > 0 || displaySmoke > 0) {
                Log.add('detect', `Lửa: ${displayFire} | Khói: ${displaySmoke}`);
            }
        }
        if (!displayActive) { this._lastLogTime = 0; this._lastFire = 0; this._lastSmoke = 0; }

        // Biểu đồ theo giờ cập nhật khi có cảnh báo mới (load lại từ DB)

        // Cảnh báo mới → fetch danh sách & cập nhật Dashboard realtime
        const newCount = d.total_alerts || 0;
        if (newCount > this._lastAlertCount) {
            this._lastAlertCount = newCount;
            this._fetchAlerts(true);
            if (App.current === 'dashboard') Dashboard.refreshRealtime();
        } else if (App.current === 'dashboard') {
            // Đồng bộ nền định kỳ (5s/lần) để Dashboard luôn tự cập nhật khi có dữ liệu thay đổi
            Dashboard.load(false, true);
        }

        // Điều chỉnh polling rate tự động
        if (active !== this._prevActive) {
            this._prevActive = active;
            this._setRate(active ? this._fastRate : this._idleRate);
        }

        // Video kết thúc
        if (Monitor.streaming && !active && d.mode === null) Monitor.handleVideoFinished();
    },

    _lastFetchedCount: -1,
    _lastLoggedAlertId: null,   // null = chưa khởi tạo (lần đầu)
    async _fetchAlerts(force = false) {
        if (!force && this._lastAlertCount === this._lastFetchedCount) return;
        this._lastFetchedCount = this._lastAlertCount;
        try {
            const res = await fetch('/api/db/alerts?limit=10', { cache: 'no-store' });
            if (!res.ok) return;
            const d = await res.json();
            const alerts = d.alerts || [];
            this._renderAlerts(alerts);

            if (this._lastLoggedAlertId === null) {
                // Lần đầu: chỉ ghi nhớ ID mới nhất, KHÔNG log alert cũ từ DB
                this._lastLoggedAlertId = alerts.length > 0 ? alerts[0].id : 0;
                return;
            }

            // Các lần sau: chỉ log alert mới hơn _lastLoggedAlertId
            // alerts được sắp xếp newest→oldest, cần log theo oldest→newest
            const newAlerts = alerts.filter(a => a.id > this._lastLoggedAlertId);
            if (newAlerts.length === 0) return;
            this._lastLoggedAlertId = newAlerts[0].id; // newAlerts[0] là newest
            // Delay 800ms để DETECT log (poll 300ms) xuất hiện trước ALERT log trong System Log
            setTimeout(() => {
                [...newAlerts].reverse().forEach(a => {
                    Log.addWithTime('alert', a.time_str || '', a.message);
                });
            }, 800);
        } catch {}
    },

    _renderAlerts(alerts) {
        // Recent alerts (Dashboard)
        if (EL.recentAlertsList) {
            if (!alerts.length) {
                EL.recentAlertsList.innerHTML = '<div class="empty-state-sm"><span class="material-symbols-outlined">notifications_none</span><span>Chưa có cảnh báo</span></div>';
            } else {
                const frag = document.createDocumentFragment();
                alerts.forEach(a => {
                    const icon = a.alert_type === 'fire' ? '🔥' : a.alert_type === 'fire_and_smoke' ? '🔥💨' : '💨';
                    const div  = document.createElement('div');
                    div.className = 'recent-alert-item';
                    const RLBL = { warning: 'Cảnh giác', critical: 'Nguy hiểm', emergency: 'Khẩn cấp' };
                    div.innerHTML = `<span class="rai-time">${a.time_str||''}</span><span class="rai-msg">${icon} ${a.message}</span><span class="rai-badge ${a.priority}">${RLBL[a.priority] || a.priority}</span>`;
                    frag.appendChild(div);
                });
                EL.recentAlertsList.innerHTML = '';
                EL.recentAlertsList.appendChild(frag);
            }
        }
        // Alert ticker (Monitor) — chỉ đồng bộ khi không đang stream
        if (EL.tickerList && !Monitor.streaming) {
            EL.tickerList.innerHTML = '<div class="ticker-empty">Chưa có cảnh báo trong phiên này</div>';
        }
    },

    _setRate(ms) {
        if (this._rate === ms) return;
        this._rate = ms;
        clearTimeout(this._timer);
        this._schedNext();
    },

    _schedNext() {
        this._timer = setTimeout(() => {
            this.fetch().finally(() => this._schedNext());
        }, this._rate);
    },

    start() {
        this.fetch();
        this._fetchAlerts();
        this._schedNext();
    }
};


/* ═══════════════════════════════════════════════════════════════════════════
   MONITOR PAGE
═══════════════════════════════════════════════════════════════════════════ */
const Monitor = {
    mode: 'video',
    videoStreaming: false,   // Luồng Video chạy ngầm độc lập
    webcamStreaming: false,  // Luồng Camera chạy ngầm độc lập
    selectedFile: null,
    uploadedServerFile: null, // Lưu thông tin file đã tải sẵn trên server

    // Computed: có bất kỳ luồng nào đang chạy không
    get streaming() { return this.videoStreaming || this.webcamStreaming; },

    /**
     * Khi người dùng chọn video: Chỉ hiển thị tên file và âm thầm tải sẵn ngầm trong nền (Silent Pre-upload)
     * KHÔNG tự động chạy phân tích khi người dùng chưa bấm nút "Xử Lý Video"
     */
    /**
     * Khi người dùng chọn video: Chỉ hiển thị tên file và sẵn sàng nút Xử Lý Video
     * Không chạy ngầm gây nghẽn kết nối và không tự ý phân tích khi chưa bấm nút
     */
    handleVideoSelected(f) {
        if (!f) return;

        // Nếu luồng video cũ đang chạy, dừng ngay lập tức để giải phóng tài nguyên
        if (this.videoStreaming) {
            this.stopVideo();
        }

        // Nếu file khác với file đã có trên server, reset uploadedServerFile
        if (!this.uploadedServerFile || this.uploadedServerFile.name !== f.name || this.uploadedServerFile.size !== f.size) {
            this.uploadedServerFile = null;
        }

        this.selectedFile = f;

        // Cập nhật giao diện chọn file
        EL.fileSelected?.classList.remove('hidden');
        setText(EL.selectedFileName, f.name);
        if (EL.selectedFileName) EL.selectedFileName.title = f.name;

        const btn = EL.btnProcessVid;
        if (btn) {
            btn.classList.remove('hidden');
            btn.disabled = false;
            btn.innerHTML = '<span class="material-symbols-outlined">play_arrow</span><span>Xử Lý Video</span>';
        }
        $('#btnStopVideo')?.classList.add('hidden');
        if (this.mode === 'video') {
            setText(EL.monitorSubtitle, `Sẵn sàng xử lý: ${f.name}`);
            if (EL.monitorSubtitle) EL.monitorSubtitle.title = `Sẵn sàng xử lý: ${f.name}`;
        }
        Log.add('sys', `Video: ${f.name} (${(f.size / 1024 / 1024).toFixed(1)} MB)`);
    },

    /** Reset sạch cảnh báo phiên khi bắt đầu một luồng giám sát mới */
    resetSessionAlerts() {
        this._sessionAlertCount = 0;
        setText(EL.lmAlerts, 0);
        // KHÔNG reset nav badge ở đây — badge phản ánh cảnh báo chưa xem
        // Badge chỉ reset khi user vào trang Lịch Sử
        if (EL.tickerList) {
            EL.tickerList.innerHTML = '<div class="ticker-empty">Chưa có cảnh báo trong phiên này</div>';
        }
    },

    /** Thêm ngay lập tức cảnh báo thời gian thực từ WebSocket vào Monitor sidebar */
    addSessionAlert(data) {
        this._sessionAlertCount = (this._sessionAlertCount || 0) + 1;
        setText(EL.lmAlerts, this._sessionAlertCount);
        // Nav badge được cập nhật qua polling loop (total_alerts - _lastSeenTotal)

        if (EL.tickerList) {
            const empty = EL.tickerList.querySelector('.ticker-empty');
            if (empty) empty.remove();

            const icon = data.alert_type !== 'smoke' ? '🔥' : '💨';
            const cls  = data.alert_type !== 'smoke' ? 'fire' : 'smoke';
            const time = data.time_str || new Date().toLocaleTimeString('vi-VN', { hour12: false });

            const div = document.createElement('div');
            div.className = `ticker-item ${cls}`;
            div.innerHTML = `<span class="ticker-time">${time}</span><span class="ticker-msg">${icon} ${data.message}</span>`;
            EL.tickerList.prepend(div);

            // Giữ tối đa 100 cảnh báo gần nhất trong phiên để người dùng có thể cuộn xem lại
            while (EL.tickerList.children.length > 100) {
                EL.tickerList.lastElementChild?.remove();
            }
        }
    },

    _initialized: false,

    init() {
        // Guard: chỉ gắn event listener 1 lần, tránh duplicate khi gọi nhiều lần
        if (this._initialized) return;
        this._initialized = true;

        $$('.mode-tab').forEach(btn => btn.addEventListener('click', () => this.switchMode(btn.dataset.mode)));
        EL.videoInput?.addEventListener('click', e => { e.target.value = ''; });
        EL.videoInput?.addEventListener('change', e => {
            const f = e.target.files[0]; if (!f) return;
            this.handleVideoSelected(f);
        });

        // Kéo thả video
        const zone = EL.uploadZone;
        zone?.addEventListener('dragover', e => { e.preventDefault(); zone.style.borderColor = 'var(--fire-400)'; });
        zone?.addEventListener('dragleave', () => { zone.style.borderColor = ''; });
        zone?.addEventListener('drop', e => {
            e.preventDefault(); zone.style.borderColor = '';
            const f = e.dataTransfer.files[0];
            if (f?.type.startsWith('video/') || f?.name.match(/\.(mp4|avi|mov|mkv)$/i)) {
                this.handleVideoSelected(f);
            }
        });

        EL.btnStartCam?.addEventListener('click',    () => this.startWebcam());
        EL.btnProcessVid?.addEventListener('click',  () => this.processVideo());
        // Nút dừng riêng cho từng luồng
        $('#btnStopVideo')?.addEventListener('click', () => this.stopVideo());
        $('#btnStopCam')?.addEventListener('click',   () => this.stopWebcam());

        // Log controls
        EL.logToggle?.addEventListener('click', () => this.toggleLog());
        $$('.lf').forEach(btn => btn.addEventListener('click', () => {
            $$('.lf').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            Log.setFilter(btn.dataset.filter);
        }));
        EL.btnLogScroll?.addEventListener('click', () => Log.toggleAutoScroll());
        EL.btnLogClear?.addEventListener('click', () => Log.clear());
        this.switchMode('video');
    },

    /**
     * Switch tab hiển thị — KHÔNG dừng luồng AI đang chạy.
     * Kiến trúc 2 luồng độc lập: AI phân tích ngầm liên tục,
     * display chỉ là viewer có thể đổi nguồn bất cứ lúc nào.
     */
    switchMode(mode) {
        if (this.mode === mode) return;
        this.mode = mode;
        $$('.mode-tab').forEach(btn => btn.classList.toggle('active', btn.dataset.mode === mode));
        // CSS cover/contain theo loại nguồn
        EL.monitorPanel?.classList.toggle('mode-cam', mode === 'webcam');
        // Đổi ctrl panel hiển thị
        EL.ctrlVideo?.classList.toggle('hidden', mode !== 'video');
        EL.ctrlWebcam?.classList.toggle('hidden', mode !== 'webcam');
        // Reset border state để _updateUI tính lại ngay (tránh giữ màu từ mode cũ)
        Stats._prev.fa = null;
        Stats._prev.sa = null;
        EL.monitorPanel?.classList.remove('fire-active', 'smoke-active');
        // Đổi feed src sang đúng endpoint của mode đang xem
        this._updateFeedDisplay();
        Log.add('sys', `Chế độ: ${mode === 'webcam' ? 'Camera' : 'Video'}`);
    },

    /** Đồng bộ trạng thái stream từ backend để giao diện luôn đúng 100% */
    syncWithBackend(d) {
        if (!d) return;
        const vidActive = d.video_active === true;
        const camActive = d.webcam_active === true;
        let changed = false;

        if (this.videoStreaming !== vidActive) {
            this.videoStreaming = vidActive;
            changed = true;
            EL.btnProcessVid?.classList.toggle('hidden', vidActive);
            $('#btnStopVideo')?.classList.toggle('hidden', !vidActive);
            if (!vidActive && this.mode === 'video') setText(EL.monitorSubtitle, 'Chọn nguồn để bắt đầu');
        }

        if (this.webcamStreaming !== camActive) {
            this.webcamStreaming = camActive;
            changed = true;
            EL.btnStartCam?.classList.toggle('hidden', camActive);
            $('#btnStopCam')?.classList.toggle('hidden', !camActive);
            if (!camActive && this.mode === 'webcam') setText(EL.monitorSubtitle, 'Chọn nguồn để bắt đầu');
        }

        if (changed) {
            this._updateFeedDisplay();
        }
    },

    /**
     * Cập nhật feed img dựa trên mode hiện tại và trạng thái streaming.
     * - Nếu mode đang có stream chạy → hiện feed endpoint tương ứng
     * - Nếu mode không có stream → hiện idle (nhưng mode kia vẫn chạy ngầm)
     */
    _updateFeedDisplay() {
        const isCurrentModeActive = this.mode === 'video' ? this.videoStreaming : this.webcamStreaming;
        if (isCurrentModeActive) {
            const src = this.mode === 'video' ? '/video_feed/video' : '/video_feed/webcam';
            if (EL.feedImg) {
                EL.feedImg.classList.remove('hidden');
                if (!EL.feedImg.src.includes(src.split('?')[0])) {
                    EL.feedImg.src = src + '?' + Date.now();
                }
            }
            EL.idleState?.classList.add('hidden');
        } else {
            if (EL.feedImg) { EL.feedImg.classList.add('hidden'); EL.feedImg.src = ''; }
            EL.idleState?.classList.remove('hidden');
        }
    },

    async startWebcam() {
        const btn = EL.btnStartCam; if (!btn) return;
        const locName = (document.getElementById('cameraNameInput')?.value || '').trim();
        btn.disabled = true;
        btn.innerHTML = '<div class="spinner"></div><span>Đang kết nối...</span>';
        try {
            const res = await fetch('/start_webcam', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ location_name: locName })
            });
            const d = await res.json();
            if (!d.success) throw new Error(d.error || 'Không thể mở webcam');
            this.webcamStreaming = true;
            this.resetSessionAlerts();
            // Reset detection log state khi bắt đầu stream mới
            Stats._lastLogFire = -1; Stats._lastLogSmoke = -1; Stats._lastLogTime = 0;

            // Hiện nút Dừng Camera, ẩn nút Bật Camera
            EL.btnStartCam?.classList.add('hidden');
            $('#btnStopCam')?.classList.remove('hidden');
            this._updateFeedDisplay();
            Stats._setRate(Stats._fastRate);
            const displayLoc = 'Đang giám sát: Camera';
            Log.add('sys', `Camera stream bắt đầu${locName ? ` · ${locName}` : ''}`);

            if (this.mode === 'webcam') setText(EL.monitorSubtitle, displayLoc);
        } catch (err) {
            Toast.show(`Lỗi: ${err.message}`, 'error');
            Log.add('error', err.message);
            btn.disabled = false;
        } finally {
            btn.innerHTML = '<span class="material-symbols-outlined">videocam</span><span>Bật Camera</span>';
        }
    },

    async processVideo() {
        if (!this.selectedFile) { Toast.show('Vui lòng chọn video trước', 'warning'); return; }
        const btn = EL.btnProcessVid; if (!btn) return;
        const locName = this.selectedFile ? this.selectedFile.name : '';

        btn.disabled = true;
        btn.innerHTML = '<div class="spinner"></div><span>Đang khởi động video...</span>';

        // Ngắt kết nối feed image cũ trước khi mở luồng mới
        if (EL.feedImg) EL.feedImg.src = '';

        try {
            let startOk = false;
            // Nếu file đã có sẵn trên server (phát lại cùng video), khởi động tức thì qua /start_video (0ms upload!)
            if (this.uploadedServerFile && this.uploadedServerFile.filename) {
                const res = await fetch('/start_video', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ filename: this.uploadedServerFile.filename, location_name: locName })
                });
                const d = await res.json();
                if (d.success) {
                    startOk = true;
                } else {
                    // Nếu file không còn trên server, fallback sang upload lại
                    this.uploadedServerFile = null;
                }
            }

            if (!startOk) {
                const fd = new FormData();
                fd.append('file', this.selectedFile);
                fd.append('location_name', locName);
                const res = await fetch('/upload_video', { method: 'POST', body: fd });
                const d = await res.json();
                if (!d.success) throw new Error(d.error || 'Khởi động video thất bại');
                if (d.filename) {
                    this.uploadedServerFile = {
                        filename: d.filename,
                        name: this.selectedFile.name,
                        size: this.selectedFile.size
                    };
                }
            }

            this.videoStreaming = true;
            this.resetSessionAlerts();
            if (typeof WS !== 'undefined' && WS.resetCooldown) WS.resetCooldown();
            // Reset detection log state khi bắt đầu stream mới
            Stats._lastLogFire = -1; Stats._lastLogSmoke = -1; Stats._lastLogTime = 0;

            // Hiện nút Dừng Video, ẩn nút Xử Lý
            btn.classList.add('hidden');
            $('#btnStopVideo')?.classList.remove('hidden');
            if (EL.feedImg) {
                EL.feedImg.classList.remove('hidden');
                EL.feedImg.src = '/video_feed/video?t=' + Date.now();
            }
            EL.idleState?.classList.add('hidden');
            Stats._setRate(Stats._fastRate);
            const displayLoc = `Phân tích: ${this.mode === 'webcam' ? 'Camera' : 'Video'}`;
            Log.add('sys', `Video stream bắt đầu${locName ? ` · ${locName}` : ''}`);

            if (this.mode === 'video') setText(EL.monitorSubtitle, displayLoc);

        } catch (err) {
            Toast.show(`Lỗi: ${err.message}`, 'error');
            Log.add('error', err.message);
        } finally {
            btn.innerHTML = '<span class="material-symbols-outlined">play_arrow</span><span>Xử Lý Video</span>';
            btn.disabled = !this.selectedFile;
        }
    },

    /** Lam sach visual effects khi dung luong — giu lai _sessionAlertCount de hien thi sau khi dung */
    _clearStreamVisuals(mode) {
        if (this.mode === mode) {
            // Khong reset _sessionAlertCount o day — chi reset khi bat dau phien moi (resetSessionAlerts)
            setText(EL.lmFire, 0);
            setText(EL.lmSmoke, 0);
            setText(EL.fpsText, '0 FPS');
            EL.monitorPanel?.classList.remove('fire-active', 'smoke-active');
            EL.detOverlays?.classList.add('hidden');
            EL.kpiFireCard?.classList.remove('fire-glow');
            if (Stats._prev) {
                Stats._prev.fa = false;
                Stats._prev.sa = false;
                Stats._prev.fire = 0;
                Stats._prev.smoke = 0;
                Stats._prev.fps = 0;
            }
        }
        if (!this.streaming) {
            EL.navLiveBadge?.classList.add('hidden');

        }
    },

    /** Dừng riêng luồng Video */
    async stopVideo() {
        Log.add('sys', 'Đang dừng Video...');
        this.videoStreaming = false;
        this._clearStreamVisuals('video');
        EL.btnProcessVid?.classList.remove('hidden');
        if (EL.btnProcessVid) {
            EL.btnProcessVid.disabled = !this.selectedFile;
            EL.btnProcessVid.innerHTML = '<span class="material-symbols-outlined">play_arrow</span><span>Xử Lý Video</span>';
        }
        $('#btnStopVideo')?.classList.add('hidden');
        this._updateFeedDisplay();
        if (!this.streaming) Stats._setRate(Stats._idleRate);
        Log.add('sys', 'Video stream đã dừng');
        if (this.mode === 'video') setText(EL.monitorSubtitle, 'Chọn nguồn để bắt đầu');

        try { await fetch('/stop_video', { method: 'POST' }); } catch {}
        Stats.fetch();
    },

    /** Dừng riêng luồng Camera */
    async stopWebcam() {
        Log.add('sys', 'Đang dừng Camera...');
        this.webcamStreaming = false;
        this._clearStreamVisuals('webcam');
        EL.btnStartCam?.classList.remove('hidden');
        EL.btnStartCam && (EL.btnStartCam.disabled = false);
        $('#btnStopCam')?.classList.add('hidden');
        this._updateFeedDisplay();
        if (!this.streaming) Stats._setRate(Stats._idleRate);
        Log.add('sys', 'Camera stream đã dừng');
        if (this.mode === 'webcam') setText(EL.monitorSubtitle, 'Chọn nguồn để bắt đầu');

        try { await fetch('/stop_webcam', { method: 'POST' }); } catch {}
        Stats.fetch();
    },

    handleVideoFinished() {
        if (!this.videoStreaming) return;
        this.videoStreaming = false;
        this._clearStreamVisuals('video');
        EL.btnProcessVid?.classList.remove('hidden');
        if (EL.btnProcessVid) {
            EL.btnProcessVid.disabled = !this.selectedFile;
            EL.btnProcessVid.innerHTML = '<span class="material-symbols-outlined">play_arrow</span><span>Xử Lý Video</span>';
        }
        $('#btnStopVideo')?.classList.add('hidden');
        this._updateFeedDisplay();
        if (!this.streaming) Stats._setRate(Stats._idleRate);
        if (this.mode === 'video') setText(EL.monitorSubtitle, 'Chọn nguồn để bắt đầu');
        Log.add('sys', 'Video xử lý hoàn tất');
        Stats.fetch();
    },

    toggleFullscreen() {
        const p = EL.monitorPanel; if (!p) return;
        document.fullscreenElement ? document.exitFullscreen() : p.requestFullscreen?.().catch(() => p.classList.toggle('is-fullscreen'));
    },

    toggleLog() {
        EL.logBody?.classList.toggle('collapsed');
        EL.logChevron?.classList.toggle('collapsed');
    }
};

/* ═══════════════════════════════════════════════════════════════════════════
   DASHBOARD — Bộ lọc thời gian, biểu đồ tháng, donut mức độ, phân bố hôm nay
═══════════════════════════════════════════════════════════════════════════ */
const Dashboard = {
    _chartMonthly: null,
    _chartSeverity: null,
    _chartToday: null,
    _lastLoad: 0,
    _hasLoaded: false,
    _lastSig: '',
    _rtTimer: null,
    _period: 'current_month',
    _selYear: null,
    _selMonth: null,

    refreshRealtime() {
        clearTimeout(this._rtTimer);
        this._rtTimer = setTimeout(() => {
            if (App.current === 'dashboard') this.load(true, true);
            else { this._hasLoaded = false; this._lastSig = ''; }
        }, 150);
    },

    _getPeriodLabel(period, year, month) {
        const now = new Date();
        if (period === 'current_month') {
            return `Tháng ${now.getMonth() + 1}/${now.getFullYear()}`;
        }
        if (period === 'prev_month') {
            const pm = now.getMonth() === 0 ? 12 : now.getMonth();
            const py = now.getMonth() === 0 ? now.getFullYear() - 1 : now.getFullYear();
            return `Tháng ${pm}/${py}`;
        }
        if (period === 'current_year') {
            return `Năm ${now.getFullYear()}`;
        }
        if (period === 'all_time') {
            return 'Từ Trước Tới Nay';
        }
        if (period === 'custom_month' && year && month) {
            return `Tháng ${month}/${year}`;
        }
        return '';
    },

    _initialized: false,

    init() {
        // Guard: chỉ gắn event listener 1 lần, tránh duplicate khi gọi nhiều lần
        if (this._initialized) return;
        this._initialized = true;

        // Khởi tạo giá trị mặc định cho month picker là tháng hiện tại
        const now = new Date();
        const monthInput = document.getElementById('dashMonthInput');
        if (monthInput) {
            const y = now.getFullYear();
            const m = String(now.getMonth() + 1).padStart(2, '0');
            monthInput.value = `${y}-${m}`;
            // Giới hạn không chọn tháng tương lai
            monthInput.max = `${y}-${m}`;
        }

        // Period filter buttons
        document.querySelectorAll('.dash-period').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('.dash-period').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                const period = btn.dataset.period;
                this._period = period;
                const picker = document.getElementById('dashMonthPicker');
                if (picker) picker.style.display = period === 'custom_month' ? 'flex' : 'none';
                if (period !== 'custom_month') {
                    this._selYear = null;
                    this._selMonth = null;
                    if (EL.dashPeriodLabel) EL.dashPeriodLabel.textContent = this._getPeriodLabel(period);
                    this.load(true);
                }
            });
        });

        // Auto-apply khi thay đổi month input (không cần bấm nút)
        document.getElementById('dashMonthInput')?.addEventListener('change', (e) => {
            const val = e.target.value; // "YYYY-MM"
            if (val) {
                const [y, m] = val.split('-').map(Number);
                this._selYear  = y;
                this._selMonth = m;
                this._period   = 'custom_month';
                if (EL.dashPeriodLabel) EL.dashPeriodLabel.textContent = this._getPeriodLabel('custom_month', y, m);
                this.load(true);
            }
        });

        // Set label mặc định (Tháng Này)
        if (EL.dashPeriodLabel) EL.dashPeriodLabel.textContent = this._getPeriodLabel('current_month');
    },

    async load(force = false, realtime = false) {
        const now = Date.now();
        if (!force && this._hasLoaded && now - this._lastLoad < 5000) return;
        this._lastLoad = now;
        try {
            const params = new URLSearchParams({ period: this._period });
            if (this._period === 'custom_month' && this._selYear && this._selMonth) {
                params.set('year',  this._selYear);
                params.set('month', this._selMonth);
            }
            const res = await fetch(`/api/db/dashboard_stats?${params}`, { cache: 'no-store' });
            if (!res.ok) return;
            const data = await res.json();
            const s = data.alert_stats || {};
            const sev = data.severity || {};

            // Tránh vẽ lại biểu đồ khi dữ liệu không thay đổi trong chế độ cập nhật realtime
            const sig = JSON.stringify({
                p: this._period, y: this._selYear, m: this._selMonth,
                s, sv: sev, ml: data.monthly, md: data.monthly_distribution, mc: data.monthly_comparison
            });
            if (realtime && this._hasLoaded && sig === this._lastSig) return;
            this._lastSig = sig;

            // KPI Cards
            setText(EL.kpiAlertsTotal, s.total || 0);
            setText(EL.kpiFireTotal,   s.fire_alerts || 0);
            setText(EL.kpiSmokeTotal,  s.smoke_alerts || 0);

            // Sub labels — hiển thị tháng/năm đang xem
            const lbl = EL.dashPeriodLabel?.textContent || '';
            const kpiFireSubEl  = document.getElementById('kpiFireSub');
            const kpiSmokeSubEl = document.getElementById('kpiSmokeSub');
            if (EL.kpiAlertsSub) EL.kpiAlertsSub.textContent = lbl;
            if (kpiFireSubEl)   kpiFireSubEl.textContent   = lbl;
            if (kpiSmokeSubEl)  kpiSmokeSubEl.textContent  = lbl;




            // Today date label — hiển thị tháng đang xem
            const todayEl = document.getElementById('dashTodayDate');
            if (todayEl) todayEl.textContent = EL.dashPeriodLabel?.textContent || '';

            if (!realtime) {
                // Reset center donut ngay (trước rAF) để tránh giá trị cũ hiển thị khi switch filter
                const _centerEl = document.getElementById('donutCenterTotal');
                if (_centerEl) _centerEl.innerHTML = '';
            }

            requestAnimationFrame(() => {
                const prevDur = Chart.defaults.animation.duration;
                if (realtime) Chart.defaults.animation.duration = 0;
                try {
                    this._buildMonthlyChart(data.monthly || []);
                    this._buildSeverityDonut(sev);
                    this._buildTodayDistribution(data.monthly_distribution || []);
                    this._buildMonthlySummary(data.monthly_comparison || {});
                } finally {
                    Chart.defaults.animation.duration = prevDur;
                }
            });


            // Recent alerts (đồng bộ khi có dữ liệu mới)
            Stats._fetchAlerts(realtime);
            this._hasLoaded = true;
        } catch (e) { Log.add('error', `Dashboard: ${e.message}`); }
    },

    _buildMonthlyChart(monthly) {
        const canvas = EL.chartMonthly; if (!canvas) return;
        this._chartMonthly = ChartFactory.destroy(this._chartMonthly);

        // Lấy năm đang xem (theo bộ lọc)
        const now = new Date();
        let chartYear = now.getFullYear();
        if (this._period === 'prev_month') {
            chartYear = now.getMonth() === 0 ? now.getFullYear() - 1 : now.getFullYear();
        } else if (this._period === 'custom_month' && this._selYear) {
            chartYear = this._selYear;
        }
        // current_year / all_time → luôn hiện năm hiện tại
        const monthNames = ['T1','T2','T3','T4','T5','T6','T7','T8','T9','T10','T11','T12'];
        const fire  = new Array(12).fill(0);
        const smoke = new Array(12).fill(0);
        monthly.forEach(r => {
            const idx = parseInt(r.month, 10) - 1;
            if (idx >= 0 && idx < 12) {
                fire[idx]  = r.fire  || 0;
                smoke[idx] = r.smoke || 0;
            }
        });

        const yearEl = document.getElementById('dashMonthlyYear');
        if (yearEl) yearEl.textContent = `Năm ${chartYear}`;

        // Tạo chart trực tiếp để kiểm soát ticks (autoSkip:false đảm bảo hiện đủ 12 tháng)
        this._chartMonthly = new Chart(canvas, {
            type: 'line',
            data: {
                labels: monthNames,
                datasets: [
                    { label: 'Lửa',  data: fire,  borderColor: '#ff4d2a', backgroundColor: 'rgba(255,77,42,0.12)', tension: 0.4, fill: true, pointRadius: 4, pointHoverRadius: 6, borderWidth: 2 },
                    { label: 'Khói', data: smoke, borderColor: '#fbbf24', backgroundColor: 'rgba(251,191,36,0.10)', tension: 0.4, fill: true, pointRadius: 4, pointHoverRadius: 6, borderWidth: 2 }
                ]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { position: 'top' },
                    tooltip: { mode: 'index', intersect: false },
                },
                scales: {
                    x: {
                        grid: { color: ChartFactory.G },
                        ticks: { autoSkip: false, maxRotation: 0, maxTicksLimit: 12, font: { size: 10 } }  // Hiện đủ 12 tháng
                    },
                    y: { grid: { color: ChartFactory.G }, beginAtZero: true, ticks: { stepSize: 1 } }
                }
            }
        });
    },

    _buildSeverityDonut(sev) {
        const canvas = EL.chartSeverity; if (!canvas) return;
        // Destroy chart cũ — cả instance stored và chart registered trên canvas
        this._chartSeverity = ChartFactory.destroy(this._chartSeverity);
        const existingChart = Chart.getChart(canvas);
        if (existingChart) existingChart.destroy();

        const warn  = sev.warning   || 0;
        const crit  = sev.critical  || 0;
        const emerg = sev.emergency || 0;
        const total = warn + crit + emerg;

        // Reset center text trước (tránh giữ lại giá trị cũ)
        const centerEl = document.getElementById('donutCenterTotal');
        if (centerEl) centerEl.innerHTML = '';

        const makeChart = (labels, data, colors) => new Chart(canvas, {
            type: 'doughnut',
            data: { labels, datasets: [{ data, backgroundColor: colors, borderColor: '#0F172A', borderWidth: 3, hoverOffset: 6 }] },
            options: {
                responsive: true, maintainAspectRatio: false, cutout: '68%',
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => ` ${ctx.label}: ${ctx.parsed} CB`
                        }
                    }
                }
            }
        });

        const leg = document.getElementById('donutLegend');

        if (total === 0) {
            // Vẽ donut xám placeholder
            this._chartSeverity = makeChart(['Chưa có'], [1], ['rgba(255,255,255,0.08)']);
            if (leg) leg.innerHTML = '<div class="donut-no-data">Chưa có cảnh báo</div>';
            // Vẫn hiển thị 0 CB ở giữa
            if (centerEl) centerEl.innerHTML = `<span class="donut-ct-num">0</span><span class="donut-ct-label">CB</span>`;
            return;
        }

        this._chartSeverity = makeChart(
            ['Cảnh Giác', 'Nguy Hiểm', 'Khẩn Cấp'],
            [warn, crit, emerg],
            ['#fbbf24', '#ff8c42', '#ef4444']
        );

        // Custom HTML legend
        if (leg) {
            const pct = v => total > 0 ? Math.round(v / total * 100) : 0;
            leg.innerHTML = `
                <div class="donut-leg-item"><span class="donut-dot" style="background:#fbbf24"></span><span>Cảnh Giác</span><strong>${warn} <small>(${pct(warn)}%)</small></strong></div>
                <div class="donut-leg-item"><span class="donut-dot" style="background:#ff8c42"></span><span>Nguy Hiểm</span><strong>${crit} <small>(${pct(crit)}%)</small></strong></div>
                <div class="donut-leg-item"><span class="donut-dot" style="background:#ef4444"></span><span>Khẩn Cấp</span><strong>${emerg} <small>(${pct(emerg)}%)</small></strong></div>
            `;
        }

        // Số tổng ở giữa donut
        if (centerEl) {
            centerEl.innerHTML = `<span class="donut-ct-num">${total}</span><span class="donut-ct-label">CB</span>`;
        }
    },

    _buildTodayDistribution(monthlyDist) {
        const canvas = EL.chartDaily; if (!canvas) return;
        this._chartToday = ChartFactory.destroy(this._chartToday);

        // 24 cột (1 cột/giờ), nhãn giờ chẵn, dùng data tháng
        const labels = [];
        const fire   = new Array(24).fill(0);
        const smoke  = new Array(24).fill(0);
        for (let h = 0; h < 24; h++) labels.push(`${String(h).padStart(2,'0')}h`);

        monthlyDist.forEach(r => {
            const h = parseInt(r.hour, 10);
            if (h >= 0 && h < 24) {
                fire[h]  += r.fire  || 0;
                smoke[h] += r.smoke || 0;
            }
        });

        // Màu đồng nhất cho mọi cột (không làm đậm/nhạt riêng giờ cao điểm)
        const fireBg  = 'rgba(255,77,42,0.9)';
        const smokeBg = 'rgba(251,191,36,0.85)';

        // Sub-title: lấy từ label bộ lọc đang chọn (đã set từ load())
        const subEl = document.getElementById('dashTodayDate');
        if (subEl && EL.dashPeriodLabel) subEl.textContent = EL.dashPeriodLabel.textContent;

        // Đổi title chart theo period
        const hourTitleEl = document.getElementById('dashHourChartTitle');
        if (hourTitleEl) {
            if (this._period === 'current_year')  hourTitleEl.textContent = 'Phân Bố Theo Giờ (Năm)';
            else if (this._period === 'all_time') hourTitleEl.textContent = 'Phân Bố Theo Giờ (Tổng)';
            else                                  hourTitleEl.textContent = 'Phân Bố Theo Giờ (Tháng)';
        }

        this._chartToday = new Chart(canvas, {
            type: 'bar',
            data: { labels, datasets: [
                { label: 'Lửa',  data: fire,  backgroundColor: fireBg,  borderRadius: 3, borderSkipped: false, stack: 's' },
                { label: 'Khói', data: smoke, backgroundColor: smokeBg, borderRadius: 3, borderSkipped: false, stack: 's' }
            ]},
            options: {
                responsive: true, maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { position: 'top' },
                    tooltip: { mode: 'index', intersect: false }
                },
                scales: {
                    x: {
                        grid: { color: ChartFactory.G }, stacked: true,
                        ticks: {
                            autoSkip: false, maxRotation: 0,
                            callback: (val, idx) => idx % 2 === 0 ? labels[idx] : '',
                            color: '#94A3B8'
                        }
                    },
                    y: { grid: { color: ChartFactory.G }, beginAtZero: true, stacked: true, ticks: { stepSize: 1 } }
                }
            }
        });
    },

    _buildMonthlySummary(mc) {
        if (!mc || !mc.current_month) return;
        const cur  = mc.current_month || {};
        const prev = mc.prev_month    || {};
        const setEl = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };

        // Xác định ngữ cảnh theo period để đổi label phù hợp
        const isYear    = this._period === 'current_year';
        const isAllTime = this._period === 'all_time';
        const isMonthBased = !isYear && !isAllTime;

        // Tiêu đề phụ card (góc phải)
        const monthNameEl = document.getElementById('dashMonthName');
        if (monthNameEl) {
            if (isYear || isAllTime) {
                // month_name từ backend đã là "Năm 2026" hoặc "Tất Cả"
                monthNameEl.textContent = mc.month_name || '';
            } else {
                monthNameEl.textContent = mc.month_name ? `Tháng ${mc.month_name}` : '';
            }
        }

        // Tiêu đề chính card
        const cardTitleEl = document.getElementById('dashMonthCardTitle');
        if (cardTitleEl) {
            if (isYear)                             cardTitleEl.textContent = 'Tổng Quan Năm Nay';
            else if (isAllTime)                     cardTitleEl.textContent = 'Tổng Quan Tổng Thể';
            else if (this._period === 'prev_month') cardTitleEl.textContent = 'Tổng Quan Tháng Trước';
            else if (this._period === 'custom_month') cardTitleEl.textContent = 'Tổng Quan Tháng Đã Chọn';
            else                                    cardTitleEl.textContent = 'Tổng Quan Tháng Này';
        }

        // Label dòng 1: "Cảnh Báo Tháng Này" / "Cảnh Báo Năm Nay" / "Tổng Cảnh Báo"
        const labelRow1 = document.querySelector('.monthly-label:first-of-type') ||
                          document.querySelector('.info-rows .monthly-row-main:first-child .monthly-label');
        if (labelRow1) {
            if (isYear)                             labelRow1.textContent = 'Cảnh Báo Năm Nay';
            else if (isAllTime)                     labelRow1.textContent = 'Tổng Cảnh Báo';
            else if (this._period === 'prev_month') {
                const mn = mc.month_name || '';
                labelRow1.textContent = mn ? `Cảnh Báo Tháng ${mn}` : 'Cảnh Báo Tháng Trước';
            }
            else if (this._period === 'custom_month') {
                const mn = mc.month_name || '';
                labelRow1.textContent = mn ? `Cảnh Báo Tháng ${mn}` : 'Cảnh Báo Tháng Đã Chọn';
            } else                                  labelRow1.textContent = 'Cảnh Báo Tháng Này';
        }

        // Label dòng 2: "Giờ Cao Điểm (Tháng)" / "Giờ Cao Điểm (Năm)" / "Giờ Cao Điểm"
        const labelRow2 = document.querySelector('.info-rows .monthly-row-main:last-child .monthly-label');
        if (labelRow2) {
            if (isYear)        labelRow2.textContent = 'Giờ Cao Điểm (Năm)';
            else if (isAllTime) labelRow2.textContent = 'Giờ Cao Điểm';
            else               labelRow2.textContent = 'Giờ Cao Điểm (Tháng)';
        }

        // Tổng cảnh báo
        const curT  = cur.total  || 0;
        const prevT = prev.total || 0;
        const diff  = curT - prevT;
        setEl('dashMonthTotal', curT);

        // Badge xu hướng
        const badgeEl = document.getElementById('dashMonthBadge');
        if (badgeEl) {
            badgeEl.className = 'monthly-badge-text';
            if (isAllTime) {
                // Không có so sánh → ẩn badge
                badgeEl.textContent = '';
                badgeEl.style.color = '';
            } else if (isYear) {
                // So sánh với năm trước
                const prevName = mc.prev_month_name || 'năm trước';
                if (prevT === 0 && curT === 0) {
                    badgeEl.textContent = '';
                    badgeEl.style.color = '';
                } else if (prevT === 0) {
                    badgeEl.textContent = 'Lần cảnh báo';
                    badgeEl.style.color = '';
                } else if (diff > 0) {
                    badgeEl.textContent = `↑ +${diff} so với ${prevName}`;
                    badgeEl.style.color = 'var(--fire-400)';
                } else if (diff < 0) {
                    badgeEl.textContent = `↓ ${Math.abs(diff)} so với ${prevName}`;
                    badgeEl.style.color = '#4ade80';
                } else {
                    badgeEl.textContent = `= so với ${prevName}`;
                    badgeEl.style.color = '';
                }
            } else {
                const prevName = mc.prev_month_name ? `T.${parseInt(mc.prev_month_name)}` : 'tháng trước';
                if (prevT === 0 && curT === 0) {
                    badgeEl.textContent = '';
                    badgeEl.style.color = '';
                } else if (prevT === 0) {
                    badgeEl.textContent = 'Mới tháng này';
                    badgeEl.style.color = '';
                } else if (diff > 0) {
                    badgeEl.textContent = `↑ +${diff} so với ${prevName}`;
                    badgeEl.style.color = 'var(--fire-400)';
                } else if (diff < 0) {
                    badgeEl.textContent = `↓ ${Math.abs(diff)} so với ${prevName}`;
                    badgeEl.style.color = '#4ade80';
                } else {
                    badgeEl.textContent = `= so với ${prevName}`;
                    badgeEl.style.color = '';
                }
            }
        }

        // Sub-line: thống kê kỳ trước (ẩn khi xem tất cả thời gian)
        const deltaEl = document.getElementById('dashMonthDelta');
        if (deltaEl) {
            if (isAllTime || prevT === 0) {
                deltaEl.textContent = '';
            } else if (isYear) {
                const prevName2 = mc.prev_month_name || 'Năm trước';
                deltaEl.textContent = `${prevName2}: ${prevT} CB`;
            } else {
                const prevName2 = mc.prev_month_name ? `T.${parseInt(mc.prev_month_name)}` : 'Tháng trước';
                deltaEl.textContent = `${prevName2}: ${prevT} CB`;
            }
        }

        // Giờ cao điểm
        const ph = mc.peak_hour;
        setEl('dashMonthPeak', ph != null
            ? `${String(ph).padStart(2,'0')}:00 – ${String(ph+1).padStart(2,'0')}:00`
            : 'Chưa có');
    },
};

/* ═══════════════════════════════════════════════════════════════════════════
   HISTORY — AbortController, search debounce
═══════════════════════════════════════════════════════════════════════════ */
const History = {
    currentPage: 1, totalPages: 1, _hasLoaded: false,
    _abort: null,

    _initialized: false,

    init() {
        // Guard: chỉ gắn event listener 1 lần, tránh duplicate khi gọi nhiều lần
        if (this._initialized) return;
        this._initialized = true;

        EL.btnHistoryRefresh?.addEventListener('click', () => this.load(1, true));
        EL.btnPrevPage?.addEventListener('click', () => { if (this.currentPage > 1) this.load(this.currentPage - 1, false); });
        EL.btnNextPage?.addEventListener('click', () => { if (this.currentPage < this.totalPages) this.load(this.currentPage + 1, false); });
        EL.historySearch?.addEventListener('input', debounce(() => this.load(1, true), 450));
        EL.historyLevelFilter?.addEventListener('change', () => this.load(1, true));
        if (EL.btnModalClose) EL.btnModalClose.addEventListener('click', () => EL.imgModal?.classList.add('hidden'));
        EL.imgModal?.addEventListener('click', e => { if (e.target === EL.imgModal) EL.imgModal.classList.add('hidden'); });
        document.addEventListener('keydown', e => { if (e.key === 'Escape' && EL.imgModal && !EL.imgModal.classList.contains('hidden')) EL.imgModal.classList.add('hidden'); });
    },

    async load(page = 1, showSpinner = false) {
        this.currentPage = page;
        this._abort?.abort();
        this._abort = new AbortController();

        const search = EL.historySearch?.value.trim() || '';
        const level  = EL.historyLevelFilter?.value || 'all';
        const params = new URLSearchParams({ page, limit: 20 });
        if (search)         params.set('search',   search);
        if (level !== 'all') params.set('priority', level);

        // Chỉ hiển thị spinner khi chưa từng tải lần nào hoặc người dùng chủ động bấm Làm Mới / Lọc
        if (EL.historyTableBody && (!this._hasLoaded || showSpinner)) {
            EL.historyTableBody.innerHTML = '<tr><td colspan="8" class="table-empty"><div class="spinner" style="margin:auto"></div></td></tr>';
        }

        try {
            const res = await fetch('/api/db/alerts?' + params, { signal: this._abort.signal, cache: 'no-store' });
            if (!res.ok) return;
            const data = await res.json();
            this.totalPages = data.pages || 1;
            this._render(data.alerts || []);
            this._hasLoaded = true;
            setText(EL.historyTotal, `${data.total} cảnh báo`);
            setText(EL.pageInfo, `Trang ${data.page} / ${this.totalPages}`);
            if (EL.btnPrevPage) EL.btnPrevPage.disabled = page <= 1;
            if (EL.btnNextPage) EL.btnNextPage.disabled = page >= this.totalPages;
        } catch (e) { if (e.name !== 'AbortError') Log.add('error', `Lịch sử: ${e.message}`); }
    },

    _render(alerts) {
        const body = EL.historyTableBody; if (!body) return;
        if (!alerts.length) {
            body.innerHTML = '<tr><td colspan="9" class="table-empty"><span class="material-symbols-outlined">notifications_none</span><span>Không có dữ liệu</span></td></tr>';
            return;
        }
        const TMAP  = { fire:'Lửa', smoke:'Khói', fire_and_smoke:'Lửa & Khói' };
        const PCLS  = { warning:'priority-warning', critical:'priority-critical', emergency:'priority-emergency' };
        const PLBL  = { warning:'Cảnh giác', critical:'Nguy hiểm', emergency:'Khẩn cấp' };
        const frag = document.createDocumentFragment();
        const isMulti = this._multiSelect;
        alerts.forEach(a => {
            const fn = a.image_path ? a.image_path.split(/[\\/]/).pop() : '';
            let srcInfo = '';
            if (a.source_mode) {
                const sm = String(a.source_mode).trim();
                let displaySource = '';
                if (sm.startsWith('video')) {
                    displaySource = 'Video';
                } else if (sm.startsWith('webcam') || sm.startsWith('camera')) {
                    const parts = sm.split(':');
                    const camName = parts.length > 1 ? parts.slice(1).join(':').trim() : '';
                    displaySource = camName || 'Camera';
                } else {
                    displaySource = sm;
                }
                if (displaySource) {
                    srcInfo = `<div style="font-size:0.7rem;color:var(--color-muted-fg);margin-top:3px;display:flex;align-items:center;gap:3px;"><span class="material-symbols-outlined" style="font-size:12px;width:12px;height:12px;">videocam</span><span>${displaySource}</span></div>`;
                }
            }
            const tr = document.createElement('tr');
            tr.dataset.id = a.id;
            tr.innerHTML = `
                <td class="col-check${isMulti ? '' : ' hidden'}"><input type="checkbox" class="row-check" data-id="${a.id}"></td>
                <td style="font-family:var(--font-mono);font-size:.75rem;white-space:nowrap">${a.date_str||''} ${a.time_str||''}</td>
                <td style="white-space:nowrap">${TMAP[a.alert_type]||a.alert_type}</td>
                <td><span class="priority-badge ${PCLS[a.priority]||''}">${PLBL[a.priority]||a.priority}</span></td>
                <td style="max-width:200px;word-break:break-word;overflow-wrap:anywhere">${a.message}${srcInfo}</td>
                <td style="font-family:var(--font-mono);text-align:center">${a.fire_count}</td>
                <td style="font-family:var(--font-mono);text-align:center">${a.smoke_count}</td>
                <td>${fn ? `<img class="img-thumb" src="/api/alert_image/${encodeURIComponent(fn)}" loading="lazy" alt="Ảnh cảnh báo" onclick="History._modal('${encodeURIComponent(fn)}','${a.message.replace(/'/g,"\\'")}')">` : '<span style="color:var(--color-muted);font-size:.72rem">—</span>'}</td>
                <td><button class="btn-icon-sm del-btn" data-id="${a.id}" aria-label="Xóa cảnh báo ${a.id}"><span class="material-symbols-outlined">delete</span></button></td>`;

            // Long-press trên nút xóa → bật multi-select
            const delBtn = tr.querySelector('.del-btn');
            let pressTimer = null;
            const startPress = () => {
                pressTimer = setTimeout(() => {
                    pressTimer = null;
                    History._enterMultiSelect(a.id);
                }, 600);
            };
            const cancelPress = () => { if (pressTimer !== null) { clearTimeout(pressTimer); pressTimer = null; } };
            const doRelease = () => {
                if (pressTimer !== null) {
                    clearTimeout(pressTimer);
                    pressTimer = null;
                    if (!History._multiSelect) {
                        History._del(a.id);
                    } else {
                        const cb = tr.querySelector('.row-check');
                        if (cb) { cb.checked = !cb.checked; History._onRowCheck(cb); }
                    }
                }
            };
            delBtn.addEventListener('mousedown', startPress);
            delBtn.addEventListener('touchstart', startPress, { passive: true });
            delBtn.addEventListener('mouseup', doRelease);
            delBtn.addEventListener('touchend', doRelease);
            delBtn.addEventListener('mouseleave', cancelPress);
            delBtn.addEventListener('touchcancel', cancelPress);

            // Checkbox change
            const cbEl = tr.querySelector('.row-check');
            if (cbEl) cbEl.addEventListener('change', () => History._onRowCheck(cbEl));

            // Click vao hang de toggle checkbox (khi o che do multi-select)
            tr.addEventListener('click', (e) => {
                if (!History._multiSelect) return;
                // Neu click vao del-btn, checkbox, hoac anh thi bo qua (da xu ly rieng)
                if (e.target.closest('.del-btn') || e.target.classList.contains('row-check') || e.target.classList.contains('img-thumb')) return;
                const cb2 = tr.querySelector('.row-check');
                if (cb2) { cb2.checked = !cb2.checked; History._onRowCheck(cb2); }
            });
            // Con tro row trong multi-select
            tr.style.cursor = History._multiSelect ? 'pointer' : '';

            frag.appendChild(tr);
        });
        body.innerHTML = ''; body.appendChild(frag);
    },

    // ── Multi-select state ──
    _multiSelect: false,
    _selectedIds: new Set(),

    _enterMultiSelect(firstId) {
        this._multiSelect = true;
        this._selectedIds = new Set();
        // Hien cot checkbox
        document.querySelectorAll('.col-check').forEach(el => el.classList.remove('hidden'));
        // Hien toolbar (Tat ca / Xoa / Huy)
        const toolbar = document.getElementById('multiSelectToolbar');
        if (toolbar) toolbar.classList.remove('hidden');
        // Bat cursor pointer tren toan hang
        document.querySelector('.alerts-table')?.classList.add('multi-active');
        // Vo hieu Xoa cho den khi co gi duoc chon
        const btnSel = document.getElementById('btnDeleteSelected');
        if (btnSel) btnSel.disabled = true;
        // Tu tick checkbox dong duoc long-press dau tien
        if (firstId) {
            const cb = document.querySelector(`.row-check[data-id="${firstId}"]`);
            if (cb) { cb.checked = true; this._onRowCheck(cb); }
        }
    },

    _exitMultiSelect() {
        this._multiSelect = false;
        this._selectedIds = new Set();
        // An cot checkbox
        document.querySelectorAll('.col-check').forEach(el => el.classList.add('hidden'));
        // An toolbar
        const toolbar = document.getElementById('multiSelectToolbar');
        if (toolbar) toolbar.classList.add('hidden');
        // Tat cursor pointer
        document.querySelector('.alerts-table')?.classList.remove('multi-active');
        // Reset hien thi historyTotal
        const tot = document.getElementById('historyTotal');
        if (tot && tot.dataset.base) { tot.textContent = tot.dataset.base; delete tot.dataset.base; }
    },

    _onRowCheck(cb) {
        const id = parseInt(cb.dataset.id);
        if (cb.checked) this._selectedIds.add(id);
        else this._selectedIds.delete(id);
        // Cap nhat trang thai nut Xoa
        const btnSel = document.getElementById('btnDeleteSelected');
        if (btnSel) btnSel.disabled = this._selectedIds.size === 0;
        // Hien so da chon tren dong historyTotal
        const tot = document.getElementById('historyTotal');
        if (tot && this._multiSelect) {
            if (!tot.dataset.base) tot.dataset.base = tot.textContent;
            tot.textContent = this._selectedIds.size > 0
                ? `${tot.dataset.base} • Đã chọn ${this._selectedIds.size}`
                : tot.dataset.base;
        }
    },

    _toggleAll(checked) {
        document.querySelectorAll('.row-check').forEach(cb => {
            cb.checked = checked;
            this._onRowCheck(cb);
        });
    },

    async _deleteSelected() {
        const ids = [...this._selectedIds];
        if (!ids.length) return;
        if (!confirm(`Xóa ${ids.length} cảnh báo đã chọn?`)) return;
        try {
            const res = await fetch('/api/db/alerts/batch_delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ids })
            });
            const d = await res.json();
            if (d.success) {
                Toast.show(`Đã xóa ${d.deleted} cảnh báo`, 'success');
                this._exitMultiSelect();
                this.load(1, true);
                Dashboard._hasLoaded = false; Dashboard._lastSig = '';
                Stats._fetchAlerts(true);
            }
        } catch { Toast.show('Lỗi khi xóa', 'error'); }
    },

    async _deleteAll() {
        if (!confirm('Xóa toàn bộ cảnh báo? Hành động này không thể hoàn tác!')) return;
        try {
            const res = await fetch('/api/db/alerts', { method: 'DELETE' });
            const d = await res.json();
            if (d.success) {
                Toast.show(`Đã xóa ${d.deleted} cảnh báo`, 'success');
                this.load(1, true);
                Dashboard._hasLoaded = false; Dashboard._lastSig = '';
                Stats._fetchAlerts(true);
            }
        } catch { Toast.show('Lỗi khi xóa tất cả', 'error'); }
    },

    _modal(fn, caption) {
        if (!EL.imgModal || !EL.modalImg) return;
        EL.modalImg.src = `/api/alert_image/${fn}`;
        setText(EL.modalCaption, decodeURIComponent(caption));
        EL.imgModal.classList.remove('hidden');
    },

    async _del(id) {
        if (!confirm('Xóa cảnh báo này?')) return;
        try {
            const res = await fetch(`/api/db/alerts/${id}`, { method: 'DELETE' });
            const d = await res.json();
            if (d.success) {
                Toast.show('Đã xóa cảnh báo', 'success');
                this.load(this.currentPage);
                Dashboard._hasLoaded = false; Dashboard._lastSig = '';
                Stats._fetchAlerts(true);
            }
        } catch { Toast.show('Lỗi khi xóa', 'error'); }
    }
};

/* ═══════════════════════════════════════════════════════════════════════════
   SETTINGS
═══════════════════════════════════════════════════════════════════════════ */
const Settings = {
    _timers: {}, _loaded: false,
    _tgHasToken: false, _tgTokenMasked: '', _tgSavedChatId: '', _tgPendingClear: false, _tgTokenVisible: false,

    _initialized: false,

    init() {
        // Guard: chỉ gắn event listener 1 lần, tránh duplicate khi gọi nhiều lần
        if (this._initialized) return;
        this._initialized = true;

        const sliders = [
            ['confFireSlider',  'confFireValue',  v => v.toFixed(2), 'conf_fire'],
            ['confSmokeSlider', 'confSmokeValue', v => v.toFixed(2), 'conf_smoke'],
            ['iouSlider',       'iouValue',       v => v.toFixed(2), 'iou_threshold'],
            ['cooldownSlider',  'cooldownValue',  v => `${v}s`,      'alert_cooldown'],
        ];
        sliders.forEach(([sid, vid, fmt, key]) => {
            const sl = EL[sid]; const vl = EL[vid]; if (!sl) return;
            sl.addEventListener('input', () => {
                const v = parseFloat(sl.value);
                setText(vl, fmt(v));
                clearTimeout(this._timers[key]);
                this._timers[key] = setTimeout(() => this._save({ [key]: v }), 800);
            });
        });

        EL.btnSaveDetection?.addEventListener('click', () => {
            this._save({
                conf_fire:      parseFloat(EL.confFireSlider?.value  || 0.4),
                conf_smoke:     parseFloat(EL.confSmokeSlider?.value || 0.4),
                iou_threshold:  parseFloat(EL.iouSlider?.value       || 0.45),
                alert_cooldown: parseInt  (EL.cooldownSlider?.value  || 30),
            }, true);
        });

        // Toggle hiện / ẩn Bot Token đang nhập (dùng CSS mask, không dùng type=password để tránh Google Password Manager)
        EL.btnToggleTgToken?.addEventListener('click', () => {
            const inp = EL.tgTokenInput;
            if (!inp) return;
            const val = inp.value;
            // Nếu ô đang giữ nguyên chuỗi mask từ server (không có raw token trên client)
            if (this._tgHasToken && val === this._tgTokenMasked) {
                Toast.show('Token đã lưu được bảo mật — nhập token mới để thay thế', 'info');
                return;
            }
            this._tgTokenVisible = !this._tgTokenVisible;
            this._applyTgMask();
        });

        // Khi focus vào ô đang hiển thị mask API key -> bôi đen toàn bộ để dán đè dễ dàng
        EL.tgTokenInput?.addEventListener('focus', () => {
            const inp = EL.tgTokenInput;
            if (inp && this._tgHasToken && inp.value === this._tgTokenMasked) {
                inp.select();
            }
        });

        // Khi người dùng gõ hoặc xóa trong ô Bot Token -> cập nhật mask CSS & trạng thái xóa tạm
        EL.tgTokenInput?.addEventListener('input', () => {
            const val = EL.tgTokenInput?.value || '';
            if (this._tgHasToken && val === '') {
                this._tgPendingClear = true;
            } else if (val !== this._tgTokenMasked) {
                this._tgPendingClear = false;
            }
            this._applyTgMask();
        });

        // Xóa token tạm trên form (chỉ áp dụng khi bấm Lưu Cấu Hình Telegram)
        EL.btnClearTgToken?.addEventListener('click', () => {
            this._tgPendingClear = true;
            this._tgTokenVisible = false;
            if (EL.tgTokenInput) {
                EL.tgTokenInput.value = '';
                EL.tgTokenInput.placeholder = '';
            }
            this._applyTgMask();
            EL.btnClearTgToken?.classList.add('hidden');
        });

        // Lưu cấu hình Telegram (Bot Token + Chat ID)
        EL.btnSaveTelegram?.addEventListener('click', () => this.saveTelegram());

        // Camera name — lưu vĩnh cửu theo chuẩn Milestone/Avigilon
        document.getElementById('btnSaveCameraName')?.addEventListener('click', () => {
            const inp = document.getElementById('cameraNameInput');
            const name = (inp?.value || '').trim();
            this._save({ camera_name: name }, true);
            // Áp dụng ngay cho webcam_mgr qua server
            fetch('/api/set_camera_name', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name, camera_name: name })
            }).then(() => {
                if (Monitor.mode === 'webcam' && Monitor.webcamStreaming) {
                    setText(EL.monitorSubtitle, 'Đang giám sát: Camera');
                }
            }).catch(() => {});
        });

        EL.btnTestTg?.addEventListener('click', () => this.testTg());
    },

    _applyTgMask() {
        const inp = EL.tgTokenInput;
        if (!inp) return;
        const val = inp.value;
        const isServerMask = this._tgHasToken && val === this._tgTokenMasked;
        // Chỉ che bằng dấu chấm khi người dùng nhập token mới và đang ở chế độ ẩn; chuỗi mask từ server giữ nguyên dạng ••••••xxxx
        const shouldMask = Boolean(val) && !isServerMask && !this._tgTokenVisible;
        inp.classList.toggle('token-masked', shouldMask);
        const ic = EL.btnToggleTgToken?.querySelector('.material-symbols-outlined');
        if (ic) setText(ic, this._tgTokenVisible && !isServerMask ? 'visibility_off' : 'visibility');
    },

    _syncTgTokenUI() {
        if (EL.tgTokenInput) {
            if (this._tgPendingClear) {
                EL.tgTokenInput.value = '';
                EL.tgTokenInput.placeholder = 'Token sẽ bị xóa — bấm Lưu để xác nhận';
            } else if (this._tgHasToken) {
                EL.tgTokenInput.value = this._tgTokenMasked;
                EL.tgTokenInput.placeholder = 'Nhập Bot Token mới để thay đổi...';
            } else {
                EL.tgTokenInput.value = '';
                EL.tgTokenInput.placeholder = 'Nhập Bot Token từ @BotFather...';
            }
        }
        this._tgTokenVisible = false;
        this._applyTgMask();
        EL.btnClearTgToken?.classList.toggle('hidden', !this._tgHasToken || this._tgPendingClear);
    },

    async saveTelegram(toast = true) {
        const rawTok = (EL.tgTokenInput?.value || '').trim();
        const isUnchangedMask = this._tgHasToken && rawTok === this._tgTokenMasked;
        const newToken = isUnchangedMask ? '' : rawTok;
        const willClear = this._tgPendingClear || (this._tgHasToken && rawTok === '');
        const chatId = (EL.tgChatIdInput?.value || '').trim();
        const effectiveHasToken = Boolean(newToken) || (this._tgHasToken && !willClear);

        if (chatId && !effectiveHasToken) {
            Toast.show('Vui lòng nhập Bot Token trước khi lưu', 'warning');
            EL.tgTokenInput?.focus();
            return false;
        }
        const payload = { telegram_chat_id: chatId };
        if (newToken) {
            payload.telegram_token = newToken;
        } else if (willClear) {
            payload.clear_telegram_token = true;
        }

        const d = await this._save(payload, toast);
        if (!d?.success) return false;

        this._tgPendingClear = false;
        this._tgHasToken = Boolean(d.telegram_has_token);
        this._tgTokenMasked = d.telegram_token_masked || '';
        this._tgSavedChatId = chatId;
        this._syncTgTokenUI();
        Stats.fetch();
        return true;
    },

    async load(force = false) {
        if (!force && this._loaded) return;
        try {
            const res = await fetch('/api/db/settings', { cache: 'no-store' });
            if (!res.ok) return;
            const { settings } = await res.json();
            const map = [
                ['confFireSlider',  'confFireValue',  'conf_fire',      v => parseFloat(v).toFixed(2)],
                ['confSmokeSlider', 'confSmokeValue', 'conf_smoke',     v => parseFloat(v).toFixed(2)],
                ['iouSlider',       'iouValue',       'iou_threshold',  v => parseFloat(v).toFixed(2)],
                ['cooldownSlider',  'cooldownValue',  'alert_cooldown', v => `${v}s`],
            ];
            map.forEach(([sid, vid, key, fmt]) => {
                if (settings[key] && EL[sid]) { EL[sid].value = settings[key]; setText(EL[vid], fmt(settings[key])); }
            });
            // Telegram config: reset thay đổi chưa lưu và khôi phục đúng trạng thái từ server
            this._tgPendingClear = false;
            this._tgHasToken = Boolean(settings.telegram_has_token);
            this._tgTokenMasked = settings.telegram_token_masked || '';
            this._tgSavedChatId = settings.telegram_chat_id || '';
            if (EL.tgChatIdInput) EL.tgChatIdInput.value = this._tgSavedChatId;
            this._syncTgTokenUI();
            // Hiện tên camera đã lưu
            const camInp = document.getElementById('cameraNameInput');
            if (camInp && settings.camera_name) camInp.value = settings.camera_name;
            // Đồng bộ ngay Cooldown hiển thị trong thẻ Telegram
            if (settings.alert_cooldown && EL.tgCooldown) {
                setText(EL.tgCooldown, `${settings.alert_cooldown}s`);
            }
            this._loaded = true;
        } catch {}
    },

    async _save(payload, toast = false) {
        try {
            const res = await fetch('/api/db/settings', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) });
            const d = await res.json();
            if (toast) Toast.show(d.success ? 'Đã lưu cài đặt!' : 'Lỗi lưu cài đặt', d.success ? 'success' : 'error');
            if (d.success) {
                // Đồng bộ ngay Cooldown hiển thị trong thẻ Telegram nếu có thay đổi cooldown
                if (payload.alert_cooldown && EL.tgCooldown) {
                    setText(EL.tgCooldown, `${payload.alert_cooldown}s`);
                }
            }
            return d;
        } catch { if (toast) Toast.show('Lỗi kết nối', 'error'); return null; }
    },

    async testTg() {
        const btn = EL.btnTestTg; if (!btn) return;
        const pendingTok = (EL.tgTokenInput?.value || '').trim();
        const tokChanged = pendingTok !== (this._tgHasToken ? this._tgTokenMasked : '');
        const pendingCid = (EL.tgChatIdInput?.value || '').trim();
        if (tokChanged || this._tgPendingClear || pendingCid !== this._tgSavedChatId) {
            Toast.show('Vui lòng bấm "Lưu Cấu Hình Telegram" trước khi test', 'warning');
            return;
        }
        btn.disabled = true;
        btn.innerHTML = '<div class="spinner"></div><span>Đang kiểm tra...</span>';
        try {
            const res = await fetch('/api/telegram/test', { method: 'POST' });
            const d = await res.json();
            Toast.show(d.success ? 'Telegram kết nối thành công!' : `Lỗi Telegram: ${d.message}`, d.success ? 'success' : 'error');
            Stats.fetch();
        } catch { Toast.show('Lỗi kết nối server', 'error'); }
        finally { btn.disabled = false; btn.innerHTML = '<span class="material-symbols-outlined">bolt</span><span>Test Kết Nối Telegram</span>'; }
    }
};

/* ── Keyboard Shortcuts ────────────────────────────────────────────────── */
document.addEventListener('keydown', e => {
    const tag = e.target.tagName;
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
    switch (e.key.toUpperCase()) {
        case '1': App.navigate('dashboard'); break;
        case '2': App.navigate('monitor');   break;
        case '3': App.navigate('history');   break;
        case '4': App.navigate('settings');  break;
        case 'V': if (App.current === 'monitor') Monitor.switchMode('video');   break;
        case 'C': if (App.current === 'monitor') Monitor.switchMode('webcam');  break;
        case 'F': Monitor.toggleFullscreen(); break;
    }
});

/* ═══════════════════════════════════════════════════════════════════════════
   BOOT
═══════════════════════════════════════════════════════════════════════════ */
document.addEventListener('DOMContentLoaded', () => {
    // 1. Cache DOM
    cacheDOM();

    // 2. Chart.js globals (FIX: không gán trực tiếp animation object)
    ChartFactory.apply();

    // 3. Khởi tạo các module
    App.init();
    Monitor.init();
    History.init();
    Settings.init();

    // 4. Clock RAF
    startClock();

    // 5. Start polling
    Stats.start();

    // 6. Load data trang đầu (sau 1 frame để DOM paint xong)
    requestAnimationFrame(() => {
        Dashboard.init();   // luôn init để gắn event listener cho filter buttons
        if (App.current === 'dashboard') {
            Dashboard.load(true);
        }
        Settings.load();
    });
});

