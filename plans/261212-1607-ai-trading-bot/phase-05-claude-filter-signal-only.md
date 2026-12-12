---
phase: 5
title: "Claude làm bộ lọc, SIGNAL_ONLY, Telegram, journal"
status: completed
priority: P1
effort: "2d"
dependencies: [4]
---

# Phase 5: Claude làm bộ lọc và chế độ SIGNAL_ONLY (Giai đoạn 2 của brief)

## Goal

Mỗi lần nến H4 đóng, với từng symbol, bot chạy các bước sau:

1. Tạo snapshot.
2. Chiến lược ở phase 4 tìm setup.
3. Nếu có setup, Claude duyệt hoặc từ chối.
4. Ghi journal và gửi tín hiệu Telegram.

Mỗi khi nến D1 đóng, Claude xem lại các lệnh đang mở để đưa nhận xét. Phase này chưa đặt lệnh.

## Vai trò của Claude (đã chốt 2026-12-13, thay mục 5 của brief)

- **Code quyết định** hướng, điểm vào, SL, TP1 và stop dời. Claude không được sửa các con số này.
- **Claude là bộ lọc thứ hai.** Claude chỉ được gọi khi code đã có setup. Claude trả về `APPROVE` hoặc `REJECT`, kèm diễn giải bối cảnh theo Wyckoff dựa trên dữ kiện do code tính: vùng đi ngang, ứng viên Spring/UTAD, cờ VSA, anchored VWAP.
- **Thất bại thì đóng cửa:** output sai sau 2 lần retry, timeout, CLI lỗi hoặc hết giới hạn gói thuê bao đều được tính là `REJECT`.
- **Xem lại lệnh mở khi nến D1 đóng chỉ để tham khảo.** Claude trả về `HOLD` hoặc `CONSIDER_CLOSE` kèm lý do. Bot gửi nhận xét qua Telegram và **không tự thực hiện**, để luật thoát lệnh vẫn hoàn toàn do code quyết và kiểm tra được bằng backtest.

## Schema output

`FilterVerdict`:

```json
{
  "symbol": "XAUUSD",
  "setup_id": "string",
  "verdict": "APPROVE|REJECT",
  "wyckoff": {"context": "accumulation|markup|distribution|markdown|unclear", "note": "string"},
  "risks": ["string"],
  "confidence": 0.0,
  "reason": "string (tiếng Việt, ngắn gọn)"
}
```

`PositionReview`:

```json
{"symbol": "XAUUSD", "action": "HOLD|CONSIDER_CLOSE", "reason": "string"}
```

Kiểm tra bằng pydantic. `setup_id` phải trùng với setup đã gửi. `confidence` nằm trong khoảng 0 đến 1.

## Kiến trúc Claude harness (giữ từ plan cũ)

- `analyzer.py` gọi Claude qua interface `ClaudeRunner`. Bản thật là `ClaudeCliRunner`, chạy `claude -p` bằng subprocess. Test dùng runner giả.
- Lệnh gọi:
  ```
  claude -p <snapshot JSON + setup JSON + bối cảnh vĩ mô>
    --system-prompt-file prompts/filter_system.md
    --json-schema <schema sinh từ model pydantic>
    --output-format json --tools "" --no-session-persistence
    --model $CLAUDE_MODEL
  ```
- **Cô lập cấu hình.** Chế độ `--bare` không nhận OAuth token, nên phải tự cô lập:
  - chạy subprocess trong một thư mục làm việc trống;
  - dùng thư mục cấu hình Claude riêng cho bot;
  - thêm `--setting-sources` và `--strict-mcp-config` với danh sách MCP rỗng;
  - **xóa `ANTHROPIC_API_KEY` khỏi môi trường của subprocess**;
  - có test chạy thật với CLI (marker `claude`, mặc định bỏ qua).
- Exit code phải bằng 0 và phải có `structured_output`. Sai thì retry tối đa 2 lần.

## Prompt (`prompts/filter_system.md`)

- Chỉ dùng số liệu được cung cấp, không bịa giá. Được khuyến khích trả về `REJECT`.
- Giải thích các trường khối lượng. Đây là tick volume, chỉ có ý nghĩa khi so sánh tương đối. BTC có khối lượng thấp hơn vào cuối tuần, nên nến thứ Bảy và Chủ Nhật hay có `rel_volume` thấp và hay bị gắn cờ `no_demand`/`no_supply`. Những cờ này không mang ý nghĩa như vào ngày thường.
- Từ chối khi bối cảnh cho thấy đang phân phối ngược hướng lệnh mua (UTAD, `upthrust` với khối lượng lớn ở vùng cản), hoặc đang tích lũy ngược hướng lệnh bán.

## Thử Claude trên dữ liệu quá khứ (chuyển từ phase replay cũ)

- Lấy 30 đến 50 setup mà backtest ở phase 4 tìm được, gửi qua `claude -p`. Gửi lần lượt từng setup và có khoảng nghỉ giữa các lần, để không ăn hết giới hạn gói thuê bao.
- So kết quả của nhóm được `APPROVE` với nhóm bị `REJECT`, dùng kết quả lệnh có sẵn từ backtest. Mục đích là xem Claude có lọc được lệnh xấu không. Mẫu nhỏ nên chỉ coi đây là tham khảo.

## Files

- Create: `prompts/filter_system.md`, `src/analyzer.py`, `src/claude_runner.py`, `src/telegram_bot.py` (chỉ gửi tin), `src/journal.py`, `scripts/claude_sample.py`, `tests/test_analyzer.py`, `tests/test_journal.py`.
- Modify: `src/main.py` (thêm lệnh `run-once` và `review-positions`), `requirements.txt` (thêm `python-telegram-bot`), `.env.example`.

## Journal (SQLite)

- `analyses`: thời điểm, symbol, snapshot JSON, setup JSON, raw response, verdict đã parse, phiên bản CLI, thời gian chạy, số lần retry.
- `decisions`: kết quả cuối cùng (có setup hay không, Claude duyệt hay từ chối) và lý do.
- `position_reviews`: nhận xét của Claude về các lệnh đang mở.

Phase 6 thêm bảng `orders` và `closed_trades`.

## Verification

- `pytest`: output hợp lệ, schema sai rồi retry, retry hết thì `REJECT`, CLI timeout, thiếu `structured_output`, `setup_id` không khớp.
- `pytest -m claude` chạy được trên Mac.
- `python -m src.main run-once` với Mock gửi được tin Telegram và có bản ghi trong journal.
- `python -m scripts.claude_sample --n 30` chạy xong và in bảng so sánh hai nhóm `APPROVE`/`REJECT`.

## Trạng thái (2026-12-13)

Đã viết xong code và test. `pytest`: 178 passed; hai test `mt5` và `claude` bị bỏ qua theo mặc định. `pytest -m claude` qua khi chạy với CLI thật. `python -m src.main run-once` và `review-positions` chạy được trên dữ liệu thật trong `data/sample`; lúc chạy chưa có setup nào. `scripts.claude_sample --n 30` đã chạy xong, kết quả ở [claude-sample-261213-0303-filter-vs-backtest.md](../reports/claude-sample-261213-0303-filter-vs-backtest.md): **Claude từ chối 23/30 setup, và nhóm bị từ chối có kết quả tốt hơn nhóm được duyệt.** Người dùng chốt ngày 2026-12-13: vẫn giữ Claude làm bộ lọc, chạy demo SIGNAL_ONLY rồi đánh giá và cập nhật sau. Cách đánh giá ghi ở câu hỏi mở số 6 trong `plan.md`.

Chưa kiểm tra được: gửi Telegram thật, vì chưa có `TELEGRAM_TOKEN` và `CHAT_ID`.

Những điểm khác so với plan:
- **Lệnh giấy:** ở SIGNAL_ONLY, tín hiệu được Claude duyệt trở thành lệnh giấy. Lệnh giấy được quản lý bằng đúng `manage_position_on_bar` của backtest, mỗi nến dùng ATR D1 đã biết tại lúc nến mở. `review-positions` nhận xét các lệnh giấy này, sau khi đã cập nhật chúng theo các nến mới.
- **Telegram chỉ gửi tin, dùng `urllib`** của thư viện chuẩn. `python-telegram-bot` để sang phase 6, khi cần nút bấm và lệnh.
- **Journal có thêm hai bảng:** `strategy_state` (setup đang hoạt động, nến D1 và H4 đã xét) và `paper_positions`. Chạy lại cùng một nến không tạo thêm việc gì mới. Mọi bước ghi sau khi Claude trả lời nằm trong một giao dịch, và tin nhắn chỉ được gửi sau khi giao dịch đó đã ghi xong.
- **Có thêm `prompts/review_system.md`** cho phần nhận xét lệnh đang mở.
- **Tín hiệu đến muộn quá `claude.max_trigger_delay_minutes` (60 phút) sau khi nến kích hoạt đóng thì bị bỏ.** Sau thời gian bot ngừng chạy, các nến bị lỡ không được xét lại. Hai lần chạy không được trùng nhau; scheduler ở phase 7 sẽ chạy tuần tự.
- **Subprocess của CLI không nhận bất kỳ biến môi trường `ANTHROPIC_*` hay `CLAUDE*` nào** từ tiến trình cha. Đã thử trực tiếp: quy tắc cá nhân trong `~/.claude` không lọt vào context. Khối thông tin môi trường mà Claude Code tự chèn vẫn còn (có email tài khoản), như đã ghi ở phase 1.
