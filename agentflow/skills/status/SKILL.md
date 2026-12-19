---
name: status
description: Tổng quan AgentFlow của repo này — số ticket theo stage, loop agentflow-autorun, việc chờ người (merge, QC tay, cần thông tin, bị chặn), bất thường (issue đóng mà chưa Done, cột ngoài mapping). --metrics thêm cycle time, first-pass yield, số lần review/QC fail, token + thời gian agent mỗi ticket/bước, thống kê journal. Chỉ đọc.
argument-hint: "[--metrics] [--days N]"
disable-model-invocation: true
allowed-tools: Bash(agentflow-board inspect*) Bash(agentflow-board items*) Bash(agentflow-board metrics*) Bash(agentflow-journal stats*) Bash(agentflow-metrics*) Bash(agentflow-autorun schedule status*)
---

**Chỉ đọc — không ghi gì lên GitHub.** Dùng `agentflow-board` (một lệnh trả kết quả đã gom, rẻ token hơn đọc từng issue qua MCP).

## 1. Đếm

Đọc `agentflow.yaml` (schema gate), chạy:

```bash
agentflow-board inspect "<board.url>" --done "<board.status.done>" --repo <owner/repo>
agentflow-board items "<board.url>" --open --fields "Status,<fields.priority>" --repo <owner/repo>
agentflow-autorun schedule status
```

In bảng theo **stage** (`board.status`: tên cột → stage), không in từng card trừ dòng chờ người:

```
<repo> · board <title>
backlog         <n>
ready           <n>    (QC người trả về: <k>)
in_progress     <n>    (rework: <k>)
in_review       <n>
in_qc           <n>    (chờ QC tay: <k>)
ready_to_merge  <n>    ← chờ merge: #a, #b
done            <n>
Chờ người: needs-info #… · blocked #… · qc-manual #…
Loop: <log cuối · chờ thử lại #… | chưa cài: `! agentflow-autorun schedule install`>
```

## 2. Bất thường (mỗi cái một dòng `⚠`, kèm cách sửa)

- `closed_not_done` khác rỗng → issue đóng, card chưa done: loop chuyển; bật workflow *Item closed*.
- Option Status ngoài mapping có card (inspect `open_by_status` có tên không thuộc `board.status`) → card vô hình với agent.
- Status `(trống)` → card chưa vào luồng.
- Ticket **không** mang `labels.agent` ở `in_progress`…`in_qc` → người làm tay hay thiếu label, agent bỏ qua; muốn agent tiếp quản: `/agentflow:do #n`.
- Ticket mang `labels.agent` ở `in_progress` không có rework label → DEV run trước có thể đã chết; loop hay `/agentflow:do #n` resume.
- Ticket mang `labels.agent` ở `in_qc` không có `labels.qc_manual` → luồng cũ, loop bỏ qua: kéo về Ready hoặc đóng.
- `.claude/worktrees/af-<n>` của issue đã đóng → loop dọn cuối nhịp, hoặc `agentflow-base clean --issue <n>`.

Sạch → `✓ không có bất thường`.

## 3. `--metrics` — **chỉ khi `$ARGUMENTS` có `--metrics`**, không thì bỏ qua mục này

```bash
agentflow-board metrics "<board.url>" --days <N|30> --stages "ready_to_merge=<board.status.ready_to_merge>" \
  --parked "<labels.blocked>,<labels.needs_info>,<labels.qc_manual>"
agentflow-metrics --days <N|30>
agentflow-journal stats
```

In nguyên output, thêm tối đa 3 dòng **nhận định**: first-pass yield thấp → agent nào hay bị trả về và vì sao (đọc 1–2 lần trả về gần nhất); bước chiếm phần lớn token-eq → nêu nó; journal có ≥ 3 entry cùng loại → gợi `/agentflow:learn`.
