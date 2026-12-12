---
phase: 3
title: "Analyzer, rules, SIGNAL_ONLY, Telegram, journal"
status: pending
priority: P1
effort: "2d"
dependencies: [2]
---

# Phase 3: Analyzer và SIGNAL_ONLY (Giai đoạn 2 của brief)

## Goal

Với mỗi symbol: tạo snapshot → Claude ra quyết định JSON → rules kiểm tra → ghi journal → gửi tín hiệu Telegram. Chưa đặt lệnh.

## Kiến trúc Claude harness (đã chốt: harness A)

- `analyzer.py` gọi Claude qua interface `ClaudeRunner`. Bản thật là `ClaudeCliRunner`, chạy `claude -p` bằng subprocess. Test dùng runner giả, không gọi Claude thật.
- Lệnh gọi:
  ```
  claude -p <snapshot JSON + bối cảnh vĩ mô>
    --system-prompt-file prompts/analyst_system.md
    --json-schema <schema sinh từ model pydantic AnalystDecision>
    --output-format json --tools "" --no-session-persistence
    --model $CLAUDE_MODEL
  ```
- **Cô lập cấu hình.** Chế độ `--bare` không nhận OAuth token, nên phải tự cô lập:
  - Chạy subprocess trong một thư mục làm việc trống.
  - Dùng thư mục cấu hình Claude riêng cho bot.
  - Thêm `--setting-sources` và `--strict-mcp-config` với danh sách MCP rỗng.
  - **Xóa `ANTHROPIC_API_KEY` khỏi môi trường của subprocess.**
  - Viết một test chạy thật với CLI (marker `claude`, mặc định bỏ qua) để kiểm tra không có hook hay CLAUDE.md nào lọt vào.
- **Validate:**
  - Exit code phải bằng 0 và phải có trường `structured_output`.
  - Parse bằng pydantic. `score` là số nguyên từ −2 đến 2, `confidence` từ 0 đến 1.
  - Hướng `trend` phải khớp dấu của `score`. Nếu `action` khác NO_TRADE thì phải có đủ entry, SL, TP.
  - Sai thì retry tối đa 2 lần, vẫn sai thì ra NO_TRADE và ghi log.
- Gặp giới hạn của gói thuê bao, timeout, hoặc CLI lỗi: xử lý như output sai, kết quả là NO_TRADE.

## Rules (`rules.py`)

Các luật đúng theo mục 6 của brief, ngưỡng để trong `settings.yaml`. Những tổ hợp brief không nêu thì mặc định chặn. Mỗi lần chặn trả về tên luật và lý do.

Cần người dùng xác nhận trước khi code (đề xuất từ buổi brainstorm):
- Hướng của W1 và D1 lấy theo `trend`. Hướng của H4 lấy theo dấu của `score`. Output có `trend` mâu thuẫn với `score` thì coi là không hợp lệ.
- "Size 50%" nghĩa là rủi ro bằng 50% mức `risk_per_trade`.

## Files

- Create: `prompts/analyst_system.md`, `src/analyzer.py`, `src/claude_runner.py`, `src/rules.py`, `src/telegram_bot.py` (chỉ gửi tin), `src/journal.py`, `tests/test_analyzer.py`, `tests/test_rules.py`, `tests/test_journal.py`.
- Modify: `src/main.py` (thêm lệnh `run-once`), `requirements.txt` (thêm `python-telegram-bot`), `.env.example`.

## Journal (SQLite)

Các bảng:
- `analyses`: thời điểm, symbol, snapshot JSON, raw response, quyết định đã parse, phiên bản CLI, thời gian chạy, số lần retry.
- `decisions`: kết quả rules và lý do chặn.

Phase 4 thêm bảng `orders` và `closed_trades`.

## Verification

- `pytest`: test analyzer gồm output hợp lệ, schema sai rồi retry, retry hết thì ra NO_TRADE, CLI timeout, thiếu `structured_output`.
- `pytest`: mỗi luật trong rules có test chặn và test cho phép.
- `pytest -m claude` chạy được trên Mac.
- `python -m src.main run-once` với Mock: gửi được tin Telegram và có bản ghi trong journal.
