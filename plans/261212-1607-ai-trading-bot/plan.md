---
title: "AI Trading Bot XAUUSD & BTCUSD trên Exness MT5"
description: "Bot đánh dài hạn (giữ 1–6 tuần) theo nhịp hồi D1: code quyết định vào và thoát lệnh, Claude (claude -p) làm bộ lọc và diễn giải Wyckoff, risk bằng code cứng có quyền phủ quyết, thực thi qua MT5."
status: in-progress
priority: P1
effort: 15.5d
branch: main
tags: [feature, backend, trading, experimental]
blockedBy: []
blocks: []
created: 2026-12-12
updated: 2026-12-13
---

# AI Trading Bot XAUUSD & BTCUSD trên Exness MT5

## Overview

Python lấy nến, tính chỉ báo và chạy chiến lược phương án C:

- Vào lệnh theo nhịp hồi trên D1 khi W1 và D1 đồng thuận.
- Nhịp hồi phải có khối lượng thấp.
- Điểm vào được kích hoạt trên H4.
- Đóng 50% ở 2R, phần còn lại để stop dời theo 3×ATR D1.

Claude được gọi qua `claude -p` như một hàm thuần, không có tool. Claude chỉ duyệt hoặc từ chối setup do code tìm ra, và diễn giải bối cảnh theo Wyckoff. Lớp risk viết bằng code cứng, có quyền chặn cuối cùng trước khi lệnh tới MT5. Claude không bao giờ đặt lệnh hay sửa giá trong lệnh.

Vì code là bên quyết định vào và thoát lệnh, toàn bộ chiến lược được backtest ở phase 4, trước khi tốn công làm phần Claude và phần đặt lệnh.

- Yêu cầu gốc: [docs/project-brief.md](../../docs/project-brief.md). Các quyết định đã chốt nằm ở cuối file đó.
- Cơ sở cho thay đổi ngày 2026-12-13: [brainstorm chiến thuật dài hạn](../reports/brainstorm-261213-0040-long-term-trading-strategies.md), [nghiên cứu khối lượng và Wyckoff](../reports/research-261213-0040-volume-wyckoff-techniques.md).

## Phases

| # | Phase | Brief | Effort | Status |
|---|-------|-------|--------|--------|
| 1 | [Cài đặt Mac công ty và kiểm chứng MT5](./phase-01-mac-setup-and-mt5-spike.md) | — | 3h | In progress |
| 2 | [Nền tảng: config, MT5Client, data, chỉ báo, snapshot](./phase-02-foundation.md) | Giai đoạn 1 | 2d | Completed |
| 3 | [Chỉ báo dài hạn: hướng, khối lượng, VSA, anchored VWAP, vùng Wyckoff](./phase-03-long-term-volume-indicators.md) | Mới | 1.5d | Completed |
| 4 | [Chiến lược bằng code và backtest](./phase-04-code-strategy-and-backtest.md) | Thay Giai đoạn 5 | 3d | Completed |
| 5 | [Claude làm bộ lọc, SIGNAL_ONLY, Telegram, journal](./phase-05-claude-filter-signal-only.md) | Giai đoạn 2 | 2d | Completed |
| 6 | [Risk, executor, quản lý lệnh, SEMI_AUTO, kill switch](./phase-06-risk-executor-position-management.md) | Giai đoạn 3 | 3d | Pending |
| 7 | [AUTO, scheduler, heartbeat, report, deploy](./phase-07-auto-scheduler-deploy.md) | Giai đoạn 4 | 2d | Pending |

Dừng sau mỗi phase để người dùng review. Cuối mỗi phase phải chạy toàn bộ test, tóm tắt những gì đã làm, những gì còn thiếu và những gì người dùng cần kiểm tra.

**Điểm quyết định sau phase 4:** người dùng xem kết quả backtest rồi chọn một trong ba hướng: làm tiếp, chỉnh chiến lược, hoặc dừng.

## Thay đổi ngày 2026-12-13

| Trước | Sau |
|---|---|
| Vào lệnh theo setup H4, một TP cố định | Vào lệnh theo nhịp hồi D1, kích hoạt trên H4. Đóng 50% ở 2R, phần còn lại để stop dời theo chandelier 3×ATR D1 |
| Claude đề xuất lệnh (entry, SL, TP, điểm số) | Code đề xuất lệnh, Claude `APPROVE` hoặc `REJECT` và diễn giải Wyckoff |
| Luật đồng thuận dựa trên điểm số của Claude | Luật đồng thuận dựa trên hướng do code tính (giá đóng so với EMA50, độ dốc, cấu trúc) |
| SL trong [0.5, 3]×ATR H4 | SL trong [1, 3]×ATR D1 |
| Replay lịch sử là phase cuối, tùy chọn | Backtest là phase 4, bắt buộc |
| Không có phần quản lý lệnh đang mở | Có quản lý lệnh: dời stop chỉ theo hướng an toàn hơn, chốt từng phần, Claude nhận xét lệnh mở mỗi ngày (chỉ tham khảo) |

## Dependencies

- Phase 3 và 4 làm được trên Mac với Mock. Riêng backtest cần lịch sử dài, xuất từ MT5 thật (phase 1 và 2).
- Phase 5 cần Claude Code CLI và `CLAUDE_CODE_OAUTH_TOKEN` đã cài ở phase 1.
- Phase 6 và 7 cần đã chốt cách chạy MT5 trên Mac (máy ảo Windows hoặc MetaApi).

## Success Criteria

- [ ] `pytest` qua hết trên Mac, không cần MT5 và không gọi Claude thật.
- [ ] Backtest phase 4 chạy trên ít nhất 2 năm dữ liệu H4 của mỗi symbol, không nhìn trước, và báo cáo có đủ các chỉ số.
- [ ] Bot chạy SIGNAL_ONLY trên tài khoản demo ít nhất 2 tuần, có journal và tín hiệu Telegram.
- [ ] Mọi lần chặn lệnh đều ghi rõ luật nào chặn và vì sao.
- [ ] Không thể gửi lệnh lên tài khoản thật khi `LIVE_TRADING` chưa bật.
- [ ] Không có đường code nào nới SL của lệnh đang mở ra xa hơn.

## Câu hỏi còn mở

1. Mac công ty là Apple Silicon hay Intel? Công ty có cho cài Parallels và MT5, và cho chạy bot cá nhân 24/7 trên máy đó không? Phase 1 sẽ trả lời.
2. Chạy MT5 bằng máy ảo Windows (đề xuất) hay MetaApi? Phase 1 sẽ trả lời.
3. Sau backtest phase 4 (xem [báo cáo](../reports/backtest-261213-0127-phase-4-baseline.md)), đã chốt: bỏ luật vùng cản và tắt bộ lọc khối lượng. Người dùng chốt thêm: vẫn giao dịch BTCUSD, và vẫn giữ size 50% khi W1 neutral.
4. Các câu cần chốt trước phase 6 (xem phase 6): cách chốt 50% ở TP1, lỗ ngày/tuần tính theo equity hay balance, news blackout cho BTC, loại lệnh.
5. Tài khoản Exness có tính swap cho XAUUSD và BTCUSD không, và mức bao nhiêu?
6. Vai trò của Claude ([báo cáo mẫu thử](../reports/claude-sample-261213-0303-filter-vs-backtest.md)). Người dùng chốt ngày 2026-12-13: **giữ Claude làm bộ lọc**, chạy demo SIGNAL_ONLY rồi mới đánh giá lại. Cách đánh giá: sau giai đoạn demo, xuất lại lịch sử, chạy backtest và `scripts.claude_sample --since <ngày bắt đầu demo>`, rồi so nhóm APPROVE với nhóm REJECT. So thêm với các lệnh giấy trong journal.
