---
title: "AI Trading Bot XAUUSD & BTCUSD trên Exness MT5"
description: "Bot phân tích đa khung W1/D1/H4 với Claude (claude -p) làm bộ não, rules và risk bằng code cứng có quyền phủ quyết, thực thi qua MT5."
status: in-progress
priority: P1
effort: 12d
branch: main
tags: [feature, backend, trading, experimental]
blockedBy: []
blocks: []
created: 2026-12-12
---

# AI Trading Bot XAUUSD & BTCUSD trên Exness MT5

## Overview

Python lấy nến và tính chỉ báo. Claude, gọi qua `claude -p` như một hàm thuần (snapshot vào, JSON ra, không có tool), tổng hợp và đề xuất lệnh. Lớp rules và risk viết bằng code cứng, có quyền chặn cuối cùng trước khi lệnh tới MT5. Claude không bao giờ đặt lệnh trực tiếp.

Yêu cầu gốc: [docs/project-brief.md](../../docs/project-brief.md). Các quyết định thay đổi so với brief nằm ở cuối file đó, mục "Quyết định đã chốt".

## Phases

Phase 1 là phần chuẩn bị máy Mac. Từ phase 2 trở đi khớp với "Giai đoạn 1–5" của brief.

| # | Phase | Brief | Effort | Status |
|---|-------|-------|--------|--------|
| 1 | [Cài đặt Mac công ty và kiểm chứng MT5](./phase-01-mac-setup-and-mt5-spike.md) | — | 3h | In progress |
| 2 | [Nền tảng: config, MT5Client, data, chỉ báo, snapshot](./phase-02-foundation.md) | Giai đoạn 1 | 2d | In progress (chờ dữ liệu thật) |
| 3 | [Analyzer, rules, SIGNAL_ONLY, Telegram, journal](./phase-03-analyzer-signal-only.md) | Giai đoạn 2 | 2d | Pending |
| 4 | [Risk, executor, SEMI_AUTO, kill switch](./phase-04-risk-executor-semi-auto.md) | Giai đoạn 3 | 3d | Pending |
| 5 | [AUTO, scheduler, heartbeat, report, deploy](./phase-05-auto-scheduler-deploy.md) | Giai đoạn 4 | 2d | Pending |
| 6 | [Replay lịch sử (tùy chọn)](./phase-06-historical-replay.md) | Giai đoạn 5 | 2d | Pending |

Dừng sau mỗi phase để người dùng review. Cuối mỗi phase phải chạy toàn bộ test, tóm tắt những gì đã làm, những gì còn thiếu và những gì người dùng cần kiểm tra.

## Dependencies

- Phase 2 bắt đầu được ngay trên Mac với Mock. Riêng phần `RealMT5Client` cần kết quả kiểm chứng của phase 1 mới chạy thật được.
- Phase 3 cần Claude Code CLI và `CLAUDE_CODE_OAUTH_TOKEN` đã cài ở phase 1.
- Phase 4–5 cần đã chốt cách chạy MT5 trên Mac (máy ảo Windows hoặc MetaApi).

## Success Criteria

- [ ] `pytest` qua hết trên Mac, không cần MT5 và không gọi Claude thật.
- [ ] Bot chạy SIGNAL_ONLY trên tài khoản demo ít nhất 2 tuần, có journal và tín hiệu Telegram.
- [ ] Mọi lần chặn lệnh đều ghi rõ luật nào chặn và vì sao.
- [ ] Không thể gửi lệnh lên tài khoản thật khi `LIVE_TRADING` chưa bật.

## Câu hỏi còn mở

1. Mac công ty là Apple Silicon hay Intel? Công ty có cho cài Parallels và MT5, và cho chạy bot cá nhân 24/7 trên máy đó không? Phase 1 sẽ trả lời.
2. Chạy MT5 bằng máy ảo Windows (đề xuất) hay MetaApi? Phase 1 sẽ trả lời.
3. Loại lệnh là market hay pending? Lỗ ngày/tuần tính theo equity hay balance? News blackout có áp cho BTC không? Cần chốt trước phase 4.
