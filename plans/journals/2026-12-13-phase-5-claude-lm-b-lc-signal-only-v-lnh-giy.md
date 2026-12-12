---
title: "Phase 5: Claude làm bộ lọc, SIGNAL_ONLY và lệnh giấy"
date: 2026-12-13
summary: Code xong (178 test qua); mẫu 30 setup cho thấy Claude từ chối 23 và nhóm bị từ chối lại tốt hơn
---

# Phase 5: Claude làm bộ lọc, SIGNAL_ONLY và lệnh giấy

## Chuyện gì đã xảy ra

- Thêm `src/claude_runner.py`. Lệnh `claude -p` chạy qua stdin, không có tool, MCP hay settings, và không nhận biến môi trường ANTHROPIC_* hay CLAUDE* nào từ tiến trình cha.
- Thêm `src/analyzer.py`: Claude APPROVE hoặc REJECT, và mọi lỗi đều thành REJECT. Có thêm phần nhận xét lệnh đang mở, chỉ để tham khảo.
- Thêm `src/journal.py` (SQLite, có trạng thái setup và lệnh giấy), `src/signal_cycle.py`, Telegram chỉ gửi tin qua urllib, các lệnh `run-once` và `review-positions`, và `scripts/claude_sample.py`.
- `fetch_frames` được tách ra khỏi `build_snapshot`.
- Reviewer độc lập tìm ra các lỗi sau, đã sửa:
  - gửi Telegram lỗi sau khi APPROVE thì lần chạy sau hỏi lại Claude (đã gom các bước ghi thành một giao dịch);
  - cơ chế "lỗi thì REJECT" chỉ bắt `ClaudeError`;
  - nến D1 đóng trong lúc giữ lệnh giấy không được ghi nhận;
  - ATR dùng cho lệnh giấy có chỗ nhìn trước tương lai;
  - tín hiệu đến muộn không bị bỏ.
- Đã thử trực tiếp: quy tắc cá nhân trong `~/.claude` không lọt vào context của bộ lọc.

## Kết quả

Trên 30 setup của backtest (2025–2026), Claude duyệt 7 setup: PF 1.29, avg R 0.12. Claude từ chối 23 setup: PF 2.13, avg R 0.50. Không có lần gọi nào lỗi.

## Bước tiếp theo

Người dùng chọn vai trò của Claude: giữ làm bộ lọc, chỉ dùng để nhận xét, hay sửa prompt rồi thử lại. Chưa kiểm tra được gửi Telegram thật vì chưa có token.

> Historical work record — not durable authority. Prefer docs/specs/ADRs for current decisions.
