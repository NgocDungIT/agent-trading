# Brainstorm: chiến thuật và kỹ thuật cho kiểu đánh dài hạn

Ngày: 2026-12-13. Loại: brainstorm, chưa có quyết định triển khai. Báo cáo liên quan: [research-261213-0040-volume-wyckoff-techniques.md](./research-261213-0040-volume-wyckoff-techniques.md).

## Kết luận

Bot hiện tại được thiết kế để vào lệnh ngắn: có tín hiệu thì vào, để giá chạm SL hoặc TP, và không có bước nào xử lý lệnh trong lúc đang giữ. Muốn đánh dài hạn thì thứ cần làm thêm nhiều nhất là quản lý lệnh khi đang mở: dời SL theo giá, chốt lời từng phần, xem lại lệnh khi nến D1 đóng. Cách vào lệnh chỉ cần sửa ít.

Đề xuất là phương án C bên dưới: vào lệnh theo nhịp hồi trên D1, rồi để lệnh chạy theo xu hướng với stop dời theo ATR D1.

## Hợp đồng brainstorm

- Kết quả mong muốn: chọn bộ chiến thuật và kỹ thuật phù hợp với cách giữ lệnh nhiều ngày đến nhiều tuần, khớp với kiến trúc W1/D1/H4 đang có.
- Ràng buộc: Claude không đặt lệnh trực tiếp; rules và risk có quyền chặn cuối cùng; không tự nới luật rủi ro; chỉ báo do Python tự tính.
- Ngoài phạm vi: buổi brainstorm không viết code, không sửa `settings.yaml` và không sửa plan.
- Tiêu chí hoàn thành: người dùng chọn được một hướng, và các luật bị xung đột với hướng đó đều đã được nêu ra để người dùng quyết.

## Hiện trạng (đọc từ repo)

- Lệnh được vào theo tín hiệu H4 và bot chạy mỗi khi nến H4 đóng (brief mục 9).
- SL bị giới hạn trong khoảng 0.5 đến 3×ATR H4 (`config/settings.yaml`). Một nến D1 gồm khoảng 6 nến H4, nên ATR D1 vào khoảng 2.4×ATR H4. Như vậy SL rộng nhất chỉ khoảng 1.2×ATR D1, tức là một nhịp dao động bình thường của nến ngày cũng đủ quét SL. Giới hạn này quá chặt để giữ lệnh nhiều tuần.
- Schema trả về từ Claude chỉ có một mức `tp` cố định. Hệ thống không có bước nào xem lại lệnh đang mở.
- Hệ thống chưa tính đến chi phí giữ lệnh qua đêm (swap) và rủi ro giá nhảy khi thị trường mở lại sau cuối tuần.

## Ba hướng chiến thuật

| | A. Swing theo nhịp hồi D1 | B. Position trend-following (phá đỉnh/đáy kiểu Donchian) | C. Lai: vào lệnh như A, thoát lệnh như B |
|---|---|---|---|
| Thời gian giữ | 3 đến 15 ngày | Vài tuần đến vài tháng | 1 đến 6 tuần |
| Vào lệnh | W1 và D1 cùng hướng, giá hồi về EMA20/50 D1 hoặc vùng HL, H4 xác nhận cấu trúc đổi chiều | Giá phá đỉnh hoặc đáy 20 hay 55 ngày theo hướng W1 | Giống A |
| Thoát lệnh | TP ở vùng cản D1, thường R:R 2 đến 3 | Stop dời theo giá (chandelier, khoảng 3×ATR D1), không đặt TP | Chốt 1/3 đến 1/2 ở 2R, dời SL về hòa vốn, phần còn lại để stop dời theo |
| Dựa vào điều gì nhất | Thị trường có những nhịp hồi rõ ràng | Có những xu hướng dài để bù cho nhiều lệnh thua nhỏ | Cả hai điều trên, nhưng mức độ phụ thuộc vừa phải hơn |
| Hỏng đầu tiên khi | Giá đi một mạch không hồi, bỏ lỡ cả con sóng | Thị trường đi ngang và giật qua lại, thua liên tục nhiều lệnh | Đi ngang kéo dài: phần lệnh còn lại liên tục bị quét ở hòa vốn |
| Mức sửa code | Thấp, vì chỉ báo hiện có đã đủ | Phải thêm kênh Donchian, bỏ TP và đổi schema | Vừa phải: phải thêm vòng quản lý lệnh |

Kiểu đánh ngược xu hướng tại vùng W1 không được đề xuất, vì lệnh cắt ngược xu hướng rất khó giữ lâu.

## Các kỹ thuật quan trọng hơn điểm vào lệnh

1. Dời stop theo giá: dùng chandelier (đỉnh cao nhất kể từ lúc vào lệnh trừ k×ATR D1), hoặc dời theo đáy swing D1 gần nhất. Luật cứng: chỉ được kéo SL lại gần giá, không bao giờ nới ra xa hơn.
2. Chốt lời từng phần và dời SL về hòa vốn, để giảm áp lực tâm lý khi giữ lệnh lâu.
3. Xem lại lệnh khi nến D1 đóng: Claude trả về `HOLD`, `TIGHTEN_SL` hoặc `CLOSE`. Code chỉ thực hiện những thay đổi làm giảm rủi ro.
4. Lọc trạng thái thị trường: chỉ vào lệnh khi EMA50 D1 có độ dốc rõ và cấu trúc là HH_HL hoặc LH_LL. Gặp `range` thì đứng ngoài. Các chỉ báo này đã có trong `src/indicators.py`.
5. Tính lot với cả rủi ro giá nhảy: khi giữ qua cuối tuần hoặc qua tin FOMC, giá có thể nhảy vượt SL và lỗ thật lớn hơn 1%.
6. Chi phí swap: giữ BTC hoặc vàng hàng tuần có thể tốn kha khá. Cần kiểm tra mức swap của loại tài khoản Exness đang dùng.

## Xung đột với các luật đã chốt (người dùng quyết)

- SL tối đa 3×ATR H4 quá hẹp cho kiểu giữ lâu. Lựa chọn: (a) giữ nguyên, chấp nhận đây thực chất vẫn là swing ngắn; (b) đổi sang giới hạn theo ATR D1, ví dụ 1 đến 3×ATR D1. Rủi ro mỗi lệnh vẫn là 1%, chỉ có lot nhỏ hơn.
- Lỗ ngày 3% và lỗ tuần 6%: nếu tính theo equity thì phần lỗ tạm thời của lệnh đang giữ có thể kích hoạt luật dừng. Câu hỏi "equity hay balance" đã nằm trong danh sách chờ chốt trước phase 4.
- Mỗi symbol tối đa 1 lệnh: luật này chặn việc nhồi thêm lệnh khi xu hướng đã xác nhận. Đề nghị giữ nguyên.
- News blackout ±60 phút chỉ chặn lệnh mới, không bảo vệ lệnh đang giữ qua tin.

## Hướng tốt hơn

Thay đổi đáng cân nhắc nằm ở việc ai ra quyết định vào và thoát lệnh. Luật vào và thoát lệnh nên viết bằng code cứng để kiểm tra được trên dữ liệu quá khứ ở phase 6, còn Claude đóng vai trò bộ lọc thứ hai (đồng ý hoặc từ chối) và giải thích lý do.

Lý do: kiểu đánh dài hạn cho rất ít lệnh, chỉ vài lệnh mỗi tháng, nên chạy demo 2 tuần không đủ để đánh giá. Quyết định của Claude thì không chạy lại trên dữ liệu quá khứ được với giá rẻ, và phase 6 hiện chỉ thử một mẫu nhỏ quyết định của Claude. Cái giá là đổi vai trò của Claude so với brief mục 5, một quyết định kiến trúc cần người dùng đồng ý.

## Bước tiếp theo

Nếu người dùng chọn C, cập nhật plan chủ yếu ở hai chỗ: phase 3 thêm schema quản lý lệnh; phase 4 thêm trailing stop, chốt từng phần và đổi giới hạn SL.

## Câu hỏi còn mở

1. "Lâu dài" là giữ khoảng 1 đến 2 tuần (swing) hay vài tuần đến vài tháng (position)?
2. Có đổi giới hạn SL từ ATR H4 sang ATR D1 không?
3. Giữ Claude làm người quyết định chính, hay chuyển sang để code quyết định và Claude làm bộ lọc?
4. Tài khoản Exness có tính swap cho XAUUSD và BTCUSD không, và mức bao nhiêu?
