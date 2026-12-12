---
phase: 4
title: "Risk, executor, SEMI_AUTO, kill switch"
status: pending
priority: P1
effort: "3d"
dependencies: [3]
---

# Phase 4: Risk, executor, SEMI_AUTO (Giai đoạn 3 của brief)

## Goal

Đề xuất nào đã qua rules thì phải qua tiếp RiskManager, rồi mới gửi lệnh lên MT5 demo. Ở chế độ SEMI_AUTO, lệnh chỉ được gửi khi người dùng bấm Duyệt trên Telegram.

## Cần chốt trước khi code

1. **Loại lệnh:** vào lệnh market tại giá hiện tại rồi tính lại R:R theo giá khớp thật, hay đặt lệnh chờ (pending) tại `entry`?
2. **Lỗ ngày/tuần:** tính theo equity hay balance? Mốc bắt đầu ngày và tuần theo giờ server?
3. **News blackout:** chỉ áp cho XAUUSD như brief, hay áp cả cho BTCUSD?
4. **Làm tròn lot** (đề xuất): luôn làm tròn xuống theo `volume_step`. Nếu kết quả nhỏ hơn `volume_min` thì chặn lệnh, không làm tròn lên.
5. **Loại tài khoản** (đề xuất): `trade_mode` contest coi như tài khoản thật, tức là bị chặn.

## Requirements (mục 7 và 8 của brief, không nới lỏng luật nào)

- Lot tính từ khoảng cách SL dựa trên `tick_value`, `tick_size`, `volume_min/max/step`, kèm giới hạn lot tối đa tuyệt đối.
- Bắt buộc có SL. Khoảng cách SL phải nằm trong [0.5, 3]×ATR H4. R:R ≥ 1.5.
- Mỗi symbol chỉ 1 vị thế mở. Ngưỡng spread riêng cho từng symbol.
- Lỗ ngày ≥ 3% hoặc lỗ tuần ≥ 6% thì dừng đến hết kỳ.
- News blackout ±60 phút. BTC mặc định không mở lệnh mới vào thứ Bảy và Chủ Nhật.
- Kill switch: lệnh `/stop` trên Telegram hoặc file `STOP` ở thư mục gốc.
- Chặn tài khoản thật: chỉ gửi lệnh khi tài khoản là demo, trừ khi `LIVE_TRADING=true`. Khi bật, phải log cảnh báo lúc khởi động.
- SEMI_AUTO: nút Duyệt/Bỏ qua chỉ có hiệu lực trong 30 phút, và giá chưa đi quá 0.3×ATR H4 khỏi entry.
- Mỗi lần chặn đều ghi tên luật và lý do vào journal.

## Files

- Create: `src/risk.py`, `src/executor.py`, `tests/test_risk.py`, `tests/test_executor.py`, `tests/test_kill_switch.py`.
- Modify: `src/mt5_client.py` (thêm `positions`, `order_send`, `history_deals`, có cả bản Mock), `src/telegram_bot.py` (nút bấm, `/status`, `/stop`), `src/journal.py` (thêm bảng `orders`).

## Verification

- `pytest`: tính lot (nhiều symbol, các trường hợp biên), mọi luật chặn, kill switch (cả file lẫn lệnh Telegram), chặn tài khoản thật, nút duyệt hết hạn, giá trượt quá ngưỡng.
- Trong máy ảo Windows với tài khoản demo: SEMI_AUTO mở và đóng được một lệnh thật trên demo.
