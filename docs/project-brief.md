# PROJECT BRIEF — AI Trading Bot (XAUUSD & BTCUSD trên Exness MT5)

> Bản gốc do chủ dự án viết. Các điểm đã thay đổi sau buổi brainstorm nằm ở mục cuối "Quyết định đã chốt". Nếu có mâu thuẫn, mục đó được ưu tiên.

## 1. Mục tiêu

Xây dựng bot giao dịch dùng Claude (Anthropic API) làm "bộ não" phân tích đa khung thời gian (W1 → D1 → H4) cho XAUUSD và BTCUSD trên tài khoản Exness MT5. Python lấy dữ liệu và tính chỉ báo, Claude tổng hợp và ra quyết định dạng JSON, lớp quản lý rủi ro bằng code cứng có quyền phủ quyết cuối cùng, sau đó mới thực thi lệnh qua MT5.

Nguyên tắc tối thượng: Claude không bao giờ được đặt lệnh trực tiếp. Mọi đề xuất của Claude đều phải đi qua bước validate và lớp Risk trước khi tới MT5.

## 2. Môi trường & công nghệ

- Chạy production: Windows VPS 24/7, MT5 terminal đã đăng nhập Exness (thư viện MetaTrader5 chỉ chạy trên Windows).
- Python 3.11+, MetaTrader5, anthropic, pandas, numpy, pydantic (v2), python-dotenv, APScheduler, python-telegram-bot, sqlite3, pytest.
- Chỉ báo: tự viết bằng pandas/numpy (EMA, RSI, ATR, swing points) để không phụ thuộc thư viện ít bảo trì.
- Model Claude cấu hình được qua .env (CLAUDE_MODEL), dùng structured output / JSON schema, có retry khi output không hợp lệ.
- Phải phát triển và test được trên Linux/Mac: tạo một lớp MT5Client trừu tượng với 2 bản cài đặt RealMT5Client và MockMT5Client (đọc dữ liệu từ CSV).
- Bí mật (MT5 login/password/server, ANTHROPIC_API_KEY, TELEGRAM_TOKEN, CHAT_ID) chỉ nằm trong .env. Có .env.example, .gitignore chặn .env.

## 3. Cấu trúc thư mục đề xuất

```
trading-bot/
├── config/settings.yaml        # symbols, risk params, schedule, news blackout
├── src/
│   ├── config.py               # load .env + yaml, pydantic settings
│   ├── mt5_client.py           # interface + Real/Mock
│   ├── data.py                 # lấy nến W1/D1/H4, chuẩn hóa DataFrame
│   ├── indicators.py           # EMA, RSI, ATR, swing, structure, key levels
│   ├── snapshot.py             # gom số liệu từng khung thành MarketSnapshot
│   ├── analyzer.py             # build prompt, gọi Claude, parse + validate JSON
│   ├── rules.py                # luật đồng thuận đa khung (code cứng)
│   ├── risk.py                 # RiskManager: phủ quyết, tính lot
│   ├── executor.py             # gửi lệnh / đóng lệnh qua MT5
│   ├── telegram_bot.py         # gửi đề xuất, nút Duyệt/Bỏ qua, lệnh /status /stop
│   ├── journal.py              # SQLite: snapshot, quyết định Claude, lý do risk, lệnh
│   ├── scheduler.py            # chạy khi đóng nến H4
│   └── main.py
├── prompts/analyst_system.md   # system prompt cho Claude
├── tests/
├── data/sample/                # CSV mẫu cho Mock
├── .env.example
└── README.md
```

## 4. Dữ liệu & chỉ báo (Python tính, không để Claude tự tính)

Với mỗi khung W1, D1, H4 (lấy ít nhất 300 nến):

- Giá đóng cửa hiện tại; EMA20/50/200, vị trí giá so với từng EMA, độ dốc EMA50 (% thay đổi trong 10 nến).
- RSI14, ATR14 (giá trị tuyệt đối và % so với giá).
- Swing high/low (fractal, mặc định 5 nến) — lấy 4 swing gần nhất, suy ra cấu trúc: HH_HL / LH_LL / range.
- Key levels: gom các swing gần nhau thành vùng hỗ trợ/kháng cự; khoảng cách từ giá hiện tại tới vùng gần nhất tính theo đơn vị ATR D1.
- Thông tin thị trường: spread hiện tại, phiên giao dịch (Á/Âu/Mỹ theo giờ UTC), ngày trong tuần.
- Tên symbol trên Exness có thể có hậu tố (XAUUSDm, BTCUSDm…): tự dò symbol đúng bằng symbols_get() theo tên gốc.

Gom tất cả thành object MarketSnapshot (pydantic) rồi serialize sang JSON gọn để gửi cho Claude.

## 5. Claude Analyst

- System prompt lưu trong prompts/analyst_system.md với nội dung chính: bạn là chuyên viên phân tích kỹ thuật top-down; chỉ dùng số liệu được cung cấp, không bịa giá; W1 cho bối cảnh, D1 cho hướng giao dịch, H4 cho điểm vào; được phép và được khuyến khích trả về NO_TRADE; entry/SL/TP phải nằm trong biên hợp lý so với giá và ATR được cung cấp.
- Output bắt buộc đúng schema sau (validate bằng pydantic; sai → retry tối đa 2 lần, vẫn sai → NO_TRADE và ghi log):

```json
{
  "symbol": "XAUUSD",
  "W1": {"trend": "up|down|neutral", "score": -2, "note": "string"},
  "D1": {"trend": "up|down|neutral", "score": 0, "note": "string"},
  "H4": {"setup": "string", "score": 0, "note": "string"},
  "alignment": "aligned|partial|conflict",
  "action": "BUY|SELL|NO_TRADE",
  "entry": 0.0, "sl": 0.0, "tp": 0.0,
  "confidence": 0.0,
  "reason": "string (tiếng Việt, ngắn gọn)"
}
```

- score là số nguyên từ -2 đến +2; confidence trong khoảng 0–1.
- Có thể truyền thêm phần "bối cảnh vĩ mô" dạng text do người dùng nhập tay trong settings.yaml (ví dụ: lịch Fed tuần này); chưa cần tự động cào tin tức ở giai đoạn đầu.

## 6. Luật đồng thuận đa khung (rules.py, code cứng)

- W1 và D1 cùng hướng, H4 có setup cùng hướng → cho phép, size 100%.
- D1 có hướng, W1 trung lập → cho phép, size 50%.
- D1 ngược W1, hoặc H4 ngược D1 → chặn.
- |W1.score + D1.score + H4.score| < 3 → chặn.
- Giá cách vùng cản W1/D1 ngược hướng lệnh < 1×ATR D1 → chặn.
- Hướng lệnh Claude đưa ra phải khớp với dấu của tổng điểm; không khớp → chặn. Các ngưỡng đều để trong settings.yaml.

## 7. Risk Manager (risk.py, quyền phủ quyết cuối cùng)

- Rủi ro mỗi lệnh: mặc định 1% equity (có thể cấu hình), tính lot từ khoảng cách SL bằng tick_value, tick_size, volume_min/max/step của symbol.
- Bắt buộc có SL; khoảng cách SL phải nằm trong [0.5×ATR H4, 3×ATR H4]; R:R ≥ 1.5.
- Mỗi symbol tối đa 1 vị thế mở. Giới hạn lot tối đa tuyệt đối trong config.
- Lỗ trong ngày ≥ 3% hoặc lỗ trong tuần ≥ 6% → dừng vào lệnh mới đến hết kỳ.
- Spread > ngưỡng của từng symbol → không vào lệnh.
- News blackout: danh sách khung giờ trong config (ví dụ CPI, NFP, FOMC) → không vào lệnh XAUUSD trong ±60 phút quanh tin.
- BTC: mặc định không mở lệnh mới vào thứ Bảy/Chủ Nhật (có thể bật/tắt).
- Kill switch: lệnh /stop trên Telegram hoặc file STOP trong thư mục gốc → ngừng mọi lệnh mới.
- Chặn tài khoản thật: chỉ được gửi lệnh khi account_info().trade_mode là demo, TRỪ KHI .env có LIVE_TRADING=true — kể cả khi đó vẫn phải log cảnh báo lúc khởi động.
- Mọi lần chặn phải ghi rõ luật nào chặn và vì sao.

## 8. Chế độ chạy (MODE trong .env)

- SIGNAL_ONLY: chỉ phân tích, ghi log và gửi Telegram.
- SEMI_AUTO: gửi đề xuất kèm nút Duyệt/Bỏ qua; chỉ vào lệnh khi người dùng duyệt trong vòng 30 phút và giá chưa chạy quá 0.3×ATR H4 khỏi entry.
- AUTO: tự vào lệnh nếu vượt qua rules + risk. Mặc định là SIGNAL_ONLY.

## 9. Lịch chạy

- Chạy 1–2 phút sau khi mỗi nến H4 đóng, theo giờ server MT5 (không dùng giờ máy).
- Mỗi lần chạy, từng symbol được xử lý độc lập; một symbol lỗi không được làm sập vòng chạy.
- Heartbeat Telegram mỗi ngày một lần (equity, lệnh mở, PnL ngày).

## 10. Journal & đánh giá

- SQLite lưu: snapshot gửi Claude, raw response, quyết định sau rules/risk (kèm lý do), lệnh, kết quả đóng lệnh.
- Script report.py: winrate, avg R, profit factor, max drawdown, thống kê theo symbol và theo mức confidence.

## 11. Chất lượng code

- Type hints, docstring ngắn, logging có cấu hình (file + console), không dùng print.
- Unit test bắt buộc cho: indicators, rules, risk (tính lot, mọi luật chặn), parse/validate output Claude, kill switch, chặn tài khoản thật. Dùng Mock MT5 và mock Anthropic client.
- README hướng dẫn cài đặt trên Windows VPS từng bước.

## 12. Lộ trình triển khai (làm lần lượt, dừng sau mỗi giai đoạn để tôi review)

- Giai đoạn 1: khung dự án, config, MT5Client (Real + Mock), data, indicators, snapshot, kèm test.
- Giai đoạn 2: analyzer (prompt + gọi Claude + validate), rules, chế độ SIGNAL_ONLY, Telegram thông báo, journal.
- Giai đoạn 3: risk manager đầy đủ, executor, SEMI_AUTO với nút duyệt, kill switch.
- Giai đoạn 4: AUTO mode, scheduler hoàn chỉnh, heartbeat, report, README triển khai VPS.
- Giai đoạn 5 (tùy chọn): replay lịch sử — dựng snapshot tại các thời điểm trong quá khứ để kiểm tra rules và một mẫu nhỏ quyết định của Claude.

## 13. Cách làm việc với tôi

- Trước khi code, đọc toàn bộ brief này, đưa ra kế hoạch chi tiết cho Giai đoạn 1 và liệt kê các điểm chưa rõ cần tôi trả lời.
- Không tự ý nới lỏng bất kỳ luật rủi ro nào. Nếu thấy luật nào bất hợp lý, nêu ra để tôi quyết định.
- Cuối mỗi giai đoạn: chạy toàn bộ test, tóm tắt đã làm gì, còn thiếu gì, và tôi cần kiểm tra gì.

---

## Quyết định đã chốt (2026-12-12, ưu tiên hơn phần trên)

| # | Chủ đề | Quyết định | Thay thế phần nào của brief |
|---|---|---|---|
| 1 | Gọi Claude | Dùng **`claude -p`** (Claude Code CLI) với `CLAUDE_CODE_OAUTH_TOKEN`, không dùng thư viện `anthropic` hay `ANTHROPIC_API_KEY` | Mục 2 (thư viện `anthropic`, `ANTHROPIC_API_KEY`), mục 11 ("mock Anthropic client" đổi thành runner giả) |
| 2 | Kiến trúc | **Harness:** Python điều khiển toàn bộ luồng, `claude -p` chỉ nhận snapshot và trả JSON trong một lượt, không có tool nào. Không làm agent | Bổ sung cho mục 5 |
| 3 | Nơi chạy | **Code và deploy trên Mac**, không dùng Windows VPS. MT5 chạy trong máy ảo Windows (đề xuất), hoặc dùng MetaApi nếu máy ảo không chạy được. Phase 1 của plan sẽ quyết định | Mục 2 (Windows VPS), mục 11 (README VPS) |
| 4 | Docker | Không dùng. Dùng venv | — |
| 5 | Cấu trúc repo | Code đặt ở thư mục gốc của repo, không tạo thêm thư mục `trading-bot/` | Mục 3 |
| 6 | Chỉ báo | Fractal 2+2. Cấu trúc dựa trên 2 swing high và 2 swing low gần nhất. Gom vùng trong 0.5×ATR. Chỉ tính trên nến đã đóng. RSI và ATR làm mượt kiểu Wilder. Lấy 600 nến để EMA200 đủ "ấm". `min_bars` mặc định 250 | Làm rõ mục 4 |
| 7 | Kiểu đánh (2026-12-13) | Đánh dài hạn, giữ 1–6 tuần (phương án C): vào lệnh theo nhịp hồi D1 khi W1/D1 đồng thuận, kích hoạt trên H4, đóng 50% ở 2R, phần còn lại để stop dời theo chandelier 3×ATR D1. Stop chỉ được dời theo hướng an toàn hơn | Mục 5, 6 và 9 |
| 8 | Vai trò Claude (2026-12-13) | Code quyết định hướng, entry, SL, TP1 và stop dời. Claude chỉ `APPROVE`/`REJECT` setup và diễn giải bối cảnh Wyckoff. Thất bại thì tính là `REJECT`. Nhận xét lệnh mở của Claude chỉ để tham khảo, bot không tự thực hiện. Luật đồng thuận dùng hướng do code tính thay cho điểm số của Claude | Mục 5 (schema output) và mục 6 |
| 9 | Giới hạn SL (2026-12-13) | Khoảng cách SL trong [1, 3]×ATR D1, thay cho [0.5, 3]×ATR H4. Rủi ro mỗi lệnh vẫn là 1% equity. R:R ≥ 1.5 được đảm bảo bằng TP1 đặt ở 2R (config bắt buộc `tp1_r ≥ min_rr`) | Mục 7 |
| 10 | Khối lượng và Wyckoff (2026-12-13) | Chỉ dùng `tick_volume` của MT5, so sánh tương đối. Khối lượng là bộ lọc cho nhịp hồi. Code tính cờ VSA, anchored VWAP và dữ kiện vùng đi ngang. Claude gán nhãn pha Wyckoff. Chưa có luật vào lệnh theo Spring/LPS | Mục 4 |
| 11 | Backtest (2026-12-13) | Backtest chiến lược bằng code (không gọi Claude) là bắt buộc và làm trước phần Claude và phần đặt lệnh | Mục 12 (Giai đoạn 5) |
| 12 | Sau backtest (2026-12-13) | **Bỏ luật vùng cản:** không còn chặn khi vùng cản W1/D1 ngược hướng cách giá dưới 1×ATR D1, và không còn tính R:R tới vùng cản. Lý do: luật này chặn gần hết lệnh (4–7 lệnh trong 8 năm với XAUUSD). **Tắt bộ lọc khối lượng** (`strategy.volume_filter: false`), vì backtest không cho thấy lợi ích. Code của bộ lọc vẫn giữ để so sánh. Khối lượng vẫn có trong snapshot cho Claude đọc | Mục 6 (luật vùng cản), mục 7 (R:R) |
| 13 | Claude sau mẫu thử (2026-12-13) | Vẫn giữ Claude làm bộ lọc APPROVE/REJECT, dù mẫu thử 30 setup cho thấy nhóm bị từ chối có kết quả tốt hơn. Sẽ chạy demo SIGNAL_ONLY rồi đánh giá lại bằng backtest kết hợp `scripts.claude_sample` trên giai đoạn demo | Mục 5 |

Rủi ro đã được nêu và chủ dự án chấp nhận: tài liệu Claude Code ghi rằng đăng nhập bằng gói thuê bao dành cho "ordinary use of Claude Code", và khuyến nghị dùng API key cho "products or services". Một bot cá nhân chạy tự động không nằm rõ trong trường hợp nào. Nguồn: https://code.claude.com/docs/en/legal-and-compliance.md
