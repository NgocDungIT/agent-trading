---
title: "Phase 3: chỉ báo dài hạn, khối lượng và vùng Wyckoff"
date: 2026-12-13
summary: "Thêm hướng xu hướng, rel_volume, cờ VSA, anchored VWAP và vùng đi ngang D1 vào snapshot; 90 test qua; chưa kiểm được trên dữ liệu MT5 thật"
---

# Phase 3: chỉ báo dài hạn, khối lượng và vùng Wyckoff

## Chuyện gì đã xảy ra

- `src/indicators.py` có thêm các hàm thuần: `trend_direction`, `relative_volume`, `relative_volume_by_slot`, `bar_features`, `vsa_flags`, `extreme_position`, `anchored_vwap`, `find_trading_range`.
- `src/snapshot.py` có thêm `direction`, `rel_volume` và `bar` cho mỗi khung, cùng các trường `vsa_d1`, `anchored_vwap` và `trading_range_d1`.
- Config có thêm hai mục `volume` và `wyckoff`.
- `pytest`: 90 passed (trước đó là 58).

Reviewer độc lập không tìm thấy lỗi nhìn trước tương lai. Đã sửa hai điểm reviewer nêu:
- Anchored VWAP có thể neo sai nến khi lịch sử D1 bắt đầu giữa tuần của swing W1. Giờ trường hợp này bị bỏ qua và có ghi log. Ngoài ra bot cảnh báo khi giá swing W1 không khớp với cực trị trên D1.
- Kiểm tra số nến tối thiểu chưa tính đủ cho `rel_volume` theo khung giờ của H4. Đã bổ sung.

Đã thêm test chống vẽ lại cho các hàm khối lượng, test các giá trị biên của VSA, và test tính tay anchored VWAP trên dữ liệu W1 gộp từ D1.

## Rủi ro còn mở

- Chưa kiểm tra được dữ liệu thật, vì MT5 trên máy chưa đăng nhập tài khoản demo.
- Nếu XAUUSD có nến D1 ngắn vào Chủ Nhật thì cờ VSA và `rel_volume` của vàng sẽ bị lệch. Khi đó cần lọc nến này ở tầng `data`.

## Bước tiếp theo

Đăng nhập tài khoản demo Exness, xuất dữ liệu thật, kiểm tra `real_volume`, `tick_volume` và nến Chủ Nhật, rồi mới sang phase 4.

> Historical work record — not durable authority. Prefer docs/specs/ADRs for current decisions.
