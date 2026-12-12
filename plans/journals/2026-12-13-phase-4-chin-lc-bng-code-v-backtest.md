---
title: "Phase 4: chiến lược bằng code và backtest"
date: 2026-12-13
summary: "Strategy và backtest chạy được trên lịch sử Exness; đúng luật plan chỉ có 1–7 lệnh vì luật vùng cản; chẩn đoán cho thấy XAUUSD có lợi thế, BTCUSD không"
---

# Phase 4: chiến lược bằng code và backtest

## Chuyện gì đã xảy ra

- Viết `src/strategy.py`: các hàm setup, kích hoạt H4, tính điểm vào/SL/TP1 và quản lý lệnh, đều là hàm thuần.
- Viết `src/metrics.py` và `scripts/backtest.py`. `scripts/export_sample_data.py` có thêm `--bars`. Đã xuất 16–19 nghìn nến H4 mỗi symbol vào `data/history`.
- Reviewer độc lập tìm ra 6 lỗi, đã sửa hết:
  - stop dời chạy cả trước TP1;
  - khi khớp TP1, SL có thể bị nới;
  - setup cũ vẫn còn sống khi D1 đảo chiều;
  - test chống nhìn trước tương lai quá yếu;
  - số liệu theo nhóm bị méo vì lãi kép;
  - nến Chủ Nhật của vàng khiến setup bị đánh giá hai lần.
- `pytest`: 143 passed.

## Kết quả

- Với đúng luật trong plan: XAUUSD có 4 đến 7 lệnh, BTCUSD có 1 đến 2 lệnh. Nguyên nhân chính là luật vùng cản (< 1×ATR D1) và việc mất hướng D1 khi nhịp hồi đóng dưới EMA50.
- Chẩn đoán với luật vùng cản và R:R tắt:
  - XAUUSD: 48 đến 61 lệnh, profit factor khoảng 2.2, tốt ở cả in-sample lẫn out-of-sample.
  - BTCUSD: profit factor khoảng 0.8 đến 1.0.
- Bộ lọc khối lượng không giúp gì.

## Bước tiếp theo

Người dùng quyết định về luật vùng cản (đây là luật rủi ro), bộ lọc khối lượng, BTCUSD và size 50%. Chi tiết trong plans/reports/backtest-261213-0127-phase-4-baseline.md.

> Historical work record — not durable authority. Prefer docs/specs/ADRs for current decisions.
