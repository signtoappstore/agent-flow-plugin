# `/agentflow:do` có người — cổng trước chain

Người dùng đang ngồi trước terminal: được hỏi **tối đa một câu** ở các điểm 2–6 và Nhận lại. Mọi câu có option cuối "Tự quyết theo đề xuất" (clarify.md §Autopilot). Ticket `autopilot: on` thì không hỏi mà lấy đề xuất (trừ điểm 2; điểm 6 chỉ chạy tiếp khi người đã trả lời sau comment chặn). Sau khi chain bắt đầu thì không hỏi nữa, trừ cổng ask ở điểm 9 (trước khi DEV code).

## Trước chain

1. **Tìm item**: `#n` hoặc link `…/<owner>/<repo>/issues/<n>` (repo khác origin ⇒ dừng). `issue_read method=get`; đã đóng ⇒ dừng, đề nghị mở lại + comment lý do. `agentflow-board group . --issue <n> --subs` → `in_group` ⇒ dừng, chỉ sang `/agentflow:do #<cha>`; `subs` khác rỗng = ticket cha (điểm 5). `next` trả "issue chưa có trên board" ⇒ `add_project_item`, rồi coi Status trống như `backlog`.
2. **`next` dừng "ticket của người"** (không `labels.agent`, assign cho người khác) → hỏi một câu xác nhận trước khi tiếp quản; không trả lời thì dừng. Có `labels.agent` thì assignee không quan trọng.
3. **`next` dừng "không nhãn agent"** (người tự làm dở ở stage sau `ready`) → hỏi "agent tiếp quản #n ở <stage>?". Đồng ý thì gắn `labels.agent` (`transition --add agent`) rồi `next`.
4. **`backlog`** (cha có `free`: điểm 5 trước) → cổng của PO: tóm tắt 3 dòng (AC, Size/Priority, còn thiếu gì; cha: các sub). Autopilot ⇒ làm `${CLAUDE_PLUGIN_ROOT}/skills/task/SKILL.md` mode `#n` theo clarify.md §Task **Tự quyết**, Ready thì chạy chain. Không ⇒ AskUserQuestion "Hoàn thiện spec ngay (Recommended)" (làm task skill mode `#n`, PO xác nhận Ready rồi chain) · "Dừng". Không tự ghi `ready` ngoài hai đường đó và SYS *grouped* (điểm 5).
5. **Ticket cha** (`subs` khác rỗng; `free` = sub còn gộp được, `taken` = sub không gộp + lý do):
   - Cha từ `ready` trở đi = ticket nhóm (protocol §2), không hỏi: báo `Nhóm #<n>: #a #b … chung một PR`, chạy chain (`next` tự đồng bộ Status các sub).
   - Cha ở `backlog`, `free` khác rỗng ⇒ **đề xuất chung một PR**: AskUserQuestion, preview mỗi sub một dòng `#<sub> <tiêu đề> · <Status>`, rồi `không gộp: #<sub> — <why>`:
     - **"Chung một PR (Recommended)"** — DEV code hết các sub trước, rồi gom một lượt flow automation + Đỏ trước + Đối chiếu hợp đồng → staging + chạy flow → chốt → QC cho cả nhóm (một nhánh, PR `Closes` cha + từng sub); sub theo Status cha; SA vẫn soát DoR từng sub.
     - "Từng sub riêng" — dừng, liệt kê `/agentflow:do #<sub>` (sub Ready), `/agentflow:task #<sub>` (sub Backlog).
     - "Hoàn thiện spec trước" — dừng, đề nghị `/agentflow:task #<n>`.
     Chọn chung = PO xác nhận cổng Ready của cha ⇒ `agentflow-board sys . --issue <n> grouped --group "<sub gộp>" --note "<sub không gộp + lý do>"` rồi chain. Chưa trả lời ⇒ dừng, không ghi gì.
   - `free` rỗng ⇒ điểm 4, kèm `taken`.
6. **`blocked` / `needs_info`** (`next` dừng, `next` đã gỡ chờ theo `waiting_on` nếu issue chờ đã đóng) → đọc comment chặn mới nhất, trình cho người: đã trả lời chưa? Người xác nhận đã gỡ → bỏ label rồi `next`; không thì dừng.
7. **`ready_to_merge`** → `next` tự xử (PR đã merge → *done*, QC người đã pass → *qc-manual-pass*, góp ý → DEV `rework`). Dừng "chờ người merge" → báo, in link PR. Không bao giờ merge.
8. `--model` → `next --model <m>` (DEV của ticket này). `--auto` / `--ask` → bật / tắt autopilot của ticket (clarify.md §Autopilot): `transition --set autopilot=on` / `--unset autopilot` kèm `[AF:SYS] decision`, trước chain.
9. **Chế độ ask** (`clarify.implement`, mặc định): `next` giao SA design `CLARIFY: ask-live`. RESULT `decide`, hay ticket `needs_info` có state `plan: options|confirm` → cổng trong terminal theo clarify.md §Điều phối: người chọn phương án (chọn mọi đề xuất = xác nhận; khác đề xuất ⇒ xác nhận Sẽ thực hiện), DEV mới bắt đầu.

## Nhận lại ticket đã làm

State có `design`/`pr` ⇒ trước chain: `agentflow-base drift --branch <branch> --since <design>` (bỏ phần thiếu), in ≤ 5 dòng **Nhận lại #n**: dừng ở đâu (Status, `step`, `next`), dùng lại gì (hợp đồng, flow @`test_sha` khi bằng head), base (`behind_base`, `overlap`, `conflict`, `since.files`), bước sẽ chạy.
- `conflict` ở `in_qc`/`ready_to_merge` ⇒ hỏi "Sync <base> gỡ conflict? (về In Review + chạy lại flow)". Có ⇒ `agentflow-board sys . --issue <n> sync --expect <stage> --note "conflict <file>"` rồi `next`. Ở stage khác: DEV tự sync (protocol §8), lần chốt thấy conflict thì giao DEV verify.
- Mở lại (OPEN, Status `done`): lý do = comment của người sau `[AF:SYS] done`; không có ⇒ hỏi, ghi `[AF:SYS] decision`. Rồi `agentflow-board sys . --issue <n> reopened --note "PR #<m> — <lý do>"` → `next` (SA thiết kế lại).
