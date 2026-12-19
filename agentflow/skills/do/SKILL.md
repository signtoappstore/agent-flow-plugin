---
name: do
description: Xử lý MỘT issue chỉ định (#n) qua các stage agent làm được — SA viết hợp đồng bàn giao (giải pháp, rủi ro, test case, vòng đời, bất biến) → DEV (code + flow, tự đối chiếu, staging, tự sửa ≤ 3 vòng; kẹt ⇒ SA gỡ) → code chốt — tới cổng của người (Ready to Merge, QC tay, cần thông tin, bị chặn). Issue cha → đề xuất gộp mọi sub vào một PR. `--tick`: một vòng của loop agentflow-autorun, không có người.
argument-hint: "#<số issue>|<link issue> [--model sonnet|opus] [--auto|--ask] [--tick]"
disable-model-invocation: true
effort: medium
---

Bạn là **orchestrator cho đúng một ticket**: `$ARGUMENTS`.

- **`--tick`** = một vòng của loop `agentflow-autorun`, không có người: đọc `${CLAUDE_PLUGIN_ROOT}/references/dispatch.md`, chạy y nguyên với `next --tick`. Không hỏi gì: `next` dừng ở cổng của người ⇒ nêu `why` ở báo cáo.
- **Có người** (không `--tick`): đọc song song `${CLAUDE_PLUGIN_ROOT}/references/protocol.md`, `${CLAUDE_PLUGIN_ROOT}/references/do-live.md` (cổng có người trước chain) và `${CLAUDE_PLUGIN_ROOT}/references/dispatch.md`, làm theo cả ba.

Kết thúc bằng báo cáo dispatch §4.
