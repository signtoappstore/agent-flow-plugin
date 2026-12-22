# Làm rõ yêu cầu — auto · ask

Đọc khi: `/agentflow:task` (§Task), orchestrator chế độ ask (§Điều phối), câu hỏi về ticket (§Autopilot). SA chế độ ask: `sa-ask.md`; SA, DEV của ticket `autopilot: on`: `autopilot.md`.

## Chế độ

Hai cổng: `task` (trước khi ghi ticket) và `implement` (trước khi DEV code). Chế độ đọc từ `clarify.<cổng>` trong `agentflow.yaml` của repo; thiếu key hay cả block ⇒ `ask`.

- **auto** — agent tự phân tích, chọn phương án tốt nhất và hợp nhất (tài liệu sản phẩm, hành vi đang chạy, tech stack, pattern sẵn có), ghi mỗi quyết định kèm căn cứ. Chỉ dừng hỏi khi thiếu thứ không suy ra được.
- **ask** — agent đưa **điểm cần chọn** (≤ 4 mỗi lượt, mỗi điểm 2–4 phương án, đề xuất đứng đầu kèm "(Recommended)", mỗi phương án nói được/mất) cùng **Sẽ thực hiện** theo đề xuất; người chọn. Chọn mọi đề xuất = xác nhận; khác đề xuất hay không có điểm nào ⇒ trình Sẽ thực hiện để xác nhận. Chưa xác nhận ⇒ không ghi ticket, DEV không bắt đầu. Cổng `implement` chỉ hỏi khi `/do` có người; loop tự quyết (§Điều phối).

Điểm cần chọn chỉ gồm thứ làm đổi kết quả: cách hiểu yêu cầu mơ hồ, phạm vi, hành vi người dùng thấy, giải pháp khi ≥ 2 cách khả thi có đánh đổi thật. Không hỏi điều tài liệu, `CLAUDE.md`, pattern sẵn có đã quyết.

## Task

**ask** — skill §2–§9 như viết, thêm:
- Mục §3 có ≥ 2 hướng sản phẩm hợp lý (phạm vi, luồng, luật) → AskUserQuestion, option = hướng, preview = được/mất khi cần so.
- Thay "chờ PO duyệt" của §4: trình bản nháp kèm **Sẽ thực hiện**, mỗi issue một dòng `<tạo | sửa #n> "<tiêu đề>" · type · <k> AC · Priority/Size · nền tảng · assignee · milestone · cha/sub · Bị chặn/Liên quan`, rồi `→ <board.status.backlog>` + comment `[AF:SPEC]`. AskUserQuestion: "Ghi lên GitHub (Recommended)" · "Sửa" (hỏi sửa gì, soạn lại, trình lại) · "Huỷ" (không ghi gì). Chỉ chạy §5 sau "Ghi lên GitHub".

**auto** — §1, §2 như viết; thay phần hỏi của §3 và bước duyệt nháp của §4:
- Không hỏi (trừ khi không có mô tả). Mỗi điểm mở của checklist §3 tự chọn theo thứ tự căn cứ: tài liệu/design → hành vi đang chạy → bản nhỏ nhất vẫn có giá trị và an toàn cho người dùng (có đường lỗi, không mất dữ liệu).
- Luật, con số, ngưỡng tự đặt vào section cuối body `### Giả định (agent tự chọn)`, mỗi dòng `- <quyết định> — <căn cứ>`, thay cho `Chưa rõ`. Thứ chỉ PO biết mà không có căn cứ (bằng chứng bug, hạn chót, đối tác) → vẫn `Chưa rõ` + `needs_info`.
- Trùng gần giống → tạo mới kèm `Liên quan #m`; trùng hẳn → không tạo, báo #m. Cấu trúc theo dấu hiệu §3: chung mục tiêu ⇒ cha + sub-issue, khác mục tiêu ⇒ N ticket, không dấu hiệu ⇒ 1. Priority/Size, label nền tảng theo checklist, assignee = login `get_me`, milestone mở gần hạn nhất.
- Lint + bảng chấm §4 vẫn chạy: `errors`, `warnings`, ✗ thì tự sửa; trạng thái không áp dụng ⇒ dòng `Không áp dụng` kèm căn cứ. Ghi luôn (§5); `[AF:SPEC] created` thêm `auto · <k> giả định`.
- Cổng Ready (§6) vẫn hỏi PO — agent không đưa ticket ra khỏi Backlog khi người chưa xác nhận: câu hỏi liệt kê các Giả định. PO muốn đổi giả định → hỏi điểm đó như ask, cập nhật body (§5 mode `#n`), xét lại §6.

**Tự quyết** (option ở mọi câu hỏi, §Autopilot) ⇒ từ điểm đó ticket đang soạn (cha: cả sub) theo **auto** ở trên, trừ thứ chỉ PO biết (vẫn hỏi); body ghi kèm state block `autopilot: on`. Cổng Ready §6 đạt ⇒ chuyển Ready không hỏi (`[AF:SPEC] created … · autopilot`), rồi §8 chạy `/agentflow:do #n` (assignee = login `get_me`); chưa đạt ⇒ ở Backlog, báo thiếu gì.

## Autopilot

Theo **từng ticket**: state `autopilot: on`. Bật khi người chọn **"Tự quyết theo đề xuất"** ở một câu hỏi về ticket, trả lời `AUTO` trên GitHub, gõ `/agentflow:do #n --auto` hay loop `--auto`; cha bật ⇒ cả nhóm. Tắt (`off`): `/agentflow:do #n --ask`. Bật = người xác nhận trước mọi cổng của ticket, kể cả Ready.

**Câu hỏi** — mọi AskUserQuestion về một ticket (`/task`, `/do`, §Điều phối) có option cuối "Tự quyết theo đề xuất" (mô tả: "lấy đề xuất ở câu này và mọi câu sau, agent tự quyết tới khi xong"); phương án thật ≤ 3, đề xuất đứng đầu. Chọn ⇒ câu đó và các câu còn lại lấy đề xuất, không hỏi nữa; lần ghi kế của ticket thêm state `autopilot: on` + `[AF:SYS] decision` nêu lựa chọn.

**Agent quyết thay người** (SA, DEV) — `${CLAUDE_PLUGIN_ROOT}/references/autopilot.md`.

## Điều phối

`agentflow-board next` giao SA design `CLARIFY: ask-live` khi `/do` có người, `clarify.implement: ask`, không `autopilot: on`; còn lại `auto`. `[AF:SYS] decision` = lời người nhập trong terminal, đọc như comment của người.

**`--tick`** — không hỏi: SA tự quyết theo đề xuất, ghi căn cứ (điểm sản phẩm đã chốt ở `/task`). `/do` đứt giữa cổng (`needs_info` + `plan`), người gỡ label ⇒ `options`: SA theo lời đáp, điểm chưa đáp theo đề xuất; `confirm`: có comment của người sau `[AF:SA] design` mới nhất ⇒ SA thiết kế lại, không ⇒ SYS *confirmed* → DEV.

**`/do` có người** — RESULT `decide`, hoặc ticket mang `needs_info` có state `plan: options|confirm`:
1. `plan: options` → đọc `[AF:SA] options` mới nhất; AskUserQuestion mỗi điểm một câu (≤ 4 mỗi lượt, đủ lượt cho mọi điểm), option = phương án, đề xuất đầu "(Recommended)", preview = được/mất, cuối là option Tự quyết (§Autopilot: chọn ⇒ lời đáp `AUTO`). Comment `[AF:SYS] decision` (`1A 2B`; mọi điểm chọn đề xuất ⇒ `OK`; hay `AUTO`; + nguyên văn ghi chú). `SendMessage` (ToolSearch) cho chính SA vừa chạy: "Người dùng chọn <…> (`[AF:SYS] decision`). Làm `sa-ask.md` bước 3, kết thúc bằng RESULT."; agent không còn ⇒ `next` (SA `MODE=design`, `CLARIFY: ask-live`).
2. `plan: confirm` → in mục **0. Sẽ thực hiện** của `[AF:SA] design` mới nhất + link, AskUserQuestion:
   - "Xác nhận — DEV bắt đầu (Recommended)" ⇒ `agentflow-board sys . --issue <n> confirmed` (gỡ cả `needs_info`), rồi `next`.
   - "Sửa" ⇒ hỏi sửa gì, `[AF:SYS] decision` ghi nguyên văn, `SendMessage` SA làm `sa-ask.md` bước 4, lại bước 2.
   - "Tự quyết theo đề xuất" ⇒ như Xác nhận, thêm `transition --set autopilot=on` kèm `[AF:SYS] decision`.
   - "Dừng ở đây" ⇒ giữ (thiếu thì gắn) `needs_info`, `[AF:SYS] decision` "dừng trước khi code: bỏ label `<labels.needs_info>` = xác nhận, comment = yêu cầu sửa". Báo cáo, dừng.
3. Mỗi `SendMessage` tính một spawn (trần dispatch §2).
