---
title: "Biến thể H1 của chiến lược nhịp hồi: backtest trước, demo sau"
description: "Dời thang khung của chiến lược phương án C xuống một bậc (D1/H4 → H4 → H1) và backtest trên lịch sử H1 của Exness demo."
status: completed
priority: P2
effort: 0.5d
branch: feat/h1-variant
tags: [feature, backtest, trading, experimental]
blockedBy: []
blocks: []
created: 2026-12-13
---

# Biến thể H1 của chiến lược nhịp hồi

## Bối cảnh

Người dùng muốn đánh demo ở khung H1 để có nhiều dữ liệu hơn (2026-12-13). Thứ tự đã chốt: chờ phase 4 của [plan chính](../261212-1607-ai-trading-bot/plan.md) xong, backtest biến thể H1 trước, chiến lược nào backtest đạt mới đưa lên demo. Phần đặt lệnh demo cần risk và executor của phase 6, nên nằm ngoài plan này.

## Phạm vi

Giữ nguyên toàn bộ luật của phương án C, chỉ dời thang khung xuống một bậc:

| Vai trò | Bản gốc | Biến thể H1 |
|---|---|---|
| Xu hướng lớn (size 100% hoặc 50%) | W1 | D1 |
| Xu hướng và nhịp hồi | D1 | H4 |
| Kích hoạt, quản lý lệnh | H4 | H1 |
| ATR cho SL, giới hạn SL, stop dời | ATR D1 | ATR H4 |

Các tham số `*_d1` trong `strategy` và `risk.sl_*_atr_d1` được hiểu theo khung nhịp hồi của thang đang chạy. Rủi ro mỗi lệnh vẫn 1%. Cấu hình mặc định và bot chạy thật không đổi: biến thể chỉ bật qua `--ladder h1` của backtest.

Ngoài phạm vi: đặt lệnh demo, Claude, thay đổi luật rủi ro của bản gốc, dò tham số tự động.

## Việc cần làm

1. `src/mt5_client.py`: thêm `Timeframe.H1`.
2. `scripts/export_sample_data.py`: thêm `--timeframes` để xuất cả H1.
3. `scripts/backtest.py`: thêm `Ladder` và `--ladder {h4,h1}`; chỉ nạp các khung của thang đang chạy; gộp nến Chủ nhật chỉ áp cho khung D1.
4. Test: thang H1 không nhìn trước, có vào lệnh trên dữ liệu tổng hợp, lệnh khớp ở nến H1 kế tiếp.
5. Chạy backtest cả hai thang trên `data/history`, ghi báo cáo vào `plans/reports/`.

## Tiêu chí hoàn thành

- `pytest` qua hết; kết quả thang H4 không đổi so với phase 4 (XAUUSD 61 lệnh, PF 2.23; BTCUSD 48 lệnh, PF 1.00).
- `python -m scripts.backtest --ladder h1` chạy xong trên cả hai symbol và in đủ số liệu.
- Báo cáo so sánh H4 và H1, trước và từ 2025, kèm các giới hạn (chưa tính swap, spread lấy từ cột của nến H1).

## Rủi ro

- Khung nhỏ có nhiều nhiễu hơn và chi phí spread lớn hơn so với khoảng SL. Báo cáo phải nêu spread tính bằng R.
- SL theo ATR H4 ngắn hơn nhiều so với ATR D1, nên cùng 1% rủi ro thì khối lượng lệnh lớn hơn. Người dùng cần duyệt trước khi đưa lên demo.

## Kết quả

Xem [báo cáo backtest H1 so với H4](../reports/backtest-261213-0318-h1-ladder-vs-h4.md). Đưa H1 lên demo cần người dùng quyết định và cần phase 6 (risk và executor).
