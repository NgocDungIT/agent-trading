---
phase: 7
title: "AUTO, scheduler, heartbeat, report, deploy"
status: pending
priority: P2
effort: "2d"
dependencies: [6]
---

# Phase 7: AUTO, scheduler, deploy (Giai đoạn 4 của brief)

## Goal

Bot chạy 24/7 trên Mac. Mỗi khi nến H4 đóng, bot tìm setup và quản lý lệnh. Mỗi khi nến D1 đóng, Claude xem lại các lệnh đang mở. Bot gửi heartbeat mỗi ngày, có `report.py` và README hướng dẫn deploy.

## Requirements

- AUTO: tự vào lệnh khi setup đã qua Claude và risk.
- Scheduler (APScheduler), tính giờ **theo giờ server MT5**:
  - 1 đến 2 phút sau khi nến H4 đóng: quản lý lệnh đang mở trước, sau đó mới tìm setup mới.
  - 1 đến 2 phút sau khi nến D1 đóng: Claude xem lại các lệnh đang mở (chỉ tham khảo, gửi qua Telegram).
  - Mỗi symbol xử lý độc lập, một symbol lỗi không làm sập cả vòng chạy. Thị trường đóng cửa (XAU cuối tuần) thì bỏ qua.
- Heartbeat Telegram mỗi ngày: equity, các lệnh đang mở (R hiện tại, SL hiện tại, số ngày đã giữ), PnL ngày. Thêm cảnh báo khi OAuth token sắp hết hạn (token có hạn 1 năm, ghi ngày tạo token trong config).
- `report.py` dùng `src/metrics.py` của phase 4 để tính winrate, avg R, profit factor, max drawdown, thời gian giữ trung bình và tổng swap. Thống kê theo symbol, theo size, và theo verdict của Claude. Có thể so sánh kết quả demo với kết quả backtest trên cùng khoảng thời gian.

## Deploy trên Mac (tùy kết quả phase 1)

- **Máy ảo Windows:** máy ảo tự khởi động cùng Mac, Windows tự đăng nhập. Task Scheduler ("At log on", tự chạy lại khi lỗi) khởi động MT5 và bot. Không chạy bot dưới dạng Windows service.
- **Mac:** tắt chế độ ngủ, tự bật lại sau mất điện, tắt cập nhật macOS tự động.
- Cài Claude CLI ở phiên bản cố định và tắt auto-update. Lấy code về bằng `git pull`. File `.env` tạo tay trên máy chạy.
- Lên production theo thứ tự:
  1. SIGNAL_ONLY trên demo.
  2. SEMI_AUTO trên demo.
  3. Xem `report.py`.
  4. Người dùng tự quyết có bật `LIVE_TRADING` hay không.
- Với kiểu đánh dài hạn chỉ có vài lệnh mỗi tháng, nên chạy demo **ít nhất 2 đến 3 tháng**. Đánh giá bằng cả số liệu demo lẫn backtest, không chỉ dựa vào vài lệnh demo.

## Files

- Create: `src/scheduler.py`, `report.py`, `README.md` (cài đặt và deploy từng bước).
- Modify: `src/main.py`, `src/journal.py`, `src/telegram_bot.py`.

## Verification

- `pytest`: tính thời điểm chạy H4 và D1 theo giờ server, quản lý lệnh chạy trước tìm setup, một symbol lỗi không làm hỏng vòng chạy, các chỉ số của report trên dữ liệu mẫu.
- Chạy 48 giờ liên tục trên demo mà không cần can thiệp tay.
