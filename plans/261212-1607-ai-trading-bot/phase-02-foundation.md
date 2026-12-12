---
phase: 2
title: "Nền tảng: config, MT5Client, data, chỉ báo, snapshot"
status: completed
priority: P1
effort: "2d"
dependencies: []
---

# Phase 2: Nền tảng (Giai đoạn 1 của brief)

## Goal

Chạy `python -m src.main snapshot --symbol XAUUSD` là in ra một `MarketSnapshot` JSON hợp lệ, gồm số liệu W1/D1/H4 và thông tin thị trường. Lệnh chạy được với Mock trên Mac và với Real MT5 trong Windows. Toàn bộ test qua hết.

## Ngoài phạm vi

Analyzer/Claude, rules, risk, executor, Telegram, journal, scheduler. Interface MT5 chưa có hàm đặt lệnh, phần đó để phase 6 (đánh số lại ngày 2026-12-13).

## Quyết định đã chốt cho phase này

| Chủ đề | Quyết định |
|---|---|
| Fractal | Bill Williams: 2 nến trái + 2 nến phải (tổng 5 nến), cấu hình được |
| Cấu trúc | Dựa trên 2 swing high và 2 swing low gần nhất. Cả hai cùng tăng là `HH_HL`, cả hai cùng giảm là `LH_LL`, còn lại là `range` |
| Key levels | Gom các swing cách nhau ≤ 0.5×ATR của khung đó thành một vùng. Vùng chính lấy từ W1 và D1, H4 chỉ để tham khảo. Khoảng cách tới vùng tính theo ATR D1 |
| Nến đang hình thành | Chỉ báo chỉ tính trên nến đã đóng ở cả ba khung. Giá hiện tại lấy từ tick bid/ask |
| RSI, ATR | Làm mượt kiểu Wilder (RMA) |
| Số nến | Lấy 300 nến. Nếu ít hơn `min_bars` (mặc định 250, cấu hình được) thì bỏ qua symbol đó và ghi log lý do |
| CSV mẫu | Xuất dữ liệu thật từ MT5 bằng script. Unit test dùng thêm dữ liệu nhỏ dựng tay để tính được kết quả bằng tay |
| Docker | Không dùng. Trên Mac dùng venv |

## Files to Create

| File | Mục đích |
|---|---|
| `requirements.txt` | pandas, numpy, pydantic>=2, python-dotenv, pyyaml, pytest, `MetaTrader5; sys_platform == "win32"`. Thư viện cho các phase sau sẽ thêm khi cần |
| `pyproject.toml` | Chỉ để cấu hình pytest (`pythonpath`, marker `mt5`) |
| `.gitignore` | `.env`, `.venv/`, `*.db`, `logs/`, `STOP`, `__pycache__/` (đã có bản tối thiểu) |
| `.env.example` | `MODE`, `LIVE_TRADING`, `MT5_BACKEND`, `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER`, `MT5_PATH`, `MOCK_DATA_DIR`, `CLAUDE_CODE_OAUTH_TOKEN`, `CLAUDE_MODEL`, `CLAUDE_CLI_PATH`, `TELEGRAM_TOKEN`, `CHAT_ID` |
| `config/settings.yaml` | Symbols (tên gốc, ngưỡng spread), số nến, tham số chỉ báo, giờ các phiên theo UTC, ngưỡng rules/risk, bối cảnh vĩ mô |
| `src/__init__.py` | Đánh dấu package |
| `src/config.py` | Đọc `.env` + YAML, model pydantic, secret dùng `SecretStr`. Config sai thì dừng ngay lúc khởi động |
| `src/logging_setup.py` | Log ra file xoay vòng và console, không dùng `print` |
| `src/mt5_client.py` | `MT5Client` (ABC), `RealMT5Client`, `MockMT5Client`, các model `SymbolSpec`, `Tick`, `AccountInfo` |
| `src/data.py` | `get_bars()`: lấy N+1 nến, bỏ nến đang hình thành, chuẩn hóa sang UTC, kiểm tra dữ liệu |
| `src/indicators.py` | `ema`, `rsi`, `atr`, `ema_slope_pct`, `find_swings`, `classify_structure`, `cluster_zones`, `nearest_zones` |
| `src/snapshot.py` | `TimeframeSnapshot`, `KeyZone`, `MarketInfo`, `MarketSnapshot`, `build_snapshot()`, `to_prompt_json()` |
| `src/main.py` | Chỉ có lệnh `snapshot` để review |
| `scripts/export_sample_data.py` | Chạy trên Windows có MT5: xuất CSV W1/D1/H4 và thông số symbol vào `data/sample/` |
| `data/sample/*.csv`, `data/sample/symbols.json` | Dữ liệu cho Mock |
| `tests/conftest.py`, `tests/test_*.py` | Xem phần Test |

## Tasks & Steps

1. **Khung dự án:** tạo các file `requirements.txt`, `pyproject.toml`, `.env.example`, venv, rồi chạy `pip install -r requirements.txt`.
2. **Config:**
   - Mặc định `MODE=SIGNAL_ONLY` và `LIVE_TRADING=false`.
   - Kiểm tra giá trị hợp lệ: `MODE` thuộc 3 chế độ, ngưỡng là số dương, `min_bars ≤ bars`.
   - Secret không xuất hiện trong `repr` hay log.
3. **MT5Client:**
   - Interface gồm: `connect`, `shutdown`, `resolve_symbol(base)`, `get_rates(symbol, tf, count)`, `symbol_info`, `tick`, `account_info`, `server_time`.
   - `RealMT5Client` chỉ import `MetaTrader5` bên trong class, nhờ vậy macOS không cần thư viện này.
   - `resolve_symbol`: ưu tiên tên khớp chính xác, sau đó đến tên gốc + hậu tố, và chỉ nhận symbol cho phép giao dịch. Nhiều ứng viên thì báo lỗi kèm danh sách. Không tìm thấy thì báo lỗi.
   - Giờ server: suy ra độ lệch so với UTC từ thời gian tick, và cho phép ghi đè trong config. Không dùng giờ máy.
   - `MockMT5Client`: đọc `data/sample/{SYMBOL}_{TF}.csv` và `symbols.json`. "Giờ hiện tại" của Mock là nến cuối trong CSV. Tài khoản Mock là demo.
4. **Data:** trả DataFrame có index UTC và các cột `open high low close tick_volume spread`. Báo lỗi khi thời gian không tăng dần, có NaN, hoặc thiếu nến.
5. **Chỉ báo:**
   - EMA 20/50/200, vị trí giá so với từng EMA.
   - Độ dốc EMA50 = (EMA50[t] / EMA50[t−10] − 1) × 100.
   - RSI14, ATR14 (cả giá trị tuyệt đối lẫn % so với giá).
   - Swing chỉ được xác nhận khi đã có đủ 2 nến bên phải đã đóng, để không nhìn trước tương lai.
6. **Snapshot:**
   - Mỗi khung gồm giá đóng cửa, các EMA, độ dốc, RSI, ATR, 4 swing gần nhất, cấu trúc, vùng gần nhất phía trên và phía dưới kèm khoảng cách theo ATR D1.
   - `MarketInfo` gồm bid, ask, spread (points và theo giá), phiên (Á/Âu/Mỹ theo UTC, có thể trùng nhau), thứ trong tuần, giờ server.
   - Số làm tròn theo `digits` của symbol.
7. **Dữ liệu mẫu:** chạy `scripts/export_sample_data.py` trong Windows hoặc máy ảo, rồi commit CSV. Mỗi khung khoảng 400 nến, dung lượng nhỏ.
8. **CLI:** `python -m src.main snapshot --symbol XAUUSD` in JSON ra stdout. Đây là output dữ liệu, không phải log, nên dùng `sys.stdout.write`.

## Test

| File | Nội dung |
|---|---|
| `tests/test_indicators.py` | EMA, RSI, ATR so với giá trị tính tay trên dữ liệu nhỏ. Fractal 2+2. Thêm nến mới thì swing cũ không đổi (chống nhìn trước). Ba trường hợp cấu trúc. Gom vùng và vùng gần nhất |
| `tests/test_mt5_client.py` | `resolve_symbol`: khớp chính xác, có hậu tố, nhiều ứng viên, không tìm thấy, không cho giao dịch. Mock đọc CSV đúng |
| `tests/test_data.py` | Bỏ nến đang hình thành. Thiếu nến. Thời gian sai thứ tự |
| `tests/test_config.py` | Mặc định `SIGNAL_ONLY`, `LIVE_TRADING=false`. Giá trị sai thì báo lỗi. Secret không lộ trong `repr` |
| `tests/test_snapshot.py` | Chạy trọn luồng bằng Mock, JSON đúng schema, số đã làm tròn |
| `tests/test_real_mt5.py` | Đánh dấu `@pytest.mark.mt5`, mặc định bỏ qua, chỉ chạy trong Windows có MT5 |

## Verification

- `pytest` trên Mac: tất cả test qua, các test `mt5` bị bỏ qua.
- `pytest -m mt5` trong Windows hoặc máy ảo có MT5: qua.
- `python -m src.main snapshot --symbol XAUUSD` và `--symbol BTCUSD` với `MT5_BACKEND=mock` in JSON hợp lệ.
- `git status` không có `.env` hay file `.db`.

## Trạng thái (2026-12-12)

Code và test đã xong. `pytest`: 58 passed, test `mt5` bị bỏ qua theo mặc định. Còn thiếu phần chạy với dữ liệu thật: xuất CSV vào `data/sample/`, chạy `pytest -m mt5` và lệnh `snapshot`. Phần này cần một terminal MT5 đã đăng nhập tài khoản demo (xem phase 1, bước 16).

Khác so với kế hoạch ban đầu:
- **Số nến lấy về là 600, không phải 300** (brief yêu cầu "ít nhất 300"). Lý do: EMA200 khởi tạo bằng SMA của 200 nến đầu. Sau 300 nến, giá trị khởi tạo này vẫn chiếm khoảng 37% EMA200, sau 600 nến chỉ còn khoảng 2%. Broker có ít lịch sử hơn thì lấy bao nhiêu dùng bấy nhiêu, miễn ≥ `min_bars`.
- **Swing fractal:** bên trái so sánh `>`, bên phải `>=`. Với đỉnh phẳng (các nến bằng giá nhau), nến đầu tiên được tính là swing. Cách này vẫn không nhìn trước.
- **Giờ server:** độ lệch lấy theo config (mặc định 0). Lệnh CLI cảnh báo khi tick mới nhất cho thấy một độ lệch khác. Mình không tự suy ra độ lệch, vì khi mọi thị trường đóng cửa thì tick đã cũ và suy ra sẽ sai.
- **"Bây giờ"** là thời gian tick mới nhất của tất cả symbol được cấu hình. BTC giao dịch cả cuối tuần, nên các nến thứ Sáu của XAU được tính là đã đóng. Snapshot có thêm trường `tick_age_minutes`.
- Config từ chối `min_bars` nhỏ hơn số nến mà chỉ báo cần (200 cho EMA200), và từ chối giờ tin tức không có múi giờ.

**Cập nhật 2026-12-13:** đã xuất dữ liệu thật từ Exness demo vào `data/sample/`. Tên symbol không có hậu tố (`XAUUSD`, `BTCUSD`). BTCUSD có 491 nến W1, XAUUSD có 674. `pytest -m mt5` qua. Lệnh `snapshot` chạy được với cả hai symbol.

## Rủi ro

- **Chênh lệch giờ server:** nếu suy sai thì nến bị lệch và có thể lấy nhầm nến đang hình thành. Có test riêng và cho phép ghi đè trong config.
- **BTCUSD không đủ nến W1:** phase 1 đo số nến thật, rồi chỉnh `min_bars` theo đó.
- **Lot và giá của symbol có hậu tố** (ví dụ XAUUSDm) có thể khác bản chuẩn. Lấy từ `symbol_info`, không hardcode.
