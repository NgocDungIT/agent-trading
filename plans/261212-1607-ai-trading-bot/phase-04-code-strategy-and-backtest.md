---
phase: 4
title: "Chiến lược bằng code và backtest (không gọi Claude)"
status: completed
priority: P1
effort: "3d"
dependencies: [3]
---

# Phase 4: Chiến lược phương án C bằng code, kèm backtest

## Goal

Luật vào lệnh, đặt SL, chốt từng phần và dời stop được viết bằng các hàm thuần, kiểm tra được bằng test. Lệnh `python -m scripts.backtest` chạy lại các luật này trên dữ liệu quá khứ và in số liệu thống kê. **Người dùng xem kết quả backtest rồi quyết định có làm tiếp phase 5 hay không.**

Phase này thay cho phase "Replay lịch sử" cũ (Giai đoạn 5 của brief) và được đưa lên trước. Lý do: code là bên quyết định vào và thoát lệnh, nên toàn bộ chiến lược kiểm tra được trên dữ liệu quá khứ mà không tốn lượt gọi Claude. Phần thử Claude trên dữ liệu quá khứ chuyển sang phase 5.

## Ngoài phạm vi

Claude, Telegram, journal SQLite, gửi lệnh lên MT5, scheduler.

## Luật chiến lược (phương án C, đã chốt 2026-12-13)

Mô tả cho lệnh mua. Lệnh bán dùng luật đối xứng.

**Đồng thuận đa khung** (thay mục 6 của brief, vì hướng giờ do code tính thay vì lấy từ điểm số của Claude):
- W1 và D1 cùng `up`: size 100%.
- D1 `up` và W1 `neutral`: size 50%.
- W1 ngược hướng D1, hoặc D1 `neutral`: không có setup.
- ~~Giá cách vùng cản W1 hoặc D1 ngược hướng lệnh ít hơn 1×ATR D1: chặn.~~ Người dùng bỏ luật này ngày 2026-12-13, sau khi xem kết quả backtest.

**Setup nhịp hồi trên D1** (cả hai điều kiện phải đúng):
- Đáy của một trong 3 nến D1 gần nhất chạm vùng nhịp hồi. Vùng nhịp hồi là khoảng giữa EMA20 và EMA50 D1, nới rộng thêm `pullback_buffer_atr` = 0.25×ATR D1 ở mỗi đầu. Ngoài ra, vùng hỗ trợ D1 gần nhất (nếu cách giá không quá 0.5×ATR D1) cũng được tính là vùng nhịp hồi.
- Giá đóng của nến D1 gần nhất vẫn nằm trên EMA50 D1 − 0.5×ATR D1.

**Bộ lọc khối lượng:**
- `rel_volume` trung bình của các nến D1 trong nhịp hồi (từ swing high D1 gần nhất đến nay) phải < `pullback_max_rel_volume` = 1.0.
- Trong nhịp hồi không có nến giảm nào có `rel_volume ≥ climax_volume` và `range_atr` lớn. Nến như vậy cho thấy lực bán mạnh.
- Có thể bật hoặc tắt bộ lọc bằng `strategy.volume_filter`, để backtest so sánh hai trường hợp.

**Kích hoạt trên H4:** sau khi có setup, một nến H4 đóng trên swing high H4 gần nhất. Setup hết hạn sau `setup_expiry_d1_bars` = 5 nến D1.

**Điểm vào, SL, chốt lời:**
- Vào lệnh market ở lần chạy kế tiếp, giá vào = ask.
- SL thô = đáy thấp nhất của nhịp hồi − 0.25×ATR D1.
- Khoảng cách SL phải nằm trong [1, 3]×ATR D1. Ngắn hơn 1×ATR D1 thì đẩy SL ra đúng 1×ATR D1. Dài hơn 3×ATR D1 thì bỏ setup.
- ~~R:R tính tới vùng cản ngược hướng ≥ 1.5.~~ Đã bỏ cùng với luật vùng cản. R:R ≥ 1.5 giờ được đảm bảo bằng TP1 đặt ở 2R (config bắt buộc `tp1_r ≥ min_rr`).
- TP1 = giá vào + 2R. Đóng 50% khối lượng ở TP1, rồi dời SL của phần còn lại về giá vào.
- Phần còn lại không có TP. Stop dời theo kiểu chandelier: đỉnh cao nhất kể từ lúc vào lệnh − 3×ATR D1. Mỗi lần nến H4 đóng thì tính lại, **và chỉ được kéo SL lên, không bao giờ hạ xuống.**

Tất cả tham số đặt trong `settings.yaml`, mục `strategy`. Giới hạn SL trong mục `risk` đổi từ `sl_min_atr_h4`/`sl_max_atr_h4` sang `sl_min_atr_d1: 1.0` và `sl_max_atr_d1: 3.0` (người dùng chốt 2026-12-13).

## Backtest

- **Chống nhìn trước:** dùng "đồng hồ tua" trên các mốc đóng nến H4. Tại thời điểm T chỉ thấy những nến đã đóng trước T. Snapshot tại T phải giống hệt snapshot dựng từ dữ liệu bị cắt tại T.
- **Khớp lệnh:** vào lệnh ở giá mở của nến H4 kế tiếp cộng spread của nến đó (cột `spread`). SL, TP1 và stop dời được kiểm tra bằng high và low của từng nến H4. Nếu một nến chạm cả SL lẫn TP1 thì coi như SL khớp trước (giả định bất lợi). Giá mở nến vượt qua SL (giá nhảy) thì khớp ở giá mở.
- **Rủi ro mỗi lệnh:** 1% × hệ số size. Vốn tính theo kiểu lãi kép trên một equity giả lập.
- **Chưa tính swap.** Báo cáo phải ghi rõ điều này. Swap thật sẽ được ghi lại khi chạy demo ở phase 6.
- **Dữ liệu:** cần nhiều lịch sử hơn 600 nến H4 (khoảng 100 ngày). Mở rộng `scripts/export_sample_data.py` thêm tham số `--bars`, xuất càng nhiều càng tốt (mục tiêu ≥ 3 năm H4) vào `data/history/`. Thư mục này không commit lên git.
- **Số liệu trong báo cáo:** số lệnh, winrate, avg R, profit factor, max drawdown, thời gian giữ trung bình. Thống kê theo symbol, theo size 100% hoặc 50%, và có hoặc không có bộ lọc khối lượng. Ít hơn 30 lệnh thì in cảnh báo rằng mẫu quá nhỏ để kết luận.

## Files

- Create: `src/strategy.py` (các hàm thuần: `directions`, `find_pullback_setup`, `h4_trigger`, `plan_entry`, `manage_position`), `src/metrics.py` (dùng chung với `report.py` ở phase 7), `scripts/backtest.py`, `tests/test_strategy.py`, `tests/test_backtest.py`, `tests/test_metrics.py`.
- Modify: `src/config.py` và `config/settings.yaml`:
  - thêm mục `strategy`;
  - đổi giới hạn SL sang ATR D1;
  - bỏ `rules.min_abs_total_score`, vì luật tổng điểm của Claude không còn dùng.
- Modify: `scripts/export_sample_data.py` (thêm `--bars`, `--out`), `.gitignore` (thêm `data/history/`), `src/mt5_client.py` (`MockMT5Client` nhận thêm thời điểm "bây giờ" để tua).

## Test

- Mỗi luật có test cho phép và test chặn: đồng thuận đa khung, vùng nhịp hồi, bộ lọc khối lượng, kích hoạt H4, hết hạn setup, giới hạn SL (đẩy ra 1×ATR D1, bỏ setup khi quá 3×ATR D1), R:R tới vùng cản.
- `manage_position`: TP1 đóng 50% rồi dời SL về giá vào. Stop dời chỉ đi lên. Nến chạm cả SL lẫn TP1 thì SL khớp trước. Giá nhảy qua SL.
- Backtest không nhìn trước: kết quả không đổi khi thêm dữ liệu sau thời điểm kết thúc.
- `metrics`: so với giá trị tính tay trên danh sách lệnh nhỏ.

## Verification

- `pytest` qua hết.
- `python -m scripts.backtest --symbol XAUUSD --from 2023-01-01` và `--symbol BTCUSD` chạy xong và in báo cáo.
- Gửi người dùng bảng số liệu backtest để quyết định có làm tiếp hay không.

## Rủi ro

- Luật lọc khối lượng có thể vô ích hoặc có hại. Đã có cờ bật/tắt để so sánh trong backtest.
- Tối ưu tham số quá khớp với dữ liệu quá khứ (overfitting). Chỉ chỉnh tham số trên dữ liệu trước 2025, dùng phần từ 2025 trở đi để kiểm tra lại. Không dò tham số tự động.
- Sàn có thể không cho lấy đủ lịch sử H4. Nếu thiếu thì backtest trên khoảng thời gian ngắn hơn và ghi rõ trong báo cáo.

## Trạng thái (2026-12-13)

Đã viết xong code và test. `pytest`: 143 passed. Đã xuất lịch sử dài vào `data/history`: XAUUSD có 16,580 nến H4, BTCUSD có 19,505 nến H4. Kết quả backtest: [backtest-261213-0127-phase-4-baseline.md](../reports/backtest-261213-0127-phase-4-baseline.md). **Người dùng quyết định ngày 2026-12-13:** bỏ luật vùng cản (gồm cả R:R tính tới vùng cản), và tắt bộ lọc khối lượng. Với các luật mới, backtest cho kết quả sau. XAUUSD có 61 lệnh, profit factor 2.23, avg R 0.57, max drawdown 4.9%. BTCUSD có 48 lệnh, profit factor 1.00. Còn mở hai câu hỏi: có tiếp tục với BTCUSD không, và có giữ size 50% khi W1 neutral không.

Những điểm khác so với plan:
- **Bỏ luật "giá đóng D1 không thấp hơn EMA50 − 0.5×ATR D1".** Hướng `up` đã đòi giá đóng nằm trên EMA50, nên luật này không bao giờ có tác dụng. Config giờ bắt buộc `strategy.pullback_ema_slow` bằng `indicators.ema_slope_period`.
- **Backtest không dùng `MockMT5Client` "tua thời gian".** Thay vào đó, ở mỗi mốc, backtest cắt lịch sử bằng đúng hàm `closed_bars` mà bot chạy thật dùng. Có test kiểm tra cửa sổ dữ liệu này giống hệt bản xuất tại thời điểm đó.
- **Stop dời chỉ áp cho phần còn lại sau TP1.** Khi khớp TP1, SL được dời về giá vào, trừ khi SL đang tốt hơn giá vào.
- **Setup không bị bỏ khi `plan_entry` từ chối.** Một lần kích hoạt sau đó vẫn có thể vào lệnh, miễn là setup còn hạn.
- **Setup bị hủy ngay khi hướng D1 không còn khớp với phía của setup** (lý do ghi là `trend_changed`).
- **Một số chỗ chặt hơn:**
  - Nếu giá vào đã vượt qua SL cấu trúc thì bỏ lệnh (lý do `entry_beyond_stop`).
  - Vùng hỗ trợ dùng làm vùng nhịp hồi phải nằm hẳn dưới giá đóng.
  - Swing H4 dùng để kích hoạt phải hình thành từ nến D1 đầu tiên sau nến swing.
- **Báo cáo backtest:** các nhóm (trước/sau mốc chia, theo size) dùng rủi ro cố định, không lãi kép. Lãi kép chỉ in cho toàn bộ giai đoạn.
- **Nến D1 Chủ Nhật của vàng** đóng lúc 00:00 thứ Hai nhưng không làm backtest đánh giá lại setup, vì cửa sổ D1 sau khi gộp không đổi.
