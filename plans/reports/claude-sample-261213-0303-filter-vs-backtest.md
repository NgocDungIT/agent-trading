# Thử Claude làm bộ lọc trên 30 setup lấy từ backtest

Ngày: 2026-12-13.

- Lệnh chạy: `python -m scripts.claude_sample --n 30`, model `claude-opus-5-5` (giá trị mặc định của `CLAUDE_MODEL`).
- Dữ liệu: `data/history` (Exness demo). Mỗi symbol lấy 15 lệnh gần nhất của backtest theo cấu hình hiện tại (không có luật vùng cản, tắt bộ lọc khối lượng), từ 2025-01 đến 2026-12.
- Câu trả lời từng lệnh nằm trong `data/history/claude_sample.jsonl` (thư mục này không commit).

## Kết luận

**Trên mẫu này, Claude không lọc được lệnh xấu, ngược lại còn bỏ đi phần lớn lệnh tốt.** Claude từ chối 23 trên 30 setup, và nhóm bị từ chối có kết quả tốt hơn nhóm được duyệt:

| Nhóm | Lệnh | Win | Avg R | Profit factor |
|---|---|---|---|---|
| Claude APPROVE | 7 | 29% | 0.12 | 1.29 |
| Claude REJECT | 23 | 43% | 0.50 | 2.13 |
| Claude lỗi | 0 | – | – | – |

Theo symbol:
- XAUUSD: Claude duyệt 3/15 lệnh. Trong 12 lệnh bị từ chối có 6 lệnh lãi từ +1.9R đến +4.7R.
- BTCUSD: Claude duyệt 4/15 lệnh, và cả 4 lệnh đó đều thua (−1R).

Cả 30 lần gọi đều trả về câu trả lời hợp lệ. Như vậy các flag của CLI và cách gửi prompt qua stdin hoạt động ổn định.

## Giới hạn

- Mẫu nhỏ (30 lệnh), mức chênh có thể chỉ là ngẫu nhiên.
- Prompt chứa ngày tháng và giá thật. Với các giai đoạn nằm trong dữ liệu huấn luyện của model, Claude có thể "nhớ" diễn biến sau đó. Lần này mẫu chủ yếu nằm trong năm 2025–2026. Nếu Claude có nhớ thì kết quả lẽ ra phải nghiêng về phía làm bộ lọc trông tốt hơn, nhưng thực tế lại ngược lại.
- Bản script chạy lần này còn tính cả lệnh bị đóng do hết dữ liệu (lệnh XAUUSD short ngày 2026-12-10, −0.18R). Bản hiện tại đã loại các lệnh này ra.

## Lựa chọn cho người dùng

1. **Giữ Claude làm bộ lọc như plan.** Chạy SIGNAL_ONLY trên demo rồi đánh giá lại khi có thêm dữ liệu. Nhược điểm: bot sẽ bỏ qua khoảng 3/4 số tín hiệu.
2. **Chỉ dùng Claude để nhận xét.** Mọi setup do code tìm ra đều mở lệnh (giấy, rồi thật ở các phase sau). Claude chỉ ghi nhận xét Wyckoff và mức độ tin cậy vào journal và Telegram, để sau này so sánh. Hướng này khớp với kết quả mẫu thử.
3. **Sửa prompt rồi thử lại.** Hiện prompt khuyến khích từ chối ("rejecting is always acceptable"). Có thể đổi thành chỉ từ chối khi có bằng chứng rõ ràng ngược hướng lệnh, rồi chạy lại mẫu trên các lệnh khác (ví dụ dùng `--since`).
