# AgentFlow — Design notes

File này **không bao giờ được load lúc runtime**. Nó giữ mục tiêu, bất biến và giới hạn đã biết của thiết kế hiện tại — không giữ lịch sử thay đổi (lịch sử ở git). Hệ thống chạy thế nào: [`ARCHITECTURE.md`](ARCHITECTURE.md); cách dùng: [`README.md`](README.md). `/agentflow:learn` đọc §Non-goals làm gate trước khi sửa plugin.

## Mục tiêu

1. Agent hoàn thành ticket trên GitHub Projects board **tới cổng của con người** (review/merge, QC tay, PO duyệt scope) — không hơn.
2. **Chi phí token thấp, đoán trước được**: prompt ngắn, đọc ít, đọc đúng lúc; mỗi ticket một session, mỗi bước một subagent, để không session nào phình.
3. **Một plugin cho nhiều project**: mọi thứ khác nhau giữa project (tên cột, label, branch, lệnh check) nằm trong `agentflow.yaml`; plugin chỉ giữ ngữ nghĩa.
4. **Tự cải thiện có kiểm soát**: friction được ghi journal tự động, bài học chỉ vào plugin sau khi người duyệt diff.

## Non-goals (bất biến — `/learn` phải DỪNG nếu bài học đụng vào)

- **Agent không approve PR**, không force-push, không push vào nhánh `git.protected`, không merge thẳng nhánh qua API, không xoá repo hay package (token có full scope nên GitHub không chặn hộ). Hook chặn mọi session.
- **Subagent không merge PR, không rerun/cancel run ngoài nhánh staging** (hook chặn mọi subagent). Session chính làm được cả hai khi người yêu cầu (chủ plugin cho phép). Flow vẫn dừng ở `ready_to_merge`: orchestrator và loop không tự merge — luật của prompt (`references/do-live.md`), hook không chặn. Ngoại lệ: DEV push thường vào `staging.branch` từ worktree staging (hook kiểm role và worktree); DEV dispatch workflow khai trong `staging.workflows` với ref staging (input chỉ qua `toggles`/`wipe`/`inputs` của config), rerun job fail (≤ 2 lần mỗi run) và cancel run cũ của nhánh staging; orchestrator dispatch bản build QC (`--qc`) khi ticket sang In QC — chỉ qua `agentflow-board dispatch|rerun|cancel`; DEV chạy lệnh `staging.ops` người khai (`agentflow-board ops`), commit sửa tương thích thẳng trên staging, mở PR sửa staging dạng draft (người merge) (lệnh kiểm nhánh, danh sách, trần; hook chặn mọi lối khác, chặn DEV dùng `--qc`).
- **Agent được chạy workflow ngoài staging và tạo release** (chủ plugin cho phép, kể cả workflow deploy production): session chính và DEV, khi người, AC của ticket hay `CLAUDE.md` yêu cầu; SA, Audit không. Workflow của staging vẫn chỉ qua `agentflow-board dispatch`, vì luật wipe và bản QC nằm ở đó.
- **Agent không bao giờ chuyển ticket ra khỏi `backlog`** khi chưa có xác nhận tường minh của người trong session. Ngoại lệ: ticket do `/agentflow:audit-improve` tạo khớp luật `improve.auto_ready` người tự bật trong `agentflow.yaml` (xác nhận đứng, kiểm bằng code, giới hạn `improve.wip`, comment `[AF:SPEC] auto-ready`); ticket người bật autopilot cho chính nó (`clarify.md` §Autopilot: xác nhận đứng của riêng ticket đó, vẫn phải đạt cổng Ready của `/task` §6).
- **Agent không bao giờ chuyển ticket ra khỏi `ready_to_merge`** trừ hai trường hợp: PR đã merge (→ `done`) hoặc có feedback của người trên PR (→ `in_progress`, PR về draft).
- **Agent không bao giờ sửa hay in nội dung path trong `forbidden`** (mặc định: secret).
- **Không message bus, không database ngoài GitHub.** Trạng thái = Status trên board + label + state block + comment.
- **Không thêm field bắt buộc vào state block** khi chưa có consumer đọc nó.
- **Không có bản sao thứ hai của một fact** trong prompt runtime — một nơi gốc, chỗ khác trỏ về.

## Giới hạn đã biết

- Pipeline báo xanh trước khi deploy xong thì flow có thể chạy trên bản cũ: plugin chỉ thấy check, không thấy phiên bản đang chạy trên staging. Giảm nhẹ: chờ tối thiểu 2 phút từ `deploy_at`, init yêu cầu check bao trùm bước deploy.
- Simulator theo dự án của `agentflow-e2e` chỉ có iOS; Android nhiều máy thì người bật emulator và truyền `--device`. Tài khoản của flow đọc từ `inputText` (tài khoản rồi mật khẩu): flow đăng nhập bằng đường khác (deep link, token qua API) không được gộp phiên, không được khoá theo tài khoản.
- Script riêng của repo tự gọi `simctl create` thì plugin không biết và không chặn: máy nó tạo nằm ngoài năm máy của dự án cho tới khi script chuyển sang `agentflow-e2e lend`.
- Guard không thấy thứ chỉ lộ ra lúc chạy: script được ghi rồi chạy ở lệnh sau mà nội dung tạo động, `make deploy`, `npm run x`, payload decode (`base64 -d | sh`), `grep -r` trên thư mục con có file secret (guard chỉ soát file secret ở ngay thư mục được chỉ định), tên file ghép động (`cat "$(printf .%s env)"`). Agent cố tình lách vẫn lách được; guard nhắm vào agent bình thường hoặc bị văn bản trong issue dẫn dắt. Đọc file script chỉ áp luật git/gh, không áp luật path secret.
- Guard không thấy cú bấm trong Chrome: agent dùng phiên đăng nhập của người, nên không merge/xoá/trả tiền trên web chỉ là luật của prompt (`references/browser.md`). Subagent phụ mà agent tự spawn (không phải `agentflow:*`) không mang role: chịu luật chung của guard và luật của mọi subagent (không merge PR, không rerun/cancel).
- Guard coi `source .env` là được phép: giá trị vào env của lệnh, không vào transcript; lệnh in env bị chặn riêng.
- `/agentflow:audit-improve`: checklist, phương án và khuyến nghị là phán đoán của chuyên gia. Code kiểm bằng chứng **có thật** (file trong `evidence/`, `path:line` trong worktree audit), đủ tiêu chí, đủ phương án, mục `cao` không dựa trên suy luận — không kiểm bằng chứng có chứng minh điều được nói hay không. Mục `suy luận` và tiêu chí chưa kiểm được (`⋯`) là chỗ người nên xem trước. Chưa có eval cho agent Audit.
- Video chuyển động: `moves` là quãng hình ảnh thay đổi (`ffmpeg freezedetect`), không phải đường cong easing; easing đọc từ code animation. Quay được simulator iOS và máy Android qua `adb` (mỗi đoạn ≤ 180 giây); web dùng GIF của Chrome, không có `moves`.
- Guard chỉ ràng MCP `maestro` của subagent vào máy đang được `agentflow-e2e drive` giữ; session chính gọi MCP này không qua kiểm tra. Khoá của phiên lái bảo vệ lượt chạy flow, không tách các chuyên gia: chuyên gia khác lái được máy một chuyên gia đang giữ.
- `disableAllHooks` trong settings do người đặt thì hook không chạy; subagent không sửa được file đó, session chính bị chặn khi ghi key này.
- Projects v2 không có compare-and-swap; compare-then-write chỉ thu hẹp cửa sổ race. So sánh Status đặt **trước** khi ghi state/comment/label: so sánh ở cuối làm abort để lại state block và label nửa vời. **Một loop session cho mỗi repo** là giả định vận hành.
- Projects v2 không có history API; metrics dựng lại từ timestamp của comment `[AF:…]`.
- `updateProjectV2Field` thay toàn bộ option; `ProjectV2SingleSelectFieldOptionInput.id` cho phép giữ option sẵn có ⇒ `status-apply` luôn truyền id của option cũ, chỉ option bị bỏ mới mất Status của card (cần `--allow-drop`). Hành vi giữ id mới verify qua schema, chưa verify end-to-end trên board có card — `status-plan` luôn chạy trước.
- Người tự kéo card đi tiếp mà không gỡ `changes_requested` thì loop đưa ticket về DEV: kéo tay thì gỡ label.
- Guard không theo được nhánh tạo gián tiếp từ staging (vd tên nhánh khác trỏ vào commit merge của staging rồi merge vào nhánh ticket): chặn các đường trực tiếp (merge/reset/restore/push `origin/staging:<nhánh>`, `update-ref`, `read-tree`, `git branch` ghi), phần còn lại là luật của prompt.
- Claim (`scripts/claims.py`) chỉ trên một máy: hai máy cùng chạy loop cho một repo vẫn có thể cùng nhận một ticket (compare-then-write của `transition` là lớp còn lại). Ghi claim trước khi spawn: spawn bị người từ chối quyền thì claim còn tới khi session tắt hoặc 6 giờ (`agentflow-autorun claims --clear <n>`).
- Mention chính mình không tạo notification — mention người khác (`people.*`) mới có tác dụng.
