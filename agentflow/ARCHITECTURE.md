# AgentFlow — Kiến trúc

File này tả **hệ thống chạy thế nào**. Cách dùng, key cấu hình: [`README.md`](README.md). Mục tiêu, bất biến, giới hạn: [`DESIGN-NOTES.md`](DESIGN-NOTES.md). Contract chính xác mà agent làm theo nằm ở `references/protocol.md` và `references/dispatch.md` — lệch nhau thì hai file đó đúng.

| Muốn biết | Mục |
|---|---|
| Ai làm gì, model nào | [§2](#2-vai) |
| Ticket đi qua các cột ra sao, khi nào dừng | [§3](#3-vòng-đời-ticket) · [§8](#8-issue-cha-và-nhóm) |
| Ghi gì lên GitHub, theo thứ tự nào | [§4](#4-phối-hợp-qua-github) |
| Nhánh, worktree, deploy staging | [§5](#5-mô-hình-git) · [§6](#6-staging-và-pipeline) |
| Flow chạy và ticket được chốt thế nào | [§7](#7-kiểm-thử-tự-động) |
| Audit, loop | [§9](#9-agentflowaudit-improve-bên-trong) · [§10](#10-loop-agentflow-autorun) |
| File nào làm gì, file sinh ra trên máy | [§11](#11-thành-phần) |
| Guard chặn gì | [§12](#12-lớp-an-toàn) |

## 1. Tổng quan

```
 Bạn ──/agentflow:task──────────► PO (ngay trong session của bạn)
     ──/agentflow:do #n─────────► orchestrator của một ticket (session chính: đọc ticket, spawn, chuyển cột)
 loop agentflow-autorun (code) ─► từng ticket một tới cổng người: mỗi bước một session /agentflow:do #n --tick mới
     ──/agentflow:audit-improve─►   │  mỗi ticket / chuyên gia một subagent, session chính chỉ giữ khối RESULT
                                    ▼
                      ┌─────────────┬──────────────┬──────────────┐
                      │ SA (Opus)   │ DEV (Opus)   │ Audit (Opus) │
                      │ chỉ đọc     │ ghi worktree │ chỉ đọc      │
                      └──────┬──────┴──────┬───────┴──────┬───────┘
                             ▼             ▼              ▼
     GitHub: board (Status) · label · state block · comment [AF:…] · PR · Actions
                                           │ merge dồn
                                           ▼
                 nhánh staging ─dispatch─► pipeline ─► server/web staging ◄── flow Maestro (runner nền, emulator)

 Hook bọc mọi tool call: guard (PreToolUse) · context-guard (PostToolUse) · result-check (SubagentStop)
```

Nguyên tắc:

- **Tới cổng của con người, không hơn**: flow không tự merge, không tự đưa ticket ra khỏi Backlog hay Ready to Merge. Bất biến và ngoại lệ: `DESIGN-NOTES.md` §Non-goals.
- **Một plugin, nhiều repo**: tên cột, label, nhánh, lệnh check nằm trong `agentflow.yaml`; khuôn code và cách test riêng nằm ở `CLAUDE.md` và skill của repo, thắng chuẩn chung của plugin. Plugin chỉ giữ ngữ nghĩa và quy trình.
- **Trạng thái chỉ trên GitHub** ([§4](#4-phối-hợp-qua-github)): không message bus, không database.
- **Không đụng checkout của bạn** ([§5](#5-mô-hình-git)): code luôn từ `origin` trong worktree riêng.
- **Phần máy làm được nằm trong code có test**: lọc, thứ tự ghi, cổng chất lượng, chọn flow, luật Ready… là script trong `bin/`; prompt chỉ gọi lệnh.
- **Tự học có kiểm soát** ([§13](#13-tự-học-và-đo-lường)): agent ghi friction, người duyệt diff trước khi plugin đổi.

**Tối ưu token**:

- Mỗi ticket một session của loop, mỗi bước một subagent; session chính chỉ giữ khối `RESULT`.
- Lệnh, reference chỉ nạp khi cần; prompt tách theo `MODE` nên spawn không trả token cho mode khác.
- Hợp đồng của SA có bản đồ code để DEV khỏi dò lại, và để DEV tự đối chiếu: không có lượt review code.
- Không có QC agent: DEV vốn đã build app và biết UI nên tự viết và chạy flow.
- Lệnh dài chạy tách, chờ từng bước < 180 giây (harness đẩy nền lệnh dài hơn, mỗi lần poll đọc lại cả context); output dài vào log.
- Số flow có trần, ảnh chỉ mở khi cần ([§7](#7-kiểm-thử-tự-động)).

## 2. Vai

| Vai | Chạy ở đâu | Quyền | Việc |
|---|---|---|---|
| **PO** | `/agentflow:task`, ngay trong session của bạn | Ghi issue | Cố vấn viết ticket. Không đọc code, không đưa giải pháp kỹ thuật vào ticket |
| **SA** (Opus) | Subagent, ở Ready; ở In Progress/In Review chỉ khi DEV nhờ; trong `/agentflow:task` lúc soạn ticket | Chỉ đọc code | Chặn ticket chưa đủ, chọn giải pháp, viết hợp đồng bàn giao, gỡ DEV ở nguyên nhân gốc. Không review code |
| **DEV** (Opus) | Subagent, ở In Progress và In Review | Ghi trong worktree của ticket | Kỹ sư kiêm automation tester: code, flow, đối chiếu hợp đồng, deploy staging, tự sửa |
| **Audit** (Opus) | Subagent của `/agentflow:audit-improve`, một chuyên gia mỗi agent (frontend, design, backend, biên tập) | Chỉ đọc | Lấy bằng chứng trên staging, chấm checklist, hội chẩn, biên tập thành ticket ([§9](#9-agentflowaudit-improve-bên-trong)). Code tạo ticket |

**Hợp đồng bàn giao** (`[AF:SA] design`): giải pháp, rủi ro, test case `TC` (mức `e2e`/`api`/`tay`, kèm kỳ vọng flow phải assert), Regression, vòng đời `L` (mọi lối vào/ra của state đổi), bất biến `I`, Dữ liệu staging, bản đồ code (`path:line` cần theo, dùng lại, bị ảnh hưởng); ticket có màn thêm mục UX.

| Lượt (`MODE`) | Khi nào | Ra gì |
|---|---|---|
| SA `check` | `/agentflow:task` lúc soạn, guard chặn mọi lệnh ghi | Điểm lệch `K<i>` giữa bản nháp với code, nền tảng, luật repo, ticket mở khác, kèm bằng chứng và phương án |
| SA `design` | Ticket Ready chưa có thiết kế | DoR rồi hợp đồng, qua `design-lint` |
| SA `assist` | State `assist: asked`: DEV hết vòng sửa hay phải đổi hợp đồng | Hợp đồng mới (`[AF:SA] design` thay bản cũ), hoặc `[AF:SA] assist` chỉ đúng chỗ sửa |
| DEV `new` · `resume` | Có hợp đồng · việc dở | Code + flow đỏ trước, Đối chiếu hợp đồng trong PR, deploy staging, flow chạy nền |
| DEV `rework` | Góp ý trên PR, QC người fail, sau SA `assist` | Xử lý từng mục rồi giao test lại |
| DEV `verify` | Flow xong mà fail, có ảnh cần soát, hay chưa chốt được | Đọc kết quả với context mới, sửa, giao chốt |

- DEV được lệch thiết kế trong Bản đồ code, ghi mục "Lệch thiết kế" của PR; không tự đổi contract, migration, quyền, dependency, CI: nhờ SA (`precheck` chặn file thiết kế không nêu).
- Một lượt DEV code trọn ticket. Ticket rủi ro: code xong (`RESULT … continue`) thì một lượt context mới soát diff như reviewer theo hợp đồng rồi mới viết flow và giao test.

**Model và effort** nằm ở plugin (frontmatter agent + `agentflow-board next`), không ở `agentflow.yaml`: nâng plugin là mọi repo đồng bộ. Chỉ `/agentflow:do --model` đổi model DEV của một ticket.

| Lượt | Effort |
|---|---|
| SA `design` | xhigh ở ticket rủi ro; còn lại, và khi sửa lỗi lint, high |
| SA `assist` | xhigh |
| DEV `new`, `resume` | xhigh ở ticket rủi ro, còn lại high |
| DEV `verify` | medium khi chỉ còn soát ảnh màn hình, còn lại high |
| DEV `rework`, SA `check` | high |
| Audit (ba chuyên gia và biên tập) | xhigh |
| Orchestrator `/agentflow:audit-improve` (chốt hướng giữa các phương án) | high |
| Orchestrator `/agentflow:do` | medium; session `--tick` của loop dùng model + effort mặc định của Claude Code trên máy |

*Ticket rủi ro* = state `risk: high` SA ghi lúc thiết kế. Trước thiết kế, code ước từ ticket: Size thuộc 2 mức lớn nhất, ≥ 2 nhãn nền tảng, nhóm, hoặc từ khoá auth/quyền, migration/xoá dữ liệu, thanh toán, contract API, vòng đời phiên/nền. Biến môi trường `CLAUDE_CODE_EFFORT_LEVEL` đè mọi effort trên.

## 3. Vòng đời ticket

```
Backlog ─PO (/task)→ Ready ─SA design: hợp đồng bàn giao — giải pháp, rủi ro, TC, vòng đời, bất biến (+agentflow)─DEV→ In Progress
   In Progress: code + element id + flow → flow mới đỏ trên bản chưa có thay đổi
                → Đối chiếu hợp đồng → precheck → draft PR + merge staging, flow chạy nền ─→ In Review (step: verify)
                  (runner nền: chờ pipeline staging → build app → flow của ticket ×2 + Regression của thiết kế, chia cho các máy đang boot)
   In Review:   orchestrator chờ runner xong ─ xanh trên head, không ảnh màn hình, đủ Đối chiếu hợp đồng ─→ chốt bằng code (agentflow-board finalize)
                còn lại ─→ DEV verify (context mới): soát ảnh / fail → sửa (gắn id / sửa code) → deploy lại + chạy lại nền
                hết run.max_test_rounds (3) vòng → [AF:DEV] assist → SA assist (nguyên nhân gốc) → DEV thêm một vòng
                vẫn fail → [AF:DEV] blocked: lỗi block từng TC lên issue, +blocked, đứng nguyên cột
                pass (step: final) ─→ chốt bằng code ─┬─ PR còn mục QC tay → In QC +qc-manual → QC người tick + kéo card → undraft ─┐
                                                      └─ không có → undraft ──────────────────────────────────────────────────────┴→ Ready to Merge ─người merge→ Done
```

| Rẽ nhánh | Chuyện gì xảy ra |
|---|---|
| SA hỏi PO | `[AF:SA] ?` + `needs-info`, ticket ở Ready chưa ai nhận: PO sửa bằng `/agentflow:task #n` rồi bỏ label |
| DEV phải đổi hợp đồng | `[AF:DEV] assist` → SA chấp nhận (hợp đồng mới) hoặc chỉ cách làm trong hợp đồng → DEV làm tiếp |
| QC người fail | Gắn `qc-failed` + comment → Ready; DEV tái hiện bằng flow, sửa trước việc mới. Quá `run.max_qc_rounds` lần → `blocked` + `[AF:SYS] escalated`, số vòng đếm lại |
| Góp ý trên PR | → In Progress, PR về draft (loại góp ý nào kéo ticket về: README §Việc của bạn trên board) |
| Pipeline fail | DEV đọc log: do ticket thì sửa (tính vòng); không do ticket thì tự gỡ ([§6](#6-staging-và-pipeline)) |
| Bị chặn ở cột nào | `blocked` / `needs-info`, ticket đứng nguyên; người trả lời rồi bỏ label |
| Không tiến triển | Ticket không đổi sau một lượt, hay DEV verify đã giao chốt mà code vẫn không chốt được ⇒ `[AF:SYS] stuck` + `blocked` |
| Ticket Done mở lại | Lượt mới: PR mới, SA thiết kế phần còn thiếu |

**Orchestrator** (`/agentflow:do`, `references/dispatch.md`): một ticket mỗi session, chain SA → DEV → chốt tới cổng của người, hay tới khi DEV giao flow cho staging (`--tick`).

- Bước kế là code: `agentflow-board next` đọc ticket một lần, áp bảng hành động (`route`, cùng bảng loop dùng xếp hàng), tự làm phần chỉ cần ghi (SYS transition, `finalize`, `unblock`, escalate QC, `group-sync`) rồi trả `spawn` (agent, prompt, effort, model) · `wait` · `stop`.
- Orchestrator chỉ chép lời gọi Agent, đọc `RESULT`, hỏi lại `next --prev <key>`: trùng key ⇒ code ghi *stuck*.
- Trước mỗi spawn chạy `agentflow-board preflight` (push dry-run + env thiếu); trần 10 spawn mỗi session; subagent thiếu khối `RESULT` được gửi tiếp một lần rồi mới *stuck*.
- `/do` có người đọc thêm `references/do-live.md` (cổng trước chain).

**Sync base**: mỗi lượt DEV có code merge `origin/<base>` mới nhất vào nhánh trước khi code (không rebase), conflict thì DEV giải.

### Làm rõ yêu cầu và DoR

Hai cổng `auto` · `ask` theo `clarify.*` và autopilot theo ticket: README §Làm rõ yêu cầu. Cơ chế tách theo người đọc: `references/clarify.md` cho session chính, `sa-ask.md` cho SA `design` chế độ ask, `autopilot.md` cho SA/DEV của ticket `autopilot: on`.

- **DoR** chặn ở cả hai chế độ: `agentflow-board ac-lint` báo lỗi (thiếu AC, còn `Chưa rõ`, từ mơ hồ, nhiều hành vi một dòng), AC mâu thuẫn, Size phải tách, bị chặn, thiếu input không suy ra được. Cảnh báo của lint (thiếu trạng thái, chữ hiển thị chưa chính xác, thiếu Hành vi không đổi) đi theo chế độ: auto tự chọn và ghi căn cứ, ask hỏi. Ticket autopilot: SA tự viết lại AC sửa được rồi thiết kế.
- **Cổng implement ask** chỉ chạy khi `/do` có người: `next` giao SA `CLARIFY: ask-live`; lời đáp lấy mọi đề xuất (và thiết kế không lệch kế hoạch đã trình) là xác nhận luôn (`plan: ok`), khác đề xuất ⇒ hỏi xác nhận "Sẽ thực hiện". Loop (`--tick`) luôn giao `CLARIFY: auto`.
- **`/do` đứt giữa cổng**: ticket giữ `needs-info` + state `plan`. Người bỏ label ⇒ `options`: SA theo lời đáp; `confirm`: không có comment mới ⇒ `[AF:SYS] confirmed` ⇒ DEV.
- **design-lint** (`agentflow-board design-lint`): SA chạy trước khi ghi design, `next` chạy lại trước khi giao DEV `new`. Kiểm mọi AC (nhóm: cả `#<sub>/AC<i>`) có dòng `TC`, mỗi `TC` có mức và kỳ vọng không mơ hồ, đủ mục, `L`/`I` có cột kiểm bằng, Regression ≤ `run.max_regression`. Lỗi ⇒ SA design lại với `LINT: <lỗi>`; lặp lại cùng lỗi ⇒ *stuck*.

## 4. Phối hợp qua GitHub

| Kênh | Vai trò |
|---|---|
| **Status** trên board | Sự thật về stage. Tên option thật map qua `board.status` |
| **Label** | Tín hiệu: `agentflow` (agent sở hữu), `blocked`, `needs-info`, `changes-requested`, `qc-failed`, `qc-manual`, `platform:*` |
| **State block ẩn** cuối issue body | `<!-- agentflow:state … -->` — round, PR, branch, sha, deploy, `step`, `risk`, `group`… Body là của PO; comment HTML không render nhưng parse được |
| **Comment `[AF:ROLE] event`** | Nhật ký + phân biệt agent với người, vì agent dùng token của bạn (cùng login). Chỉ tin tác giả OWNER/MEMBER/COLLABORATOR |

Mỗi bước của agent **một lần đọc, một lần ghi**:

- **Đọc** `agentflow-board context`: Status, label, state, body, comment tin được đã lọc, PR, góp ý chưa trả lời (protocol §5). Góp ý của người trên PR gom bằng `agentflow-board feedback`.
- **Ghi** `agentflow-board transition` theo thứ tự protocol §6: kiểm Status còn đúng và body không bị sửa → state → comment → label → draft → Status → notify. Lệch thì tự comment `[AF:SYS] abort` và dừng.
- **SYS transition** (*done*, *feedback*, *qc-failed*, *reopened*, *stuck*…) là `agentflow-board sys <event>`, `next` và loop tự gọi, cùng đường ghi.
- MCP của GitHub là đường dự phòng và dùng cho thao tác script không làm (trả lời thread…).

Projects v2 không có compare-and-swap, nên giả định vận hành là **một loop mỗi repo**. Loop, lệnh người gõ và audit-improve chạy cùng lúc được nhờ **claim** (`scripts/claims.py`): mỗi ticket một session Claude.

- Guard ghi claim khi orchestrator spawn `agentflow:sa|dev` (`ISSUE: #n` trong prompt), và chặn spawn hay `agentflow-board transition|sys|next|finalize|group-sync --issue n` của session khác (`[AF:claim]`).
- `result-check` nhả claim khi agent dừng với `RESULT`; claim cũng chết theo process Claude giữ nó, hoặc sau 6 giờ. Không ghi gì lên GitHub.

## 5. Mô hình git

- **Worktree ticket** `.claude/worktrees/af-<n>`, **detached**, tạo từ `origin/<base>` vừa fetch (ticket đã có nhánh trên remote: từ `origin/<branch>`) qua `agentflow-base worktree`. Không tạo nhánh local; push `HEAD:refs/heads/<branch>`. `git.base` trống = `master`.
- **Không đụng checkout chính của bạn**: không đổi nhánh, không stash, không sửa `.gitignore` (`.claude/worktrees/` ghi vào `.git/info/exclude`), không prune worktree, không dời nhánh local. Bạn đổi nhánh, sửa dở, kể cả checkout đúng nhánh của ticket lúc agent đang chạy cũng không ảnh hưởng agent.
- **Luật repo** (`CLAUDE.md`, skill) và code đọc trong worktree hoặc ở base trên remote. **Config** đọc ở checkout chính (guard cũng vậy, để DEV không sửa được luật của chính mình); nhánh bạn mở không có `agentflow.yaml` thì agent và hook dùng bản đã commit trên origin.
- **Nhánh staging** chỉ để build test: DEV merge dồn từ worktree tạm `af-<n>-staging`, mỗi lần deploy merge `origin/<base>` trước rồi nhánh ticket. Không reset, không force-push, không merge ngược về PR hay base. Vì vậy trên staging có thể có code chưa đạt của ticket khác; lệch quá nhiều thì người tự reset.
- **PR**: DEV mở draft vào base ngay sau commit đầu; chỉ lần chốt bằng code (`finalize`, không còn QC tay) hoặc QC người pass mới undraft. Một ticket một PR; PR từ fork không bao giờ được nhận.
- **Dọn**: worktree của ticket đã đóng hay Done được dọn bằng `agentflow-base clean` (`/agentflow:do` khi *done*, loop khi hết việc). Không bao giờ xoá sửa dở hay commit chưa push.

Hook giữ các luật này: [§12](#12-lớp-an-toàn).

## 6. Staging và pipeline

**Dispatch — agent tự quyết theo task.** Agent đọc ô (input boolean + mô tả) của `staging.workflows` bằng `agentflow-board workflows` rồi tự chọn ô nào bật. Mọi thao tác đi qua `agentflow-board dispatch|rerun|cancel`: ref luôn là `staging.branch`, chỉ workflow khai báo, agent chỉ đặt được ô boolean (input khác giữ mặc định hay giá trị cố định trong config).

- **Deploy**: sau mỗi lần push staging, DEV chạy `agentflow-board dispatch` (ô cần bật thì `--on <ô>`, ô boolean khác gửi `false`).
- **Bỏ qua deploy**: không bật ô nào thì lệnh so head staging với bản deploy thành công gần nhất; thay đổi chỉ nằm ở doc, `.claude/`, `agentflow.yaml`, `e2e_dir` hay surface có `install` ⇒ không dispatch, flow chạy luôn (`deployed`). Run mới nhất còn chạy, đỏ, bị huỷ hay của nhánh khác ⇒ vẫn dispatch; `--force` để dispatch bất kể.
- **Huỷ run cũ**: run deploy cũ hơn do agent dispatch bị huỷ khi run mới bật ít nhất chừng ấy ô. Giữ nguyên run của người, run có wipe (1 giờ), bản build QC (3 giờ).
- **Chờ** tới khi run kết thúc, không có giới hạn cố định; `blocked` khi dispatch rồi mà 10 phút không có run nào; run xếp hàng (`queued`) thì chờ tiếp. Xét check của **head staging**: merge dồn + `cancel-in-progress` huỷ build của SHA cũ dù head đã chứa nó.
- **Fail do hạ tầng/flaky**: rerun job fail, tối đa 2 lần mỗi run, rồi mới `blocked`.
- **`[skip ci]`**: merge commit DEV push lên staging mang nhãn này khi có `staging.workflows`. Repo deploy bằng CI tự chạy khi push thì `workflows` trống, DEV không gắn và chờ check của push.

**Bản build cho QC người**: lúc giao test, DEV ghi vào state `qc_release` ô cần bật, chỉ khi có mục QC tay phải làm trên app mà simulator không thay được (push, mua trong app, camera, vị trí, màn khoá/widget, chạy nền, cảm biến, hiệu năng, icon; hay người soát UI app), chỉ nền tảng có mục đó; còn lại `—`. `agentflow-board finalize` khi chốt sang In QC dispatch bản đó (`--qc`) rồi comment `[AF:SYS] qc-build` mention `people.qc`; không phát được thì comment nói QC tự chạy.

**Mobile**: flow mobile chạy trên emulator với bản DEV build trên máy, trỏ server staging (`surfaces.<key>.install`), chỉ build lại khi code mobile đổi. DEV không build/distribute mobile trên CI.

**Staging không do ticket — DEV tự gỡ** (`references/staging.md`, chỉ đọc khi gặp; không tính vòng sửa, mỗi việc một dòng `[AF:DEV] staging-fix`):

| Tình huống | DEV làm |
|---|---|
| Thiếu/bẩn dữ liệu test | Tạo/dọn qua API, UI bằng tài khoản test hay `ops seed`; dữ liệu mới tiền tố `af-<n>-` |
| Staging sập, runner kẹt | `ops restart` rồi `ops health` (≤ 2 lần mỗi lượt), huỷ run cũ chặn hàng đợi |
| Pipeline đỏ do code/config đã có trên base | PR `fix/staging-…` riêng từ worktree `af-<n>-fix` (draft, người merge), merge lên staging để gỡ chặn |
| Pipeline đỏ do ticket khác đang trên staging | Commit sửa tương thích ngay trên staging, comment lên ticket kia để nhánh nó mang theo |
| Flow regression đã đỏ trước khi ticket deploy | Ghi `Đỏ sẵn` + bằng chứng vào PR. `finalize` cần mọi flow xanh nên không chốt ticket này: ticket *stuck*, người xử lý. Flow của ticket không bao giờ được `Đỏ sẵn` |

Thiếu thứ agent không có (billing, secret, tài khoản, OTP, máy tắt) ⇒ `blocked`. Lệnh `ops` là của người: agent không sửa được `agentflow.yaml` nên chỉ chạy được lệnh đã khai.

**Wipe — agent tự quyết theo task**: ô xoá dữ liệu luôn gửi `false`, trừ khi ticket cần dữ liệu sạch. SA chốt trong thiết kế (mục **Dữ liệu staging**: migration không hợp dữ liệu cũ, seed đổi mà flow dựa vào); DEV còn wipe khi dữ liệu bẩn không phải của ticket làm flow sai và tự dọn không hết.

- Lệnh `agentflow-board dispatch --on <ô wipe> --issue <n>` ở lần deploy đầu của lượt (vòng sửa không wipe lại), lý do ghi vào comment `[AF:DEV]`.
- Lệnh từ chối (exit 5) khi ticket khác của repo đang In QC hoặc đang chạy flow trên máy này: DEV deploy không wipe, bắt buộc phải wipe thì `blocked` hỏi người.

## 7. Kiểm thử tự động

- **Không unit/mock test mới**: kiểm chứng là automation chạy thật trên staging (test có sẵn của repo vẫn phải xanh; `CLAUDE.md` bắt buộc unit thì theo repo). Maestro trước cho UI mobile và web; repo đã dùng framework khác trong `e2e_dir` thì theo repo. Quy ước element id, cách viết flow, phân định fail: `references/automation.md`.
- **Đỏ trước**: flow mới phải fail trên bản chưa có thay đổi (`agentflow-e2e run --baseline`) để chứng minh nó kiểm đúng thay đổi.
- **Precheck** (`agentflow-board precheck`) trước khi giao test: draft, base, conflict, link issue, checklist AC, mục bắt buộc + PR template, mọi TC `e2e`/`api` của thiết kế, dòng Đỏ trước, `Kỳ vọng:` ở mỗi mục QC tay, mục xác nhận lại lỗi QC khi `qc_round` > 0, file ngoài thiết kế phải ghi ở Lệch thiết kế (dependency/migration/CI thì chặn), **Đối chiếu hợp đồng** trả lời mọi TC/L/I kèm bằng chứng.
- **Runner nền** (`agentflow-e2e run --after-deploy`), tách khỏi shell của agent: chờ pipeline → build + cài app khi thiết bị chưa có đúng bản → chạy flow của ticket ×2 + Regression ×1. Mỗi thiết bị một ticket một lúc (lượt sau báo `queued`).
- **Làn và phiên đăng nhập** (`agentflow-e2e`, `scripts/flowsessions.py`): runner đọc từ flow xem nó đăng nhập tài khoản nào, gộp flow cùng tài khoản vào một lệnh `maestro test` nên tài khoản đăng nhập một lần rồi dùng tiếp phiên, và chạy các nhóm trên nhiều Chrome hay simulator cùng lúc. Số làn: `surfaces.<key>.e2e_lanes`, trống thì web tính theo CPU, chỉ mở thêm làn khi rút ngắn được lượt chạy theo thời lượng đã đo. Mobile ≥ 2 làn dùng simulator của dự án (build một lần rồi cài lên từng máy, duyệt sẵn link của app). Nhiều bộ tài khoản (`--shard-env`) thì mỗi làn một bộ và flow của một role chia được cho nhiều làn. Khoá theo tài khoản giữ hai làn, hai surface hay hai ticket không dùng chung một tài khoản cùng lúc; tag `serial-<tên>` khoá thứ dùng chung khác, `exclusive` chạy một mình trên staging. `staging.lanes` là số chỗ chung của cả máy: mỗi lệnh Maestro giữ một chỗ, hết chỗ thì chờ. Lệnh Maestro sập giữa chừng thì giữ kết quả các flow đã xong, phần còn lại chạy tiếp trong một lệnh. Kết quả `run` có `sessions`: flow và subflow đăng nhập/xuất thừa.
- **Simulator theo dự án** (`<repo>-1` … `<repo>-5`, tên repo lấy từ origin, không có thì tên thư mục checkout chính): mọi worktree, ticket và script của repo lấy từ đây, vì một simulator mới ghi 1–3 GB xuống đĩa trước flow đầu tiên. Máy đã có tên khác tên repo ở hoa thường hay chữ `s` cuối vẫn nhận, máy tạo thêm theo tên của chúng. Runner và `agentflow-e2e lend` ưu tiên máy đang rảnh, chỉ tạo khi có ít máy hơn số cần, bật lần lượt lúc chạy (macOS báo thiếu RAM thì không mở thêm, `lost` ở kết quả), xong thì tắt và xoá log hệ thống trong máy. `lend` báo `busy` khi cả 5 máy bận; runner thì xếp hàng. Máy do người hay script khác bật (không có dấu `/tmp/af-device-<udid>.booted`) thì không lấy, không tắt. `--model` cho case layout: dùng máy có sẵn đúng cỡ, không có thì giữ riêng tối đa hai máy `<repo>-<cỡ>`, cỡ thứ ba thay máy lâu chưa dùng nhất.
- **Chrome của máy** (`references/browser.md`): agent xem UI lúc code, debug flow web fail, cấu hình trên web bằng Claude in Chrome; `agentflow-e2e here` xác minh Chrome nằm trên chính máy đang chạy. Không thay flow làm bằng chứng pass. Loop mở session với `--chrome` vì `claude -p` không theo mặc định của `/chrome`.
- **Chờ runner**: `agentflow-e2e wait` ≤ 160 giây mỗi lần gọi; `/agentflow:do` có người chờ bằng một lệnh nền (`--max 14400`), loop chờ bằng code.
- **Chốt bằng code** (`agentflow-board finalize`): mọi lượt chạy trên máy này xanh trên head PR, mỗi TC của Đối chiếu hợp đồng có flow đã chạy xanh, mọi L/I có bằng chứng, không góp ý chưa trả lời, PR còn draft không conflict, có mục QC tay; từ `step: verify` thì thêm: không flow nào chụp ảnh màn hình. Đạt ⇒ ghi state, comment, label, PR (dòng **Staging**, tick AC), Status, không spawn agent. Không đạt ⇒ DEV verify; DEV verify xong vẫn không đạt ⇒ *stuck*. Chỉ tính lượt chạy của `agentflow-e2e`.
- **Ảnh** chỉ mở khi flow fail + một ảnh cuối mỗi AC UI (DEV verify); ticket không có màn thì không cần lượt verify nào khi flow xanh.

**Flow nào được chạy lại**: flow của ticket (tag `af-<n>`) + mục **Regression** SA ghi trong thiết kế, tối đa `run.max_regression`. SA lấy gợi ý từ `agentflow-e2e select`, mỗi flow kèm lý do, theo thứ tự:

1. Flow đổi trong diff.
2. `e2e_map` (glob path → tag flow): cách duy nhất chắc chắn cho backend, vì flow UI không chứa path code backend.
3. Path API trong script của flow trùng thư mục bị đổi.
4. Element id của flow nằm trong file client bị đổi.

Diff chỉ chạm backend ⇒ chỉ flow web. Chạm code client dùng chung thì SA thêm flow hành trình chính, vẫn trong trần. Phần vượt trần vào "Đề xuất kiểm chứng thêm"; agent không bao giờ chạy cả suite.

## 8. Issue cha và nhóm

Issue cha ở Ready trở đi là **một ticket**: mọi sub chung một nhánh, một PR (`Closes` cha + từng sub), một lượt test, một lần chốt, một QC; nhánh, worktree, flow `af-<cha>`, state, label, comment đều ở cha. Cha ở Backlog chỉ gom việc, sub đi riêng.

- `agentflow-board group` cho biết sub nào gộp được (sub đã có PR riêng hay đã do agent làm riêng thì không); SA chốt tập sub trong state `group`.
- `agentflow-board group-sync` kéo Status của sub theo cha mỗi lượt `next`; orchestrator bỏ qua sub đang trong nhóm.
- DEV code hết các sub rồi mới gom một lượt automation (flow mọi TC + Đỏ trước + precheck).

## 9. `/agentflow:audit-improve` bên trong

Trạng thái nằm ở **issue chiến dịch**: bảng **Tính năng**, **Checklist chuyên gia**, **Bản đồ phủ** vùng × role, **Sổ phát hiện**, JSON ẩn `agentflow:improve`. Việc lặp lại là code: `bin/agentflow-improve` (gom tính năng, hàng đợi, luật Ready, tạo ticket, ghi chiến dịch) và `bin/agentflow-audit` (kiểm kê, kiểm bằng chứng và checklist, gộp phát hiện, kiểm bản ticket). Skill điều phối ba chuyên gia và biên tập, lặp qua hàng đợi, và chốt hướng xử lý từ bản tóm tắt (`digest.md`) code đưa ra.

Một lần chạy:

1. **Bản đồ sản phẩm** (`agentflow-audit map`, trong worktree `af-audit` từ `origin/<base>` vừa fetch): mọi màn/route web và mobile, mọi endpoint API kèm gợi ý thiếu kiểm quyền, các role code nhắc tới, tài khoản test của từng role (chỉ tên key trong `staging.notes` và flow, không đọc giá trị).
2. **Tính năng và hàng đợi** (`agentflow-improve next`): gom vùng theo đoạn route đầu và nhóm API (+ `improve.features`; quá `improve.max_areas` vùng thì chia theo đoạn thứ hai).
   - Trạng thái: `chờ` → `đang sửa` (còn ticket mở) → `xác minh` (mọi ticket đã đóng) → `đạt`; `đổi code` khi file của nó đổi từ lần audit trước.
   - Thứ tự: `xác minh` → chưa audit, nhiều thay đổi nhất trong 90 ngày trước → `đổi code`. `đang sửa` chờ ticket xong, trừ khi người chỉ định `--feature`.
   - Mỗi lần gọi đưa ra tính năng kế chưa đưa trong lần chạy này và ghi thư mục của nó: `plan.json` (vùng cần test: ticket đã đóng → code đổi → chưa test → test lâu nhất), `known.md` (phát hiện đã có ticket hay đã ghi nhận), `action.json`.
   - Không đọc được board thì dừng trước khi audit; chưa có issue chiến dịch thì tạo.
3. **Ready theo luật của người**: ticket Backlog của chính chiến dịch (footer `Nguồn: agentflow-improve`) khớp `improve.auto_ready` sang Ready trong giới hạn `improve.wip`, comment `[AF:SPEC] auto-ready`; sub đi theo cha. Loop nhận ticket đó, lệnh này không chạy SA/DEV.
4. **Lấy bằng chứng** (`frontend`), từng vùng × từng role trên staging:
   - Flow có sẵn của vùng chạy trước; hành trình chưa có flow thì viết flow thăm dò trong `_audit/`.
   - Role được phép: đi trọn hành trình chính, chụp từng state. Role không được phép: mở thẳng URL/deep link và gọi API, phải bị chặn ở cả UI lẫn server (`⛔`); lọt qua là bug `cao`. Có đủ tài khoản: thử thêm dữ liệu lộ chéo giữa hai tài khoản.
   - Chạy lại flow tái hiện của lỗi đã đóng.
   - Tự lái app cho thứ flow chưa phủ: web bằng Chrome của máy (ba cỡ màn, console, network, LCP/CLS/INP), mobile bằng thiết bị đang giữ (cây màn hình, ảnh, video); đọc client code của vùng.
   - Ra bảng phủ và **bộ bằng chứng** (`evidence/index.md` + ảnh, video, log mạng: vùng, role, state, lỗi console/mạng, thời gian chờ, số bước).
5. **Hội chẩn**: `design` và `backend` chạy song song trên bộ bằng chứng và các mục frontend vừa tìm, tự lấy phần còn thiếu: design quay chuyển động và đọc code animation, backend dùng radar `agentflow-audit scan` và gọi thử API staging. Thấy mục của chuyên gia khác chạm chuyên môn mình thì **thêm góc nhìn vào chính mục đó** (`- extends: frontend:F<k>`), có thể nâng mức độ, và chọn phương án khác (`- prefer:`).
6. **Gộp** (`agentflow-audit findings`), kiểm bằng code từng file phát hiện:
   - **Bằng chứng có thật**: `path:line` là một dòng của file trong worktree audit, ảnh/video/log là file trong `evidence/`. `verify: tái hiện` cần một file, `code` cần một dòng, mục `cao` không được là `suy luận`.
   - **Phương án**: mỗi mục ≥ 2 phương án (Bug effort S được 1) và `### Khuyến nghị` mở đầu bằng chữ của một phương án.
   - **Checklist**: mỗi tiêu chí của chuyên gia (bảng trong `references/audit-<chuyên gia>.md`, code đọc mã và tên từ đó) đúng một dòng `✓ ✗ · —`; `✗` dẫn mục có `- check:` là mã đó, và ngược lại.
   - Nhập góc nhìn, gộp trùng, xếp theo mức độ → tái phát → số chuyên gia cùng thấy → công sức → RICE. Mục có chuyên gia chọn phương án khác khuyến nghị là `contested`.
7. **Chốt hướng** (agent chính): đọc `digest.md` (mục cao và mục tranh luận kèm đủ phương án, mục vừa kèm khuyến nghị, mục thấp một dòng), ghi `decisions.md` (`- <id>: <chữ> — <lý do>`). Code nối `### Hướng đã chốt` vào body của mục và lấy effort của phương án được chọn.
8. **Biên tập** (`ticket`, khi có mục cao/vừa): gom theo cùng hành trình, cùng màn, cùng nguyên nhân gốc thành cha + sub, mục lẻ thành ticket riêng; AC theo hướng đã chốt. `agentflow-audit tickets` kiểm bằng code: mỗi mục cao/vừa nằm đúng một ticket hoặc ở `Không lên ticket` kèm lý do, 2–5 sub, sub 1–10 AC qua `ac-lint`, cha không có AC, tổng effort một nhóm ≤ 6 điểm (S=1, M=2, L=4).
9. **Tạo ticket và ghi** (`agentflow-improve file`): ticket cấp trên là sub-issue của issue chiến dịch, vào board ở **Backlog** với Priority theo mức độ, Size theo effort (không bao giờ option cuối), type và label nền tảng. `tickets.md` thiếu hay sai ⇒ mỗi mục cao/vừa một ticket riêng (`fallback`). Rồi ghi bảng phủ (`✗ frontend:F2` → `✗ #45`), mức sẵn sàng, điểm checklist của từng chuyên gia (bảng **Checklist chuyên gia**: đạt/áp dụng, mã hỏng, mã chưa kiểm được), một comment liệt kê từng tiêu chí với bằng chứng và ticket của tiêu chí hỏng, Sổ phát hiện, trạng thái tính năng. Ghi lỗi giữa chừng ⇒ dừng, báo issue đã tạo. Xong thì sang tính năng kế.

**Lượt nào chạy chuyên gia nào**: tính năng không có màn chỉ `frontend` + `backend`; lượt `xác minh` chỉ `frontend`, frontend không xong thì `file` không ghi gì, lần sau xác minh lại. Body issue vượt trần của GitHub thì vùng test lâu nhất rời Bản đồ phủ và quay lại thành `new`.

**Lái mobile**: `agentflow-e2e drive --open` giữ một thiết bị bằng chính khoá của runner (một tiến trình nền giữ khoá, tự nhả sau 15–30 phút), nên lượt chạy flow của ticket khác không rơi vào máy đang lái, và ngược lại `--open` trả `busy` khi máy đang chạy flow. Trên máy đang giữ: `drive <flow>` chạy một flow với tài khoản của role, `--shot` chụp, `--tree` đọc cây màn hình, `--record` quay video rồi `ffmpeg` cắt thành tấm khung hình và đo từng quãng hình ảnh thay đổi (`moves`: giây bắt đầu, số ms). MCP `maestro` của plugin (`scripts/maestro-mcp.py`) cho agent lái từng bước: nó trả lời `initialize` và `tools/list` bằng câu trả lời Maestro đã cho lần trước, chỉ khởi động Maestro (một JVM) ở lần gọi công cụ đầu tiên, và chỉ mở `list_devices`, `inspect_screen`, `take_screenshot`, `run`, `cheat_sheet`. Guard chỉ cho subagent gọi công cụ có `device_id` trên máy đang được một phiên `drive` giữ.

**Mức sẵn sàng production**: `agentflow-audit ready` đếm trước dấu hiệu còn giống prototype (nội dung giả, hành vi dở, lệch hệ thiết kế, asset nặng/thiếu, chữ ngoài l10n, thiếu tracking và crash reporting). design xác nhận trên ảnh và chấm mỗi vùng vừa test:

| Mức | Nghĩa là |
|---|---|
| **Prototype** | Dấu vết prototype người dùng thấy, luồng chính chưa nối, thiếu state lỗi/rỗng |
| **Beta** | Dùng được, còn mục cao/vừa |
| **Production** | Không còn mục nào ở trên |

Mức phải khớp các mục được dẫn ra (`- ready: prototype|beta`, frontend và backend cũng gắn được); `findings` kiểm bằng code. Mức của tính năng là mức thấp nhất trong các vùng của nó.

Lượt chạy flow và phiên lái của audit dùng `--issue 0` nên không lẫn với ticket, nhưng vẫn phải chờ khi DEV đang giữ thiết bị.

## 10. Loop: `agentflow-autorun`

Một process nền mỗi repo (`start`, giữ `flock` suốt đời nó), không session nào giữ hơn một ticket. `start` tách loop khỏi terminal và khỏi session Claude Code đã gõ nó (process session riêng, bỏ biến môi trường của session đó). Mỗi vòng:

1. **`wake`**: code đọc board và xếp việc theo hạng của bảng hành động (`route`, chung với `next`): góp ý PR → QC người fail → chốt / SA gỡ / sync / verify → DEV làm tiếp, QC trả về Ready → Ready đã thiết kế → Ready chưa thiết kế; cùng hạng theo option Priority (option đầu cao nhất, không có ⇒ cuối), rồi số issue.
2. **Việc chỉ cần ghi** chạy bằng code, không mở session: PR merge → `sys done`, PR đóng → `sys stuck`, QC tay pass → `sys qc-manual-pass`, issue chờ đã đóng → `unblock`, flow xong → `finalize` (+ bản QC khi sang In QC), ticket nhóm thì `group-sync` sau đó. Lệnh không qua (finalize exit 4, lỗi GitHub) ⇒ ticket sang session.
3. **Flow staging đang chạy** (ticket nào cũng vậy) ⇒ không mở session: chờ bằng file của runner, đọc lại board mỗi `--every` phút. Quá `--wait-flows` phút ⇒ ping người một lần, vẫn chờ.
4. **Preflight** (push được không); hỏng ⇒ không mở session, ping một lần, thử lại sau `--every` phút.
5. **Ticket của loop** (`current`): ticket đầu hàng, được giữ tới khi rời hàng việc của agent (cổng của người, chờ thử lại, session khác giữ); ticket khác, kể cả xếp hạng cao hơn, phải chờ. Mỗi bước là một session `claude -p "/agentflow:do #n --tick"` mới. Session dừng khi DEV giao flow (`deploying`): ngồi chờ flow 30–80 phút trong session là poll đọc lại cả context.
6. **`start --auto`**: ticket sắp mở session mà state chưa có `autopilot` ⇒ code ghi `sys autopilot` (gỡ `needs_info`, `[AF:SYS] decision — AUTO`, `autopilot: on`) rồi đọc lại board. `wake` xếp ticket `needs_info` chưa autopilot như thể không có nhãn, trừ ticket có `waiting_on`; đã `on` mà còn `needs_info` ⇒ việc của người. `autopilot: off` (`/agentflow:do --ask`) ⇒ không bật.
7. Session không đổi dấu vân tay của ticket (Status + label + state block) ⇒ ticket đó chờ `--retry` phút hoặc tới khi nó đổi; loop sang ticket khác.
8. **Hết việc** ⇒ dọn worktree của ticket đã đóng hay Done (worktree còn sửa dở hay commit chưa push được giữ và ghi log một lần), rồi đọc lại board mỗi `--every` phút.

**Dừng**: `stop` ghi file yêu cầu; loop đọc nó giữa hai bước và thoát khi không còn ticket của loop. `stop --now` gửi SIGTERM: loop dừng session đang chạy (cả process group), nhả file của mình rồi thoát; không thoát trong 60 giây ⇒ SIGKILL. Claim chết theo session; runner của flow tách riêng nên chạy tiếp.

**Nâng plugin**: giữa hai ticket, loop thấy Claude Code cài bản plugin khác cho repo (`installed_plugins.json`) ⇒ `exec` bản đó, giữ pid và cờ (`--plugin-dir` ghim).

## 11. Thành phần

Lệnh con, cờ và exit code của mỗi script: docstring đầu file.

| Prompt | Vai trò |
|---|---|
| `agents/sa.md` · `dev.md` · `audit.md` | System prompt của ba subagent: phần chung mọi `MODE` hay chuyên gia. Audit không đọc `protocol.md` |
| `references/sa-design.md` · `sa-assist.md` · `sa-check.md` · `dev-code.md` · `dev-verify.md` | Quy trình theo `MODE`: spawn đọc đúng một file (DEV `verify` đọc thêm `dev-code.md` khi phải sửa code) |
| `references/protocol.md` | Contract chung: stage, label, board call, state block, comment `[AF:…]`, thứ tự ghi, git, token hygiene, journal |
| `references/dispatch.md` · `do-live.md` | Orchestrator một ticket · cổng của `/agentflow:do` khi có người |
| `references/clarify.md` · `sa-ask.md` · `autopilot.md` | Làm rõ yêu cầu: session chính · SA chế độ ask · SA/DEV của ticket autopilot |
| `references/engineering.md` · `automation.md` | Chuẩn kỹ thuật chung của SA, DEV · test case, element id, viết và chạy flow, phân định fail |
| `references/ux.md` · `design.md` · `staging.md` | Chỉ nạp khi gặp: nguyên lý UX `U1`–`U9` dùng chung cho PO, SA, DEV, Audit (ticket có màn) · Figma/design trong repo · staging chặn ticket mà không do ticket |
| `references/browser.md` | Dùng Chrome của máy: mở đúng máy, dùng khi nào, luật |
| `references/audit-frontend.md` · `audit-design.md` · `audit-backend.md` · `audit-ticket.md` | Quy trình và checklist của từng chuyên gia, mỗi agent Audit đọc file của mình (frontend thêm `automation.md`, design thêm `ux.md`, backend thêm `engineering.md`). Bảng checklist trong file là nguồn duy nhất của mã và tên tiêu chí: code đọc từ đó |
| `skills/*` | 7 lệnh (`disable-model-invocation`: không tốn context khi không gọi) |

| Script | Vai trò |
|---|---|
| `bin/agentflow-board` | Mọi việc với GitHub: đọc và ghi ticket, bước kế (`next`), các cổng (`ac-lint`, `design-lint`, `precheck`, `finalize`), workflow staging, `ops`, nhóm, doctor |
| `bin/agentflow-base` | Worktree của ticket, sync và đo lệch base, dọn, dàn ý file (`outline`) |
| `bin/agentflow-e2e` | Chọn flow chạy lại (`select`), chạy flow tách khỏi shell của agent trên nhiều Chrome/simulator (`run`), chờ (`wait`), giữ một thiết bị để lái từng bước, chụp, đọc cây màn hình, quay video (`drive`), cho script mượn simulator của dự án (`lend`), xác minh Chrome của máy (`here`) |
| `scripts/flowsessions.py` | Đọc từ flow Maestro: đăng nhập những tài khoản nào, chỗ nào đăng nhập/xuất thừa |
| `bin/agentflow-autorun` | Loop ([§10](#10-loop-agentflow-autorun)) |
| `bin/agentflow-improve` · `agentflow-audit` | Trạng thái, quyết định của chiến dịch · bằng chứng rẻ, lặp lại được và kiểm dạng đầu ra cho Audit ([§9](#9-agentflowaudit-improve-bên-trong)) |
| `bin/agentflow-style` | Soát dòng code mới: biểu thức ngắn bị formatter bẻ dòng |
| `bin/agentflow-metrics` · `agentflow-journal` | Token, thời gian, chất lượng mỗi bước, đọc từ transcript trên máy · journal tự học |
| `bin/agentflow-notify` · `agentflow-settings` | Ping Telegram · sửa settings local và chạy lệnh với `env` của nó, không lộ secret |
| `hooks/hooks.json` | Gắn hook: `scripts/guard.py` + `shellparse.py` ([§12](#12-lớp-an-toàn)) · `context-guard.py` + `outline.py` (lệnh in nguyên file > 12k ký tự nhận dàn ý + 40 dòng đầu, trừ file của plugin) · `result-check.py` (subagent phải kết thúc bằng khối `RESULT`, nhả claim) |
| `scripts/claims.py` | Claim ticket theo session ([§4](#4-phối-hợp-qua-github)) |
| `scripts/mcp-headers.py` | Cấp token của `gh` cho GitHub MCP mỗi lần connect |
| `scripts/maestro-mcp.py` | MCP `maestro`: khởi động Maestro ở lần gọi công cụ đầu tiên, chỉ mở công cụ chạy trên máy này ([§9](#9-agentflowaudit-improve-bên-trong)) |
| `scripts/afconfig.py` | Đọc `agentflow.yaml` (parser YAML stdlib), path `forbidden`, phân loại path phải build. Script của plugin đọc thẳng `env` của `.claude/settings.local.json` nên giá trị mới có hiệu lực ngay |
| `templates/` · `tests/` · `evals/` | Issue form, PR template, README board · test không tốn token · eval agent thật (`CONTRIBUTING.md`) |

**File sinh ra trên máy** — mỗi loại một chỗ, một mục đích, có người dọn:

| File | Để làm gì | Dọn |
|---|---|---|
| `<repo>/.claude/worktrees/af-<n>`, `af-<n>-fix` | Code của ticket · PR sửa staging (ghi vào `.git/info/exclude`) | `agentflow-base clean` khi ticket đóng/Done (`/do`, autorun); giữ nếu còn sửa dở/commit chưa push |
| `af-<n>-staging`, `af-<n>-qc` | Deploy staging · bản QC tạm | Tạo và xoá trong một lệnh; sót ⇒ autorun `clean --staging` khi hết việc và không session nào giữ ticket |
| `af-audit` | Bản sao `origin/<base>` cho Audit | Đặt lại mỗi lượt, giữ deps |
| `/tmp/af-<n>*.log`, `/tmp/af-<n>-e2e/`, `/tmp/af-audit-*` | Log lệnh dài, kết quả flow; Audit: bản đồ của lần chạy, mỗi tính năng một thư mục (phát hiện, `digest.md`, `decisions.md`, bản ticket, `evidence/`: ảnh, video, tấm khung hình, log mạng và API) | `--reset` của lượt chạy kế; hệ điều hành dọn `/tmp` |
| `/tmp/af-<n>-drive/<tên>/` | Phiên lái một thiết bị: `drive.json` (máy đang giữ, hết giờ lúc nào), log của flow vừa chạy | `drive --close` xoá `drive.json`; hết giờ thì tiến trình giữ máy tự thoát; hệ điều hành dọn `/tmp` |
| `/tmp/af-maestro-mcp.json` | Câu trả lời `initialize` và danh sách công cụ của Maestro, để session không gọi công cụ nào khỏi khởi động JVM | Ghi đè khi Maestro đổi bản; hệ điều hành dọn `/tmp` |
| `/tmp/af-*.lock`, `/tmp/af-device-*.installed`, `/tmp/af-device-*.booted`, `/tmp/af-e2e-durations.json` | Khoá thiết bị, tài khoản, cổng driver, chỗ `staging.lanes` của runner · bản build đang có trên máy · máy do plugin bật · thời lượng từng flow để chia làn | Khoá nhả khi runner thoát; hệ điều hành dọn `/tmp` |
| Simulator `<repo>-1…5`, `<repo>-<cỡ>` (tối đa 2) | Simulator của dự án cho flow mobile và `lend`, mỗi máy 3–6 GB | Tắt và xoá log hệ thống sau mỗi lượt, giữ máy cho lượt sau; `<repo>-<cỡ>` cũ nhất bị thay khi cần cỡ thứ ba. Xoá tay: `xcrun simctl delete <repo>-1`; sau khi đổi bản iOS: `xcrun simctl delete unavailable` |
| `~/.claude/agentflow/journal.jsonl` | Friction cho `/agentflow:learn` | Xoá tay được |
| `~/.claude/agentflow/claims/<repo>/` | Ticket nào đang có session giữ | `result-check` nhả; chết theo process, hoặc sau 6 giờ |
| `~/.claude/agentflow/autorun-<repo>.*` | Nhật ký (kèm báo cáo của từng session), ticket chờ thử lại, khoá của loop, việc loop đang làm (`.live.json`), yêu cầu dừng (`.stop`) | Log autorun giữ ≤ 1 MiB; ticket chờ thử lại tự hết hạn; `.live.json` và `.stop` loop xoá khi thoát, `start` xoá `.stop` cũ |
| `~/.claude/agentflow/ops/` | Log lệnh `staging.ops` | Tự xoá sau 14 ngày |

Thêm loại file mới ⇒ thêm một dòng ở bảng này: để làm gì, ai dọn.

## 12. Lớp an toàn

**Quyền**: plugin không tự cấp quyền (`settings.json` của plugin và `permissionMode` trong frontmatter agent bị Claude Code bỏ qua); loop chạy không hỏi nhờ allow rule người thêm (`agentflow-settings allow`). Agent không khai `tools:` nên có mọi tool của session (MCP, Claude in Chrome); ranh giới theo role do hook guard giữ.

**Hook guard** (`scripts/guard.py`, PreToolUse) luôn chạy, kể cả bypass; thiếu Python hoặc quá giờ thì chặn; guard lỗi nội bộ thì chặn nếu lệnh có từ khoá rủi ro. Guard đọc cấu trúc lệnh (`scripts/shellparse.py`), kể cả qua lệnh bọc (`bash -c`, `env`, `timeout`, `$(…)`, `xargs`, `eval`, code Python/Node).

Mọi session có plugin:

- Chặn approve PR, merge thẳng nhánh qua API, force-push, xoá nhánh remote, xoá repo/package, push nhánh protected/base, đọc/sửa/in path `forbidden` (kể cả `.claude/settings.local.json`), token trong tham số.
- Cho chạy workflow (`gh workflow run <file>.yml`, MCP `run_workflow`) và tạo release. Workflow khai trong `staging.workflows` hay ref staging chỉ qua `agentflow-board dispatch`. Tên file và ref phải viết thẳng: tên hiển thị, id, biến, REST, `repository_dispatch`, code Python/Node thì chặn vì guard không biết đó có phải staging không.
- Merge PR, rerun/cancel run: chỉ session chính. Mọi subagent bị chặn; run của staging thì chúng dùng `agentflow-board rerun|cancel`.
- Spawn `agentflow:sa/dev/audit` và script đẩy flow chỉ chạy trong một lệnh `/agentflow:*` người đã gõ (sau `/goal`, `/loop` hay lệnh khác thì chặn). Đọc board và `agentflow-board workflows|dispatch|rerun|cancel` mở cho mọi session: board tự giữ nhánh staging, `staging.workflows`, wipe cần `--issue`.

Theo role (`agent_type` của hook):

| Role | Luật |
|---|---|
| SA, DEV | Không ghi gì lên GitHub, board trước khi đã đọc quy trình của `MODE` mình; DEV commit cần đã đọc `dev-code.md` + `engineering.md` (trừ merge trong worktree staging). Guard đọc transcript của chính spawn; không đọc được thì cho qua. Không undraft PR |
| SA | Chỉ đọc: không sửa file, không push, không đổi git, không workflow, không release, không `ops` |
| Audit | Như SA, thêm: không ghi gì lên GitHub (MCP GitHub, Figma chỉ `get_*`/`list_*`/`search_*`/`*_read`, `gh` chỉ list/view, board chỉ đọc), ghi nháp chỉ trong `af-audit` hoặc ngoài repo |
| DEV | Chỉ ghi trong worktree `af-<n>`, `af-<n>-fix`, `af-<n>-staging`. Không tạo/gắn nhánh local, không `update-ref`/`read-tree`/`git branch` ghi, không `pull` ngoài worktree. Push staging chỉ từ worktree staging và worktree đó chỉ push vào staging; không đưa staging vào nhánh ticket (merge, reset, restore, push `origin/staging:<nhánh>`). Không `--qc` |

**Giới hạn**: guard là best-effort — nó không thấy thứ chỉ lộ ra lúc chạy (`make deploy`, script sinh động, tên file ghép động). Branch protection phía GitHub vẫn là lớp chắc nhất. Danh sách đầy đủ: `DESIGN-NOTES.md` §Giới hạn đã biết. Token có full scope nên lộ token là lộ toàn quyền: xem [`PRIVACY.md`](PRIVACY.md).

## 13. Tự học và đo lường

1. Agent gặp friction → `agentflow-journal add …` một dòng vào journal cấp user (gom từ mọi project).
2. `/agentflow:status --metrics` cho thấy chỗ đau (first-pass yield, aging); `agentflow-metrics` đo token, thời gian, chất lượng từ transcript trên máy, dùng để so trước/sau khi đổi plugin.
3. `/agentflow:learn` → ≤ 5 bài học, mỗi bài một diff nhỏ vào đúng file (có trần ký tự để prompt không phình, `tests/test_contract.py`), gate theo `DESIGN-NOTES.md` §Non-goals, người duyệt → bump → `claude plugin validate` + unit test.
