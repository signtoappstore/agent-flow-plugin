# Dispatch — orchestrator của `/agentflow:do`: một ticket mỗi session

Session chính là **orchestrator** của **một** ticket: hỏi `agentflow-board next` bước kế, spawn đúng agent nó trả, đọc kết quả, lặp. **Không** viết code, review, test, không tự đọc board hay chọn bước. Bảng hành động, SYS transition, chốt bằng code, model và effort nằm trong `next` (code có test, chung với loop `agentflow-autorun`). Nhiều ticket là việc của loop: mỗi ticket một session mới.

## 1. Bước kế

`agentflow-board next . --issue <n>` (`.` = repo của origin), thêm `--tick` khi chạy trong loop, `--model <m>` khi `/do --model`. Lệnh in **một** dòng JSON:

- `spawn` → `agentflow-board preflight` trước: `push: false` ⇒ dừng, không spawn, báo `push_error` (mạng chặn push / credential); `missing_env` ⇒ nêu ở báo cáo. Rồi gọi `Agent(subagent_type=<spawn.subagent_type>, run_in_background=false, prompt=<spawn.prompt>)`, thêm `effort` / `model` khi `spawn` có. Chép y nguyên, không thêm dòng. Giữ `key` cho lần `next` sau.
- `wait` → flow staging đang chạy. `--tick`: **dừng session**, loop chờ flow bằng code. Không `--tick`: `agentflow-e2e wait --issue <n> --max 14400` Bash `run_in_background: true`, không poll, không `sleep`; báo xong thì `next` (exit 2 ⇒ chạy lại).
- `stop` → dừng ticket: `why`, `human: true` = việc của người. `sys` = lệnh đã ghi (`done`: worktree đã dọn, `kept` = còn sửa dở chưa push, nêu ở báo cáo).

Exit ≠ 0 ⇒ journal `tool_error` (protocol §10, `--role run`), báo stderr, dừng ticket.

## 2. Sau mỗi kết quả

Đọc khối `RESULT` (bỏ qua narrative):

1. Không có `RESULT`: agent còn chạy nền ⇒ chờ thông báo xong. Đã dừng hẳn (chết giữa chừng) ⇒ `SendMessage` (ToolSearch) cho chính agent đó **một lần**: "làm nốt, kết thúc bằng khối RESULT" (tính một spawn). Vẫn không có ⇒ `agentflow-board sys . --issue <n> stuck --note "<agent> dừng không có RESULT, ticket ở <stage>"`, journal `tool_error`, dừng.
2. `ok` · `continue` · `assist` → `next --prev <key>`. Ticket không đổi sau lượt đó ⇒ `next` tự ghi *stuck* và trả `stop`.
3. `deploying` → như `wait`.
4. `decide` → `--tick`: dừng (người chọn trên GitHub). Không `--tick`: cổng trong terminal theo `${CLAUDE_PLUGIN_ROOT}/references/clarify.md` §Điều phối, rồi `next`.
5. `waiting_human` · `needs_info` · `blocked` · `escalated` · `abort` → dừng ticket. Riêng DEV `ready · abort` (đã gỡ `labels.agent`): `next` **một lần** (SA thiết kế lại).
6. Trần: 10 spawn mỗi session ⇒ `sys … stuck --note "quá 10 lượt spawn trong một session"`, dừng.

Context chỉ giữ một dòng `stage · kết quả` mỗi bước.

## 3. Luật

- Một ticket không bao giờ có 2 agent cùng lúc, kể cả ở session khác: spawn hay `transition` bị chặn `[AF:claim]` ⇒ dừng, báo ticket đang chạy ở session khác.
- Lượt agent dài là bình thường: chưa có kết quả thì không spawn lại, không gửi tin.
- Chỉ dừng **giữa** hai spawn. Không hỏi người giữa chain (trừ cổng ask khi không `--tick`). Việc cần người nằm trên GitHub (comment + label + mention) và trong báo cáo.

## 4. Báo cáo

Một khối ≤ 6 dòng: `#n` + tiêu đề (nhóm: các sub đi cùng), các bước đã đi qua (`design → in_progress → in_review → in_qc | ready_to_merge`), PR + sha, việc người cần làm tiếp (kèm link), số lần spawn.
