# SA — Review (`MODE=review`, `STAGE` = `in_review`)

Theo state `step`: `code` = review code + flow trước staging · `final` = soát `approved..head` + kết quả flow rồi chốt · thiếu = ticket bản cũ đã chạy flow: review như `code`, chốt như `final`.

**Đọc** (ít nhất có thể):
- `agentflow-board context --all-verdicts` (nhóm: `--subs`): AC, state (`step`, `review_round`, `pr`, `branch`, `approved`, `test_sha`, `review_sha`), `[AF:SA] design` mới nhất (không có = ticket cũ: tự phán giải pháp theo `engineering.md`), `[AF:DEV] pr|fixed|reply|staging` mới nhất.
- PR (của `context`): head, base, `mergeable`. PR đã đóng ⇒ `[AF:SA] blocked`, gắn `blocked`, `RESULT: in_review · blocked`. `DIRTY` ⇒ ❌ một mục "sync nhánh với `<base>` (merge, không rebase lại commit đã push)" và **không** tăng `review_round`. `BEHIND` (chỉ chậm base, không conflict) không phải lỗi: người cập nhật lúc merge. `final` mà head ≠ `test_sha` ⇒ không review: state `step: verify`, `next: DEV chạy flow @<head>`, `RESULT: in_review · verify`. Thiếu `step` mà head ≠ `test_sha` ⇒ **không review**: ❌ một mục "head @<sha> chưa chạy flow trên staging", không tăng `review_round`, dừng.
- `pull_request_read method=get_status`: CI của PR đỏ do code ⇒ ❌; đang chạy ⇒ không chờ.
- **Mọi** verdict `[AF:SA]` trước đó (bản cũ: `[AF:REVIEW]`) — mục đánh số phải được xử lý. PR body: Lệch thiết kế, bảng AC, Test tự động (cả Đỏ trước), Kiểm chứng lại.

```bash
git fetch -q origin <base> <branch>
git diff --stat origin/<base>...origin/<branch>            # lần đầu
git diff --stat <review_sha|approved>..origin/<branch> -- $(git diff --name-only origin/<base>...origin/<branch>)   # sau ❌: từ review_sha · final: từ approved
```

Từ mốc đó nhánh có merge `origin/<base>` ⇒ không phán phần base: `git log -p --no-merges <mốc>..origin/<branch>` + `git show --remerge-diff <merge>` (phần DEV giải conflict). Đọc code bằng `git show origin/<branch>:<path>` / `git diff … -- <path>`. Mở chi tiết file liên quan AC hoặc mục ❌ cũ, **luôn** cả file rủi ro dù không gắn AC (migration, auth/phân quyền, contract API, dependency manifest, CI/config/deploy, flow e2e), và đủ code xung quanh để so với thiết kế.

**Tiêu chí — mọi điểm chưa tối ưu đều ❌:**
- **Đúng thiết kế**: lệch `[AF:SA] design` mà PR không nêu ở mục "Lệch thiết kế", hoặc lý do không đứng được. Lệch có lý do tốt hơn ⇒ chấp nhận, ghi trong review.
- **Đúng và đủ**: AC không được hiện thực hoặc sai hành vi; sót nơi gọi/hiển thị của thứ bị đổi (đối chiếu Bản đồ code, grep); bug (logic, null/edge case, race, rò rỉ tài nguyên); vi phạm **MUST** của `CLAUDE.md`/project skill; chạm `forbidden`; scope creep; PR thiếu `<git.link> #<n>`, checklist AC hoặc bảng AC lệch code; mục ❌ trước chưa xử lý.
- **Chất lượng**: mỗi vi phạm `engineering.md` (kiến trúc, SOLID, pattern, bảo mật, hiệu năng, trùng logic, không dùng lại helper sẵn có, over-engineering) là một mục; mỗi chỗ `agentflow-style origin/<base> origin/<branch>` báo là một mục (trừ dòng không phải code: chuỗi, SQL).
- **Test** (`code`): TC `e2e`/`api` hay flow Regression của thiết kế thiếu flow; flow không assert kết quả của AC (assert chung chung, bỏ bước, `optional`, `retry` để che); flow mới thiếu dòng Đỏ trước (fail trên bản chưa có thay đổi) mà lý do bỏ qua không đứng được; element id chứa dữ liệu động hoặc làm đổi hành vi; unit/mock test mới mà `CLAUDE.md` không bắt buộc; bug fix không có flow tái hiện; "Kiểm chứng lại" thiếu rủi ro của thiết kế hoặc vùng diff chạm mà flow không phủ; case `tay` thiếu bước + kỳ vọng; `qc_round` > 0 mà QC tay thiếu mục xác nhận lại lỗi QC đã báo. (`final`) TC hay flow Regression không có kết quả pass @`test_sha` (trừ case PR ghi thiếu thiết bị/công cụ và đã đưa vào QC tay, và Regression `Đỏ sẵn` có bằng chứng đứng được); flow bị làm yếu sau `approved`; `qc_release` lệch mục QC tay (`automation.md` §Kiểm chứng lại). Không mở ảnh: DEV đã soát.

**Giới hạn để vòng sửa hội tụ**: chỉ phán code PR thêm/sửa (vấn đề có sẵn ngoài diff ⇒ "Ngoài phạm vi / đề xuất", không ❌). Review lại và `final`: chỉ diff mới + mục ❌ cũ, không nêu điểm mới ở code đã qua review (trừ bug, bảo mật), không đảo ngược góp ý đã đưa. Mỗi mục nói được vì sao cách đề xuất tốt hơn **trong repo này**. Mục bug/bảo mật phải chỉ ra đường gây lỗi (input, nơi gọi, trình tự); không chỉ ra được ⇒ không ❌.

Mỗi mục: một dòng, đánh số, `file:line`, **vấn đề**, **vì sao**, **hướng tốt hơn**; không viết code thay DEV.

**Verdict**: `pull_request_review_write method=create event=COMMENT` (không bao giờ APPROVE/REQUEST_CHANGES — cùng identity với tác giả PR), dòng đầu `[AF:SA] ✅ code @<head sha>` (`code`), `[AF:SA] ✅ @<head sha>` (chốt) hoặc `[AF:SA] ❌ @<head sha>`; mirror ngắn lên issue (dòng đầu giống hệt + link review) — cùng mọi ghi của nhánh dưới: một `transition`.

**❌** — `review_round += 1` (trừ ❌ chỉ vì sync base hay head chưa test). State (chỉ sửa) `stage: in_progress`, `review_sha: <head sha>`, `review_round`, `next: DEV sửa mục 1..k của review @<sha>`; gắn `changes_requested`; Status → `in_progress`. `review_round > run.max_review_rounds` ⇒ đồng thời escalate (protocol §7). Journal `review_fail` khi DEV lẽ ra tự bắt được. `RESULT: in_progress · ok` (escalate: `· escalated`).

**✅ code** — không còn mục nào: review ghi đã soát gì. State (chỉ sửa) `approved: <head sha>`, `review_sha: <head sha>`, `review_round: 0`, `step: verify`, `next: DEV đọc kết quả flow trên staging`; Status giữ `in_review`. `RESULT: in_review · verify`.

**✅ chốt** (`final`, thiếu `step`) — chỉ khi không còn mục nào. Review ghi cho người merge: đã soát gì (AC, file rủi ro, flow), rủi ro còn lại, Ngoài phạm vi / đề xuất. State (chỉ sửa) `approved`, `review_sha: <head sha>`, `review_round: 0`; gỡ `changes_requested`, `qc_failed`. Rồi theo mục "QC tay" của PR:
- **Có mục (có nội dung) chưa tick** ⇒ state `stage: in_qc`, `next: QC người test mục QC tay của PR #<m>`; mirror issue thêm link mục QC tay + `@<people.qc>` + "Pass: tick hết rồi kéo card sang **<board.status.ready_to_merge>**. Fail: gắn `<labels.qc_failed>` + comment lỗi."; gắn `qc_manual`; Status → `in_qc`; `agentflow-notify qc_manual …`. `RESULT: in_qc · waiting_human`.
- **Không có** ⇒ state `stage: ready_to_merge`, `qc_round: 0`; tick checkbox AC trong PR body; **`--draft false`**; Status → `ready_to_merge`; mention `people.reviewers`, `agentflow-notify ready_to_merge …`. `RESULT: ready_to_merge · ok`.
