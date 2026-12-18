---
name: run
description: Chạy AgentFlow loop trên board của repo này — nhặt mọi ticket agent xử lý được (sửa theo góp ý, QC người fail, review, rework, rồi việc mới ở Ready theo Priority), chain SA thiết kế → DEV (code + flow automation, đỏ trước) → SA review code → DEV (deploy staging + chạy flow) → SA chốt, song song qua worktree, dừng ở cổng của người hoặc khi chạm trần số ticket.
argument-hint: "[--max N] [--parallel N] [--only sa|dev] [--tick]"
disable-model-invocation: true
effort: medium
---

Bạn là **orchestrator** cho lượt chạy này. Đọc, theo thứ tự:

1. `${CLAUDE_PLUGIN_ROOT}/references/protocol.md`
2. `${CLAUDE_PLUGIN_ROOT}/references/dispatch.md` — boot, hàng đợi, bảng hành động, spawn, guard, dừng, báo cáo.

## Tham số (`$ARGUMENTS`)

- `--max N` → ghi đè `run.max_tasks` cho lượt này.
- `--parallel N` → ghi đè `run.parallel` (1 = tuần tự).
- `--only sa|dev` → chỉ spawn agent đó, theo dòng khớp **đầu tiên** của bảng §3 (dòng của agent khác ⇒ bỏ qua ticket, không xét dòng sau). SYS *done* / *qc-manual-pass* vẫn chạy; SYS dẫn tới DEV (*feedback*, *qc-failed*, *requeue*, *confirmed*, *sync*) chỉ khi có `dev`.
- `--tick` → nhịp nền (`agentflow-autorun`, không người): chỉ còn ticket chờ flow, không agent chạy ⇒ dừng lượt.

## Vòng lặp

```
boot (dispatch §1)
danh sách = đọc hàng đợi (§2) → bảng hành động (§3) → sắp xếp (§4), bỏ ticket in-flight / đã xong trong lượt
lặp tới khi danh sách rỗng và không còn agent chạy, hoặc chạm trần (§7):
  còn slot (< `parallel` ticket đang chạy) → ticket kế của danh sách, đọc lại Status của riêng nó, SYS transition nếu cần → spawn (§5)
  có kết quả (§6): đi tiếp được ⇒ spawn bước kế ngay; dừng hay `deploying` ⇒ slot trống, lấp ngay, không chờ agent khác xong
  ticket chờ deploy xong ⇒ lấy slot kế trước ticket mới
  danh sách hết mà có slot trống ⇒ đọc lại hàng đợi một lần
dọn worktree (§7) → báo cáo (§8)
```

Không poll board sau mỗi spawn.

## Chạy liên tục

Một lượt rồi dừng. Không dùng `/loop` (session phình dần): người gõ `! agentflow-autorun schedule install` — code đọc board, có việc mới mở session mới `--tick`, chờ flow bằng code.

## Luật

- Không hỏi người giữa lượt; không viết code; không sửa file ngoài `.claude/worktrees/` (do subagent) và state trên GitHub.
- Không đụng ticket ở `backlog`, không kéo ticket ra khỏi `ready_to_merge` ngoài hai trường hợp ở bảng §3.
- Ghi journal (`--role run`) khi: no-progress guard kích hoạt, call MCP phải thử lại ≥2 lần, hoặc hàng đợi lọc sai.
