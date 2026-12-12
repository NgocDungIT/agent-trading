# Backtest phase 4: chiến lược phương án C trên dữ liệu Exness demo

Ngày: 2026-12-13. Dữ liệu: `data/history` (xuất từ `Exness-MT5Trial17`). XAUUSD có 16,580 nến H4, BTCUSD có 19,505 nến H4. Chiến lược chỉ bắt đầu giao dịch khi đã có đủ 250 nến W1: XAUUSD từ 2018-10, BTCUSD từ 2022-04.

Lệnh chạy: `python -m scripts.backtest --compare-volume-filter`. Phần chẩn đoán dùng một script tạm, không nằm trong repo.

## Kết luận

**Với đúng các luật trong plan, chiến lược gần như không vào lệnh:** XAUUSD có 4 đến 7 lệnh trong 8 năm, BTCUSD có 1 đến 2 lệnh trong 4.5 năm. Chưa thể đánh giá được gì từ số lệnh này.

Hai luật chặn gần hết:
- **`zone_too_close`** (vùng cản W1/D1 ngược hướng cách giá vào lệnh dưới 1×ATR D1), cùng với R:R tính tới vùng cản đó. Vùng cản được gom từ swing của khoảng 600 nến W1 và 600 nến D1, nên rất dày. Trong một nhịp hồi, chính đỉnh swing nơi nhịp hồi bắt đầu thường nằm trong khoảng 1 đến 2×ATR phía trên.
- **`d1_neutral`**: hướng `up` đòi giá đóng nằm trên EMA50. Vì vậy nhịp hồi nào đóng cửa dưới EMA50 cũng làm mất xu hướng, và setup bị hủy.

**Chẩn đoán**, chỉ để đo, không phải đề xuất: tắt luật vùng cản và R:R, giữ nguyên mọi thứ khác.
- **XAUUSD có lợi thế rõ:** 48 đến 61 lệnh, profit factor khoảng 2.2, avg R từ 0.57 đến 0.61, max drawdown dưới 5%. Kết quả tốt ở cả giai đoạn trước 2025 (in-sample) lẫn từ 2025 trở đi (out-of-sample).
- **BTCUSD không có lợi thế:** profit factor từ 0.78 đến 1.0.
- **Bộ lọc khối lượng không giúp gì.** Với XAUUSD nó giảm số lệnh nhưng không cải thiện chất lượng. Với BTCUSD nó làm kết quả kém đi.

## Số liệu

Các nhóm đều tính với rủi ro cố định 1% × size, không lãi kép. Chưa trừ swap và commission.

### Đúng luật trong plan

| Symbol | Bộ lọc KL | Lệnh | Win | Avg R | PF | Max DD | Lý do chặn nhiều nhất |
|---|---|---|---|---|---|---|---|
| XAUUSD | bật | 4 | 75% | 1.49 | 5.74 | 1.0% | d1_neutral 521, pullback_volume_high 445, zone_too_close 186 |
| XAUUSD | tắt | 7 | 71% | 1.61 | 6.04 | 1.0% | d1_neutral 521, zone_too_close 270 |
| BTCUSD | bật | 1 | 0% | −1.00 | 0 | 1.0% | d1_neutral 482, pullback_volume_high 326, zone_too_close 100 |
| BTCUSD | tắt | 2 | 0% | −1.00 | 0 | 2.0% | d1_neutral 445, zone_too_close 149 |

### Chẩn đoán: tắt luật vùng cản và R:R

| Symbol | Bộ lọc KL | Lệnh | Win | Avg R | PF | Max DD | Trước 2025 (lệnh / PF) | Từ 2025 (lệnh / PF) | Giữ TB |
|---|---|---|---|---|---|---|---|---|---|
| XAUUSD | bật | 48 | 46% | 0.61 | 2.23 | 4.3% | 37 / 1.88 | 11 / 3.72 | 29 ngày |
| XAUUSD | tắt | 61 | 46% | 0.57 | 2.23 | 4.9% | 46 / 1.81 | 15 / 4.11 | 31 ngày |
| BTCUSD | bật | 40 | 23% | −0.13 | 0.78 | 9.3% | 25 / 0.72 | 15 / 0.92 | 14 ngày |
| BTCUSD | tắt | 48 | 27% | 0.03 | 1.00 | 9.1% | 28 / 1.20 | 20 / 0.69 | 16 ngày |

Với XAUUSD, lệnh size 100% (W1 và D1 cùng hướng) có kết quả tốt hơn rõ rệt so với size 50% (W1 neutral): avg R khoảng 0.73 so với 0.28 đến 0.41.

## Giới hạn

- Chưa trừ swap. Với thời gian giữ trung bình khoảng 30 ngày, swap của vàng có thể ăn đáng kể vào avg R. Cần kiểm tra mức swap của tài khoản.
- Spread lấy từ cột `spread` của nến H4. Cột này có thể là spread thấp nhất trong nến, nên chi phí lúc mở phiên hoặc lúc ra tin có thể bị tính thấp hơn thực tế.
- Khớp lệnh mô phỏng trên OHLC của nến H4. Nến chạm cả SL lẫn TP1 thì giả định SL khớp trước. Nếu giá quay về giá vào ngay trong nến TP1 thì phần còn lại bị tính là đóng ở hòa vốn.
- Mẫu out-of-sample (từ 2025) chỉ có 11 đến 15 lệnh. Phase 4 chưa chỉnh tham số nào, nên chưa có nguy cơ khớp quá mức với dữ liệu, nhưng mẫu này vẫn nhỏ.

## Lựa chọn cho người dùng

1. **Luật vùng cản:** giữ nguyên như brief, hay đổi cách tính để không chặn gần hết lệnh? Ví dụ: chỉ dùng vùng W1, chỉ dùng vùng có từ 2 lần chạm trở lên, hoặc bỏ luật "≥ 1×ATR" và chỉ giữ R:R tới vùng cản. Đây là luật rủi ro nên người dùng quyết định.
2. **Bộ lọc khối lượng:** dữ liệu cho thấy nên tắt mặc định, hoặc chỉ giữ làm thông tin cho Claude.
3. **BTCUSD:** chiến lược này không cho thấy lợi thế với BTCUSD. Có thể chỉ chạy XAUUSD, hoặc cần một chiến lược khác cho BTC.
4. **Size 50% khi W1 neutral:** đóng góp ít. Có thể bỏ trường hợp này để chỉ vào lệnh khi W1 và D1 cùng hướng.

## Quyết định của người dùng (2026-12-13)

- Bỏ luật vùng cản, gồm cả phần R:R tính tới vùng cản. R:R ≥ 1.5 giờ được đảm bảo bằng TP1 ở 2R.
- Tắt bộ lọc khối lượng.

Với các luật mới (`python -m scripts.backtest`), kết quả khớp với lần chẩn đoán "tắt luật vùng cản và R:R, tắt bộ lọc khối lượng" ở bảng trên:
- XAUUSD: 61 lệnh, win 46%, avg R 0.57, profit factor 2.23, max drawdown 4.9%. Lãi kép: +36.0%.
- BTCUSD: 48 lệnh, win 27%, avg R 0.03, profit factor 1.00, max drawdown 9.1%.

Còn mở: có tiếp tục với BTCUSD không, và có giữ size 50% khi W1 neutral không.
