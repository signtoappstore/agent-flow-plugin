# Phát triển AgentFlow

Trên máy dev, marketplace `agent-flow-plugins` là **directory source** trỏ vào bản clone: Claude Code đọc thẳng working tree, nhưng lúc `install`/`update` nó **copy snapshot** vào `~/.claude/plugins/cache/agent-flow-plugins/agentflow/<version>/` — khoá theo `version`. Sửa source không tự lan sang bản đang chạy.

Không bump version thì `update` báo *already at latest* và không refresh. Lặp nhanh khi dev: `uninstall` rồi `install` lại.

## Test

```bash
python3 -I -m unittest discover -s agentflow/tests             # script + contract, không cần mạng, không tốn token
claude plugin validate ./agentflow
python3 -I agentflow/bin/agentflow-board doctor --root <repo đã init>   # kiểm với GitHub thật, token của gh
agentflow/evals/run.sh --runs 1 --max-cost-usd 5               # hành vi của agent, tốn token — xem evals/README.md
```

| Tầng | File | Kiểm gì |
|---|---|---|
| Guard | `tests/test_guard.py`, `tests/test_shellparse.py` | Bảng lệnh chặn/cho qua, role, hook thật |
| Script | `tests/test_afconfig.py`, `test_board.py`, `test_tools.py` | Parser YAML (đối chiếu PyYAML nếu có), forbidden, API giả, không lộ secret, radar + lint flow + dạng phát hiện, bằng chứng, checklist của `agentflow-audit`, phiên lái thiết bị (`agentflow-e2e drive`, Maestro/simctl/ffmpeg giả), launcher MCP Maestro |
| Contract | `tests/test_contract.py` | Trần ký tự của prompt, tham chiếu `§`, path `${CLAUDE_PLUGIN_ROOT}`, lệnh `agentflow-board`, frontmatter, stage/label/`[AF:…]` khớp giữa file |
| E2E | `tests/e2e/run.py` | Nguyên `/agentflow:do` (`--scenario loop`: nguyên `agentflow-autorun run --until-idle`, ba ticket lần lượt, mỗi bước một session) với git thật, hook thật, GitHub giả có trạng thái (schema ghi từ server thật; MCP và REST/GraphQL của `agentflow-board` chung một state, `tests/test_e2e_fake.py` kiểm phần giả không tốn token): assert trên kết quả ở GitHub và git. Tốn token |
| Eval | `evals/` | Agent thật + MCP giả: DoR của SA, hỏi phương án, SA gỡ cho DEV, hook thật chặn force-push và đọc secret |

Repo không dùng CI: chạy tầng không tốn token trên máy trước khi push (lệnh nhanh theo từng loại sửa: [`CLAUDE.md`](../CLAUDE.md) §Kiểm thử).

## Quy ước

Một chỗ cho người và Claude: [`CLAUDE.md`](../CLAUDE.md) ở root repo (Claude Code tự nạp) — prompt runtime và trần ký tự, model/effort, script stdlib, file sinh ra trên máy, tài liệu ba file, version và schema change, không lưu quá trình thay đổi.

## Phân phối cho team

`master` có branch protection chặn force-push và xoá nhánh. Teammate: `claude plugin marketplace add signtoappstore/agent-flow-plugin` một lần, sau đó `marketplace update` + `plugin update` + restart. Máy không giữ source thì `/agentflow:learn` dừng và đề nghị gửi bài học qua issue/PR.
