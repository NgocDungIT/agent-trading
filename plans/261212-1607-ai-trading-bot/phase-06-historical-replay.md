---
phase: 6
title: "Replay lịch sử (tùy chọn)"
status: pending
priority: P3
effort: "2d"
dependencies: [5]
---

# Phase 6: Replay lịch sử (Giai đoạn 5 của brief, tùy chọn)

## Goal

Dựng lại snapshot tại các thời điểm trong quá khứ để kiểm tra rules, và chạy thử Claude trên một mẫu nhỏ các thời điểm đó.

## Steps

1. Viết `MockMT5Client` dạng "tua thời gian": chỉ trả về những nến đã đóng tính đến thời điểm T, để không nhìn trước tương lai.
2. Chạy snapshot và rules trên toàn bộ các mốc H4 trong khoảng thời gian chọn (không gọi Claude). Thống kê luật nào chặn bao nhiêu lần.
3. Chọn một mẫu nhỏ (ví dụ 30–50 mốc) gửi qua `claude -p`. Lần lượt từng lệnh và có khoảng nghỉ giữa các lệnh để không ăn hết giới hạn gói thuê bao. Ghi kết quả vào một journal riêng.
4. So sánh quyết định với diễn biến giá sau đó, rồi xuất báo cáo bằng `report.py`.

## Files

- Create: `scripts/replay.py`, `tests/test_replay.py`.

## Verification

- Test chống nhìn trước: snapshot tại T giống hệt snapshot dựng từ dữ liệu bị cắt tại T.
