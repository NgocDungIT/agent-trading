---
title: "Cook phase 2: nền tảng dữ liệu và chỉ báo"
date: 2026-12-12
summary: "Viết config, MT5Client Real/Mock, data, chỉ báo, snapshot với 58 test; sửa 4 lỗi từ review; chờ đăng nhập MT5 demo để chạy với dữ liệu thật"
---

# Cook phase 2: nền tảng dữ liệu và chỉ báo

## What happened
- Làm phase 2 của plan `261212-1607-ai-trading-bot` (Giai đoạn 1 của brief) trên máy Windows: `src/config.py`, `src/mt5_client.py`, `src/data.py`, `src/indicators.py`, `src/snapshot.py`, `src/main.py`, `scripts/export_sample_data.py`, cùng 58 test.
- Lần chạy test đầu tiên không tìm được swing nào trên dữ liệu tổng hợp. Nguyên nhân: nến mở cửa đúng bằng giá đóng của nến trước, nên đỉnh nào cũng bằng nến bên cạnh, và quy tắc so sánh nghiêm ngặt `>` ở cả hai bên loại hết. Đã đổi thành `>` bên trái và `>=` bên phải: với đỉnh phẳng, nến đầu tiên được tính.
- Review độc lập không thấy nhìn trước tương lai, không lộ secret và không sai công thức. Review tìm ra 4 lỗi quan trọng, tất cả đã sửa và có test:
  - Khi thị trường đóng cửa, "bây giờ" bị lấy theo tick cũ của symbol đó.
  - Không có cảnh báo khi độ lệch giờ server khác với config.
  - EMA200 chưa đủ ấm khi chỉ có 300 nến.
  - `min_bars` có thể đặt thấp hơn số nến EMA200 cần.

## Decision
- Lấy 600 nến thay vì 300. Brief yêu cầu ít nhất 300, và với 600 nến giá trị khởi tạo SMA chỉ còn khoảng 2% trong EMA200.
- Độ lệch giờ server lấy theo config, CLI chỉ cảnh báo khi tick mới nhất cho thấy độ lệch khác.

## Next steps
- Đăng nhập tài khoản demo Exness trên MT5, rồi chạy `python -m scripts.export_sample_data`, `pytest -m mt5` và lệnh snapshot.
- Làm tiếp phase 1 trên Mac công ty.

> Historical work record — not durable authority. Prefer docs/specs/ADRs for current decisions.
