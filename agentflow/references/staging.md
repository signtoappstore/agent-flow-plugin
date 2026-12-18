# Staging không do ticket — DEV tự gỡ

Đọc khi (`dev-verify.md`): flow hay pipeline staging chặn ticket mà không do diff của ticket. Staging là việc của agent: gỡ, không tính vòng sửa, rồi Khởi chạy lại; ngoài tầm ⇒ `blocked` như dev.md §7. Mỗi việc một dòng ở comment `[AF:DEV] staging-fix` (gì, vì sao, bằng chứng); không đưa giá trị secret vào comment.

- **Dữ liệu** thiếu/bẩn: tạo/dọn qua API, UI với tài khoản test hay `agentflow-board ops <REPO> <tên>` (`staging.ops`, vd `seed`); dữ liệu mới tiền tố `af-<n>-`, dữ liệu ngoài tiền tố chỉ qua ops/wipe.
- **Sập, kẹt** (health fail, 5xx/530, không kết nối, runner offline, run đứng hàng đợi): `agentflow-board ops <REPO> --list` → `restart` rồi `health`, ≤ 2 lần mỗi lượt; run cũ chặn hàng đợi ⇒ `agentflow-board cancel <REPO>`.
- **Đỏ do `<base>`** (code, config, toolchain đã có trên base): PR riêng — `agentflow-base worktree <n> --fix --branch fix/staging-<slug>` (path `af-<n>-fix`), sửa, `check`, commit, push, draft PR vào `<base>` (`fix(ci): …`, body: lỗi, log, "gỡ chặn staging cho #<n>", không `<git.link>`); Khởi chạy thêm `git -C "$WT" merge --no-edit origin/fix/staging-<slug>` trước dòng deploy. Người merge PR đó.
- **Do ticket khác** trên staging (`git log origin/<base>..origin/<staging.branch> --merges --oneline`): Khởi chạy tới hết các dòng merge (giữ `$WT`), sửa tương thích + commit `af: staging-fix <gì> [skip ci]` trong `$WT`, rồi push như khối; comment ticket đó `[AF:DEV] staging-fix @<sha>`: lỗi + đã sửa gì để nhánh nó mang theo.

Lệnh `ops` là của người (`staging.ops` trong `agentflow.yaml`): chạy từ root repo với env của settings, < 160 giây, output đã che secret; đọc `log` khi cần. Không có lệnh phù hợp ⇒ journal `slow` đề xuất key, rồi cách khác hoặc `blocked`.
