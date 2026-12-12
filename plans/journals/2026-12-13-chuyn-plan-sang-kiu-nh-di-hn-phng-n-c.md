---
title: Chuyển plan sang kiểu đánh dài hạn phương án C
date: 2026-12-13
summary: "Plan AI trading bot đổi sang giữ lệnh 1–6 tuần, code quyết định, Claude làm bộ lọc, backtest đưa lên phase 4"
---

# Chuyển plan sang kiểu đánh dài hạn phương án C

## Chuyện gì đã xảy ra

Buổi brainstorm cho thấy bot theo plan cũ thực chất là swing ngắn. SL tối đa 3×ATR H4 chỉ bằng khoảng 1.2×ATR D1, Claude chỉ đặt một TP cố định, và không có bước nào quản lý lệnh đang mở.

Phần nghiên cứu về khối lượng và Wyckoff cho thấy Exness MT5 chỉ có `tick_volume` cho XAUUSD và BTCUSD. Vì vậy khối lượng chỉ dùng được khi so sánh tương đối.

Báo cáo:
- plans/reports/brainstorm-261213-0040-long-term-trading-strategies.md
- plans/reports/research-261213-0040-volume-wyckoff-techniques.md

## Quyết định (người dùng chốt)

- Phương án C: vào lệnh theo nhịp hồi D1, kích hoạt trên H4. Đóng 50% ở 2R, phần còn lại để stop dời theo chandelier 3×ATR D1.
- SL nằm trong [1, 3]×ATR D1, thay cho [0.5, 3]×ATR H4.
- Code quyết định vào và thoát lệnh. Claude chỉ APPROVE hoặc REJECT setup và diễn giải Wyckoff.
- Khối lượng là bộ lọc cho nhịp hồi. Wyckoff chỉ ở mức Claude diễn giải, chưa có luật vào lệnh theo Spring/LPS.

## Thay đổi trong plan

- Đánh số lại phase 3 đến 7.
- Phase 3 mới: chỉ báo khối lượng, cờ VSA, anchored VWAP, vùng đi ngang D1.
- Phase 4 mới: chiến lược viết bằng code và backtest bắt buộc. Phase này thay cho phase replay tùy chọn cũ.
- Phase 6 thêm phần quản lý lệnh. Executor từ chối mọi yêu cầu nới SL.
- Brief có thêm các quyết định 7 đến 11.

## Bước tiếp theo

- Hoàn tất dữ liệu thật ở phase 2, rồi kiểm tra `real_volume` và độ sâu lịch sử H4.
- Trước phase 6 cần chốt: cách chốt 50% ở TP1 (tách 2 lệnh hay bot tự đóng một nửa), lỗ ngày/tuần tính theo equity hay balance, news blackout cho BTC, loại lệnh.

> Historical work record — not durable authority. Prefer docs/specs/ADRs for current decisions.
