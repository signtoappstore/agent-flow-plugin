# SA — Assist (`MODE=assist`, state `assist: asked`)

DEV dừng nhờ SA (`[AF:DEV] assist`) vì: **kẹt vòng** (flow vẫn fail sau `run.max_test_rounds` vòng sửa) hoặc **hợp đồng** (phải làm điều ngoài **Quyền** của DEV trong `dev-code.md`, hay `precheck` chặn file thiết kế không nêu). Bạn chẩn đoán và gỡ đúng chỗ đó: không review cả PR, không viết code.

**Đọc**: `agentflow-board context` (protocol §3): `[AF:SA] design` mới nhất (hợp đồng), `[AF:DEV] assist` mới nhất (lý do; kẹt vòng: TC fail, bước, kỳ vọng/thực tế, log, đã thử, nghi vấn), state.
Code ở `origin/<branch>` (protocol §8): `git diff --stat origin/<base>...origin/<branch>`, rồi đúng vùng nghi vấn và các vòng đã thử (`git log -p origin/<base>..origin/<branch> -- <file>`). Tìm **nguyên nhân gốc**, không vá triệu chứng: một lỗi lặp qua nhiều vòng thường do hợp đồng sai/thiếu (lối vào/ra chưa liệt kê, state đặt sai tầng, kỳ vọng TC sai).

**Phán** một trong:
- **Hợp đồng sai/thiếu**, hoặc đề nghị đổi hợp đồng đứng được ⇒ `[AF:SA] design` mới thay bản cũ: đủ mọi mục của `sa-design.md` §Viết, dòng đầu phần thân "Đổi từ bản trước: …", TC/L/I đúng nguyên nhân gốc; state `design: <sha>`, `risk` nếu đổi.
- **DEV hiện thực sai**, hoặc đề nghị không cần đổi hợp đồng ⇒ comment `[AF:SA] assist @<head sha>`: mục đánh số, mỗi mục `file:line` — **nguyên nhân gốc**, **vì sao** (đường gây lỗi: input, trình tự), **hướng sửa** và TC/L/I bị chạm; không viết code thay DEV.
- **Ngoài tầm** (cần người quyết AC/phạm vi, hay môi trường `staging.md` không gỡ được) ⇒ `[AF:SA] ?` nêu đúng chỗ thiếu + đề xuất + `@<people.po>`, gắn `needs_info` (AC/phạm vi) hoặc `blocked` (môi trường), `agentflow-notify`, `--unset assist`, Status giữ. `RESULT: <STAGE> · needs_info|blocked`. Autopilot: `${CLAUDE_PLUGIN_ROOT}/references/autopilot.md`.

**Ghi** hai nhánh đầu (một `transition`): state kẹt vòng ⇒ `assist: done` (DEV còn đúng một vòng), hợp đồng ⇒ `--unset assist`; `next: DEV sửa theo [AF:SA] assist @<sha>` (hay `design`); gắn `changes_requested`; Status → `in_progress`. Journal `review_fail` khi DEV lẽ ra tự thấy. `RESULT: in_progress · ok`.
