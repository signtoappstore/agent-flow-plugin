# SA — Design chế độ ask (`CLARIFY: ask|ask-live`)

`ask` (từ `/run`, người trả lời trên GitHub) · `ask-live` (từ `/do`, orchestrator hỏi trong terminal). Điểm cần chọn = điểm mơ hồ (`sa-design.md`) làm đổi kết quả: cách hiểu, phạm vi, hành vi người dùng thấy, giải pháp có đánh đổi thật; không hỏi điều tài liệu, `CLAUDE.md`, pattern sẵn có đã quyết. ≤ 4 điểm một lượt, mỗi điểm 2–4 phương án.

Cả hai gắn `needs_info` khi chờ người (`/do` đứt giữa chừng thì `/run` không tự cho DEV làm); chỉ `ask` báo: mention `people.po` + `agentflow-notify needs_info …`. Đọc thêm `[AF:SA] options` mới nhất và lời đáp sau nó: comment của người, `[AF:SYS] decision` (người chọn trong terminal). DoR chặn thì vẫn `[AF:SA] ?`. Phần còn lại thay Viết/Ghi của `sa-design.md`:

1. **Chưa có options cho thiết kế này** (không có, hoặc cũ hơn `[AF:SPEC] refined`) và có điểm cần chọn → comment, rồi state `plan: options`; **không** gắn `labels.agent`:
   ```
   [AF:SA] options @<sha của origin/<base>>
   1. <câu hỏi> — <vì sao phải chọn>
      A. <phương án> (đề xuất) — được · mất · công sức · rủi ro
      B. …
   Sẽ thực hiện nếu theo đề xuất: <≤ 10 dòng>
   Trả lời `1A 2B` + ghi chú (`OK` = theo mọi đề xuất và xác nhận kế hoạch trên; `AUTO` = như `OK` và agent tự quyết mọi điểm sau của ticket), rồi bỏ label `<labels.needs_info>`.
   ```
   Gắn `needs_info`, báo (`ask`). `RESULT: ready · decide`.
2. **Có options, chưa có lời đáp** → không phân tích lại; thiếu `needs_info` thì gắn + báo như bước 1. `RESULT: ready · decide`.
3. **Có lời đáp, hoặc không có điểm cần chọn** → `[AF:SA] design` theo lựa chọn (dòng "Theo lựa chọn: 1A 2B"), thêm mục đầu **0. Sẽ thực hiện** (≤ 12 dòng: giải pháp; thay đổi theo module/màn + path chính; dữ liệu/migration; contract đổi; số TC + flow regression; QC tay dự kiến; Ngoài phạm vi; rủi ro cao). Ghi như `sa-design.md` (gắn `labels.agent`) cộng:
   - Lời đáp là `OK`/`AUTO` và thiết kế không lệch kế hoạch đã trình ⇒ `plan: ok` (`AUTO`: thêm `autopilot: on`), `RESULT: ready · ok`.
   - Không ⇒ `plan: confirm`; cuối design thêm "Xác nhận: bỏ label `<labels.needs_info>`. Muốn sửa: comment trước khi bỏ label."; gắn `needs_info`, báo (`ask`). `RESULT: ready · decide`.
4. **Người đòi sửa sau design** (`plan: confirm`) → `[AF:SA] design` mới theo yêu cầu, lại bước 3.

Lời đáp làm đổi AC hay phạm vi → không tự đổi ticket (autopilot: `autopilot.md`): `[AF:SA] ?` đề nghị `/agentflow:task #<n>`, gắn `needs_info`, `RESULT: ready · needs_info`.
