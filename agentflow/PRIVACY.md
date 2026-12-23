# Privacy

AgentFlow chạy trên máy của bạn, bằng token của bạn. Plugin không có server riêng, không có telemetry, không gửi gì cho tác giả plugin.

| Dữ liệu | Đi đâu | Khi nào |
|---|---|---|
| Issue, PR, comment, label, trạng thái board, log CI | GitHub (`api.github.com`, GitHub MCP tại `api.githubcopilot.com/mcp/`) | Mọi lệnh làm việc với board |
| Nội dung file thiết kế | Figma MCP (`mcp.figma.com`) | Chỉ khi `design.figma: true` và bạn đã OAuth |
| Tên repo, số issue, tiêu đề ticket, link | Telegram Bot API (`api.telegram.org`) | Chỉ khi `notify.telegram: true` |
| Code và nội dung agent đọc | Anthropic, theo điều khoản tài khoản Claude Code của bạn | Như mọi session Claude Code |
| Nội dung, ảnh chụp, console, network của tab agent mở trong Chrome của bạn | Anthropic, qua Claude in Chrome | Chỉ khi bạn đã cài extension và session bật Chrome |
| Từ khoá lĩnh vực sản phẩm (không tên khách hàng, code, dữ liệu nội bộ) | Công cụ WebSearch của Claude Code | `/agentflow:audit-improve` chuyên gia `design`, khi tìm kỳ vọng phổ biến của người dùng và app cùng lĩnh vực làm mốc production mà `audit.benchmarks` trống |

**Lưu trên máy**

- Token GitHub: do `gh` giữ (keychain của hệ điều hành hoặc config của `gh`); plugin chỉ hỏi `gh` lúc cần, không lưu bản sao.
- Secret khác (Telegram): block `env` trong `.claude/settings.local.json` của từng repo (gitignored, mode 600).
- Journal friction: `~/.claude/agentflow/journal.jsonl`, một dòng cho mỗi friction, chuỗi giống token bị thay bằng `<secret>` trước khi ghi. Xoá file bất cứ lúc nào.
- Log build/test: `/tmp/af-<n>*.log`. Nhật ký chạy nền và log lệnh ops staging: `~/.claude/agentflow/` (log autorun giữ ≤ 1 MiB mỗi repo, log ops tự xoá sau 14 ngày; vòng đời mọi file: [`ARCHITECTURE.md`](ARCHITECTURE.md) §11).
- Kết quả `/agentflow:audit-improve`: file phát hiện, bản ticket (`tickets.md`), bản đồ (`map.json`, `plan.json`, `known.md`) và bộ bằng chứng (`evidence/`: ảnh chụp và video màn hình staging, log mạng và log gọi thử API — prompt chỉ cho ghi method, path, status, thời gian — và chỉ mục) ở `/tmp/af-audit-*`, log của lượt chạy flow ở `/tmp/af-0-e2e/`, của phiên lái thiết bị ở `/tmp/af-0-drive/`; tài khoản test chỉ được đọc tên key (`E2E_<ROLE>_EMAIL`…), giá trị đi thẳng vào Maestro qua `--env-file`; worktree `.claude/worktrees/af-audit` (bản sao `origin/<base>`, xoá bằng `git worktree remove`). Ảnh chỉ agent xem, không gửi dịch vụ AI ngoài.

**Lưu ý**: agent dùng token của bạn nên mọi comment trên GitHub đứng tên bạn. Token phải có full scope (mọi scope của classic token), nên agent về kỹ thuật làm được mọi việc tài khoản của bạn làm được; hook guard chặn các thao tác không lấy lại được (merge/approve PR, force-push, xoá nhánh remote, xoá repo/package) nhưng chỉ ở mức best-effort. Agent được chạy workflow và tạo release, kể cả workflow deploy production. Token lộ ra ngoài cũng mang đủ quyền đó. Guard chặn gọi tool có tham số chứa chuỗi giống token thật, nhưng chỉ nhận ra các định dạng phổ biến. Xem [`DESIGN-NOTES.md`](DESIGN-NOTES.md) §Giới hạn đã biết.
