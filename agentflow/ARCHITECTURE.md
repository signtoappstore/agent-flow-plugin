# AgentFlow — Kiến trúc

File này tả **hệ thống chạy thế nào**: thành phần, vai, vòng đời ticket, cách phối hợp qua GitHub, git, staging, test, lớp an toàn. Cách dùng: [`README.md`](README.md). Vì sao chọn như vậy (số đo, đánh đổi): [`DESIGN-NOTES.md`](DESIGN-NOTES.md). Contract chính xác mà agent làm theo nằm ở `references/protocol.md` và `references/dispatch.md` — lệch nhau thì hai file đó đúng.

## 1. Tổng quan

```
 Bạn ──/agentflow:task──────────► PO (ngay trong session của bạn)
     ──/agentflow:do | run──────► orchestrator (session chính: đọc hàng đợi, spawn, chuyển cột)
     ──/agentflow:checklist─────►   │  mỗi ticket / lăng kính một subagent, session chính chỉ giữ khối RESULT
     ──/agentflow:audit-improve─►   ▼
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
- **Tối ưu token** — lệnh chỉ load khi gọi, mỗi ticket một subagent (session chính chỉ giữ 3 dòng kết quả), thiết kế của SA để DEV khỏi dò code lại và để SA review nhanh theo chính thiết kế đó, không có QC agent (DEV vốn đã build app và biết UI nên tự viết + chạy flow trong cùng một lượt), chỉ chạy flow của ticket + danh sách Regression SA chốt (có trần `run.max_regression`; diff chỉ chạm backend thì chỉ trên web), flow mới chạy 1 lần khi sửa và thêm 2 lần ở head cuối, DEV chạy flow trong lượt verify với context mới, lệnh dài chạy tách và chờ từng bước < 180 giây (harness đẩy nền lệnh dài hơn, mỗi lần poll đọc lại cả context), xem ảnh khi fail, review lặp lại chỉ soát diff mới, chờ pipeline theo nhịp giữ prompt cache, lệnh check lưu sẵn trong config, output dài vào log.
- **Không đụng checkout của bạn** — code luôn từ `origin/<base>` trong worktree riêng (xem [§5](#5-mô-hình-git)).
- **Phần máy làm được nằm trong code có test** — lọc, thứ tự ghi, cổng chất lượng, chọn flow, luật Ready… là script trong `bin/`; prompt chỉ gọi lệnh.
- **Tự học có kiểm soát** — agent ghi friction, người duyệt diff trước khi plugin đổi (xem [§13](#13-tự-học-và-đo-lường)).

## 2. Vai

| Vai | Chạy ở đâu | Việc |
|---|---|---|
| **PO** | `/agentflow:task`, ngay trong session của bạn (không subagent) | Expert PO cố vấn bạn viết ticket: vấn đề, bối cảnh, giá trị, người dùng, kết quả đo được, phạm vi, tiêu chí nghiệm thu kiểm được. Không code, không giải pháp kỹ thuật trong ticket |
| **SA** (Opus) | subagent, ở Ready rồi In Review | Phân tích yêu cầu, chặn ticket chưa đủ, chọn giải pháp tốt nhất và hợp tech stack của repo, **đánh giá rủi ro, lập test case cần kiểm chứng**, ghi **bản đồ code** (`path:line` cần theo/dùng lại/bị ảnh hưởng) và chia lượt cho ticket lớn; sau đó **review code trước khi lên staging**, rồi chốt phần đổi + kết quả flow sau khi flow pass |
| **DEV** (Opus) | subagent, ở In Progress | Expert software engineer kiêm automation tester: code theo thiết kế của SA (kiến trúc, SOLID, pattern, clean code), gắn element id, viết flow automation (Maestro trước, **không viết unit/mock test**) phải **đỏ trên bản chưa có thay đổi**, qua `agentflow-board precheck` rồi giao SA review code; sau SA ✅ code, lượt **verify** (context mới) merge lên staging, chờ deploy server/web (không chờ release mobile), chạy flow của ticket + danh sách Regression SA chốt, tự sửa tối đa 3 vòng; vẫn fail thì ghi lỗi block lên ticket |
| **Audit** (Opus) | subagent của `/agentflow:checklist` và `/agentflow:audit-improve`, một lăng kính mỗi agent: qa trước, hội đồng sau | Kiểm thử toàn sản phẩm theo từng role rồi đề xuất việc có bằng chứng: **qa** (tester: ma trận vùng × role trên staging web/mobile, phân quyền, xác minh lỗi đã sửa, bộ bằng chứng ảnh/log, độ phủ automation) · hội đồng cùng đọc bằng chứng đó: **ux** (UI/UX designer: lỗi giao diện, trải nghiệm, chỗ còn prototype chưa đạt production, mức Prototype/Beta/Production từng vùng, ý tưởng đẹp hơn) · **product** (ma sát theo role, sáng kiến) · **arch** (engineering: nguyên nhân gốc, quyền phía server, code khó bảo trì). Chỉ đọc; bạn chọn mục nào thành ticket |

**Lượt và chế độ**:

- **SA** `MODE=design`: DoR + thiết kế (`[AF:SA] design`: giải pháp, rủi ro, test case `e2e`/`api`/`tay`, Regression, Dữ liệu staging, bản đồ code, chia lượt). `MODE=review`: `step: code` soát code + flow theo thiết kế + file rủi ro + Kiểm chứng lại trước staging; `step: final` soát phần đổi sau ✅ code + kết quả flow, ✅ thì giao QC người hoặc undraft.
- **DEV** code theo thiết kế, viết + chạy flow trên staging, ghi "Lệch thiết kế", bảng AC → code → TC → flow, Kiểm chứng lại vào PR. Thiết kế chia lượt (`part`) hay context lượt quá `run.context_budget` ⇒ DEV checkpoint (RESULT `continue`), lượt sau context mới. Ticket rủi ro: code xong thì một lượt DEV context mới soát diff như reviewer rồi mới viết flow và giao SA.

**Model và effort**: SA, DEV, Audit chạy Opus (đổi model qua `run.models`). Effort theo rủi ro (`risk` SA ghi lúc thiết kế: Size lớn, nhiều surface, nhóm, auth/quyền, migration/xoá dữ liệu, thanh toán, contract API, vòng đời phiên/nền): SA xhigh khi thiết kế và review lần đầu ticket rủi ro, còn lại high (lượt chỉ soát phần đổi chạy high); DEV xhigh khi code ticket rủi ro, medium khi verify mà mọi flow đã pass, còn lại high; Audit high. Orchestrator (`/agentflow:run`, `/agentflow:do`, `/agentflow:audit-improve`) chạy medium.

## 3. Vòng đời ticket

```
Backlog ─PO (/task)→ Ready ─SA design: giải pháp + rủi ro + test case (+agentflow)─DEV→ In Progress
   In Progress: code + element id + flow (lượt 1..k nếu thiết kế chia lượt) → flow mới đỏ trên bản chưa có thay đổi
                → precheck → draft PR + merge staging, flow chạy nền ─→ In Review (step: code) ─SA review code ❌→ In Progress
                  (runner nền, song song với SA review: chờ pipeline staging → build app → flow của ticket ×2 + Regression
                   của thiết kế, chia cho các máy đang boot; SA ❌ thì dừng)
   In Review:   SA ✅ code (step: verify) ─→ orchestrator chờ runner xong ─→ DEV verify (context mới) đọc kết quả
                fail → sửa (gắn id / sửa code) → deploy lại + chạy lại nền, tối đa run.max_test_rounds (3) vòng
                vẫn fail → [AF:DEV] blocked: lỗi block từng TC lên issue, +blocked, đứng nguyên cột
                pass (step: final) ─head không đổi từ ✅ code: tự chốt (agentflow-board finalize), đổi: SA chốt ✅─┬─ PR còn mục QC tay → In QC +qc-manual → QC người tick + kéo card → undraft ─┐
                                                                   └─ không có → undraft ──────────────────────────────────────────────────────┴→ Ready to Merge ─người merge→ Done

Chế độ ask (SA)     → [AF:SA] options: người chọn phương án → [AF:SA] design có mục "0. Sẽ thực hiện" → người xác nhận → DEV
Autopilot (ticket)  → người chọn "Tự quyết theo đề xuất" / AUTO / --auto ⇒ state autopilot: on: agent tự quyết mọi cổng quyết định của
                      ticket (phương án, kế hoạch, DoR sửa được, Ready, chờ #m đóng) và ghi căn cứ; QC tay, merge vẫn của người
SA hỏi PO           → [AF:SA] ? +needs-info, ticket ở Ready chưa ai nhận: PO sửa bằng /agentflow:task #n rồi bỏ label
Review ❌            → In Progress +changes-requested; DEV sửa rồi giao review phần mới (chưa lên staging nên không tốn deploy)
QC người fail       → gắn qc-failed + comment → Ready; DEV tái hiện bằng flow, sửa trước việc mới
Góp ý trên PR       → In Progress, PR về draft: comment trên dòng code chưa được trả lời hoặc Request changes (ở In Review,
                      In QC, Ready to Merge), gắn changes-requested (ở Ready to Merge). DEV xét từng góp ý: hợp lý thì sửa, không
                      thì trả lời lý do trong thread; người vẫn giữ ý thì làm theo. Comment thường chỉ được đọc kèm
Pipeline fail       → DEV đọc log: do ticket thì sửa (tính vòng); do hạ tầng/ticket khác hay dispatch không chạy gì → +blocked
Bị chặn ở cột nào   → +blocked / +needs-info, ticket đứng nguyên; người trả lời rồi bỏ label
Issue cha ở Ready   → một ticket: các sub-issue chung một nhánh, một PR (Closes cha + từng sub), một lượt test trên staging,
                      một review, một lượt QC; Status của sub theo cha. DEV code hết các sub rồi mới gom một lượt flow
                      automation. Cha ở Backlog chỉ gom việc, sub đi riêng; /agentflow:do #cha đề xuất gộp chung một PR
Review ❌ liên tiếp > 3 hoặc QC người fail > 2 → +blocked + [AF:SYS] escalated (round reset); người góp ý rồi bỏ blocked
```

**Orchestrator** (`references/dispatch.md`): xếp hàng việc dở trước (feedback → QC người fail → review → rework), rồi Ready theo Priority; DEV nhận việc đã thiết kế trước khi SA thiết kế việc mới. Song song theo slot (`run.parallel`): ticket dừng thì lấp slot ngay bằng ticket kế, danh sách hết mới đọc lại board. Hàng đợi lọc theo `repo:` + `is:issue` để board org dùng chung nhiều repo không nhầm số issue. Trước mỗi spawn chạy `agentflow-board preflight` (push dry-run + env thiếu). Mỗi ticket có trần spawn (no-progress guard); subagent thiếu khối `RESULT` được gửi tiếp một lần rồi mới `blocked`.

**Nhận lại ticket đã làm** (gọi lại `/agentflow:do #n`, ticket bị trả về, lượt sau của thiết kế chia lượt): mỗi lượt DEV có code merge `origin/<base>` mới nhất vào nhánh trước khi code (không rebase), conflict thì DEV giải; SA review lại bỏ qua phần base kéo vào. Trước SA review code, orchestrator đo `agentflow-base drift` (chỉ đọc ref origin): conflict thì đưa DEV sync thay vì spawn SA chỉ để ❌. Ticket Done mở lại thành lượt mới: PR mới, SA thiết kế phần còn thiếu.

### Làm rõ yêu cầu và DoR

Hai cổng (tạo task, implement), mỗi cổng `auto` hoặc `ask` theo `clarify.*` (bảng ở README); ticket mang `autopilot: on` luôn chạy như `auto` và không dừng ở cổng Ready (`clarify.md` §Autopilot). Cơ chế nằm ở `references/clarify.md`, chỉ đọc khi cần (`/agentflow:task` luôn đọc; implement chỉ ở chế độ ask). Ask qua `/agentflow:run` dùng label `needs-info` sẵn có: `[AF:SA] options` không gắn `labels.agent` nên DEV không nhận; người xác nhận kế hoạch ⇒ `[AF:SYS] confirmed` ⇒ DEV.

DoR chặn ở cả hai chế độ: `agentflow-board ac-lint` báo lỗi (thiếu AC, còn `Chưa rõ`, từ mơ hồ, nhiều hành vi một dòng), cộng AC mâu thuẫn, Size phải tách, bị chặn, thiếu input không suy ra được. Cảnh báo của lint (thiếu trạng thái, chữ hiển thị chưa chính xác, thiếu Hành vi không đổi) đi theo chế độ: auto tự chọn và ghi căn cứ, ask hỏi.

## 4. Phối hợp qua GitHub

| Kênh | Vai trò |
|---|---|
| **Status** trên board | Sự thật về stage. Tên option thật map qua `board.status` |
| **Label** | Tín hiệu: `agentflow` (agent sở hữu), `blocked`, `needs-info`, `changes-requested`, `qc-failed`, `qc-manual`, `platform:*` |
| **State block ẩn** cuối issue body | `<!-- agentflow:state … -->` — round, PR, branch, sha, deploy, `step`, `risk`, `group`… Body là của PO; comment HTML không render nhưng parse được |
| **Comment `[AF:ROLE] event`** | Nhật ký + phân biệt agent với người, vì agent dùng token của bạn (cùng login). Chỉ tin tác giả OWNER/MEMBER/COLLABORATOR |

Mỗi bước của agent **một lần đọc, một lần ghi**: `agentflow-board context` in ticket như protocol §5 đọc (Status, label, state, body, comment tin được đã lọc, PR, góp ý chưa trả lời); `agentflow-board transition` ghi theo thứ tự protocol §6 — kiểm Status còn đúng và body không bị sửa → state → comment → label → draft → Status → notify. Lệch thì tự comment `[AF:SYS] abort` và dừng (compare-then-write; Projects v2 không có compare-and-swap nên giả định vận hành là **một loop mỗi repo**). Góp ý của người trên PR gom bằng `agentflow-board feedback`. MCP của GitHub là đường dự phòng và dùng cho thao tác script không làm (trả lời thread…).

## 5. Mô hình git

- **Worktree ticket** `.claude/worktrees/af-<n>`, **detached**, tạo từ `origin/<base>` vừa fetch (ticket đã có nhánh trên remote: từ `origin/<branch>`) qua `agentflow-base worktree`. Không tạo nhánh local (hook chặn DEV tạo hay gắn vào nhánh local); push `HEAD:refs/heads/<branch>`. `git.base` trống = `master`.
- **Không đụng checkout chính của bạn**: không đổi nhánh, không stash, không sửa `.gitignore` (`.claude/worktrees/` ghi vào `.git/info/exclude`), không prune worktree của bạn, không dời nhánh local nào. Bạn đổi nhánh, sửa dở, kể cả checkout đúng nhánh của ticket lúc agent đang chạy cũng không ảnh hưởng agent. `CLAUDE.md`, code đọc trong worktree hoặc ở base trên remote.
- **Config** đọc ở checkout chính (guard cũng vậy, để DEV không sửa được luật của chính mình); nhánh bạn mở không có `agentflow.yaml` thì agent và hook dùng bản đã commit trên origin.
- **Nhánh staging** (`staging.branch`) chỉ để build test: DEV merge dồn nhánh ticket vào đó từ worktree tạm `af-<n>-staging` (hook kiểm), không reset, không force-push, không merge ngược về PR hay master. Vì vậy trên staging có thể có code chưa đạt của ticket khác. Mỗi lần deploy DEV merge `origin/<base>` vào staging trước nhánh ticket, nên staging không tụt sau base; nhánh lệch quá nhiều thì người tự reset.
- **PR**: DEV mở draft vào base ngay sau commit đầu; chỉ SA ✅ (không còn QC tay) hoặc QC người pass mới undraft. Một ticket một PR; PR từ fork không bao giờ được nhận.
- **Worktree audit** `.claude/worktrees/af-audit` (`agentflow-base audit`) đặt lại về `origin/<base>` mỗi lần, giữ deps đã cài.
- Orchestrator dọn worktree bằng `agentflow-base clean`, không bao giờ xoá commit chưa push.

## 6. Staging và pipeline

**Staging chỉ chạy qua dispatch — agent tự quyết theo task**: `staging.workflows` chỉ là danh sách file workflow agent được chạy trên staging. Agent đọc ô (input boolean + mô tả trong `workflow_dispatch.inputs`) bằng `agentflow-board workflows`, rồi tự chọn bật ô nào theo task. Workflow staging không cần trigger push (doctor báo workflow nào còn chạy khi push staging).

- **DEV**, sau mỗi lần push staging: `agentflow-board dispatch` (ô cần bật thì `--on <ô>`, ô boolean khác gửi `false`). Không bật ô nào thì lệnh tự so head staging với bản deploy thành công gần nhất của workflow: thay đổi chỉ nằm ở doc, `.claude/`, `agentflow.yaml`, thư mục flow (`e2e_dir`) hay surface có `install` (app DEV build trên máy) ⇒ không dispatch, flow chạy luôn, không chờ pipeline (`deployed`) — vòng sửa chỉ đổi flow hay code mobile không tốn một lần deploy. Run mới nhất còn chạy, đỏ, bị huỷ hay của nhánh khác ⇒ vẫn dispatch; `--force` để dispatch bất kể. DEV không bật ô build app: flow mobile chạy trên bản build trên máy. Lúc giao review, DEV ghi vào state `qc_release` ô cần bật cho bản cài QC tay — chỉ khi có mục QC tay phải làm trên app mà simulator không thay được (thiết bị thật: push, mua trong app, camera, vị trí, màn khoá/widget, chạy nền, cảm biến, hiệu năng, icon; hay người soát UI app), chỉ ô của nền tảng có mục đó; QC tay chỉ ở web/API hay không có thì `—`. SA soát lựa chọn này lúc review.
- **Orchestrator**, khi SA giao ticket sang In QC: `qc_release` có ô thì dispatch bản đó cho QC người (`--qc`) rồi comment `[AF:SYS] qc-build` mention `people.qc`. QC tay là bước tuỳ chọn nên ticket không cần thì không build.
- **Chờ**: DEV không chờ bản build QC chạy trên cùng commit; run deploy cũ hơn do agent dispatch bị huỷ khi run mới bật ít nhất chừng ấy ô; run của người, bản build QC, run có wipe giữ nguyên. Không có giới hạn chờ cố định: chờ tới khi run kết thúc (`timeout-minutes` của job), chỉ `blocked` khi dispatch rồi mà 10 phút không có run nào; run xếp hàng sau run khác (`queued`) thì chờ tiếp. Xét check của head staging (merge dồn + `cancel-in-progress` huỷ build của SHA cũ dù head đã chứa nó).

Check fail do hạ tầng/flaky thì DEV rerun job fail, tối đa 2 lần mỗi run, rồi mới `blocked`. Mọi thao tác đi qua `agentflow-board dispatch|rerun|cancel`: ref luôn là `staging.branch`, chỉ workflow khai báo, agent chỉ đặt được ô boolean (input khác giữ mặc định của workflow hay giá trị cố định trong config); `gh workflow run`, `gh run rerun|cancel`, REST và MCP trực tiếp vẫn bị hook chặn, DEV không dùng được `--qc`. Merge commit DEV push lên staging mang `[skip ci]` khi có `staging.workflows` (vô hại khi không workflow nào chạy lúc push); repo deploy bằng CI tự chạy khi push thì `workflows` trống, DEV không gắn `[skip ci]` và chờ check của push. Push nhánh ticket và staging không cần người duyệt khi đã có allow rule.

**Staging không do ticket — DEV tự gỡ** (`references/staging.md`, DEV chỉ đọc khi gặp; không tính vòng sửa, mỗi việc một dòng `[AF:DEV] staging-fix`): dữ liệu test thiếu/bẩn ⇒ tạo/dọn (tiền tố `af-<n>-`, hay `agentflow-board ops <repo> seed`); staging sập, runner kẹt ⇒ `ops restart` rồi `ops health` (lệnh người khai trong `staging.ops`, chạy từ root repo với env của settings, output che secret); pipeline đỏ do code/config đã có trên base ⇒ PR `fix/staging-*` riêng từ worktree `af-<n>-fix` (draft, người merge) merge lên staging; đỏ do ticket khác ⇒ commit sửa tương thích thẳng trên staging + comment lên ticket đó; flow Regression đã đỏ trước khi ticket deploy ⇒ `Đỏ sẵn` có bằng chứng trong PR, không chặn (SA chốt soát, `finalize` không tự chốt). Chỉ `blocked` khi thiếu thứ agent không có (billing, secret, tài khoản, OTP, máy tắt).

**Wipe dữ liệu staging — agent tự quyết theo task**: ô xoá dữ liệu (input boolean có tên hay mô tả kiểu wipe, drop, xoá) luôn gửi `false`, trừ khi ticket cần dữ liệu sạch. SA chốt trong thiết kế (mục **Dữ liệu staging**: giữ, hoặc wipe khi migration không hợp dữ liệu cũ, seed đổi mà flow dựa vào); DEV còn wipe khi dữ liệu bẩn không phải của ticket làm flow sai và tự dọn không hết. Khi đó `agentflow-board dispatch --on wipe_data --issue <n>` ở lần deploy đầu của lượt (vòng sửa không wipe lại) và ghi lý do vào comment `[AF:DEV]`. Lệnh từ chối (exit 5) khi ticket khác của repo đang In QC (người đang test tay) hoặc đang chạy flow trên máy này; khi đó DEV deploy không wipe, bắt buộc phải wipe thì `blocked` hỏi người. Run có wipe không bị ticket push sau huỷ (trong 1 giờ), bản build QC cũng vậy (trong 3 giờ).

**Mobile**: flow mobile chạy trên emulator với bản DEV build trên máy, trỏ server staging (`surfaces.<key>.install`), chỉ build lại khi code mobile đổi: DEV không bao giờ build/distribute mobile trên CI.

## 7. Kiểm thử tự động

- **Không unit/mock test mới**: kiểm chứng là automation chạy thật trên staging (test có sẵn của repo vẫn phải xanh; `CLAUDE.md` bắt buộc unit thì theo repo). Maestro trước cho UI mobile và web; repo đã dùng framework khác trong `e2e_dir` thì theo repo. Quy ước element id, cách viết flow, phân định fail: `references/automation.md`.
- **Đỏ trước**: flow mới phải fail trên bản chưa có thay đổi (`agentflow-e2e run --baseline`) để chứng minh nó kiểm đúng thay đổi; rồi `agentflow-board precheck` (draft, base, conflict, link issue, checklist AC, mục bắt buộc + PR template, mọi TC e2e/api của thiết kế, dòng Đỏ trước, `Kỳ vọng:` ở mỗi mục QC tay, file code ngoài thiết kế phải ghi ở Lệch thiết kế).
- **Runner nền song song với SA review**: lúc giao review code, DEV merge staging và khởi chạy `agentflow-e2e run --after-deploy` — runner tách khỏi shell của agent, chờ pipeline, build + cài app khi thiết bị chưa có đúng bản, chạy flow của ticket ×2 + Regression. Nhiều simulator thì flow chia theo thời lượng đã đo, mỗi máy một bộ tài khoản; mỗi thiết bị một ticket một lúc (lượt sau báo `queued`). SA ❌ ⇒ orchestrator dừng runner. `agentflow-e2e wait` chờ ≤ 160 giây rồi in một dòng JSON, nên không lệnh nào vượt ngưỡng 180 giây của harness.
- **Head không đổi từ ✅ code + flow xanh** ⇒ orchestrator tự chốt bằng `agentflow-board finalize` (head, verdict, run xanh trên đúng head, góp ý của người, mục QC tay), không spawn SA.
- **Ảnh** chỉ mở khi flow fail + một ảnh cuối mỗi AC UI; SA không mở ảnh.

**Flow nào được chạy lại sau khi deploy staging**: flow của ticket (tag `af-<n>`) + mục **Regression** SA ghi trong thiết kế, tối đa `run.max_regression` (mặc định 6). SA lấy gợi ý từ `agentflow-e2e select`, mỗi flow kèm lý do: flow đổi trong diff › `e2e_map` (glob path → tag flow — cách duy nhất chắc chắn cho backend, vì flow UI không chứa path code backend) › path API trong script của flow trùng thư mục bị đổi › element id của flow nằm trong file client bị đổi. Diff chỉ chạm backend ⇒ chỉ flow web. Phần vượt trần vào "Đề xuất kiểm chứng thêm"; agent không bao giờ chạy cả suite — chạm code client dùng chung thì SA thêm flow hành trình chính, vẫn trong trần.

## 8. Issue cha và nhóm

Issue cha ở Ready trở đi là **một ticket**: mọi sub chung một nhánh, một PR (`Closes` cha + từng sub), một lượt test, một review, một QC; nhánh, worktree, flow `af-<cha>`, state, label, comment đều ở cha. SA chốt tập sub trong state `group` (sub đã có PR riêng hay đã do agent làm riêng thì không gộp). `agentflow-board group` cho biết sub nào gộp được, `agentflow-board group-sync` kéo Status của sub theo cha mỗi lượt `/agentflow:run` và lúc `/agentflow:do` bắt đầu; orchestrator bỏ qua sub đang trong nhóm. Trong nhóm DEV code hết các sub rồi mới gom một lượt automation (flow mọi TC + Đỏ trước + precheck). Cha ở Backlog chỉ gom việc, sub đi riêng.

## 9. `/agentflow:checklist` bên trong

1. **Bản đồ toàn sản phẩm**: worktree `.claude/worktrees/af-audit` từ `origin/<base>` vừa fetch (không đụng checkout của người). `agentflow-audit map` kiểm kê mọi màn/route (web: Next, Expo, SvelteKit, Nuxt, React Router, Vue/Angular router; mobile: React Navigation, GoRouter/AutoRoute, Compose), mọi endpoint API (Express-like, Nest, FastAPI/Flask, Django, Go, Spring, Supabase functions) kèm gợi ý thiếu kiểm quyền, các **role** code nhắc tới, **tài khoản test của từng role** (chỉ đọc tên key `E2E_<ROLE>_EMAIL`… trong secret folder `staging.notes` và trong flow, không đọc giá trị). Kết quả là danh sách vùng (màn hoặc nhóm API).
2. **Kế hoạch lượt này** (`agentflow-audit plan`, đọc **Bản đồ phủ** của issue checklist lần trước): trước hết vùng có lỗi mà ticket đã đóng (**xác minh sửa**), rồi vùng có code đổi từ lần test trước, vùng chưa test, vùng test lâu nhất. Mặc định 15 vùng mỗi lượt (`--areas`), nên sau vài lượt là phủ đủ.
3. **Đợt 1, kiểm thử** (agent `qa`): mỗi vùng × mỗi role trên staging (web + mobile khi có thiết bị). Role được phép thì đi trọn hành trình chính, chụp từng state. Role không được phép thì mở thẳng URL/deep link và gọi API: phải bị chặn ở cả UI lẫn server (`⛔`), lọt qua là bug `cao`. Có đủ tài khoản thì thử thêm dữ liệu lộ chéo giữa hai tài khoản. Chạy lại flow tái hiện của lỗi đã đóng. Kết quả gồm bảng phủ và **bộ bằng chứng** (`evidence/index.md` + ảnh: vùng, role, state, lỗi console/mạng, thời gian chờ, số bước của từng hành trình).
4. **Đợt 2, hội chẩn**: `ux`, `product`, `arch` đọc cùng bộ bằng chứng và cùng các lỗi qa vừa tìm, chạy song song (`arch` dùng thêm radar `agentflow-audit scan`). Chuyên gia nào thấy mục của qa chạm chuyên môn mình thì **thêm góc nhìn vào chính mục đó** (`- extends: qa:F<k>`): hướng thiết kế, tác động với người dùng và kinh doanh, nguyên nhân gốc. Một ticket vì vậy gom đủ ba góc nhìn, và có thể được nâng mức độ khi bằng chứng cho thấy nặng hơn.
5. `agentflow-audit findings` kiểm đúng dạng, nhập các góc nhìn, gộp trùng, rồi xếp theo mức độ → tái phát → số chuyên gia cùng thấy → công sức → RICE. Người chọn mục.
6. Ticket tạo ở **Backlog** dưới issue cha; `agentflow-audit ledger` ghi **Sức khoẻ**, **Bản đồ phủ** và **Sổ phát hiện** vào body issue cha để lượt sau đọc lại.

**Mức sẵn sàng production**: `agentflow-audit ready` đếm trước những gì còn làm sản phẩm giống prototype (lorem, dữ liệu giả, ảnh placeholder, nút không làm gì, lỗi hiện mã kỹ thuật, tiêu đề/file của template, màu/font/spacing viết cứng ngoài token, bộ icon trộn, emoji làm icon, ảnh nặng hay thiếu @2x/@3x/density, ảnh không dùng hay không có, app icon/splash/favicon/manifest thiếu, font thương hiệu, chữ ngoài l10n, màn thiếu state loading/rỗng/lỗi, tracking và crash reporting). ux xác nhận trên ảnh và chấm mỗi vùng vừa test: **Prototype** (dấu vết prototype người dùng thấy, luồng chính chưa nối, thiếu state lỗi/rỗng) · **Beta** (dùng được, còn mục cao/vừa) · **Production**. Mức phải khớp với các mục được dẫn ra (`- ready: prototype|beta`) — `findings` kiểm bằng code; product (luồng thiếu bước production) và arch (mock, cờ tạm, thiếu crash reporting) cũng gắn `ready` được.

**Chỉ đọc**: Audit chỉ đọc repo và GitHub (hook chặn ghi, push, đổi git, workflow; ghi nháp chỉ trong `af-audit` hoặc `/tmp`). Trên staging nó không thanh toán/gửi thật; dữ liệu tự tạo có tiền tố `af-audit-` và được dọn. Lượt chạy flow dùng `--issue 0` nên không lẫn với ticket, nhưng vẫn phải chờ khi DEV đang giữ thiết bị.

## 10. `/agentflow:audit-improve` bên trong

Trạng thái chiến dịch nằm trong một issue chiến dịch trên GitHub (bảng tính năng, Sổ phát hiện, JSON ẩn `agentflow:improve`). Mọi quyết định — gom tính năng, trạng thái, bước kế, luật Ready — là code có test trong `bin/agentflow-improve`; skill tái dùng nguyên bộ của `/agentflow:checklist` (map, hội đồng audit, findings) và `/agentflow:run` (pipeline), không có agent mới.

Một nhịp:

1. `agentflow-audit map` → `agentflow-improve plan` gom vùng (màn, nhóm API) thành **tính năng** theo đoạn route đầu và nhóm API (`improve.features` gom thêm, tính năng > `improve.max_areas` vùng chia theo đoạn thứ hai). Mỗi tính năng có trạng thái: `chờ` → `đang sửa` (còn ticket mở) → `xác minh` (mọi ticket đã đóng) → `đạt`, và `đổi code` khi file của nó đổi từ lần audit trước.
2. **Ready theo luật của người**: ticket Backlog khớp `improve.auto_ready` sang Ready trong giới hạn `improve.wip`, comment `[AF:SPEC] auto-ready`. Chỉ ticket của chính chiến dịch (footer `Nguồn: agentflow-improve`). Còn lại chờ người kéo.
3. **Pipeline**: một lượt `/agentflow:run` cho mọi ticket agent làm được. Xong việc trước khi mở việc mới.
4. **Một tính năng**: `xác minh` trước (qa test lại các lỗi đã sửa), rồi tính năng chưa audit có nhiều thay đổi nhất trong 90 ngày, rồi tính năng `đổi code`. Hội đồng của `/agentflow:checklist` chỉ soi vùng của tính năng đó (tính năng không có màn: qa + arch). Mục cao + vừa thành ticket Backlog dưới issue chiến dịch, mục thấp vào Sổ. Chiến dịch còn ≥ 2 × `wip` ticket mở thì không audit thêm.
5. Mỗi ngày một comment tổng hợp `[AF:IMPROVE] <ngày>`.

Lịch (`agentflow-improve schedule install`) là launchd chạy `claude -p "/agentflow:audit-improve tick"`; `stop` gỡ lịch.

## 11. Thành phần

| Thành phần | Vai trò |
|---|---|
| `agents/sa.md` · `dev.md` | Hai subagent Opus của luồng ticket (xem [§2](#2-vai)) |
| `agents/audit.md` | Subagent Opus của `/agentflow:checklist` và `/agentflow:audit-improve`, effort high: một lăng kính mỗi lượt (`LENS=qa\|ux\|product\|arch`), mỗi phát hiện có bằng chứng, `fp` ổn định giữa các lần chạy, `role` bị ảnh hưởng, body ticket viết sẵn; hội đồng thêm góc nhìn vào mục của qa (`extends`); kết thúc `RESULT: audit · …` |
| `skills/*` | 9 lệnh (`disable-model-invocation` — không tốn context khi không gọi) |
| `references/protocol.md` | Contract chung: stage, label, board call, state block, comment `[AF:…]`, thứ tự ghi, git, token hygiene, journal |
| `references/dispatch.md` | Orchestrator: hàng đợi, bảng hành động, model, song song, no-progress guard |
| `references/engineering.md` | Chuẩn kỹ thuật chung của SA và DEV: kiến trúc theo tầng của repo, SOLID, pattern khi cần, KISS/YAGNI/DRY, bảo mật, hiệu năng, test, tự review |
| `references/automation.md` | Test case từ yêu cầu + rủi ro, quy ước element id theo nền tảng, cách viết flow (Maestro trước, mobile và web, thao tác như người dùng), chọn flow liên quan, chạy trên staging, phân định fail, ảnh chỉ khi cần, mục Kiểm chứng lại — DEV đọc khi có test case e2e/api |
| `references/clarify.md` | Làm rõ yêu cầu auto · ask: `/agentflow:task`, orchestrator và SA design chỉ đọc khi cần (task luôn đọc; implement chỉ ở chế độ ask) |
| `references/design.md` | Figma / design trong repo — chỉ load khi ticket chạm UI |
| `references/staging.md` | DEV tự gỡ staging chặn ticket mà không do ticket (dữ liệu, sập/kẹt, pipeline đỏ do base hay ticket khác) — chỉ load khi gặp |
| `references/audit-qa.md` · `audit-ux.md` · `audit-product.md` · `audit-arch.md` | Chuẩn chuyên gia của từng lăng kính, agent Audit chỉ đọc file của lăng kính mình (qa đọc thêm `automation.md`, arch đọc thêm `engineering.md`) |
| `bin/agentflow-board` | Setup + chẩn đoán qua GraphQL (Status option, field, view, label, issue type, doctor, metrics) + đọc check pipeline staging + gom góp ý của người trên PR (`feedback`) + milestone mở cho `/agentflow:task` (`milestones`) + workflow trên staging (`dispatch`, `rerun`, `cancel`) + issue cha làm chung (`group`, `group-sync`) + cổng trước review của DEV (`precheck`) + lint AC (`ac-lint`) + một lần đọc ticket của agent (`context`) và một lần ghi theo thứ tự protocol §6 (`transition`) thay các call MCP + tự chốt khi head không đổi từ ✅ code (`finalize`) + chuyển field Platform sang label (`platform-migrate`) + autopilot: viết lại body cùng lần ghi (`transition --body-file`), trả ticket chờ issue đã đóng về hàng đợi (`unblock`) + lệnh staging người khai (`ops`) |
| `bin/agentflow-base` | Worktree ticket tính từ remote base: `worktree <n> --branch B` (tạo/cập nhật worktree ticket detached từ `origin/B` hoặc `origin/<base>` vừa fetch; `--fix`: worktree `af-<n>-fix` cho PR sửa staging, việc chưa bắt đầu thì dời lên base mới, giữ phần dở, fast-forward/merge khi có người push vào nhánh, từ chối bỏ việc chưa push của nhánh khác, init submodule; `--sync-base` merge `origin/<base>` khi base đã đi tiếp, conflict để DEV giải) · `drift --branch B --since <sha>` (chỉ đọc ref origin: base đi bao nhiêu commit, file hai bên cùng đổi, file sẽ conflict, file base đổi từ lúc SA thiết kế) · `clean` (orchestrator dọn worktree, không bao giờ xoá commit chưa push) · `audit` (worktree `af-audit` cho `/agentflow:checklist`, đặt lại về `origin/<base>` mỗi lần, giữ deps đã cài) · `outline <ref> <path>…` (dàn ý khai báo + số dòng của file ở ref, `.` = trên đĩa, để đọc đúng đoạn) |
| `bin/agentflow-e2e` | `select`: flow có sẵn cần chạy lại cho một thay đổi + lý do (SA lúc thiết kế, DEV khi diff lệch thiết kế) · `run`: chạy flow Maestro tách khỏi shell của agent (lặp, nhiều thiết bị, `--env-file` không lộ giá trị; `--install` build + cài app khi thiết bị chưa có đúng bản; `--baseline` chạy flow mới trên bản chưa có thay đổi — staging hiện tại hoặc bản đang cài — để chứng minh flow đỏ trước khi xanh, tự bỏ qua khi bản đó đã có commit của ticket; `--after-deploy` chờ pipeline rồi mới chạy; mỗi thiết bị một ticket một lúc, lượt sau báo `queued`) · `wait`: chờ ≤ 160 giây rồi in một dòng JSON (flow fail + bước + log), `--log` cho build chạy tách · `stop`, `devices` |
| `bin/agentflow-audit` | Bằng chứng rẻ, lặp lại được cho Audit: `scan` (radar kiến trúc: kích thước, file lớn, hotspot commit × dòng, cặp file đổi cùng nhau khác thư mục, vòng phụ thuộc + cạnh nên cắt, import ngược tầng, khối trùng, TODO, smell) · `flows` (kiểm kê + soát độ vững flow Maestro và spec Playwright/Cypress/Flutter, id flow dùng mà code không còn) · `map` (kiểm kê màn/route, endpoint + gợi ý thiếu kiểm quyền, role, tài khoản test theo tên key, vùng của bản đồ phủ) · `ready` (mức sẵn sàng production theo vùng) · `plan` (vùng nên test lượt này: xác minh sửa → vừa đổi → chưa test → lâu nhất) · `ledger` (markdown Sức khoẻ + Bản đồ phủ cho issue checklist) · `findings` (kiểm dạng + nhập góc nhìn `extends` của hội đồng + gộp + xếp file phát hiện + kiểm mức ux chấm khớp mục dẫn ra, `--body` in body ticket). Không đọc path `forbidden`, tài khoản test chỉ đọc tên key |
| `bin/agentflow-improve` | Trạng thái và quyết định của `/agentflow:audit-improve`: gom tính năng, bước kế, luật `auto_ready`, lịch launchd |
| `bin/agentflow-style` | Soát dòng code mới: hàm thân biểu thức (`=>`), điều kiện `&&`/`||`, ternary bị formatter bẻ dòng. DEV phải sạch trước khi push, SA ❌ mỗi chỗ còn lại. Viết vừa một dòng thì vẫn được; `CLAUDE.md` của repo nói khác thì theo `CLAUDE.md` |
| `bin/agentflow-metrics` | Token-eq (input + 0.1×cache read + 1.25×cache write + 5×output), lượt, đỉnh context, phút agent mỗi ticket và mỗi bước (role/MODE), số lần SA review, SA ❌/ticket và ✅ lần đầu, context TB/đỉnh; `--context`: context mỗi bước chứa gì (đọc code, dò code, ticket/PR, diff, tài liệu plugin…) và bao nhiêu file đọc nằm trong Bản đồ code — đọc transcript Claude Code trên máy, không gửi đi đâu; dùng để đo trước/sau khi đổi plugin |
| `bin/agentflow-journal` · `agentflow-notify` · `agentflow-settings` | Journal tự học (`~/.claude/agentflow/journal.jsonl`) · ping Telegram · sửa settings local và chạy lệnh với `env` của nó, không lộ secret. Script của plugin đọc thẳng `env` của `.claude/settings.local.json` nên giá trị mới có hiệu lực ngay |
| `hooks/hooks.json` + `scripts/guard.py` · `shellparse.py` | Hook PreToolUse chặn lệnh nguy hiểm, theo role (xem [§12](#12-lớp-an-toàn)) |
| `scripts/result-check.py` | Hook `SubagentStop`: subagent phải kết thúc bằng khối `RESULT` (Audit: stage `audit`), ở tin nhắn cuối hoặc báo cáo `SubagentHandback` |
| `scripts/context-guard.py` · `outline.py` | Hook `PostToolUse` cho subagent agentflow: một lệnh in nguyên file > 12k ký tự nhận dàn ý (khai báo + số dòng) + 40 dòng đầu; DEV quá `run.context_budget` (mặc định 180k token, `0` tắt) được nhắc checkpoint |
| `scripts/mcp-headers.py` | `headersHelper` cấp token của `gh` cho GitHub MCP lúc connect |
| `scripts/afconfig.py` | Đọc `agentflow.yaml` (parser YAML stdlib), path `forbidden`, phân loại path phải build |
| `templates/` | Issue form, PR template, README board |
| `tests/` · `evals/` | Test không tốn token (guard, script, contract giữa prompt và code) · eval agent thật với MCP giả (xem `CONTRIBUTING.md`) |

## 12. Lớp an toàn

**Quyền**: plugin không tự cấp quyền (`settings.json` của plugin và `permissionMode` trong frontmatter agent bị Claude Code bỏ qua); loop chạy không hỏi nhờ allow rule người thêm (`agentflow-settings allow`). Mỗi role có allowlist `tools:` riêng.

**Hook guard** (`scripts/guard.py`, PreToolUse) luôn chạy, kể cả bypass; thiếu Python hoặc quá giờ thì chặn; guard lỗi nội bộ thì chặn nếu lệnh có từ khoá rủi ro. Guard đọc cấu trúc lệnh (`scripts/shellparse.py`), kể cả qua lệnh bọc (`bash -c`, `env`, `timeout`, `$(…)`, `xargs`, `eval`, code Python/Node). Luật chung, áp cho mọi session có plugin:

- Chặn merge/approve PR, dispatch/rerun/cancel workflow ngoài `agentflow-board` (chỉ staging, workflow khai báo; SA không được), force-push, xoá nhánh remote, xoá repo/package, push nhánh protected/base, đọc/sửa/in path `forbidden` (kể cả `.claude/settings.local.json`), token trong tham số.
- Spawn `agentflow:sa/dev/audit` và script đẩy flow chỉ chạy trong một lệnh `/agentflow:*` người đã gõ (sau `/goal` hay lệnh khác thì chặn).

Luật theo role (`agent_type` của hook):

- **SA** chỉ đọc: không sửa file, không push, không đổi git, không chạy `ops`.
- **Audit** chỉ đọc như SA, thêm: không ghi gì lên GitHub (MCP chỉ `get_*`/`list_*`/`search_*`/`*_read`, `gh` chỉ list/view, board chỉ đọc), ghi nháp chỉ trong `af-audit` hoặc ngoài repo.
- **DEV** chỉ ghi trong worktree `af-<n>`, `af-<n>-fix` (PR sửa staging) và worktree staging `af-<n>-staging`, không tạo/gắn nhánh local (`switch`, `checkout -b`, `worktree add -b`), push staging chỉ từ worktree staging và worktree đó chỉ push vào staging, không đưa staging vào nhánh ticket (merge, reset, restore, push `origin/staging:<nhánh>`), không `update-ref`/`read-tree`/`git branch` ghi, không `pull` ngoài worktree, không undraft, không `--qc`.

**Giới hạn**: guard là best-effort, không phải ranh giới bảo mật tuyệt đối — nó không thấy thứ chỉ lộ ra lúc chạy (`make deploy`, script sinh động, tên file ghép động). Branch protection phía GitHub vẫn là lớp chắc nhất. Danh sách đầy đủ: `DESIGN-NOTES.md` §Giới hạn đã biết. Token có full scope nên lộ token là lộ toàn quyền: xem [`PRIVACY.md`](PRIVACY.md).

## 13. Tự học và đo lường

1. Agent gặp friction (review/QC fail mà lẽ ra tự bắt được, call phải thử lại, người sửa convention, phải tự dò lệnh check…) → `agentflow-journal add …` một dòng vào journal cấp user (gom từ mọi project).
2. `/agentflow:status --metrics` cho thấy chỗ đau (first-pass yield, aging); `agentflow-metrics` đo token, thời gian, chất lượng từ transcript trên máy.
3. `/agentflow:learn` → ≤ 5 bài học, mỗi bài một diff nhỏ vào đúng file (có trần ký tự để prompt không phình, `tests/test_contract.py`), gate theo `DESIGN-NOTES.md` §Non-goals, người duyệt → bump → `claude plugin validate` + unit test.
