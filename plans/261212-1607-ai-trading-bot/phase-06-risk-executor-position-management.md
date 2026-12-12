---
phase: 6
title: "Risk, executor, quản lý lệnh đang mở, SEMI_AUTO, kill switch"
status: pending
priority: P1
effort: "3d"
dependencies: [5]
---

# Phase 6: Risk, executor, quản lý lệnh và SEMI_AUTO (Giai đoạn 3 của brief)

## Goal

Setup đã được Claude duyệt phải đi qua RiskManager rồi mới được gửi lên MT5 demo. Lệnh đang mở được quản lý theo đúng `manage_position` của phase 4: đóng 50% ở TP1, dời SL về giá vào, và dời stop theo kiểu chandelier. Ở chế độ SEMI_AUTO, lệnh chỉ được gửi khi người dùng bấm Duyệt trên Telegram.

## Cần chốt trước khi code

1. **Cách chốt 50% ở TP1:**
   - (a) Đề xuất: tách thành 2 lệnh MT5, có chung một `trade_id`. Lệnh thứ nhất có TP ở 2R. Lệnh thứ hai không đặt TP và để stop dời. Cả hai được tính là **một vị thế** khi áp luật "mỗi symbol tối đa 1 vị thế".
   - (b) Một lệnh, bot tự đóng một nửa khi kiểm tra thấy giá đã chạm 2R. Cách này bị trễ vì bot chỉ kiểm tra khi nến H4 đóng.
2. **Lỗ ngày/tuần:** tính theo equity hay balance? Mốc bắt đầu ngày và tuần theo giờ server? Lưu ý: với kiểu giữ lâu, nếu tính theo equity thì phần lỗ tạm thời của lệnh đang mở có thể kích hoạt luật dừng.
3. **News blackout:** chỉ áp cho XAUUSD như brief, hay áp cả cho BTCUSD?
4. **Làm tròn lot** (đề xuất): luôn làm tròn xuống theo `volume_step`. Nếu kết quả nhỏ hơn `volume_min` thì chặn lệnh. Với phương án (a), mỗi nửa lệnh cũng phải đạt `volume_min`.
5. **Loại tài khoản** (đề xuất): `trade_mode` contest coi như tài khoản thật, tức là bị chặn.
6. **Loại lệnh** (đề xuất): lệnh market, sau đó tính lại R:R theo giá khớp thật. Backtest ở phase 4 cũng giả định vào lệnh market. Nếu người dùng chọn lệnh chờ (pending) thì phải sửa cả backtest.

## Requirements (mục 7 và 8 của brief, cập nhật 2026-12-13)

- Lot tính từ khoảng cách SL dựa trên `tick_value`, `tick_size`, `volume_min/max/step`, kèm giới hạn lot tối đa tuyệt đối. Rủi ro = 1% × hệ số size (100% hoặc 50%).
- Bắt buộc có SL. **Khoảng cách SL phải nằm trong [1, 3]×ATR D1** (người dùng đổi từ [0.5, 3]×ATR H4 ngày 2026-12-13). R:R ≥ 1.5 được đảm bảo bằng TP1 ở 2R. Luật vùng cản đã bỏ ngày 2026-12-13.
- Mỗi symbol chỉ 1 vị thế mở. Ngưỡng spread riêng cho từng symbol.
- Lỗ ngày ≥ 3% hoặc lỗ tuần ≥ 6% thì dừng mở lệnh mới đến hết kỳ.
- News blackout ±60 phút. BTC mặc định không mở lệnh mới vào thứ Bảy và Chủ Nhật.
- Kill switch: lệnh `/stop` trên Telegram hoặc file `STOP` ở thư mục gốc. Kill switch chặn lệnh mới, **nhưng vẫn cho phép kéo SL lên** để bảo vệ lệnh đang mở.
- Chặn tài khoản thật: chỉ gửi lệnh khi tài khoản là demo, trừ khi `LIVE_TRADING=true`. Khi bật, phải log cảnh báo lúc khởi động.
- SEMI_AUTO: nút Duyệt/Bỏ qua chỉ có hiệu lực trong 30 phút, và giá chưa đi quá 0.3×ATR H4 khỏi entry.
- Mỗi lần chặn đều ghi tên luật và lý do vào journal.

## Quản lý lệnh đang mở (mới)

- Mỗi lần nến H4 đóng: gọi `manage_position` của phase 4 cho từng vị thế, rồi gửi lệnh sửa SL lên MT5 **chỉ khi SL mới an toàn hơn SL cũ**. Executor từ chối mọi yêu cầu nới SL ra xa hơn. Đây là chốt chặn cứng, độc lập với logic của strategy.
- Khi TP1 đã khớp: dời SL của phần còn lại về giá vào.
- Đồng bộ trạng thái từ MT5 mỗi lần chạy (`positions`, `history_deals`), không chỉ dựa vào journal. Bot khởi động lại vẫn phải tiếp tục quản lý đúng các lệnh đang mở.
- Ghi `swap` và `commission` của từng lệnh vào journal để `report.py` tính được chi phí giữ lệnh.

## Files

- Create: `src/risk.py`, `src/executor.py`, `src/position_manager.py`, `tests/test_risk.py`, `tests/test_executor.py`, `tests/test_position_manager.py`, `tests/test_kill_switch.py`.
- Modify: `src/mt5_client.py` (thêm `positions`, `order_send`, `modify_sl`, `history_deals`, có cả bản Mock), `src/telegram_bot.py` (nút bấm, `/status`, `/stop`), `src/journal.py` (thêm bảng `orders` và `closed_trades`, có cột `trade_id`, `swap`, `commission`).

## Verification

- `pytest`:
  - tính lot (nhiều symbol, các trường hợp biên, chia đôi lệnh);
  - mọi luật chặn, kể cả giới hạn SL theo ATR D1;
  - kill switch (cả file lẫn lệnh Telegram) và việc vẫn được kéo SL khi kill switch bật;
  - chặn tài khoản thật;
  - nút duyệt hết hạn, giá trượt quá ngưỡng;
  - executor từ chối nới SL;
  - khởi động lại vẫn tìm đúng lệnh đang mở.
- Trong máy ảo Windows với tài khoản demo: SEMI_AUTO mở một lệnh thật, TP1 khớp, SL được dời về giá vào, và stop dời được kéo lên ít nhất một lần.
