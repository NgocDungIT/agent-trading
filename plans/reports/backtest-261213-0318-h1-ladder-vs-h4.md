# Backtest biến thể H1 so với chiến lược H4 gốc

Ngày: 2026-12-13. Dữ liệu: `data/history`, xuất từ `Exness-MT5Trial17`. XAUUSD có 58,687 nến H1, BTCUSD có 77,816 nến H1, cùng với các khung D1, H4 và W1 đã xuất ở phase 4. Nhánh: `feat/h1-variant`. Plan: [h1-variant-backtest](../261213-0246-h1-variant-backtest/plan.md).

Lệnh chạy:
- `python -m scripts.backtest --ladder h4`
- `python -m scripts.backtest --ladder h1 --compare-volume-filter`
- Để so sánh trên cùng khoảng thời gian: `--ladder h1 --symbol XAUUSD --from 2018-10-28` và `--symbol BTCUSD --from 2022-04-30`.

## Kết luận

**Thang H1 cho số lệnh gấp khoảng 6 lần nhưng lợi thế mỗi lệnh mỏng hơn nhiều.**

- **XAUUSD:** cùng khoảng thời gian, H1 có 363 lệnh, profit factor 1.21, avg R 0.13. H4 có 61 lệnh, profit factor 2.23, avg R 0.57.
- **Max drawdown của H1 cao gần gấp 3 lần** (13.7% so với 4.9%), trong khi tổng lãi tương đương.
- **Lợi thế của H1 trên vàng gần như chỉ đến từ năm 2025.** Trước 2025, H1 có profit factor 1.04, gần như hòa vốn. Từ 2025 trở đi, profit factor là 1.84. Thang H4 thì có lãi ở cả hai giai đoạn.
- **BTCUSD không có lợi thế ở cả hai thang.** H1 có profit factor 0.96, H4 có profit factor 1.00.
- **Avg R 0.13 rất dễ bị chi phí thật ăn hết.** Chi phí thật gồm trượt giá, spread lúc ra tin và commission. Backtest đã tính spread theo cột của nến H1, nhưng chưa tính trượt giá và chưa tính commission.

Nếu mục tiêu là có nhiều dữ liệu, chạy H1 trên demo đáp ứng được mục tiêu đó: vàng có khoảng 45 lệnh mỗi năm, so với khoảng 8 lệnh mỗi năm của H4. Nhưng dữ liệu này nói về chiến lược H1, không dùng để kiểm chứng chiến lược H4. Theo số liệu này, H4 vẫn là chiến lược chính.

## Số liệu

Tất cả các nhóm đều tính với rủi ro cố định 1% × size, không lãi kép. Đã trừ spread, chưa trừ swap và commission. Bộ lọc khối lượng tắt, trừ khi có ghi chú khác.

### Cùng khoảng thời gian

XAUUSD: từ 2018-10-28. BTCUSD: từ 2022-04-30.

| Symbol | Thang | Lệnh | Win | Avg R | PF | Max DD | Lãi | Trước 2025 (lệnh / PF) | Từ 2025 (lệnh / PF) | Giữ TB |
|---|---|---|---|---|---|---|---|---|---|---|
| XAUUSD | H4 | 61 | 45.9% | 0.57 | 2.23 | 4.9% | 31.6% | 46 / 1.81 | 15 / 4.11 | 31.0 ngày |
| XAUUSD | H1 | 363 | 35.5% | 0.13 | 1.21 | 13.7% | 38.8% | 279 / 1.04 | 84 / 1.84 | 4.1 ngày |
| BTCUSD | H4 | 48 | 27.1% | 0.03 | 1.00 | 9.1% | 0.1% | 28 / 1.20 | 20 / 0.69 | 16.4 ngày |
| BTCUSD | H1 | 220 | 32.3% | 0.04 | 0.96 | 17.5% | −4.3% | 126 / 0.93 | 94 / 1.01 | 4.0 ngày |

Kết quả của thang H4 khớp đúng với báo cáo phase 4, nên việc tổng quát hóa thang khung không làm thay đổi kết quả của chiến lược gốc.

### H1 trên toàn bộ lịch sử

Thang H1 chỉ cần đủ 250 nến D1, không cần 250 nến W1 như thang H4, nên bắt đầu giao dịch sớm hơn: XAUUSD từ 2014-12, BTCUSD từ 2018-08.

| Symbol | Bộ lọc KL | Lệnh | Win | Avg R | PF | Max DD | Trước 2025 (lệnh / PF) | Từ 2025 (lệnh / PF) |
|---|---|---|---|---|---|---|---|---|
| XAUUSD | tắt | 429 | 35.2% | 0.12 | 1.17 | 17.5% | 345 / 1.02 | 84 / 1.84 |
| XAUUSD | bật | 382 | 34.8% | 0.11 | 1.23 | 16.0% | 309 / 1.14 | 73 / 1.65 |
| BTCUSD | tắt | 407 | 35.1% | 0.16 | 1.25 | 13.2% | 313 / 1.33 | 94 / 1.01 |
| BTCUSD | bật | 338 | 35.2% | 0.18 | 1.28 | 10.4% | 256 / 1.33 | 82 / 1.12 |

BTCUSD trước 2022 có kết quả tốt hơn (giai đoạn 2018–2021), nhưng từ 2022 thì không còn lợi thế. Ở thang H1, bộ lọc khối lượng giảm drawdown một chút, nhưng chênh lệch nhỏ và không đồng đều giữa các giai đoạn.

## Đọc các lý do chặn

Ở thang H1, tên lý do vẫn giữ theo thang gốc. Cụ thể:
- `d1_neutral` nghĩa là H4 không có hướng.
- `w1_against_d1` nghĩa là D1 ngược hướng H4.
- `setup_expired` tính theo 5 nến H4.

## Giới hạn

- Chưa tính swap và commission. Thời gian giữ lệnh khoảng 4 ngày, nên swap nhẹ hơn nhiều so với 30 ngày của H4. Commission thì ảnh hưởng nặng hơn vì số lệnh nhiều gấp 6 lần.
- Spread lấy từ cột `spread` của nến H1. Cột này có thể là spread thấp nhất trong nến, nên chi phí lúc mở phiên hoặc lúc ra tin có thể bị tính thấp hơn thực tế. Với SL theo ATR H4, sai số này chiếm tỷ lệ lớn hơn trên mỗi R so với thang H4.
- Khớp lệnh mô phỏng trên OHLC của nến H1. Nến chạm cả SL lẫn TP1 thì giả định SL khớp trước.
- Nến H4 ngày Chủ nhật của vàng (đoạn mở cửa ngắn) không được gộp. Chỉ có khung D1 được gộp nến Chủ nhật vào thứ Hai.
- Chưa chỉnh tham số nào cho H1. Mọi tham số đều giữ nguyên từ thang H4, chỉ dời khung.

## Lựa chọn cho người dùng

1. **Có chạy H1 trên demo không?** Nếu có, nên chỉ chạy XAUUSD, và coi đây là để thu dữ liệu và kiểm tra hạ tầng (executor, journal, Telegram), không phải để kỳ vọng lãi. H4 vẫn là chiến lược chính.
2. **Giới hạn SL của H1:** SL nằm trong [1, 3]×ATR H4, ngắn hơn nhiều so với SL theo ATR D1. Với cùng mức rủi ro 1%, khối lượng mỗi lệnh sẽ lớn hơn. Đây là luật rủi ro nên người dùng cần duyệt.
3. **Bỏ BTCUSD:** cả hai thang đều không có lợi thế với BTCUSD từ 2022 trở đi.
