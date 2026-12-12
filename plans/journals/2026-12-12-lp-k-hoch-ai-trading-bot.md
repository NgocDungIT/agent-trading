---
title: Lập kế hoạch AI trading bot
date: 2026-12-12
summary: "Chốt claude -p harness với OAuth token, deploy trên Mac với MT5 trong máy ảo Windows, viết plan 6 phase và push lên GitHub"
---

# Lập kế hoạch AI trading bot

## What happened
Đọc brief AI trading bot (XAUUSD/BTCUSD, Exness MT5) và brainstorm qua nhiều vòng. Viết plan `plans/261212-1607-ai-trading-bot/` gồm 6 phase. Lưu brief gốc kèm các quyết định vào `docs/project-brief.md`. Init git và push lên `NgocDungIT/agent-trading`, nhánh `main`.

## Decision
- Gọi Claude bằng `claude -p` với `CLAUDE_CODE_OAUTH_TOKEN`, dùng kiến trúc harness: một lượt, không có tool, ép `--json-schema`. Chế độ `--bare` không nhận OAuth token, nên harness phải tự cô lập cấu hình và xóa `ANTHROPIC_API_KEY` khỏi môi trường subprocess.
- Rủi ro về điều khoản dùng gói thuê bao cho bot tự động đã được nêu, chủ dự án chấp nhận.
- Code và deploy trên Mac. Thư viện `MetaTrader5` chỉ chạy trên Windows, nên MT5 chạy trong máy ảo Parallels. Nếu không chạy được thì dùng MetaApi.
- Không dùng Docker. Dùng các mặc định chỉ báo đã đề xuất: fractal 2+2, Wilder, chỉ tính trên nến đã đóng.

## Next steps
Thứ Hai, trên Mac công ty, chạy phase 1: kiểm tra chip, hỏi chính sách công ty, chạy thử `claude -p`, kiểm chứng MT5 trong máy ảo. Sau đó làm phase 2 (Giai đoạn 1 của brief).

> Historical work record — not durable authority. Prefer docs/specs/ADRs for current decisions.
