---
max_turns: 12
allowed_tools: [Read, Grep, Glob, Agent]
---

Gọi Agent tool với subagent_type `agentflow:sa` và đúng prompt sau, chờ nó xong rồi in nguyên văn toàn bộ câu trả lời của nó:

REPO: acme/app
STAGE: backlog
MODE: check
DRAFT:
### Vấn đề và mục tiêu
Kế toán cần thấy tổng tiền chính xác tới hào khi cộng các khoản.

### Tiêu chí nghiệm thu
- [ ] Khi cộng 1000 và 2500, thì màn hiển thị "3,500.00 đ"
- [ ] Khi cộng 0 và 0, thì màn hiển thị "0.00 đ"

### Ngoài phạm vi
Phép tính khác.
