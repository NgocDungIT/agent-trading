---
phase: 1
title: "Cài đặt Mac công ty và kiểm chứng MT5"
status: pending
priority: P1
effort: "3h"
dependencies: []
---

# Phase 1: Cài đặt Mac công ty và kiểm chứng MT5

## Goal

Trên Mac công ty, clone được repo, chạy được Python và `claude -p`, và biết chắc cách nào chạy được MT5 thật để kết nối Exness demo.

## Bối cảnh

- Thư viện Python `MetaTrader5` chỉ có bản cho Windows và giao tiếp trực tiếp với `terminal64.exe` trên cùng máy. App MT5 cho Mac chạy bằng Wine nên thư viện Python không kết nối được.
- Code chính (config, chỉ báo, snapshot, rules, risk, Claude harness) chạy trên macOS bình thường bằng `MockMT5Client`.
- Hướng đề xuất là máy ảo Windows (Parallels). MT5, `MetaTrader5` và cả bot chạy trong máy ảo. Code giữ đúng brief, nên sau này chuyển sang Windows VPS không phải sửa gì.
- Nếu máy ảo không chạy được thì dùng MetaApi: một dịch vụ cloud bên thứ ba kết nối tài khoản MT5 thay mình. Cách này phải đưa mật khẩu MT5 cho họ và phải trả phí.

## Tasks & Steps

### A. Kiểm tra máy và chính sách công ty (làm trước tiên)
1. Xem loại chip: `uname -m` (`arm64` là Apple Silicon, `x86_64` là Intel). Ghi kết quả vào phần "Kết quả" bên dưới.
2. Hỏi IT hoặc kiểm tra MDM: có được cài Parallels/VMware, MT5, Claude Code không, và có được để máy chạy 24/7 cho việc cá nhân không. Nếu không được thì dừng ở đây và chọn nơi deploy khác. Code vẫn viết trên Mac như bình thường.

### B. Lấy repo và môi trường Python
3. `git clone https://github.com/NgocDungIT/agent-trading.git && cd agent-trading`
4. Cài Python 3.11 trở lên (qua Homebrew `brew install python@3.11` hoặc pyenv), rồi `python3.11 -m venv .venv && source .venv/bin/activate`.
5. Chưa cần `pip install`. Phase 2 sẽ tạo `requirements.txt`.

### C. Claude Code CLI và OAuth token
6. Cài Claude Code CLI theo hướng dẫn chính thức, ghi lại phiên bản (`claude --version`).
7. Chạy `claude setup-token` (cần gói Pro, Max, Team hoặc Enterprise). Lưu token vào trình quản lý mật khẩu. **Không dán token vào chat hay commit lên git.**
8. Thử một lệnh tối giản, chạy từ một thư mục trống:
   ```bash
   mkdir -p /tmp/claude-probe && cd /tmp/claude-probe
   env -u ANTHROPIC_API_KEY CLAUDE_CODE_OAUTH_TOKEN="<token>" claude -p "Trả về JSON {\"ok\": true}" \
     --tools "" --output-format json --no-session-persistence
   ```
   Kết quả cần đạt: exit code 0, có trường `result`. Ghi lại thời gian chạy.
9. Thử thêm `--json-schema '{"type":"object","properties":{"ok":{"type":"boolean"}},"required":["ok"]}'` và kiểm tra có trường `structured_output` không.

### D. Kiểm chứng MT5 trong máy ảo (spike)
10. Cài Parallels Desktop và Windows 11. Mac Apple Silicon chỉ cài được Windows 11 ARM.
11. Trong Windows: cài MT5 bản Exness, đăng nhập **tài khoản demo**.
12. Cài Python 3.11 **bản x64** cho Windows, rồi `pip install MetaTrader5 pandas`.
13. Chạy đoạn kiểm tra:
    ```python
    import MetaTrader5 as mt5
    assert mt5.initialize(), mt5.last_error()
    print(mt5.account_info().trade_mode)          # 0 = demo
    print([s.name for s in mt5.symbols_get("*XAU*")])
    print(len(mt5.copy_rates_from_pos("XAUUSDm", mt5.TIMEFRAME_W1, 0, 300) or []))
    mt5.shutdown()
    ```
    Thay `XAUUSDm` bằng tên thật vừa in ra. Làm tương tự với BTCUSD và khung W1/D1/H4.
14. Ghi lại số nến W1 thực tế có được của BTCUSD. Số này quyết định ngưỡng thiếu nến ở phase 2.

## Kết quả (điền vào ngày thứ Hai)

| Mục | Kết quả |
|---|---|
| Chip (`uname -m`) | |
| Chính sách công ty cho phép VM/MT5/24-7 | |
| `claude -p` + OAuth token chạy được | |
| `--json-schema` trả `structured_output` | |
| MT5 + `MetaTrader5` chạy trong VM | |
| Tên symbol Exness (XAU, BTC) | |
| Số nến W1 của BTCUSD | |
| Quyết định: VM / MetaApi / nơi khác | |

## Verification

- Bảng "Kết quả" được điền đủ và đã commit lên repo.
- Có quyết định rõ ràng cho câu hỏi 1 và 2 trong `plan.md`.

## Rủi ro

- **Windows ARM chạy x64 qua giả lập:** MT5 hoặc `MetaTrader5` có thể không chạy. Khi đó chuyển sang MetaApi, hoặc deploy trên Windows VPS.
- **Máy công ty:** dùng token của gói Claude cá nhân và chạy bot giao dịch cá nhân trên máy công ty có thể vi phạm chính sách. Cần hỏi IT trước.
- **`ANTHROPIC_API_KEY`:** nếu biến này tồn tại trong môi trường, `claude -p` sẽ dùng nó thay cho OAuth token và tính tiền API. Luôn chạy với `env -u ANTHROPIC_API_KEY`.
