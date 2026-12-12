# Nghiên cứu: giao dịch theo khối lượng và Wyckoff cho XAUUSD, BTCUSD

Ngày: 2026-12-13. Loại: nghiên cứu, chưa có quyết định triển khai.

## Kết luận

Wyckoff và các kỹ thuật đọc khối lượng hợp với kiểu đánh dài hạn, vì vùng tích lũy và phân phối của Wyckoff thường kéo dài nhiều tuần đến nhiều tháng. Giới hạn lớn nhất: trên Exness MT5, XAUUSD và BTCUSD là CFD, nên gần như chắc chắn chỉ có khối lượng tick (số lần giá thay đổi), không có khối lượng giao dịch thật.

Code đã lấy sẵn cột `tick_volume` (`src/data.py`). Cột `real_volume` trên CFD thường bằng 0, nhưng chưa kiểm tra trên dữ liệu thật của Exness.

Vì vậy chỉ nên dùng khối lượng theo kiểu so sánh tương đối trong cùng nguồn dữ liệu của sàn, không đọc như số lượng thật. Các con số và cờ tín hiệu nên do Python tính, còn việc diễn giải theo Wyckoff để Claude làm. Cách chia này khớp với kiến trúc hiện tại: Python tính chỉ báo, Claude tổng hợp, rules và risk có quyền chặn cuối cùng.

## 1. Khối lượng tick có dùng được không

- Một nghiên cứu năm 2011 về EUR/USD và EUR/CHF thấy số tick mỗi giờ tương quan ổn định với khối lượng giao dịch thật. Một nguồn khác trích lại nghiên cứu báo mức tương quan khoảng 90%, nhưng không tìm được bài gốc. Cả hai đều là dữ liệu cũ, chỉ trên các cặp FX chính, chưa có kết quả nào cho vàng hay BTC.
- Mỗi sàn đếm tick khác nhau, nên không so được khối lượng giữa các sàn.
- Hệ quả cho bot:
  - Luôn chuẩn hóa khối lượng, ví dụ chia cho trung bình 20 nến, không dùng con số tuyệt đối.
  - Khung H4 phải so với cùng khung giờ của các ngày trước, vì phiên Á luôn có ít tick hơn phiên Âu và Mỹ.
  - Khung D1 và W1 ít bị ảnh hưởng bởi phiên hơn.

## 2. Wyckoff: phần dùng được

- Ba quy luật:
  - Cung và cầu.
  - Nhân và quả: vùng tích lũy càng dài thì con sóng sau đó càng lớn.
  - Nỗ lực và kết quả: khối lượng lớn mà giá đi ít nghĩa là có lực đang hấp thụ. Đây là quy luật dễ đưa vào code nhất.
- Vùng tích lũy (theo hướng mua) gồm năm pha từ A đến E. Các sự kiện chính theo thứ tự: PS (lực mua đầu tiên), SC (bán tháo cao trào), AR (nhịp bật lên tự động), ST (kiểm tra lại đáy), Spring (giá thủng đáy vùng rồi quay lại vào trong vùng), Test với khối lượng thấp, SOS (dấu hiệu sức mạnh, giá phá lên khỏi vùng), và LPS (nhịp hồi về sau khi phá vùng). LPS là điểm vào an toàn nhất.
- Vùng phân phối (theo hướng bán) là bản đảo ngược: BC, AR, ST, UTAD (giá vượt đỉnh vùng rồi quay lại), SOW (dấu hiệu yếu), LPSY.
- Lưu ý: không phải vùng nào cũng có Spring. Các tài liệu không thống nhất quy tắc khối lượng cho từng sự kiện, và ngay tài liệu của một indicator Wyckoff cũng thừa nhận mỗi người vẽ vùng giá một cách khác. Việc gán nhãn pha mang tính chủ quan, nên để Claude diễn giải chứ không viết thành luật cứng.

## 3. Các kỹ thuật khối lượng đi kèm

| Kỹ thuật | Ý nghĩa | Tính được từ dữ liệu hiện có không |
|---|---|---|
| VSA: No demand / No supply | Nến thân hẹp, khối lượng thấp hơn 2 nến trước đó, tức không có lực tham gia | Có, chỉ cần OHLC và tick volume |
| VSA: Stopping volume và Test | Khối lượng lớn chặn đà giảm, sau đó giá quay lại kiểm tra với khối lượng thấp để xác nhận | Có |
| VSA: Climax / Upthrust | Khối lượng đột biến kèm nến đóng cửa yếu ở đỉnh, hoặc ngược lại ở đáy | Có |
| Anchored VWAP | Giá trung bình có trọng số khối lượng, tính từ một đỉnh hoặc đáy swing lớn trên D1/W1. Giá nằm trên đường này nghĩa là bên mua đang giữ quyền kiểm soát | Có, đơn giản |
| Volume Profile (POC, VAH/VAL) | POC là mức giá có nhiều khối lượng nhất. Value area chứa khoảng 70% khối lượng | Chỉ tính gần đúng được: phải lấy nến H1 hoặc M15 rồi phân bổ khối lượng vào từng mức giá |

Các ngưỡng cụ thể của VSA (độ hẹp của nến, số nến so sánh) khác nhau giữa các nguồn. Đây là lựa chọn khi cài đặt, không phải quy tắc chuẩn.

## 4. Ba hướng đưa vào bot

| | A. Dùng khối lượng làm bộ lọc xác nhận | B. Giao dịch theo vùng Wyckoff | C. Dùng các mức giá tính từ khối lượng |
|---|---|---|---|
| Cách làm | Thêm `rel_volume`, độ rộng nến/ATR, vị trí giá đóng trong nến và các cờ VSA vào snapshot. Lệnh pullback theo xu hướng chỉ được vào khi nhịp hồi có khối lượng thấp | Code tự phát hiện vùng đi ngang trên D1 và các ứng viên Spring/UTAD. Vào lệnh ở Test hoặc LPS, đặt SL dưới đáy Spring | Đưa anchored VWAP và POC/VAH/VAL vào chung danh sách key levels đang có |
| Dựa vào điều gì nhất | Khối lượng tick so sánh tương đối vẫn có ý nghĩa | Việc nhận diện vùng giá tự động được | Profile dựng từ tick volume phản ánh đúng nơi giá được chấp nhận |
| Hỏng đầu tiên khi | Nhiễu trong dữ liệu tick của sàn lấn át tín hiệu | Gán nhãn pha sai. Tín hiệu rất ít nên khó kiểm tra trên dữ liệu quá khứ | Sàn đổi nguồn dữ liệu, hoặc vùng chỉ có ít nến H1 nên profile thưa |
| Mức sửa code | Thấp | Cao | Vừa |

## Đề xuất

Làm hướng A trước, kèm anchored VWAP lấy từ hướng C. Cả hai đều khách quan và dễ viết test. Chúng bổ sung cho chiến thuật vào lệnh theo nhịp hồi D1 và để lệnh chạy theo xu hướng đã bàn trong buổi brainstorm cùng ngày.

Wyckoff (hướng B) nên dừng ở mức Claude diễn giải bối cảnh, dựa trên dữ liệu vùng giá do code tính (biên vùng, thời gian đi ngang, xu hướng khối lượng trong vùng, ứng viên Spring/UTAD). Chỉ nên biến B thành luật vào lệnh sau khi phase 6 chạy lại dữ liệu quá khứ cho kết quả tốt.

Hướng tốt hơn cho BTC: khối lượng thật từ sàn giao ngay (ví dụ dữ liệu nến công khai của Binance) có ý nghĩa hơn nhiều so với tick của CFD trên Exness. Cái giá là thêm một nguồn dữ liệu bên ngoài phải duy trì. Với vàng, chưa tìm được nguồn khối lượng thật nào miễn phí và dễ lấy.

Bước đầu tiên: khi có dữ liệu thật ở phase 2, kiểm tra `real_volume` của XAUUSD và BTCUSD có đúng bằng 0 không, và `tick_volume` thay đổi theo phiên ra sao.

## Câu hỏi còn mở

1. Có thêm nguồn khối lượng thật cho BTC (dữ liệu sàn giao ngay) không, hay chỉ dùng dữ liệu từ MT5?
2. Wyckoff chỉ là phần Claude diễn giải, hay cần có cả luật vào lệnh theo Spring và LPS?

## Nguồn

- [FX tick volume vs real volume study (PDF)](https://c.mql5.com/forextsd/forum/145/fxvolume_tick_volume_vs_real_volume_study_1.pdf)
- [Tick Volume in MT5: What It Measures and When You Can Trust It](https://www.mql5.com/en/blogs/post/782290)
- [Real volume vs tick volume (MQL5)](https://www.mql5.com/en/blogs/post/741311)
- [Tick volume vs real volume (tradingwyckoff.com)](https://tradingwyckoff.com/en/tick-volume-vs-real-volume/)
- [The Wyckoff Trading Method (TradingView)](https://www.tradingview.com/education/wyckoffmethod)
- [Wyckoff Method Explained (CMC Markets)](https://www.cmcmarkets.com/en-gb/trading-strategy/what-is-wyckoff-method)
- [Wyckoff accumulation (IG)](https://www.ig.com/uk/learn/trading/wyckoff-accumulation)
- [Volume Spread Analysis (LuxAlgo)](https://www.luxalgo.com/library/concept/volume-spread-analysis.md)
- [No-demand / No-supply Bars (LuxAlgo)](https://www.luxalgo.com/library/concept/no-demand-no-supply-bars.md)
- [Stopping Volume (LuxAlgo)](https://www.luxalgo.com/library/concept/stopping-volume.md)
- [VSA: No demand and no supply (ATAS)](https://atas.net/volume-analysis/basics-of-volume-analysis/vsa-and-cluster-analysis-no-demand-and-no-supply/)
- [Swiftedge Auction Volume Profile (TradingView)](https://in.tradingview.com/script/yZaO2xGX-Swiftedge-Auction-Volume-Profile/)
- [Volume Profile Fixed Range + Anchored VWAP (TradingView)](https://www.tradingview.com/script/Bu15itpk/)
