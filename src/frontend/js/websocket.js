/**
 * FireWatch AI — WebSocket Real-time Module
 * Kết nối ws://localhost:8000/ws/alerts
 * Nhận sự kiện: alert, stats_update, connection
 * Auto-reconnect với exponential backoff
 */
const WS = {
    _ws: null,
    _reconnectDelay: 1000,
    _maxDelay: 30000,
    _pingInterval: null,

    connect() {
        const url = `ws://${location.host}/ws/alerts`;
        try {
            this._ws = new WebSocket(url);
            this._ws.onopen    = () => this._onOpen();
            this._ws.onmessage = (e) => this._onMessage(e);
            this._ws.onclose   = (e) => this._onClose(e);
            this._ws.onerror   = (e) => console.warn('[WS] Error', e);
        } catch(e) { this._scheduleReconnect(); }
    },

    _onOpen() {
        console.log('[WS] Connected');
        this._reconnectDelay = 1000;
        // Ping mỗi 20s để giữ kết nối
        this._pingInterval = setInterval(() => {
            if (this._ws?.readyState === WebSocket.OPEN)
                this._ws.send('ping');
        }, 20000);
        // Thông báo app đã online
        if (typeof Stats !== 'undefined') Stats._setOnline(true);
    },

    _onMessage(event) {
        try {
            const data = JSON.parse(event.data);
            switch(data.type) {
                case 'alert':
                    // 1. Thêm ngay lập tức vào danh sách Cảnh Báo Phiên Này & tăng ô Cảnh Báo bên Monitor
                    if (typeof Monitor !== 'undefined') {
                        Monitor.addSessionAlert(data);
                    }
                    // 2. Cập nhật số badge trên sidebar Lịch Sử
                    const navBadge = document.getElementById('navAlertCount');
                    if (navBadge) {
                        const cur = parseInt(navBadge.textContent) || 0;
                        navBadge.textContent = cur + 1;
                    }
                    // 3. Trigger nạp thêm alerts cho Dashboard & History (sẽ tự động ghi Log hệ thống chuẩn 1 lần duy nhất)
                    if (typeof Stats !== 'undefined') {
                        Stats._lastAlertCount++;
                        Stats._fetchAlerts();
                    }
                    // 4. Chỉ hiển thị Toast cảnh báo nếu người dùng đang ở tab khác (Dashboard, Lịch Sử, Cài Đặt)
                    // và có cooldown 15s để không spam thông báo
                    const now = Date.now();
                    if (typeof Toast !== 'undefined' && typeof App !== 'undefined' && App.current !== 'monitor') {
                        if (!this._lastAlertToastTime || now - this._lastAlertToastTime > 15000) {
                            this._lastAlertToastTime = now;
                            Toast.show(`🔥 ${data.message}`, 'error', 3500);
                        }
                    }
                    if (typeof History !== 'undefined') History._hasLoaded = false;
                    // Cập nhật Dashboard realtime ngay nếu đang mở, ngược lại đánh dấu cần reload khi chuyển tab
                    if (typeof Dashboard !== 'undefined') {
                        if (typeof App !== 'undefined' && App.current === 'dashboard') {
                            Dashboard.refreshRealtime();
                        } else {
                            Dashboard._hasLoaded = false;
                            Dashboard._lastSig = '';
                        }
                    }
                    break;
                case 'stats':
                    // Cập nhật stats realtime (không cần polling)
                    if (typeof Stats !== 'undefined' && Stats.data) {
                        Object.assign(Stats.data, data.payload);
                        Stats._updateUI();
                    }
                    break;
                case 'connection':
                    if (typeof Stats !== 'undefined') Stats._setOnline(data.status === 'ok');
                    break;
            }
        } catch(e) { /* ignore non-JSON */ }
    },

    _onClose(event) {
        clearInterval(this._pingInterval);
        if (typeof Stats !== 'undefined') Stats._setOnline(false);
        console.log(`[WS] Closed (${event.code}). Reconnect in ${this._reconnectDelay}ms`);
        this._scheduleReconnect();
    },

    _scheduleReconnect() {
        setTimeout(() => this.connect(), this._reconnectDelay);
        this._reconnectDelay = Math.min(this._reconnectDelay * 2, this._maxDelay);
    },

    send(data) {
        if (this._ws?.readyState === WebSocket.OPEN)
            this._ws.send(JSON.stringify(data));
    },

    resetCooldown() {
        this._lastAlertToastTime = 0;
    }
};

// Khởi động kết nối khi DOM sẵn sàng
document.addEventListener('DOMContentLoaded', () => WS.connect());
