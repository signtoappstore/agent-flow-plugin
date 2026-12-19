# DEV — verify (`MODE=verify`)

## 7. Kết quả trên staging

**Kết quả** — `agentflow-e2e wait --issue <n>`, Bash `timeout: 170000`, tới khi hết exit 2; không có lượt chạy hay `head` ≠ head PR ⇒ Khởi chạy. `deploy`: `reset` (người reset staging) ⇒ Khởi chạy; `timeout`, `stalled` ⇒ **Staging không do ticket**, vẫn kẹt ⇒ `[AF:DEV] blocked` pipeline-timeout + sha; `failure` ⇒ log: `actions_list method=list_workflow_runs` theo head → `get_job_logs failed_only=true return_content=true tail_lines=200`. Do diff của ticket ⇒ sửa (tính một vòng); flaky ⇒ `agentflow-board rerun <REPO>` rồi Khởi chạy (≤ 2 lần mỗi run, quá thì `skipped`); còn lại ⇒ **Staging không do ticket**.

**Staging không do ticket** (dữ liệu test thiếu/bẩn, staging sập, runner kẹt, pipeline đỏ do base hay ticket khác) ⇒ DEV tự gỡ theo `${CLAUDE_PLUGIN_ROOT}/references/staging.md`, không tính vòng, rồi Khởi chạy lại; ngoài tầm (billing, secret/credential thiếu, tài khoản Apple/Google, OTP, máy tắt mà `ops` không cứu) ⇒ `[AF:DEV] blocked`.

**Vòng sửa** — flow fail ⇒ phân định (`automation.md` §Phân định): do test ⇒ sửa flow / gắn id; do code ⇒ sửa code, Đối chiếu hợp đồng lại phần vừa sửa (`dev-code.md` §5). Commit, push, Khởi chạy đủ bộ ở head mới (không có gì phải build ⇒ không deploy); phải chờ pipeline ⇒ state `next: DEV đọc kết quả flow`, `RESULT: in_review · deploying`, dừng; không ⇒ Kết quả. Mỗi lượt chạy fail do ticket: state `test_round` +1 (thiếu = 0, ghi cùng lần ghi kế). Tối đa `run.max_test_rounds` vòng; vượt mà chưa có `assist: done` ⇒ **Nhờ SA** (dev.md §8) kèm báo cáo như Lỗi block; có rồi ⇒ **Lỗi block**. Lỗi hạ tầng, ticket khác không tính vòng.

**Lỗi block** — vẫn fail sau vòng SA gỡ: comment issue dòng đầu `[AF:DEV] blocked` (không giới hạn 10 dòng), mỗi TC fail một mục, cuối comment: TC đã pass + câu hỏi/đề xuất cho người; state `test_round: 0`, `--unset assist` (người gỡ `blocked` = chu kỳ mới).

```
<k>. TC<j> / AC<i> — <chặn | nặng>
   Môi trường: <staging.url | thiết bị> @<staging sha> · flow <file>
   Bước: … · Kỳ vọng: … · Thực tế: …
   Bằng chứng: <đoạn log, tên ảnh>
   Đã thử: <vòng 1..k đã sửa gì>
   Nghi vấn: <file:line hoặc vùng code>
```
