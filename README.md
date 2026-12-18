# agent-flow-plugin

Marketplace Claude Code chứa plugin [AgentFlow](agentflow/README.md): team agent PO · SA · DEV (kiêm automation test trên staging) tự chạy ticket trên GitHub Projects board tới cổng của con người. `/agentflow:audit-improve` soát sản phẩm theo từng tính năng (QA theo role trên staging, UX, kiến trúc + chất lượng code, cố vấn sản phẩm) rồi lên ticket cải tiến có bằng chứng và xác minh lại khi sửa xong.

```bash
claude plugin marketplace add signtoappstore/agent-flow-plugin
cd <repo của bạn>
claude plugin install agentflow@agent-flow-plugins --scope local
claude plugin enable  agentflow@agent-flow-plugins --scope local
# mở Claude Code trong repo, rồi:
/agentflow:init
```

Yêu cầu, cách dùng: [`agentflow/README.md`](agentflow/README.md). Bên trong chạy thế nào: [`agentflow/ARCHITECTURE.md`](agentflow/ARCHITECTURE.md). Phát triển plugin: [`CLAUDE.md`](CLAUDE.md) (bản đồ, quy ước, lệnh test) và [`agentflow/CONTRIBUTING.md`](agentflow/CONTRIBUTING.md). Dữ liệu đi đâu: [`agentflow/PRIVACY.md`](agentflow/PRIVACY.md).

License: [MIT](LICENSE).
