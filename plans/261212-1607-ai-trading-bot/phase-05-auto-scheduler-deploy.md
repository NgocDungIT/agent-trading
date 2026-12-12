---
phase: 5
title: "AUTO, scheduler, heartbeat, report, deploy"
status: pending
priority: P2
effort: "2d"
dependencies: [4]
---

# Phase 5: AUTO, scheduler, deploy (Giai đoạn 4 của brief)

## Goal

Bot chạy 24/7 trên Mac, tự chạy sau mỗi lần đóng nến H4, gửi heartbeat mỗi ngày, có `report.py` và README hướng dẫn deploy.

## Requirements

- AUTO: tự vào lệnh khi đã qua rules và risk.
- Scheduler (APScheduler) chạy 1–2 phút sau khi nến H4 đóng, **theo giờ server MT5**. Mỗi symbol xử lý độc lập, một symbol lỗi không làm sập cả vòng chạy. Thị trường đóng cửa (XAU cuối tuần) thì bỏ qua.
- Heartbeat Telegram mỗi ngày: equity, lệnh đang mở, PnL ngày. Thêm cảnh báo khi OAuth token sắp hết hạn (token có hạn 1 năm, ghi ngày tạo token trong config).
- Thêm bảng `closed_trades` vào journal. `report.py` tính winrate, avg R, profit factor, max drawdown, thống kê theo symbol và theo mức confidence.

## Deploy trên Mac (tùy kết quả phase 1)

- **Máy ảo Windows:** máy ảo tự khởi động cùng Mac, Windows tự đăng nhập. Task Scheduler ("At log on", tự chạy lại khi lỗi) khởi động MT5 và bot. Không chạy bot dưới dạng Windows service.
- **Mac:** tắt chế độ ngủ, tự bật lại sau mất điện, tắt cập nhật macOS tự động.
- Cài Claude CLI ở phiên bản cố định và tắt auto-update. Lấy code về bằng `git pull`, `.env` tạo tay trên máy chạy.
- Lên production theo thứ tự: SIGNAL_ONLY trên demo → SEMI_AUTO trên demo trong vài tuần → xem `report.py` → người dùng tự quyết có bật `LIVE_TRADING` hay không.

## Files

- Create: `src/scheduler.py`, `report.py`, `README.md` (cài đặt và deploy từng bước).
- Modify: `src/main.py`, `src/journal.py`, `src/telegram_bot.py`.

## Verification

- `pytest`: tính thời điểm chạy theo giờ server, một symbol lỗi không làm hỏng vòng chạy, các chỉ số của report trên dữ liệu mẫu.
- Chạy 48 giờ liên tục trên demo mà không cần can thiệp tay.
