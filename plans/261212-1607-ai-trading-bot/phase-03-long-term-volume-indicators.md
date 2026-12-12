---
phase: 3
title: "Chỉ báo dài hạn: hướng xu hướng, khối lượng, VSA, anchored VWAP, vùng Wyckoff"
status: completed
priority: P1
effort: "1.5d"
dependencies: [2]
---

# Phase 3: Chỉ báo cho kiểu đánh dài hạn

## Goal

Snapshot có thêm những số liệu mà chiến lược ở phase 4 và Claude ở phase 5 cần:

- hướng xu hướng của W1 và D1 do code tính;
- khối lượng tương đối và cờ VSA;
- anchored VWAP;
- dữ kiện vùng đi ngang trên D1 để Claude diễn giải theo Wyckoff.

Mọi giá trị đều chỉ tính trên nến đã đóng và có test chống nhìn trước.

Nguồn: [brainstorm chiến thuật dài hạn](../reports/brainstorm-261213-0040-long-term-trading-strategies.md), [nghiên cứu khối lượng và Wyckoff](../reports/research-261213-0040-volume-wyckoff-techniques.md).

## Ngoài phạm vi

- Luật vào lệnh, tính SL và quản lý lệnh (phase 4).
- Volume Profile (POC, VAH/VAL): chưa làm, vì dựng từ tick volume trên nến H1 cho kết quả thô. Xem lại sau khi có kết quả backtest.
- Khối lượng thật từ sàn bên ngoài: chưa làm, chỉ dùng `tick_volume` của MT5.
- Code không gán nhãn pha Wyckoff (A đến E, SC, LPS...). Việc đó do Claude làm ở phase 5.

## Quyết định thiết kế

| Chủ đề | Quyết định |
|---|---|
| Hướng một khung (W1, D1) | `up` khi giá đóng > EMA50, độ dốc EMA50 > `min_slope_pct` và cấu trúc không phải `LH_LL`. `down` thì ngược lại. Các trường hợp khác là `neutral` |
| Khối lượng tương đối D1, W1 | `rel_volume = tick_volume / SMA20(tick_volume)` của chính khung đó, không tính nến hiện tại vào trung bình |
| Khối lượng tương đối H4 | Chia cho trung bình của **cùng khung giờ** trong 20 ngày trước, vì phiên Á luôn có ít tick hơn |
| Đặc điểm nến | `range_atr = (high − low) / ATR`, `close_location = (close − low) / (high − low)` (nến không có biên độ thì bằng 0.5) |
| Cờ VSA (D1, 5 nến gần nhất) | `no_demand`: nến tăng, `range_atr ≤ narrow`, khối lượng thấp hơn cả 2 nến trước. `no_supply`: tương tự cho nến giảm. `upthrust`: đỉnh cao hơn đỉnh cao nhất 10 nến trước, `close_location ≤ 0.33`, `rel_volume ≥ high_volume`. `stopping_volume`: đáy thấp hơn đáy thấp nhất 10 nến trước, `close_location ≥ 0.5`, `rel_volume ≥ climax_volume` |
| Anchored VWAP | Tính trên nến D1, neo tại swing high và swing low W1 gần nhất đã xác nhận. Điểm neo là nến D1 trong tuần đó có đỉnh (hoặc đáy) trùng với đỉnh hoặc đáy của tuần. Giá dùng để tính: `(high + low + close) / 3`, trọng số là `tick_volume` |
| Vùng đi ngang D1 | Bỏ 5 nến gần nhất ra khỏi phần tính biên. Tìm cửa sổ dài nhất (từ `range_min_bars` đến `range_max_bars` nến) có `max(high) − min(low) ≤ range_max_width_atr × ATR D1`. Kết quả gồm biên trên, biên dưới, số nến, và `volume_trend` = rel_volume trung bình nửa sau chia cho nửa đầu |
| Ứng viên Spring và UTAD | `spring_candidate`: trong 5 nến gần nhất có đáy thủng biên dưới nhưng giá đóng quay lại trong vùng. `utad_candidate`: trường hợp ngược lại ở biên trên. Kèm `rel_volume` của nến đó |

Mọi ngưỡng đặt trong `settings.yaml`, mục `volume` và `wyckoff`. Giá trị ban đầu: `narrow = 0.7`, `high_volume = 1.5`, `climax_volume = 2.0`, `range_min_bars = 20`, `range_max_bars = 120`, `range_max_width_atr = 6`, `min_slope_pct = 0`. **Đây là lựa chọn khi cài đặt, không phải quy tắc chuẩn.** Phase 4 sẽ hiệu chỉnh lại bằng backtest.

## Files

- Modify: `src/indicators.py` (các hàm thuần: `trend_direction`, `relative_volume`, `relative_volume_by_slot`, `bar_features`, `vsa_flags`, `anchored_vwap`, `find_trading_range`).
- Modify: `src/snapshot.py`:
  - thêm `direction`, `rel_volume` và `bar` cho mỗi khung;
  - thêm `vsa` cho D1 (5 nến gần nhất);
  - thêm `anchored_vwap` (từ swing high và swing low W1, kèm khoảng cách theo ATR D1 và vị trí giá ở trên hay dưới);
  - thêm `trading_range` (D1, có thể `null`).
- Modify: `src/config.py`, `config/settings.yaml` (thêm mục `volume` và `wyckoff`).
- Modify: `tests/test_indicators.py`, `tests/test_snapshot.py`.

## Steps

1. Kiểm tra dữ liệu thật trước (gộp với việc còn dở ở phase 2): `real_volume` của XAUUSD và BTCUSD có bằng 0 không, và `tick_volume` theo từng khung giờ H4 thay đổi ra sao. Ghi kết quả vào phần Trạng thái của phase này. Nếu `tick_volume` luôn bằng 0 hoặc là hằng số thì dừng lại và báo người dùng.
2. Viết các hàm chỉ báo. Mỗi hàm có test tính tay trên dữ liệu nhỏ.
3. Mở rộng snapshot và `to_prompt_json()`. Các số mới được làm tròn theo `digits` hoặc đến 2 chữ số thập phân.
4. Chạy `python -m src.main snapshot` với Mock để xem output.

## Test

- Mỗi hàm mới có test tính tay. Thêm một nến mới thì giá trị của các nến cũ không đổi.
- `relative_volume_by_slot` chỉ so với cùng giờ của các ngày trước.
- Anchored VWAP: điểm neo đúng nến D1, và khớp với kết quả tính tay.
- `find_trading_range`: các trường hợp có vùng, không có vùng, có Spring, có UTAD.
- `trend_direction`: đủ các trường hợp `up`, `down`, `neutral`.

## Verification

- `pytest` qua hết trên Mac.
- `python -m src.main snapshot --symbol XAUUSD` và `--symbol BTCUSD` với Mock in JSON có các trường mới.

## Rủi ro

- Tick volume của mỗi sàn mỗi khác, và chỉ có nghiên cứu cũ trên các cặp FX chính cho thấy nó tương quan với khối lượng thật. Cách giảm rủi ro: chỉ dùng so sánh tương đối, và để backtest ở phase 4 quyết định bộ lọc khối lượng có giúp được gì không.
- BTC có khối lượng cuối tuần thấp hơn, nên `rel_volume` D1 của BTC bị lệch vào thứ Bảy và Chủ Nhật. Prompt ở phase 5 phải ghi rõ điều này.

## Trạng thái (2026-12-13)

Đã viết xong code và test. `pytest`: 90 passed, test `mt5` bị bỏ qua theo mặc định. Lệnh `snapshot` với Mock in ra đủ các trường mới.

**Bước 1, kiểm tra trên dữ liệu thật (Exness demo, `Exness-MT5Trial17`, xuất ngày 2026-12-13):**
- `real_volume` = 0 ở mọi nến của cả XAUUSD và BTCUSD. `tick_volume` không có nến nào bằng 0.
- `tick_volume` H4 thay đổi rõ theo phiên. Với XAUUSD, trung vị nến 12:00 UTC là 87,505, nến 20:00 UTC là 14,008. Vì vậy H4 phải so theo cùng khung giờ, như đã thiết kế.
- **XAUUSD có nến D1 ngắn vào Chủ Nhật:** 116 nến, khối lượng khoảng 5% và biên độ khoảng 27% so với ngày thường. Đã xử lý ở tầng `data`: `symbols.XAUUSD.merge_sunday_d1: true` gộp nến Chủ Nhật vào nến thứ Hai ngay sau nó. Nếu thứ Hai chưa đóng thì nến Chủ Nhật được giữ lại chờ.
- BTCUSD giao dịch đủ 7 ngày, nến Chủ Nhật là ngày bình thường, nên không gộp.
- Snapshot của cả hai symbol chạy được trên dữ liệu thật, và `pytest -m mt5` qua.
- Còn lại một điểm nhỏ: nến H4 20:00 UTC ngày Chủ Nhật của vàng chỉ có khoảng 2 giờ giao dịch, nên `rel_volume` của nến này thấp hơn thực tế. Chưa xử lý.

Cách cài đặt đã chốt khi làm:
- `rel_volume` của H4 so với 20 nến **cùng khung giờ** gần nhất. Với vàng, 20 nến này trải ra khoảng 28 ngày lịch vì có cuối tuần, không phải đúng 20 ngày lịch.
- Vùng đi ngang phải kết thúc đúng ở nến ngay trước 5 nến gần nhất. Nếu chính nến đó là nến rộng, nằm ngoài vùng cũ, thì không báo vùng nào.
- Anchored VWAP bỏ qua swing W1 nếu tuần của swing đó cũ hơn đầu lịch sử D1, vì lúc đó có thể thiếu nến cực trị. Nếu giá của swing W1 khác với cực trị trên nến D1 thì ghi cảnh báo: đây là dấu hiệu `server_utc_offset_hours` bị sai.
- Kiểm tra số nến tối thiểu giờ tính thêm phần H4 (`rel_volume_period × 6 + 1`) và phần vùng đi ngang (`range_min_bars + recent_bars`).
