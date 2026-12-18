# CLAUDE.md — agent-flow-plugin

Marketplace một plugin: `agentflow/` (AgentFlow: PO · SA · DEV · Audit chạy ticket trên GitHub Projects). Prompt và tài liệu viết tiếng Việt; code, docstring, tên test tiếng Anh. Quy ước dưới đây dùng chung cho người và Claude ([`agentflow/CONTRIBUTING.md`](agentflow/CONTRIBUTING.md) trỏ về đây).

## Sửa gì ở đâu (trong `agentflow/`)

| Path | Là gì |
|---|---|
| `agents/` · `references/` · `skills/` | Prompt runtime = token mỗi lần chạy. Trần ký tự: `tests/test_contract.py` (`BUDGETS`, `PER_SPAWN_LIMIT`) |
| `bin/agentflow-*` · `scripts/*.py` | Code agent gọi (cách dùng: docstring đầu file). Hook: `hooks/hooks.json` → `guard.py`, `context-guard.py`, `result-check.py` |
| `agentflow.yaml` | Template config cho repo đích; parser `scripts/afconfig.py` |
| `templates/` | File `/agentflow:init` scaffold vào repo đích |
| `tests/` · `evals/` | Test không tốn token · eval agent thật (tốn token, `evals/README.md`) |
| `README.md` · `ARCHITECTURE.md` · `DESIGN-NOTES.md` | Cách dùng · chạy thế nào (thành phần §11, file sinh ra trên máy cuối §11) · vì sao (mỗi dòng bảng một quyết định, mới nhất ở đầu) |

## Đọc tiết kiệm

Không Read nguyên file lớn: `DESIGN-NOTES.md` (~107k ký tự), `bin/agentflow-board` (~135k), `bin/agentflow-audit`, `tests/test_tools.py`, `test_board.py`, `test_contract.py`, `test_guard.py`. Dàn ý có số dòng (code: khai báo, Markdown: heading) rồi đọc đoạn cần:

```bash
python3 -I agentflow/bin/agentflow-base outline . agentflow/bin/agentflow-board agentflow/README.md
grep -n "(3.22)" agentflow/DESIGN-NOTES.md     # quyết định theo version hay từ khoá
```

## Kiểm thử

- Sửa prompt: `python3 -I -m unittest discover -s agentflow/tests -p test_contract.py` (< 1 giây).
- Sửa script: module test của nó (`-p test_board.py` ~10 giây; `test_tools.py` ~3 phút, `test_guard.py` ~2 phút: chạy nền).
- Trước khi báo xong: cả bộ `python3 -I -m unittest discover -s agentflow/tests` (~6 phút) và `claude plugin validate ./agentflow`. Bảng tầng test, e2e, eval: [`CONTRIBUTING.md`](agentflow/CONTRIBUTING.md) §Test.
- Sửa guard hoặc script ⇒ thêm case cho mỗi lỗ hổng/chặn nhầm vừa sửa. Sửa prompt agent ⇒ eval của agent đó (`--case`, tốn token).

## Quy ước

- Prompt runtime: mệnh lệnh ngắn, một fact một chỗ, lý do để ở `DESIGN-NOTES.md`. Không nâng trần trong `BUDGETS` khi chưa xoá được gì; buộc phải nâng ⇒ ghi số và lý do ở comment cạnh trần.
- Prompt agent tách theo `MODE`: `agents/<x>.md` giữ phần mọi mode cần, quy trình riêng ở `references/<x>-<mode>.md` (spawn chỉ đọc file của mode mình). Luật mới vào đúng file của mode dùng nó.
- Skill chỉ dùng vài section đầu của reference dài ⇒ `` `<path>` §1–§6 (Read `limit: N`) ``; test giữ N khớp heading (sắp section để phần cần đọc liền nhau).
- Description của agent nằm trong context mọi session của repo đích (≤ 250 ký tự); skill để `disable-model-invocation: true`.
- Model + effort chỉ ở frontmatter `agents/*.md` và dispatch §5, không bao giờ trong `agentflow.yaml`.
- Script: Python 3 stdlib, không dependency. Không bao giờ in token; header bí mật qua stdin (`curl -K -`).
- Việc làm được bằng code (đọc board, chờ flow, dọn file) ⇒ viết code có test, không thêm câu vào prompt.
- File agent sinh ra trên máy người dùng phải có một chỗ, một mục đích và người dọn: thêm loại mới ⇒ thêm dòng ở bảng cuối `ARCHITECTURE.md` §11.
- Tài liệu tách ba file, mỗi fact một chỗ: `README.md` (người dùng làm gì, cấu hình gì), `ARCHITECTURE.md` (hệ thống chạy thế nào), `DESIGN-NOTES.md` (số đo, đánh đổi, Non-goals). Đổi hành vi ⇒ sửa file tương ứng + một dòng đầu bảng DESIGN-NOTES kèm version.
- Đổi hành vi ⇒ bump `version` ở `agentflow/.claude-plugin/plugin.json` (không bump thì `plugin update` không refresh).
- Đổi key `agentflow.yaml`, ngữ nghĩa stage, dòng đầu `[AF:…]` hay key state block = **schema change**: tăng `schema` (template + `scripts/afconfig.py` + `references/protocol.md`), bump minor/major. Ngoại lệ: config, ticket, comment của bản cũ vẫn được đọc đúng (key tuỳ chọn có fallback, tên cũ đọc như tên mới) ⇒ giữ `schema`, ghi lý do ở DESIGN-NOTES — tăng `schema` buộc mọi repo chạy lại `/agentflow:init`.
- `evals/results/`, `__pycache__/` là rác máy (gitignored): xoá thoải mái.
