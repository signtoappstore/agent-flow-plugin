# AgentFlow — Kiến trúc

File này tả **hệ thống chạy thế nào**: thành phần, vai, vòng đời ticket, cách phối hợp qua GitHub, git, staging, test, lớp an toàn. Cách dùng: [`README.md`](README.md). Mục tiêu, bất biến, giới hạn: [`DESIGN-NOTES.md`](DESIGN-NOTES.md). Contract chính xác mà agent làm theo nằm ở `references/protocol.md` và `references/dispatch.md` — lệch nhau thì hai file đó đúng.

## 1. Tổng quan

```
 Bạn ──/agentflow:task──────────► PO (ngay trong session của bạn)
     ──/agentflow:do #n─────────► orchestrator của một ticket (session chính: đọc ticket, spawn, chuyển cột)
 loop agentflow-autorun (code) ─► lần lượt từng ticket: mỗi ticket một session /agentflow:do #n --tick mới
     ──/agentflow:audit-improve─►   │  mỗi ticket / lăng kính một subagent, session chính chỉ giữ khối RESULT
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

- **Tới cổng của con người, không hơn** — agent không merge, không tự đưa ticket ra khỏi Backlog (trừ ticket người bật autopilot hay luật `improve.auto_ready`), không đưa ticket ra khỏi Ready to Merge (trừ khi PR đã merge hay có góp ý). Danh sách bất biến: `DESIGN-NOTES.md` §Non-goals. Staging là việc của agent: lỗi staging không do ticket thì DEV tự gỡ ([§6](#6-staging-và-pipeline)).
- **Một plugin, nhiều repo** — tên cột, label, nhánh, lệnh check của từng repo nằm trong `agentflow.yaml`; plugin chỉ giữ ngữ nghĩa.
- **Trạng thái chỉ trên GitHub** — không message bus, không database: Status trên board, label, state block, comment (xem [§4](#4-phối-hợp-qua-github)).
- **Tối ưu token** — lệnh chỉ load khi gọi, mỗi ticket một session của loop và mỗi bước một subagent (session chính chỉ giữ 3 dòng kết quả), hợp đồng bàn giao của SA để DEV khỏi dò code lại và tự đối chiếu (không có lượt review code), không có QC agent (DEV vốn đã build app và biết UI nên tự viết + chạy flow trong cùng một lượt), chỉ chạy flow của ticket + danh sách Regression SA chốt (có trần `run.max_regression`; diff chỉ chạm backend thì chỉ trên web), flow mới chạy 1 lần khi sửa và thêm 2 lần ở head cuối, DEV chạy flow trong lượt verify với context mới, lệnh dài chạy tách và chờ từng bước < 180 giây (harness đẩy nền lệnh dài hơn, mỗi lần poll đọc lại cả context), xem ảnh khi fail, chờ pipeline theo nhịp giữ prompt cache, lệnh check lưu sẵn trong config, output dài vào log.
- **Không đụng checkout của bạn** — code luôn từ `origin/<base>` trong worktree riêng (xem [§5](#5-mô-hình-git)).
- **Phần máy làm được nằm trong code có test** — lọc, thứ tự ghi, cổng chất lượng, chọn flow, luật Ready… là script trong `bin/`; prompt chỉ gọi lệnh.
- **Tự học có kiểm soát** — agent ghi friction, người duyệt diff trước khi plugin đổi (xem [§13](#13-tự-học-và-đo-lường)).

## 2. Vai

| Vai | Chạy ở đâu | Việc |
|---|---|---|
| **PO** | `/agentflow:task`, ngay trong session của bạn | Expert PO cố vấn bạn viết ticket: vấn đề, bối cảnh, giá trị, người dùng, kết quả đo được, phạm vi, tiêu chí nghiệm thu kiểm được. Không đọc code, không giải pháp kỹ thuật trong ticket; trước khi trình bản nháp, spawn SA `MODE=check` soát khả thi với code rồi hỏi bạn từng điểm lệch |
| **SA** (Opus) | subagent, ở Ready; In Progress/In Review chỉ khi DEV nhờ; `/agentflow:task` lúc soạn ticket | Phân tích yêu cầu, chặn ticket chưa đủ, chọn giải pháp tốt nhất và hợp tech stack của repo, bàn giao **hợp đồng kiểm được**: rủi ro, test case kèm điều flow phải assert, **vòng đời** (mọi lối vào/ra của state đổi), **bất biến**, **bản đồ code** (`path:line` cần theo/dùng lại/bị ảnh hưởng). **Không review code**; DEV kẹt vòng hay phải đổi hợp đồng thì SA gỡ ở nguyên nhân gốc |
| **DEV** (Opus) | subagent, ở In Progress | Expert software engineer kiêm automation tester: code theo thiết kế của SA (kiến trúc, SOLID, pattern, clean code), gắn element id, viết flow automation (Maestro trước, **không viết unit/mock test**) phải **đỏ trên bản chưa có thay đổi**, **tự đối chiếu từng mục của hợp đồng** (bảng trong PR), qua `agentflow-board precheck`, merge lên staging và khởi chạy flow nền (ticket + Regression SA chốt); lượt **verify** (context mới) chỉ khi flow fail hay có ảnh màn hình cần soát, tự sửa tối đa 3 vòng, kẹt thì nhờ SA rồi thêm một vòng; vẫn fail thì ghi lỗi block lên ticket |
| **Audit** (Opus) | subagent của `/agentflow:audit-improve`, một lăng kính mỗi agent: qa trước, hội đồng sau, biên tập cuối | Kiểm thử toàn sản phẩm theo từng role rồi đề xuất việc có bằng chứng: **qa** (tester: ma trận vùng × role trên staging web/mobile, phân quyền, xác minh lỗi đã sửa, bộ bằng chứng ảnh/log, độ phủ automation) · hội đồng cùng đọc bằng chứng đó: **ux** (UI/UX designer: lỗi giao diện, trải nghiệm, chỗ còn prototype chưa đạt production, mức Prototype/Beta/Production từng vùng, ý tưởng đẹp hơn) · **product** (ma sát theo role, sáng kiến) · **arch** (engineering: nguyên nhân gốc, quyền phía server, code khó bảo trì) · **ticket** (biên tập: gom phát hiện thành ticket cha + sub-issue có bằng chứng). Chỉ đọc; code tạo ticket ở Backlog |

**Lượt và chế độ**:

- **SA** `MODE=design`: DoR + hợp đồng bàn giao (`[AF:SA] design`: giải pháp, rủi ro, test case `TC` `e2e`/`api`/`tay` kèm kỳ vọng flow assert, Regression, vòng đời `L`, bất biến `I`, Dữ liệu staging, bản đồ code). `MODE=assist` (state `assist: asked`): DEV kẹt vòng hay phải đổi hợp đồng ⇒ nguyên nhân gốc: hợp đồng mới (`[AF:SA] design` thay bản cũ) hoặc `[AF:SA] assist` chỉ đúng chỗ sửa. `MODE=check` (`/agentflow:task`, chỉ đọc): bản nháp ticket so với code, nền tảng, luật repo, ticket mở khác ⇒ điểm lệch `K<i>` kèm bằng chứng và phương án cho PO chọn.
- **DEV** code theo thiết kế, viết + chạy flow trên staging, ghi "Lệch thiết kế", bảng AC → code → TC → flow, **Đối chiếu hợp đồng** (mỗi TC/L/I một dòng + bằng chứng), Kiểm chứng lại vào PR; không tự đổi contract, migration, quyền, dependency, CI (precheck chặn file thiết kế không nêu) — nhờ SA. Một lượt DEV code trọn ticket. Ticket rủi ro: code xong (RESULT `continue`) thì một lượt DEV context mới soát diff như reviewer theo hợp đồng rồi mới viết flow và giao test.

**Model và effort**: SA, DEV, Audit chạy Opus. Model và effort nằm ở plugin (frontmatter agent + `agentflow-board next`), không ở `agentflow.yaml`: nâng plugin là mọi repo đồng bộ; chỉ `/agentflow:do --model` đổi model DEV của một ticket. Effort theo rủi ro, do code chọn khi spawn: ticket rủi ro = state `risk: high` (SA ghi lúc thiết kế) hay, trước thiết kế, code ước từ ticket (Size thuộc 2 mức lớn nhất, ≥ 2 nhãn nền tảng, nhóm, từ khoá auth/quyền, migration/xoá dữ liệu, thanh toán, contract API, vòng đời phiên/nền trong tiêu đề, body, label). SA design xhigh ở ticket rủi ro, còn lại high; SA `assist` xhigh; DEV `new`/`resume` xhigh ở ticket rủi ro, `verify` medium khi việc còn lại chỉ là soát ảnh màn hình, còn lại high; Audit high. Orchestrator: `/agentflow:do`, `/agentflow:audit-improve` chạy medium; session `--tick` của loop dùng model + effort mặc định của Claude Code trên máy (loop không truyền cờ). Biến môi trường `CLAUDE_CODE_EFFORT_LEVEL` đè mọi effort trên: `/agentflow:doctor` cảnh báo.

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

Chế độ ask (SA)     → chỉ /do có người: [AF:SA] options → người chọn trong terminal → [AF:SA] design có "0. Sẽ thực hiện";
                      chọn mọi đề xuất = xác nhận → DEV, khác đề xuất → người xác nhận → DEV. Loop tự quyết như auto
Autopilot (ticket)  → người chọn "Tự quyết theo đề xuất" / AUTO / --auto ⇒ state autopilot: on: agent tự quyết mọi cổng quyết định của
                      ticket (phương án, kế hoạch, DoR sửa được, Ready, chờ #m đóng) và ghi căn cứ; QC tay, merge vẫn của người
SA hỏi PO           → [AF:SA] ? +needs-info, ticket ở Ready chưa ai nhận: PO sửa bằng /agentflow:task #n rồi bỏ label
DEV phải đổi hợp đồng → [AF:DEV] assist → SA chấp nhận (hợp đồng mới) hoặc chỉ cách làm trong hợp đồng → DEV làm tiếp
QC người fail       → gắn qc-failed + comment → Ready; DEV tái hiện bằng flow, sửa trước việc mới
Góp ý trên PR       → In Progress, PR về draft: comment trên dòng code chưa được trả lời hoặc Request changes (ở In Review,
                      In QC, Ready to Merge), gắn changes-requested (ở Ready to Merge). DEV xét từng góp ý: hợp lý thì sửa, không
                      thì trả lời lý do trong thread; người vẫn giữ ý thì làm theo. Comment thường chỉ được đọc kèm
Pipeline fail       → DEV đọc log: do ticket thì sửa (tính vòng); do hạ tầng/ticket khác hay dispatch không chạy gì → +blocked
Bị chặn ở cột nào   → +blocked / +needs-info, ticket đứng nguyên; người trả lời rồi bỏ label
Issue cha ở Ready   → một ticket: các sub-issue chung một nhánh, một PR (Closes cha + từng sub), một lượt test trên staging,
                      một lần chốt, một lượt QC; Status của sub theo cha. DEV code hết các sub rồi mới gom một lượt flow
                      automation. Cha ở Backlog chỉ gom việc, sub đi riêng; /agentflow:do #cha đề xuất gộp chung một PR
QC người fail > 2 → +blocked + [AF:SYS] escalated (round reset); người góp ý rồi bỏ blocked
```

**Orchestrator** (`/agentflow:do`, `references/dispatch.md`): một ticket mỗi session, chain SA → DEV → chốt tới cổng của người, hay tới khi DEV giao flow cho staging (`--tick`). Bước kế là code: `agentflow-board next` đọc ticket một lần (Status, label, state, assignee, Size, PR, góp ý), áp bảng hành động (`route`, cùng bảng loop dùng xếp hàng), tự làm phần chỉ cần ghi (SYS transition, `finalize`, `unblock`, escalate QC, `group-sync`) rồi trả `spawn` (agent, prompt, effort, model) · `wait` · `stop`. Orchestrator chỉ chép lời gọi Agent, đọc `RESULT`, hỏi lại `next --prev <key>`: ticket không đổi sau một lượt ⇒ code ghi *stuck* (no-progress guard). Trước mỗi spawn chạy `agentflow-board preflight` (push dry-run + env thiếu); trần 10 spawn mỗi session; subagent thiếu khối `RESULT` được gửi tiếp một lần rồi mới *stuck*. `/do` có người đọc thêm `references/do-live.md` (cổng trước chain). Hàng đợi, thứ tự là của loop (§10).

**Nhận lại ticket đã làm** (gọi lại `/agentflow:do #n`, ticket bị trả về, lượt soát của ticket rủi ro): mỗi lượt DEV có code merge `origin/<base>` mới nhất vào nhánh trước khi code (không rebase), conflict thì DEV giải. Ticket Done mở lại thành lượt mới: PR mới, SA thiết kế phần còn thiếu.

### Làm rõ yêu cầu và DoR

Hai cổng (tạo task, implement), mỗi cổng `auto` hoặc `ask` theo `clarify.*` (bảng ở README); ticket mang `autopilot: on` luôn chạy như `auto` và không dừng ở cổng Ready (`clarify.md` §Autopilot). Cơ chế tách theo người đọc, chỉ đọc khi cần: `references/clarify.md` cho session chính (`/agentflow:task` luôn đọc; orchestrator chỉ ở chế độ ask), `sa-ask.md` cho SA design chế độ ask, `autopilot.md` cho SA/DEV của ticket `autopilot: on`.

Câu hỏi về sản phẩm chốt lúc viết ticket: `/agentflow:task` spawn SA `MODE=check` (chỉ đọc, guard chặn mọi lệnh ghi) soát AC với code đang chạy, giới hạn nền tảng, luật repo, ticket mở khác; mỗi điểm lệch hỏi PO ngay (auto: lấy đề xuất vào `### Giả định`). Cổng implement ask chỉ chạy khi `/do` có người: `next` giao SA `CLARIFY: ask-live`, lời đáp lấy mọi đề xuất (và thiết kế không lệch kế hoạch đã trình) là xác nhận luôn (`plan: ok`); khác đề xuất ⇒ hỏi xác nhận "Sẽ thực hiện". Loop (`--tick`) luôn giao `CLARIFY: auto`. `/do` đứt giữa cổng: ticket giữ `needs-info` + state `plan`; người bỏ label ⇒ `options`: SA theo lời đáp, `confirm`: không có comment mới ⇒ `[AF:SYS] confirmed` ⇒ DEV.

**design-lint** (`agentflow-board design-lint`): SA chạy trước khi ghi design; `next` chạy lại trước khi giao DEV `new`: mọi AC (nhóm: cả `#<sub>/AC<i>`) có dòng `TC`, mỗi `TC` có mức `e2e|api|tay`, kỳ vọng không mơ hồ, đủ mục (Rủi ro, Test case, Vòng đời, Bất biến, Dữ liệu staging, Regression, Bản đồ code), `L`/`I` có cột kiểm bằng, Regression ≤ `run.max_regression`. Lỗi ⇒ SA design lại với `LINT: <lỗi>` (effort high), không lần nào DEV nhận design trượt lint; lặp lại cùng lỗi ⇒ *stuck*.

DoR chặn ở cả hai chế độ: `agentflow-board ac-lint` báo lỗi (thiếu AC, còn `Chưa rõ`, từ mơ hồ, nhiều hành vi một dòng), cộng AC mâu thuẫn, Size phải tách, bị chặn, thiếu input không suy ra được. Cảnh báo của lint (thiếu trạng thái, chữ hiển thị chưa chính xác, thiếu Hành vi không đổi) đi theo chế độ: auto tự chọn và ghi căn cứ, ask hỏi.

## 4. Phối hợp qua GitHub

| Kênh | Vai trò |
|---|---|
| **Status** trên board | Sự thật về stage. Tên option thật map qua `board.status` |
| **Label** | Tín hiệu: `agentflow` (agent sở hữu), `blocked`, `needs-info`, `changes-requested`, `qc-failed`, `qc-manual`, `platform:*` |
| **State block ẩn** cuối issue body | `<!-- agentflow:state … -->` — round, PR, branch, sha, deploy, `step`, `risk`, `group`… Body là của PO; comment HTML không render nhưng parse được |
| **Comment `[AF:ROLE] event`** | Nhật ký + phân biệt agent với người, vì agent dùng token của bạn (cùng login). Chỉ tin tác giả OWNER/MEMBER/COLLABORATOR |

Mỗi bước của agent **một lần đọc, một lần ghi**: `agentflow-board context` in ticket như protocol §5 đọc (Status, label, state, body, comment tin được đã lọc, PR, góp ý chưa trả lời); `agentflow-board transition` ghi theo thứ tự protocol §6 — kiểm Status còn đúng và body không bị sửa → state → comment → label → draft → Status → notify. Lệch thì tự comment `[AF:SYS] abort` và dừng (compare-then-write; Projects v2 không có compare-and-swap nên giả định vận hành là **một loop mỗi repo**; nhịp nền, lệnh người gõ và audit-improve chạy cùng lúc được nhờ claim mỗi ticket một session — §10). SYS transition (*done*, *feedback*, *qc-failed*, *reopened*, *stuck*…) là `agentflow-board sys <event>`, `next` và loop tự gọi: cùng đường ghi, thứ tự và nội dung nằm trong code có test thay vì trong prompt orchestrator giữ suốt session. Góp ý của người trên PR gom bằng `agentflow-board feedback`. MCP của GitHub là đường dự phòng và dùng cho thao tác script không làm (trả lời thread…).

## 5. Mô hình git

- **Worktree ticket** `.claude/worktrees/af-<n>`, **detached**, tạo từ `origin/<base>` vừa fetch (ticket đã có nhánh trên remote: từ `origin/<branch>`) qua `agentflow-base worktree`. Không tạo nhánh local (hook chặn DEV tạo hay gắn vào nhánh local); push `HEAD:refs/heads/<branch>`. `git.base` trống = `master`.
- **Không đụng checkout chính của bạn**: không đổi nhánh, không stash, không sửa `.gitignore` (`.claude/worktrees/` ghi vào `.git/info/exclude`), không prune worktree của bạn, không dời nhánh local nào. Bạn đổi nhánh, sửa dở, kể cả checkout đúng nhánh của ticket lúc agent đang chạy cũng không ảnh hưởng agent. `CLAUDE.md`, code đọc trong worktree hoặc ở base trên remote.
- **Config** đọc ở checkout chính (guard cũng vậy, để DEV không sửa được luật của chính mình); nhánh bạn mở không có `agentflow.yaml` thì agent và hook dùng bản đã commit trên origin.
- **Nhánh staging** (`staging.branch`) chỉ để build test: DEV merge dồn nhánh ticket vào đó từ worktree tạm `af-<n>-staging` (hook kiểm), không reset, không force-push, không merge ngược về PR hay master. Vì vậy trên staging có thể có code chưa đạt của ticket khác. Mỗi lần deploy DEV merge `origin/<base>` vào staging trước nhánh ticket, nên staging không tụt sau base; nhánh lệch quá nhiều thì người tự reset.
- **PR**: DEV mở draft vào base ngay sau commit đầu; chỉ lần chốt bằng code (`finalize`, không còn QC tay) hoặc QC người pass mới undraft; hook chặn SA, DEV tự undraft. Một ticket một PR; PR từ fork không bao giờ được nhận.
- **Worktree audit** `.claude/worktrees/af-audit` (`agentflow-base audit`) đặt lại về `origin/<base>` mỗi lần, giữ deps đã cài.
- Worktree của ticket đã đóng hay Done được dọn bằng `agentflow-base clean`: `/agentflow:do` khi ticket *done*, `agentflow-autorun` cuối mỗi nhịp (bằng code; không session nào giữ ticket thì cả worktree staging tạm còn sót). Không bao giờ xoá sửa dở hay commit chưa push.

## 6. Staging và pipeline

**Staging chỉ chạy qua dispatch — agent tự quyết theo task**: `staging.workflows` chỉ là danh sách file workflow agent được chạy trên staging. Agent đọc ô (input boolean + mô tả trong `workflow_dispatch.inputs`) bằng `agentflow-board workflows`, rồi tự chọn bật ô nào theo task. Workflow staging không cần trigger push (doctor báo workflow nào còn chạy khi push staging).

- **DEV**, sau mỗi lần push staging: `agentflow-board dispatch` (ô cần bật thì `--on <ô>`, ô boolean khác gửi `false`). Không bật ô nào thì lệnh tự so head staging với bản deploy thành công gần nhất của workflow: thay đổi chỉ nằm ở doc, `.claude/`, `agentflow.yaml`, thư mục flow (`e2e_dir`) hay surface có `install` (app DEV build trên máy) ⇒ không dispatch, flow chạy luôn, không chờ pipeline (`deployed`) — vòng sửa chỉ đổi flow hay code mobile không tốn một lần deploy. Run mới nhất còn chạy, đỏ, bị huỷ hay của nhánh khác ⇒ vẫn dispatch; `--force` để dispatch bất kể. DEV không bật ô build app: flow mobile chạy trên bản build trên máy. Lúc giao review, DEV ghi vào state `qc_release` ô cần bật cho bản cài QC tay — chỉ khi có mục QC tay phải làm trên app mà simulator không thay được (thiết bị thật: push, mua trong app, camera, vị trí, màn khoá/widget, chạy nền, cảm biến, hiệu năng, icon; hay người soát UI app), chỉ ô của nền tảng có mục đó; QC tay chỉ ở web/API hay không có thì `—`. SA soát lựa chọn này lúc review.
- **`agentflow-board finalize`**, khi chốt ticket sang In QC: `qc_release` có ô thì dispatch bản đó cho QC người (`--qc`) rồi comment `[AF:SYS] qc-build` mention `people.qc` (không phát được thì comment nói QC tự chạy). QC tay là bước tuỳ chọn nên ticket không cần thì không build.
- **Chờ**: DEV không chờ bản build QC chạy trên cùng commit; run deploy cũ hơn do agent dispatch bị huỷ khi run mới bật ít nhất chừng ấy ô; run của người, bản build QC, run có wipe giữ nguyên. Không có giới hạn chờ cố định: chờ tới khi run kết thúc (`timeout-minutes` của job), chỉ `blocked` khi dispatch rồi mà 10 phút không có run nào; run xếp hàng sau run khác (`queued`) thì chờ tiếp. Xét check của head staging (merge dồn + `cancel-in-progress` huỷ build của SHA cũ dù head đã chứa nó).

Check fail do hạ tầng/flaky thì DEV rerun job fail, tối đa 2 lần mỗi run, rồi mới `blocked`. Mọi thao tác đi qua `agentflow-board dispatch|rerun|cancel`: ref luôn là `staging.branch`, chỉ workflow khai báo, agent chỉ đặt được ô boolean (input khác giữ mặc định của workflow hay giá trị cố định trong config); `gh workflow run`, `gh run rerun|cancel`, REST và MCP trực tiếp vẫn bị hook chặn, DEV không dùng được `--qc`. Merge commit DEV push lên staging mang `[skip ci]` khi có `staging.workflows` (vô hại khi không workflow nào chạy lúc push); repo deploy bằng CI tự chạy khi push thì `workflows` trống, DEV không gắn `[skip ci]` và chờ check của push. Push nhánh ticket và staging không cần người duyệt khi đã có allow rule.

**Staging không do ticket — DEV tự gỡ** (`references/staging.md`, DEV chỉ đọc khi gặp; không tính vòng sửa, mỗi việc một dòng `[AF:DEV] staging-fix`): dữ liệu test thiếu/bẩn ⇒ tạo/dọn (tiền tố `af-<n>-`, hay `agentflow-board ops <repo> seed`); staging sập, runner kẹt ⇒ `ops restart` rồi `ops health` (lệnh người khai trong `staging.ops`, chạy từ root repo với env của settings, output che secret); pipeline đỏ do code/config đã có trên base ⇒ PR `fix/staging-*` riêng từ worktree `af-<n>-fix` (draft, người merge) merge lên staging; đỏ do ticket khác ⇒ commit sửa tương thích thẳng trên staging + comment lên ticket đó; flow Regression đã đỏ trước khi ticket deploy ⇒ `Đỏ sẵn` có bằng chứng trong PR, không chặn (SA chốt soát, `finalize` không tự chốt). Chỉ `blocked` khi thiếu thứ agent không có (billing, secret, tài khoản, OTP, máy tắt).

**Wipe dữ liệu staging — agent tự quyết theo task**: ô xoá dữ liệu (input boolean có tên hay mô tả kiểu wipe, drop, xoá) luôn gửi `false`, trừ khi ticket cần dữ liệu sạch. SA chốt trong thiết kế (mục **Dữ liệu staging**: giữ, hoặc wipe khi migration không hợp dữ liệu cũ, seed đổi mà flow dựa vào); DEV còn wipe khi dữ liệu bẩn không phải của ticket làm flow sai và tự dọn không hết. Khi đó `agentflow-board dispatch --on wipe_data --issue <n>` ở lần deploy đầu của lượt (vòng sửa không wipe lại) và ghi lý do vào comment `[AF:DEV]`. Lệnh từ chối (exit 5) khi ticket khác của repo đang In QC (người đang test tay) hoặc đang chạy flow trên máy này; khi đó DEV deploy không wipe, bắt buộc phải wipe thì `blocked` hỏi người. Run có wipe không bị ticket push sau huỷ (trong 1 giờ), bản build QC cũng vậy (trong 3 giờ).

**Mobile**: flow mobile chạy trên emulator với bản DEV build trên máy, trỏ server staging (`surfaces.<key>.install`), chỉ build lại khi code mobile đổi: DEV không bao giờ build/distribute mobile trên CI.

## 7. Kiểm thử tự động

- **Không unit/mock test mới**: kiểm chứng là automation chạy thật trên staging (test có sẵn của repo vẫn phải xanh; `CLAUDE.md` bắt buộc unit thì theo repo). Maestro trước cho UI mobile và web; repo đã dùng framework khác trong `e2e_dir` thì theo repo. Quy ước element id, cách viết flow, phân định fail: `references/automation.md`.
- **Đỏ trước**: flow mới phải fail trên bản chưa có thay đổi (`agentflow-e2e run --baseline`) để chứng minh nó kiểm đúng thay đổi; rồi `agentflow-board precheck` (draft, base, conflict, link issue, checklist AC, mục bắt buộc + PR template, mọi TC e2e/api của thiết kế, dòng Đỏ trước, `Kỳ vọng:` ở mỗi mục QC tay, mục xác nhận lại lỗi QC khi `qc_round` > 0, file code ngoài thiết kế phải ghi ở Lệch thiết kế, dependency/migration/CI thiết kế không nêu thì chặn — nhờ SA, **Đối chiếu hợp đồng** trả lời mọi TC/L/I kèm bằng chứng).
- **Runner nền**: lúc giao test, DEV merge staging và khởi chạy `agentflow-e2e run --after-deploy` — runner tách khỏi shell của agent, chờ pipeline, build + cài app khi thiết bị chưa có đúng bản, chạy flow của ticket ×2 + Regression. Nhiều simulator thì flow chia theo thời lượng đã đo, mỗi máy một bộ tài khoản; mỗi thiết bị một ticket một lúc (lượt sau báo `queued`). Ticket cũ: SA ❌ ⇒ orchestrator dừng runner. `agentflow-e2e wait` chờ ≤ 160 giây rồi in một dòng JSON, nên lệnh của agent không vượt ngưỡng 180 giây của harness; `/agentflow:do` có người chờ flow bằng một lệnh nền (`--max 14400`, harness báo khi xong), loop chờ bằng code.
- **Chốt bằng code** (không có review code): runner xong ⇒ orchestrator chạy `agentflow-board finalize` — mọi lượt chạy xanh trên head PR, mỗi TC của Đối chiếu hợp đồng có flow đã chạy xanh, mọi L/I có bằng chứng, không góp ý của người chưa trả lời, PR còn draft không conflict, có mục QC tay; từ `step: verify` thì thêm: không flow nào chụp ảnh màn hình. Đạt ⇒ ghi state, comment, label, PR (dòng **Staging**, tick AC), Status, không spawn agent; không ⇒ DEV verify (đã qua DEV verify ⇒ dừng ticket, `stuck`).
- **Ảnh** chỉ mở khi flow fail + một ảnh cuối mỗi AC UI (DEV verify); ticket không có màn thì không cần lượt verify nào khi flow xanh.

**Flow nào được chạy lại sau khi deploy staging**: flow của ticket (tag `af-<n>`) + mục **Regression** SA ghi trong thiết kế, tối đa `run.max_regression` (mặc định 6). SA lấy gợi ý từ `agentflow-e2e select`, mỗi flow kèm lý do: flow đổi trong diff › `e2e_map` (glob path → tag flow — cách duy nhất chắc chắn cho backend, vì flow UI không chứa path code backend) › path API trong script của flow trùng thư mục bị đổi › element id của flow nằm trong file client bị đổi. Diff chỉ chạm backend ⇒ chỉ flow web. Phần vượt trần vào "Đề xuất kiểm chứng thêm"; agent không bao giờ chạy cả suite — chạm code client dùng chung thì SA thêm flow hành trình chính, vẫn trong trần.

## 8. Issue cha và nhóm

Issue cha ở Ready trở đi là **một ticket**: mọi sub chung một nhánh, một PR (`Closes` cha + từng sub), một lượt test, một lần chốt, một QC; nhánh, worktree, flow `af-<cha>`, state, label, comment đều ở cha. SA chốt tập sub trong state `group` (sub đã có PR riêng hay đã do agent làm riêng thì không gộp). `agentflow-board group` cho biết sub nào gộp được, `agentflow-board group-sync` kéo Status của sub theo cha mỗi lượt `agentflow-board next`; orchestrator bỏ qua sub đang trong nhóm. Trong nhóm DEV code hết các sub rồi mới gom một lượt automation (flow mọi TC + Đỏ trước + precheck). Cha ở Backlog chỉ gom việc, sub đi riêng.

## 9. `/agentflow:audit-improve` bên trong

Một lệnh, hai dạng (trống: mọi tính năng còn việc; `--feature <tên>`: trọn một tính năng), một nơi giữ trạng thái: **issue chiến dịch** trên GitHub. Issue gồm:
- bảng **Tính năng**;
- **Bản đồ phủ** vùng × role;
- **Sổ phát hiện**;
- JSON ẩn `agentflow:improve`.

Mọi quyết định là code có test trong `bin/agentflow-improve` (gom tính năng, trạng thái, hàng đợi, vùng cần test, luật Ready, tạo ticket, ghi chiến dịch) và `bin/agentflow-audit` (gộp phát hiện, kiểm bản ticket). Skill chỉ điều phối các agent `agentflow:audit` và lặp qua hàng đợi; ngữ cảnh của nó chỉ giữ một dòng JSON mỗi bước.

Một lần chạy:

1. **Bản đồ toàn sản phẩm**: worktree `.claude/worktrees/af-audit` từ `origin/<base>` vừa fetch (không đụng checkout của người). `agentflow-audit map` kiểm kê:
   - mọi màn/route: web (Next, Expo, SvelteKit, Nuxt, React Router, Vue/Angular router), mobile (React Navigation, GoRouter/AutoRoute, Compose);
   - mọi endpoint API (Express-like, Nest, FastAPI/Flask, Django, Go, Spring, Supabase functions), kèm gợi ý thiếu kiểm quyền;
   - các **role** code nhắc tới;
   - **tài khoản test của từng role**: chỉ đọc tên key `E2E_<ROLE>_EMAIL`… trong secret folder `staging.notes` và trong flow, không đọc giá trị.

   `agentflow-improve next` gom vùng (màn, nhóm API) thành **tính năng** theo đoạn route đầu và nhóm API. `improve.features` gom thêm; tính năng > `improve.max_areas` vùng thì chia theo đoạn thứ hai. Trạng thái tính năng: `chờ` → `đang sửa` (còn ticket mở) → `xác minh` (mọi ticket đã đóng) → `đạt`, và `đổi code` khi file của nó đổi từ lần audit trước. `next` cũng đọc thử board (không được thì dừng trước khi audit) và tạo issue chiến dịch khi chưa có.
2. **Hàng đợi** (`next` trả `queue`): `xác minh` (qa test lại lỗi đã sửa) → tính năng chưa audit, nhiều thay đổi nhất trong 90 ngày trước → tính năng `đổi code`. Tính năng `đang sửa` chờ ticket của nó xong; `đạt` không có việc. `--feature` chỉ có tính năng đó. Ở `clarify.task: ask` người xác nhận hàng đợi một lần. Mỗi lần gọi, `next` đưa ra tính năng kế chưa đưa trong lần chạy này (`run.json` của thư mục lần chạy) và ghi thư mục của nó: `plan.json` xếp vùng cần test (vùng có lỗi mà ticket đã đóng `verify #n` → vùng có code đổi từ lần test trước → vùng chưa test → vùng test lâu nhất, kèm ô của từng role lần trước), `known.md` (fp đã có ticket hay đã ghi nhận), `action.json`.
3. **Ready theo luật của người**: ticket Backlog khớp `improve.auto_ready` sang Ready trong giới hạn `improve.wip`, comment `[AF:SPEC] auto-ready`. Chỉ áp cho ticket của chính chiến dịch (footer `Nguồn: agentflow-improve`); issue cha đi khi mọi sub mở đều khớp, sub đi theo cha. Còn lại chờ người kéo.
4. **Không chạy SA/DEV**: ticket vào Ready do loop `agentflow-autorun` nhận (§10). Loop chưa cài (`autorun` false) ⇒ báo cáo nhắc lệnh cài.
5. **Kiểm thử** (agent `qa`): chạy từng vùng × từng role trên staging (web, và mobile khi có thiết bị).
   - Role được phép: đi trọn hành trình chính, chụp từng state.
   - Role không được phép: mở thẳng URL/deep link và gọi API. Phải bị chặn ở cả UI lẫn server (`⛔`); lọt qua là bug `cao`.
   - Có đủ tài khoản: thử thêm dữ liệu lộ chéo giữa hai tài khoản.
   - Chạy lại flow tái hiện của lỗi đã đóng.

   Kết quả gồm bảng phủ và **bộ bằng chứng** (`evidence/index.md` + ảnh: vùng, role, state, lỗi console/mạng, thời gian chờ, số bước của từng hành trình).
6. **Hội chẩn**: `ux`, `product`, `arch` chạy song song, đọc cùng bộ bằng chứng và cùng các lỗi qa vừa tìm (`arch` dùng thêm radar `agentflow-audit scan`). Chuyên gia nào thấy mục của qa chạm chuyên môn mình thì **thêm góc nhìn vào chính mục đó** (`- extends: qa:F<k>`): hướng thiết kế, tác động với người dùng và kinh doanh, nguyên nhân gốc. Mục vì vậy gom đủ ba góc nhìn, và có thể được nâng mức độ khi bằng chứng cho thấy nặng hơn. `agentflow-audit findings` kiểm đúng dạng, nhập các góc nhìn, gộp trùng, xếp theo mức độ → tái phát → số chuyên gia cùng thấy → công sức → RICE.
7. **Biên tập** (agent `ticket`, khi có mục cao/vừa): gom phát hiện theo mục tiêu người dùng (cùng hành trình, cùng màn, cùng nguyên nhân gốc) thành issue cha + 2–5 sub-issue, mục lẻ thành ticket riêng; viết mục tiêu của cha từ bằng chứng; sub một mục dùng body của mục, sub gộp nhiều mục viết một bộ AC chung. `agentflow-audit tickets` kiểm bằng code: mỗi mục cao/vừa nằm đúng một ticket hoặc ở `Không lên ticket` kèm lý do (trùng `#n`…), sub 1–10 AC qua `ac-lint`, cha không có AC, tổng effort một nhóm ≤ 6 điểm (S=1, M=2, L=4) để vừa một PR.
8. **Tạo ticket và ghi** (`agentflow-improve file`): mỗi ticket cấp trên là sub-issue của issue chiến dịch, sub là sub-issue của cha; tất cả vào board ở **Backlog** với Priority theo mức độ, Size theo effort (không bao giờ option cuối), type (issue type hay label) và label nền tảng; cha nhận danh sách việc con. `tickets.md` thiếu hay sai ⇒ mỗi mục cao/vừa một ticket riêng (`fallback`). Rồi ghi vào issue chiến dịch: bảng phủ của qa (`✗ qa:F2` → `✗ #45`), mức sẵn sàng, Sổ phát hiện, trạng thái tính năng. Ghi lỗi giữa chừng ⇒ dừng, báo issue đã tạo. Xong thì quay lại bước 2 với tính năng kế.

Lượt `verify` chỉ có qa; qa không xong thì `file` không ghi gì, lần sau xác minh lại. Body issue vượt trần của GitHub thì vùng test lâu nhất rời Bản đồ phủ và quay lại thành `new`.

**Mức sẵn sàng production**: `agentflow-audit ready` đếm trước những gì còn làm sản phẩm giống prototype:
- nội dung giả: lorem, dữ liệu giả, ảnh placeholder, tiêu đề/file của template;
- hành vi dở: nút không làm gì, lỗi hiện mã kỹ thuật, màn thiếu state loading/rỗng/lỗi;
- hệ thiết kế: màu/font/spacing viết cứng ngoài token, bộ icon trộn, emoji làm icon, font thương hiệu;
- asset: ảnh nặng hay thiếu @2x/@3x/density, ảnh không dùng hay không có, app icon/splash/favicon/manifest thiếu;
- chữ ngoài l10n; tracking và crash reporting.

ux xác nhận trên ảnh và chấm mỗi vùng vừa test:
- **Prototype**: dấu vết prototype người dùng thấy, luồng chính chưa nối, thiếu state lỗi/rỗng;
- **Beta**: dùng được, còn mục cao/vừa;
- **Production**.

Mức phải khớp với các mục được dẫn ra (`- ready: prototype|beta`); `findings` kiểm bằng code. product (luồng thiếu bước production) và arch (mock, cờ tạm, thiếu crash reporting) cũng gắn `ready` được. Mức của tính năng là mức thấp nhất trong các vùng của nó.

**Chỉ đọc**: Audit chỉ đọc repo và GitHub (hook chặn ghi, push, đổi git, workflow); ghi nháp chỉ trong `af-audit` hoặc `/tmp`. Trên staging nó không thanh toán/gửi thật; dữ liệu tự tạo có tiền tố `af-audit-` và được dọn. Lượt chạy flow dùng `--issue 0` nên không lẫn với ticket, nhưng vẫn phải chờ khi DEV đang giữ thiết bị.

## 10. Loop: `agentflow-autorun`

Một cơ chế chạy hàng đợi, không session sống lâu, không session nào giữ hơn một ticket. Mỗi nhịp launchd (hoặc `watch`) chạy `agentflow-autorun tick`:

1. **`wake`** — code đọc board (cùng `agentflow-board` cho state, nhóm, góp ý PR, issue chờ) và xếp việc theo hạng của bảng hành động (`route`, chung với `next`): góp ý PR → QC người fail → chốt / SA gỡ / sync / verify → DEV làm tiếp, QC trả về Ready → Ready đã thiết kế → Ready chưa thiết kế; cùng hạng theo option Priority (option đầu cao nhất, không có ⇒ cuối), rồi số issue.
2. **Việc chỉ cần ghi** chạy bằng code, không mở session: PR merge → `sys done`, PR đóng → `sys stuck`, QC tay pass → `sys qc-manual-pass`, issue chờ đã đóng → `unblock`, flow xong → `finalize` (+ bản QC khi sang In QC), ticket nhóm thì `group-sync` sau đó. Lệnh không qua (finalize exit 4 = còn màn để soát, lỗi GitHub) ⇒ ticket sang session.
3. **Preflight**, rồi **một session `claude -p "/agentflow:do #n --tick"` cho ticket đầu hàng**, context trống. Session đi chain của ticket đó và dừng ở cổng của người hay khi DEV giao flow (`deploying`): ngồi chờ flow 30–80 phút trong session là poll đọc lại cả context.
4. Session xong ⇒ đọc lại board, ticket kế. Session không đổi dấu vân tay của ticket nó (Status + label + state block) ⇒ ticket đó chờ `--retry` phút hoặc tới khi nó đổi; loop đi tiếp ticket khác. Tối đa `--max-sessions` session mỗi nhịp.
5. Hết việc cho session mà còn flow chạy ⇒ chờ runner bằng file của `agentflow-e2e` (không token, tối đa `--wait-flows`); flow xong thì ticket đó quay lại bước 2–3 trước mọi ticket mới.

Một nhịp mỗi repo (`flock`); launchd không chạy chồng, nên chỉ một session chạy một lúc. Cuối nhịp, worktree của ticket đã đóng hay Done (`wake` → `clean`) được dọn bằng code; worktree còn sửa dở hay commit chưa push được giữ và ghi log một lần. `/loop` không mở được flow AgentFlow (guard): nó giữ mọi nhịp trong một session.

**Claim** (`scripts/claims.py`): mỗi ticket một session Claude. Guard ghi claim khi orchestrator spawn `agentflow:sa|dev` (`ISSUE: #n` trong prompt) và chặn spawn hay `agentflow-board transition|sys|next|finalize|group-sync --issue n` của session khác (`[AF:claim]`, dispatch §3: dừng, ticket đang ở session khác); `result-check` nhả claim khi agent dừng với `RESULT`. Claim chết theo process Claude giữ nó, hoặc sau 6 giờ. File trong `~/.claude/agentflow/claims/<repo>/`, không ghi gì lên GitHub.

## 11. Thành phần

| Thành phần | Vai trò |
|---|---|
| `agents/sa.md` · `dev.md` | Hai subagent Opus của luồng ticket (xem [§2](#2-vai)): phần chung của mọi `MODE` (system prompt) |
| `references/sa-design.md` · `sa-assist.md` · `sa-check.md` · `dev-code.md` · `dev-verify.md` | Quy trình theo `MODE`: spawn đọc đúng một file của `MODE` mình (DEV `verify` đọc thêm `dev-code.md` khi phải sửa code), không trả token cho phần của mode khác |
| `agents/audit.md` | Subagent Opus của `/agentflow:audit-improve`, effort high, không đọc `protocol.md` (ba luật nó cần nằm trong file): một lăng kính mỗi spawn (`LENS=qa\|ux\|product\|arch\|ticket`), mỗi phát hiện có bằng chứng, `fp` ổn định giữa các lần chạy, `role` bị ảnh hưởng, body ticket viết sẵn; hội đồng thêm góc nhìn vào mục của qa (`extends`); `ticket` gom thành cha + sub (`references/audit-ticket.md`); kết thúc `RESULT: audit · …` |
| `skills/*` | 7 lệnh (`disable-model-invocation` — không tốn context khi không gọi) |
| `references/protocol.md` | Contract chung: stage, label, board call, state block, comment `[AF:…]`, thứ tự ghi, git, token hygiene, journal |
| `references/dispatch.md` · `do-live.md` | Orchestrator một ticket: hỏi `agentflow-board next`, spawn đúng lời gọi, đọc `RESULT` · cổng của `/agentflow:do` khi có người (ticket của người, Backlog, nhóm, bị chặn, nhận lại) |
| `references/engineering.md` | Chuẩn kỹ thuật chung của SA và DEV: kiến trúc theo tầng của repo, SOLID, pattern khi cần, KISS/YAGNI/DRY, bảo mật, hiệu năng, test, tự review |
| `references/automation.md` | Test case từ yêu cầu + rủi ro, quy ước element id theo nền tảng, cách viết flow (Maestro trước, mobile và web, thao tác như người dùng), chọn flow liên quan, chạy trên staging, phân định fail, ảnh chỉ khi cần, mục Kiểm chứng lại — DEV đọc khi có test case e2e/api |
| `references/clarify.md` | Làm rõ yêu cầu auto · ask cho session chính: `/agentflow:task` (luôn đọc), orchestrator chế độ ask, cách bật autopilot |
| `references/sa-ask.md` · `autopilot.md` | SA design chế độ ask (options, xác nhận kế hoạch) · SA/DEV quyết thay người khi ticket `autopilot: on` |
| `references/design.md` | Figma / design trong repo — chỉ load khi ticket chạm UI |
| `references/ux.md` | Nguyên lý UX `U1`–`U9` chắt từ các app top App Store + việc của từng vai: PO đề xuất AC cho luồng có màn, SA viết mục UX trong thiết kế, DEV dựng và tự soát, lăng kính ux của Audit chấm theo cùng mã — chỉ load khi ticket có màn |
| `references/staging.md` | DEV tự gỡ staging chặn ticket mà không do ticket (dữ liệu, sập/kẹt, pipeline đỏ do base hay ticket khác) — chỉ load khi gặp |
| `references/audit-qa.md` · `audit-ux.md` · `audit-product.md` · `audit-arch.md` | Chuẩn chuyên gia của từng lăng kính, agent Audit chỉ đọc file của lăng kính mình (qa đọc thêm `automation.md`, arch đọc thêm `engineering.md`) |
| `bin/agentflow-board` | Setup + chẩn đoán qua GraphQL (Status option, field, view, label, issue type, doctor, metrics) + đọc check pipeline staging + gom góp ý của người trên PR (`feedback`) + milestone mở cho `/agentflow:task` (`milestones`) + workflow trên staging (`dispatch`, `rerun`, `cancel`) + issue cha làm chung (`group`, `group-sync`) + cổng trước review của DEV (`precheck`) + lint AC (`ac-lint`) + lint hợp đồng của SA (`design-lint`, `next` chạy lại trước khi giao DEV) + một lần đọc ticket của agent (`context`) và một lần ghi theo thứ tự protocol §6 (`transition`) thay các call MCP + SYS transition của orchestrator (`sys`) + bước kế của ticket (`next`: bảng hành động `route`, effort, prompt spawn, no-progress guard) + chốt bằng code khi flow xanh trên head và Đối chiếu hợp đồng đủ (`finalize`) + autopilot: viết lại body cùng lần ghi (`transition --body-file`), trả ticket chờ issue đã đóng về hàng đợi (`unblock`) + lệnh staging người khai (`ops`) |
| `bin/agentflow-base` | Worktree ticket tính từ remote base: `worktree <n> --branch B` (tạo/cập nhật worktree ticket detached từ `origin/B` hoặc `origin/<base>` vừa fetch; `--fix`: worktree `af-<n>-fix` cho PR sửa staging, việc chưa bắt đầu thì dời lên base mới, giữ phần dở, fast-forward/merge khi có người push vào nhánh, từ chối bỏ việc chưa push của nhánh khác, init submodule; `--sync-base` merge `origin/<base>` khi base đã đi tiếp, conflict để DEV giải) · `drift --branch B --since <sha>` (chỉ đọc ref origin: base đi bao nhiêu commit, file hai bên cùng đổi, file sẽ conflict, file base đổi từ lúc SA thiết kế) · `clean` (dọn worktree, không bao giờ xoá commit chưa push) · `audit` (worktree `af-audit` cho `/agentflow:audit-improve`, đặt lại về `origin/<base>` mỗi lần, giữ deps đã cài) · `outline <ref> <path>…` (dàn ý khai báo + số dòng của file ở ref, `.` = trên đĩa, để đọc đúng đoạn) |
| `bin/agentflow-e2e` | `select`: flow có sẵn cần chạy lại cho một thay đổi + lý do (SA lúc thiết kế, DEV khi diff lệch thiết kế) · `run`: chạy flow Maestro tách khỏi shell của agent (lặp, nhiều thiết bị, `--env-file` không lộ giá trị; `--install` build + cài app khi thiết bị chưa có đúng bản; `--baseline` chạy flow mới trên bản chưa có thay đổi — staging hiện tại hoặc bản đang cài — để chứng minh flow đỏ trước khi xanh, tự bỏ qua khi bản đó đã có commit của ticket; `--after-deploy` chờ pipeline rồi mới chạy; mỗi thiết bị một ticket một lúc, lượt sau báo `queued`) · `wait`: chờ ≤ 160 giây rồi in một dòng JSON (flow fail + bước + log), `--log` cho build chạy tách · `stop`, `devices` |
| `bin/agentflow-audit` | Bằng chứng rẻ, lặp lại được cho Audit: `scan` (radar kiến trúc: kích thước, file lớn, hotspot commit × dòng, cặp file đổi cùng nhau khác thư mục, vòng phụ thuộc + cạnh nên cắt, import ngược tầng, khối trùng, TODO, smell) · `flows` (kiểm kê + soát độ vững flow Maestro và spec Playwright/Cypress/Flutter, id flow dùng mà code không còn) · `map` (kiểm kê màn/route, endpoint + gợi ý thiếu kiểm quyền, role, tài khoản test theo tên key, vùng của bản đồ phủ) · `ready` (mức sẵn sàng production theo vùng) · `findings` (kiểm dạng + nhập góc nhìn `extends` của hội đồng + gộp + xếp file phát hiện + kiểm mức ux chấm khớp mục dẫn ra, `--body` in body ticket, `--out` ghi chỉ mục cho biên tập) · `tickets` (kiểm bản ticket cha + sub của biên tập: chỗ của mỗi mục cao/vừa, số sub, cỡ nhóm, `ac-lint`; `--body` in body ticket). Không đọc path `forbidden`, tài khoản test chỉ đọc tên key |
| `bin/agentflow-improve` | Trạng thái và quyết định của `/agentflow:audit-improve` trên issue chiến dịch: gom tính năng, hàng đợi (hay tính năng người chọn), vùng × role cần test + KNOWN cho auditor, tạo ticket cha + sub trên board, Bản đồ phủ, Sổ phát hiện, luật `auto_ready`, loop đã cài chưa |
| `bin/agentflow-autorun` | Loop duy nhất (§10): `wake` (việc trên board theo thứ tự, đọc bằng code) · `tick` (việc chỉ ghi bằng code, rồi mỗi ticket một session `claude -p` mới, chờ flow bằng code, ticket không tiến triển thì chờ thử lại, cuối nhịp dọn worktree) · `watch` · `schedule` (launchd, shim theo bản plugin đang cài) · `claims` |
| `bin/agentflow-style` | Soát dòng code mới: hàm thân biểu thức (`=>`), điều kiện `&&`/`||`, ternary bị formatter bẻ dòng. DEV phải sạch trước khi push (không có review code nào bắt lại). Viết vừa một dòng thì vẫn được; `CLAUDE.md` của repo nói khác thì theo `CLAUDE.md` |
| `bin/agentflow-metrics` | Token-eq (input + 0.1×cache read + 1.25×cache write + 5×output), lượt, đỉnh context, phút agent mỗi ticket và mỗi bước (role/MODE), số lần SA gỡ và DEV sửa lại, ticket không cần cả hai, context TB/đỉnh; `--context`: context mỗi bước chứa gì (đọc code, dò code, ticket/PR, diff, tài liệu plugin…) và bao nhiêu file đọc nằm trong Bản đồ code — đọc transcript Claude Code trên máy, không gửi đi đâu; dùng để đo trước/sau khi đổi plugin |
| `bin/agentflow-journal` · `agentflow-notify` · `agentflow-settings` | Journal tự học (`~/.claude/agentflow/journal.jsonl`) · ping Telegram · sửa settings local và chạy lệnh với `env` của nó, không lộ secret. Script của plugin đọc thẳng `env` của `.claude/settings.local.json` nên giá trị mới có hiệu lực ngay |
| `hooks/hooks.json` + `scripts/guard.py` · `shellparse.py` | Hook PreToolUse chặn lệnh nguy hiểm, theo role (xem [§12](#12-lớp-an-toàn)) |
| `scripts/result-check.py` | Hook `SubagentStop`: subagent phải kết thúc bằng khối `RESULT` (Audit: stage `audit`), ở tin nhắn cuối hoặc báo cáo `SubagentHandback`; dừng được thì nhả claim của ticket |
| `scripts/claims.py` | Claim ticket theo session (guard ghi + chặn, result-check nhả) để nhịp nền, `/agentflow:do` và audit-improve không cùng làm một ticket |
| `scripts/context-guard.py` · `outline.py` | Hook `PostToolUse` cho subagent agentflow: một lệnh in nguyên file > 12k ký tự nhận dàn ý (khai báo, Markdown: heading; kèm số dòng) + 40 dòng đầu, trừ file của plugin (chỉ dẫn, luôn tới nguyên vẹn) |
| `scripts/mcp-headers.py` | `headersHelper` cấp token của `gh` cho GitHub MCP lúc connect |
| `scripts/afconfig.py` | Đọc `agentflow.yaml` (parser YAML stdlib), path `forbidden`, phân loại path phải build |
| `templates/` | Issue form, PR template, README board |
| `tests/` · `evals/` | Test không tốn token (guard, script, contract giữa prompt và code) · eval agent thật với MCP giả (xem `CONTRIBUTING.md`) |

**File sinh ra trên máy** — mỗi loại một chỗ, một mục đích, có người dọn:

| File | Để làm gì | Dọn |
|---|---|---|
| `<repo>/.claude/worktrees/af-<n>`, `af-<n>-fix` | Code của ticket · PR sửa staging (ghi vào `.git/info/exclude`) | `agentflow-base clean` khi ticket đóng/Done (`/do`, autorun); giữ nếu còn sửa dở/commit chưa push |
| `af-<n>-staging`, `af-<n>-qc` | Deploy staging · bản QC tạm | Tạo và xoá trong một lệnh; sót ⇒ autorun `clean --staging` cuối nhịp khi không session nào giữ ticket |
| `af-audit` | Bản sao `origin/<base>` cho Audit | Đặt lại mỗi lượt, giữ deps |
| `/tmp/af-<n>*.log`, `/tmp/af-<n>-e2e/`, `/tmp/af-audit-*` | Log lệnh dài, kết quả flow; Audit: bản đồ của lần chạy, mỗi tính năng một thư mục (phát hiện, bằng chứng, bản ticket) | `--reset` của lượt chạy kế; hệ điều hành dọn `/tmp` |
| `~/.claude/agentflow/journal.jsonl` | Friction cho `/agentflow:learn` | Xoá tay được |
| `~/.claude/agentflow/claims/<repo>/` | Ticket nào đang có session giữ | `result-check` nhả; chết theo process, hoặc sau 6 giờ |
| `~/.claude/agentflow/autorun-<repo>.*` | Nhật ký (kèm báo cáo của từng session), ticket chờ thử lại, khoá, shim của lịch launchd | Log autorun giữ ≤ 1 MiB; ticket chờ thử lại tự hết hạn |
| `~/.claude/agentflow/ops/` | Log lệnh `staging.ops` | Tự xoá sau 14 ngày |

Thêm loại file mới ⇒ thêm một dòng ở bảng này: để làm gì, ai dọn.

## 12. Lớp an toàn

**Quyền**: plugin không tự cấp quyền (`settings.json` của plugin và `permissionMode` trong frontmatter agent bị Claude Code bỏ qua); loop chạy không hỏi nhờ allow rule người thêm (`agentflow-settings allow`). Mỗi role có allowlist `tools:` riêng.

**Hook guard** (`scripts/guard.py`, PreToolUse) luôn chạy, kể cả bypass; thiếu Python hoặc quá giờ thì chặn; guard lỗi nội bộ thì chặn nếu lệnh có từ khoá rủi ro. Guard đọc cấu trúc lệnh (`scripts/shellparse.py`), kể cả qua lệnh bọc (`bash -c`, `env`, `timeout`, `$(…)`, `xargs`, `eval`, code Python/Node). Luật chung, áp cho mọi session có plugin:

- Chặn merge/approve PR, dispatch/rerun/cancel workflow ngoài `agentflow-board` (chỉ staging, workflow khai báo; SA không được), force-push, xoá nhánh remote, xoá repo/package, push nhánh protected/base, đọc/sửa/in path `forbidden` (kể cả `.claude/settings.local.json`), token trong tham số.
- Spawn `agentflow:sa/dev/audit` và script đẩy flow chỉ chạy trong một lệnh `/agentflow:*` người đã gõ (sau `/goal` hay lệnh khác thì chặn).

Luật theo role (`agent_type` của hook):

- **SA, DEV** không ghi gì lên GitHub, board (`transition`, comment, review, PR) trước khi đã đọc quy trình của `MODE` mình (`sa-design.md`, `sa-assist.md`, `dev-code.md`, `dev-verify.md`); DEV commit cần đã đọc `dev-code.md` + `engineering.md` (trừ merge trong worktree staging). Guard đọc transcript của chính spawn; không đọc được thì cho qua.

- **SA** chỉ đọc: không sửa file, không push, không đổi git, không chạy `ops`.
- **Audit** chỉ đọc như SA, thêm: không ghi gì lên GitHub (MCP chỉ `get_*`/`list_*`/`search_*`/`*_read`, `gh` chỉ list/view, board chỉ đọc), ghi nháp chỉ trong `af-audit` hoặc ngoài repo.
- **DEV** chỉ ghi trong worktree `af-<n>`, `af-<n>-fix` (PR sửa staging) và worktree staging `af-<n>-staging`, không tạo/gắn nhánh local (`switch`, `checkout -b`, `worktree add -b`), push staging chỉ từ worktree staging và worktree đó chỉ push vào staging, không đưa staging vào nhánh ticket (merge, reset, restore, push `origin/staging:<nhánh>`), không `update-ref`/`read-tree`/`git branch` ghi, không `pull` ngoài worktree, không undraft, không `--qc`.

**Giới hạn**: guard là best-effort, không phải ranh giới bảo mật tuyệt đối — nó không thấy thứ chỉ lộ ra lúc chạy (`make deploy`, script sinh động, tên file ghép động). Branch protection phía GitHub vẫn là lớp chắc nhất. Danh sách đầy đủ: `DESIGN-NOTES.md` §Giới hạn đã biết. Token có full scope nên lộ token là lộ toàn quyền: xem [`PRIVACY.md`](PRIVACY.md).

## 13. Tự học và đo lường

1. Agent gặp friction (review/QC fail mà lẽ ra tự bắt được, call phải thử lại, người sửa convention, phải tự dò lệnh check…) → `agentflow-journal add …` một dòng vào journal cấp user (gom từ mọi project).
2. `/agentflow:status --metrics` cho thấy chỗ đau (first-pass yield, aging); `agentflow-metrics` đo token, thời gian, chất lượng từ transcript trên máy.
3. `/agentflow:learn` → ≤ 5 bài học, mỗi bài một diff nhỏ vào đúng file (có trần ký tự để prompt không phình, `tests/test_contract.py`), gate theo `DESIGN-NOTES.md` §Non-goals, người duyệt → bump → `claude plugin validate` + unit test.
