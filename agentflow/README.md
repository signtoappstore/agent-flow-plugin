# AgentFlow

Plugin Claude Code biến một repo GitHub thành **team agent có kỷ luật**, tự chạy ticket trên GitHub Projects board **tới cổng của con người**:

| Vai | Làm gì cho bạn |
|---|---|
| **PO** | `/agentflow:task`: cố vấn bạn viết ticket đủ để agent làm xong (vấn đề, người dùng, phạm vi, tiêu chí nghiệm thu kiểm được). Không code |
| **SA** | Chặn ticket chưa đủ, chọn giải pháp hợp stack, bàn giao cho DEV một **hợp đồng kiểm được** (rủi ro, test case kèm điều phải assert, vòng đời, bất biến); không review code, chỉ vào gỡ khi DEV kẹt |
| **DEV** | Code theo hợp đồng, viết flow automation (Maestro), tự đối chiếu từng mục của hợp đồng, deploy staging, chạy flow, tự sửa tới khi pass; kẹt thì nhờ SA, rồi mới báo lỗi block |
| **Audit** | `/agentflow:audit-improve`: kiểm thử sản phẩm theo từng tính năng và role, hội đồng UX · Product · Engineering đề xuất việc có bằng chứng, biên tập gom thành ticket cha + sub, xác minh lại khi sửa xong |

Bạn chỉ làm ba việc: **chốt việc** (đưa ticket Backlog → Ready), **QC tay** khi PR cần, và **merge**.

**Ticket có màn**: PO, SA, DEV và Audit dùng chung bộ nguyên lý UX `U1`–`U9` ([`references/ux.md`](references/ux.md)), chắt từ các app top App Store (Apple HIG, App Store Awards, Duolingo, Gmail, Instagram, TikTok…). PO đề xuất AC cho luồng (bước tới giá trị đầu, hoàn tác, xác nhận, phí trước bước chốt…) để bạn chọn; SA ghi mục **UX** trong thiết kế; DEV dựng và tự soát theo mục đó; lăng kính ux của `/agentflow:audit-improve` chấm bằng cùng mã. Ý ngoài AC chỉ vào ticket khi bạn chọn.

> Tài liệu này nói **cách dùng**. Bên trong chạy thế nào (vòng đời ticket, git, staging, guard, thành phần): [`ARCHITECTURE.md`](ARCHITECTURE.md). Mục tiêu, bất biến và giới hạn: [`DESIGN-NOTES.md`](DESIGN-NOTES.md).

## Yêu cầu

| Thứ | Ghi chú |
|---|---|
| Claude Code ≥ 2.1.295 | plugin dùng skills, `bin/`, hooks `onFailure` (đã test trên 2.1.314) |
| `git`, `python3` ≥ 3.9, `jq` | `jq` cho `/agentflow:learn` và init |
| Nhánh staging + pipeline | Deploy staging phải báo check về commit (GitHub Actions hoặc CI ngoài có commit status). Xem [Staging](#staging) |
| GitHub CLI `gh` đã đăng nhập, token **full scope** | Plugin dùng token của `gh`, không lưu bản sao. Token **bắt buộc có mọi scope** của classic token trừ `delete_repo`, `admin:enterprise` (`repo`, `workflow`, `admin:org`, `project`, … — danh sách gốc: `FULL_SCOPES` trong `bin/agentflow-board`); thiếu scope nào thì `whoami`/`doctor` ✗. Xem [Token GitHub và secret](#token-github-và-secret) |
| Maestro (khuyến nghị) | DEV viết và chạy flow để test UI mobile và web như người dùng: `curl -fsSL https://get.maestro.mobile.dev \| bash`, `maestro` phải nằm trong PATH; mobile cần emulator/simulator đang chạy. `/agentflow:doctor` báo khi thiếu |
| Figma (tuỳ chọn) | MCP chính thức, OAuth: `/mcp` → figma → Authenticate |
| Telegram (tuỳ chọn) | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` |

## Cài đặt

```bash
claude plugin marketplace add signtoappstore/agent-flow-plugin     # phát triển plugin: thay bằng đường dẫn tới bản clone
cd <repo của bạn>
claude plugin install agentflow@agent-flow-plugins --scope local
claude plugin enable  agentflow@agent-flow-plugins --scope local
# mở Claude Code trong repo, rồi:
/agentflow:init
```

`--scope local` để mỗi repo tự bật plugin và giữ token riêng. Plugin khai `defaultEnabled: false` — không tự chạy ở repo chưa đồng ý.

**Nâng plugin**: `claude plugin marketplace update` + `claude plugin update agentflow@agent-flow-plugins` + restart, rồi `/agentflow:doctor` ở mỗi repo. Plugin chỉ chạy theo bản mới nhất, không đọc config hay ticket theo cách của bản trước — repo đổi theo plugin: `schema` lệch ⇒ chạy lại `/agentflow:init`; `key lạ` ⇒ xoá khỏi `agentflow.yaml`; ticket đang dở mà loop đánh `stuck` ⇒ đóng, hoặc gỡ `agentflow` + `blocked` rồi kéo về Ready.

`/agentflow:init` là wizard: kiểm token + scope, link board có sẵn (map cột, thêm cột thiếu mà **không mất card**) hoặc tạo board theo preset, tạo label, issue type, issue form + PR template, đọc convention git + lệnh check từ repo, cấu hình Figma, Telegram, people, permission mode, rồi smoke test. Kết quả là `agentflow.yaml` ở root repo (commit được, không chứa secret).

## Bắt đầu nhanh

1. `/agentflow:init` rồi `/agentflow:doctor` — mọi dòng ✓.
2. `/agentflow:task <mô tả>` — PO hỏi tới khi ticket đủ, ghi vào **Backlog**, đạt cổng Ready thì hỏi bạn chuyển **Ready**.
3. `/agentflow:do #n` — chạy một ticket: SA hợp đồng bàn giao → DEV code + flow + tự đối chiếu → staging → chốt bằng code, dừng ở cổng của bạn. Cả hàng đợi: [loop `agentflow-autorun`](#loop-agentflow-autorun), mỗi ticket một session mới.
4. PR có mục **QC tay** → ticket ở **In QC**: bạn test, tick, kéo card. Không có → thẳng **Ready to Merge**.
5. Bạn merge.

## Lệnh

| Lệnh | Việc |
|---|---|
| `/agentflow:init` | Wizard cài đặt cho repo (xem [Cài đặt](#cài-đặt)) |
| `/agentflow:task <mô tả>` | **PO**: expert PO cố vấn tới khi ticket đủ — vấn đề → mục tiêu → người dùng → phạm vi → AC → luật nghiệp vụ, trường hợp biên → hành vi không đổi; nắm sản phẩm qua tài liệu thiết kế (`design.repo`, đọc đúng mục), Figma, ảnh, tìm issue trùng, **không đọc code** (SA soát khả thi với code trước khi trình bản nháp); mọi ý trong ticket do PO nói hoặc xác nhận, viết bằng ngôn ngữ sản phẩm, chỉ dẫn tài liệu khi cần; PO nói bằng giải pháp thì đổi thành nhu cầu. Chuẩn AC: một hành vi mỗi dòng `Khi …, thì …`, kết quả cụ thể (chữ hiển thị chính xác), phủ lỗi/rỗng/loading/nhập sai/quyền (hoặc `Không áp dụng — lý do`), không từ mơ hồ, Hành vi không đổi, ≤ 10 AC; `agentflow-board ac-lint` kiểm phần đếm được trên bản nháp, bảng chấm kiểm nghĩa, trước khi ghi vào **Backlog**. Đạt cổng Ready (lint không lỗi, AC kiểm được, Priority, Size, label nền tảng, assignee, milestone nếu repo có) thì hỏi PO chuyển **Ready**, rồi hỏi chạy `/agentflow:do`. Việc lớn hay nhiều việc: hỏi PO chọn 1 ticket, issue cha + sub-issue (tách theo lát giá trị) hay ticket độc lập (chế độ auto: tự chọn theo cùng dấu hiệu). Issue cha: PO chọn làm chung một PR (cha sang Ready khi mọi sub đạt cổng) hay giao từng sub (cha ở Backlog). `#n` = hoàn thiện issue ở Backlog, hoặc ở Ready khi DEV chưa nhận (kể cả needs-info) |
| `/agentflow:do #n` | Xử lý **một** ticket qua SA design (hợp đồng bàn giao) → DEV (code + flow, tự đối chiếu, deploy staging, flow chạy nền) → chốt bằng code khi flow xanh trên head và đủ đối chiếu hợp đồng (có màn: DEV soát ảnh trước; fail: DEV tự sửa ≤ 3 vòng, kẹt ⇒ SA gỡ + một vòng), tới cổng của người. Nhận `#n` hoặc link issue; issue cha = mọi sub-issue chung một PR, một lượt test, review, QC (cha ở Backlog: đề xuất gộp, người chọn); sub của nhóm đang chạy thì chỉ sang cha. Ticket đã làm trước đó: in **Nhận lại #n** (dừng ở đâu, thiết kế/review/flow nào còn dùng được, base đi bao xa, bước sẽ chạy) rồi chỉ chạy phần còn thiếu; conflict với base được gỡ trước review (ở QC/Ready to Merge thì hỏi); ticket Done mở lại thành lượt mới (PR mới, SA thiết kế phần còn thiếu) |
| `! agentflow-autorun schedule install` | **Loop** cho cả hàng đợi (lệnh shell, không phải slash command): lần lượt từng ticket, việc dở trước (góp ý PR → QC người fail → chốt / SA gỡ / verify → DEV làm tiếp) rồi Ready theo Priority; mỗi ticket một session `/agentflow:do #n --tick` mới. Xem [Loop](#loop-agentflow-autorun) |
| `/agentflow:audit-improve [--feature <tên>]` | **Kiểm thử + cải tiến theo từng tính năng**: tester theo role trên staging, hội đồng chuyên gia, biên tập gom phát hiện thành ticket cha + sub-issue có bằng chứng → Backlog; xác minh lại khi ticket đóng. Không tham số: mọi tính năng còn việc; `--feature`: trọn một tính năng. Xem [Kiểm thử và cải tiến](#kiểm-thử-và-cải-tiến-agentflowaudit-improve) |
| `/agentflow:status` | Đếm theo stage, việc chờ người, bất thường. `--metrics`: cycle time, first-pass yield, số lần fail, aging, token + phút agent mỗi ticket/bước (`agentflow-metrics`) + thống kê journal |
| `/agentflow:doctor` | Kiểm config, token/scope, board mapping, label, MCP, hook, Figma, Telegram, `CLAUDE.md` quá dài — chỉ cách sửa từng lỗi |
| `/agentflow:learn [bài học]` | Gom journal + bài học → diff nhỏ vào source plugin → bạn duyệt → bump version → validate + unit test. Xem [Tự học](#tự-học) |

Lệnh chỉ chạy khi bạn gõ (không tự kích hoạt bằng ngôn ngữ tự nhiên). Agent và script của plugin cũng chỉ chạy trong một lệnh `/agentflow:*`: sau `/goal`, `/loop`, lệnh khác hay `/clear` thì flow đóng.

## Việc của bạn trên board

Agent dùng token của bạn, nên comment của agent mang tiền tố `[AF:ROLE]` để bạn phân biệt. Ticket chờ bạn luôn mang một label hoặc nằm ở một cột của người:

| Bạn thấy | Nghĩa là | Bạn làm |
|---|---|---|
| `/agentflow:task` hỏi chuyển Ready | Ticket đạt cổng Ready | Xác nhận, hoặc tự kéo card Backlog → Ready |
| `[AF:SA] ?` + `needs-info`, ticket ở Ready | SA thấy ticket chưa đủ (DoR) | Sửa bằng `/agentflow:task #n` rồi bỏ label |
| `[AF:SA] options` + `needs-info` | `/agentflow:do` dừng giữa cổng chọn phương án (chế độ ask) | Gõ lại `/agentflow:do #n` để chọn trong terminal, hoặc trả lời `1A 2B` (`OK` = theo mọi đề xuất; `AUTO` = như `OK` và agent tự quyết mọi điểm sau của ticket) rồi bỏ label: loop làm tiếp, điểm chưa trả lời theo đề xuất |
| `[AF:SA] design` "Xác nhận: bỏ label" + `needs-info` | `/agentflow:do` dừng ở bước xác nhận **0. Sẽ thực hiện** | Bỏ label = xác nhận; muốn sửa thì comment trước khi bỏ label |
| `blocked` + `[AF:DEV] blocked` | Flow vẫn fail sau `run.max_test_rounds` vòng sửa và một vòng sau khi SA gỡ (`[AF:SA] assist`), hoặc lỗi hạ tầng / ticket khác | Đọc lỗi block từng TC (bước, kỳ vọng/thực tế, bằng chứng, nghi vấn `file:line`), xử lý, bỏ label |
| `blocked` + `[AF:SYS] escalated` | QC người fail > 2 | Góp ý hướng đi rồi bỏ `blocked` (round reset) |
| **In QC** + `qc-manual` | PR còn mục QC tay; có bản build cho QC thì `[AF:SYS] qc-build` mention `people.qc` | Test theo mục QC tay của PR. Pass: tick + kéo card (agent undraft → Ready to Merge). Fail: gắn `qc-failed` + comment → ticket về Ready, DEV tái hiện bằng flow, sửa trước việc mới |
| **Ready to Merge** | PR đã undraft, flow xanh trên head, đủ đối chiếu hợp đồng (bảng trong PR) — chưa người nào review code: review của bạn lúc merge là lần soát code duy nhất | Merge → Done |
| PR `fix/staging-…` (draft) + `[AF:DEV] staging-fix` | DEV sửa pipeline staging đỏ do code/config đã có trên base, đã merge lên staging để gỡ chặn | Review rồi merge vào base (agent không merge) |

**Góp ý trên PR** đưa ticket về In Progress (PR về draft): comment trên dòng code chưa được trả lời hoặc Request changes (ở In Review, In QC, Ready to Merge), gắn `changes-requested` (ở Ready to Merge). DEV xét từng góp ý: hợp lý thì sửa, không thì trả lời lý do trong thread; bạn vẫn giữ ý thì DEV làm theo. Comment thường chỉ được đọc kèm, không kéo ticket về. Agent không resolve thread: bạn tự resolve.

**PR có mục Kiểm chứng lại**: *QC tay* (chặn merge — case không tự động được) và *Đề xuất kiểm chứng thêm* (regression ở vùng rủi ro SA nêu và phần diff chạm mà flow không phủ — không chặn).

Kéo card qua `changes-requested` (override) thì gỡ luôn label đó, không thì mỗi lượt loop đưa ticket về DEV. Nhánh staging chỉ merge dồn, không bao giờ reset; mỗi lần deploy DEV merge `git.base` vào trước, lệch quá nhiều thì bạn tự reset.

## Cấu hình `agentflow.yaml`

Một plugin dùng cho nhiều repo: tên cột, label, nhánh, lệnh check của từng repo nằm trong `agentflow.yaml`, plugin chỉ giữ ngữ nghĩa. `/agentflow:init` điền file; mọi key có chú thích ngay trong file mẫu; `/agentflow:doctor` kiểm. Luật code của repo ở `CLAUDE.md` (root và thư mục mỗi surface): agent nạp nguyên file vào mọi spawn, nên giữ luật, lệnh, bản đồ + path tới tài liệu; contract hành vi, mô tả tính năng để ở README/docs của module (`doctor` báo file trên 12k ký tự). Các phần bạn hay chỉnh:

### Board và nền tảng

- `board.status` map stage của plugin sang **tên cột thật** của board (khớp từng ký tự). Đổi tên cột trên GitHub thì sửa luôn ở đây — `doctor` báo khi lệch.
- **Nền tảng** (mobile, web, backend) là label `labels.platform`, một ticket gắn được nhiều label: `/agentflow:task` gợi ý theo nơi người dùng dùng, PO chốt; SA thêm khi thiết kế chạm nền tảng khác (thường là backend).

### Staging

```yaml
staging:
  branch: staging
  url: https://staging.example.com
  notes: secret/staging/
  workflows: [staging.yml]       # input không phải boolean cần giá trị cố định: - {file: x.yml, inputs: {env: staging}}
  ops:                           # lệnh DEV tự chạy khi staging chặn ticket mà không do ticket
    health: "curl -fsS $STAGING_URL/api/health"
    restart: "ssh mini 'cd ~/stack && docker compose up -d'"
    seed: "pnpm --filter api seed:staging"
```

- `branch` bắt buộc, khác `git.base`. Đây là nhánh chỉ để build test: DEV merge dồn nhánh ticket vào đó.
- `workflows` là danh sách file workflow agent **được phép** chạy trên staging. Agent đọc ô của workflow (input boolean + mô tả trong `workflow_dispatch.inputs`) rồi **tự chọn bật ô nào theo task, không hỏi bạn** — viết mô tả ô rõ thì agent chọn đúng. Mỗi workflow cần trigger `workflow_dispatch` và không nên còn trigger push vào staging (doctor báo). Repo deploy staging bằng CI tự chạy khi push (Vercel, CircleCI…) thì để `workflows` trống: DEV chờ check của push.
- Ô **xoá dữ liệu** được nhận ra theo tên hay mô tả kiểu wipe, drop, xoá — đặt tên lạ thì không được bảo vệ. Agent chỉ wipe khi ticket cần dữ liệu sạch, và không bao giờ wipe khi ticket khác đang In QC.
- `url` cho flow web và test API; trống thì các case đó thành mục QC tay.
- `notes` là secret folder của project (gitignored) chứa app id và tài khoản test staging. Agent đọc ở đó, không qua `env`; folder này không được nằm trong `forbidden`. Tài khoản test theo role đặt tên key `E2E_<ROLE>_EMAIL`… để `/agentflow:audit-improve` tìm được.
- Mobile: `surfaces.<key>.install` là lệnh build + cài bản trỏ server staging lên emulator/simulator. Flow mobile chạy trên bản DEV build trên máy; DEV không bao giờ build/distribute mobile trên CI. Hai simulator chạy song song cần `$AF_DEVICE` trong lệnh này và một bộ tài khoản test mỗi máy.

- `ops` là lệnh **bạn** khai cho môi trường staging (tên tuỳ ý; `health`, `restart`, `seed` là tên agent tìm). DEV chạy qua `agentflow-board ops <repo> <tên>`: từ root repo, với `env` của `.claude/settings.local.json`, mỗi lệnh dưới 160 giây (lệnh dài tự chạy nền), output che giá trị secret. Subagent không sửa được `agentflow.yaml` nên chỉ chạy được lệnh bạn viết. `/agentflow:doctor` nhắc khi thiếu `health`/`restart`.

**Staging là việc của agent**: staging chặn ticket mà không do ticket thì DEV tự gỡ, không chờ bạn, không tính vòng sửa — mỗi việc ghi một dòng `[AF:DEV] staging-fix` trên issue:

| Tình huống | DEV làm |
|---|---|
| Staging lệch `git.base` | Mỗi lần deploy merge `origin/<base>` vào staging trước nhánh ticket |
| Thiếu/bẩn dữ liệu test | Tạo/dọn qua API, UI bằng tài khoản test hay `ops seed`; dữ liệu mới tiền tố `af-<n>-` |
| Staging sập, runner kẹt | `ops restart` rồi `ops health` (≤ 2 lần mỗi lượt), huỷ run cũ chặn hàng đợi |
| Pipeline đỏ do code/config đã có trên base | PR `fix/staging-…` riêng (draft) vào base, merge lên staging để gỡ chặn — **bạn** review + merge PR đó |
| Pipeline đỏ do ticket khác đang trên staging | Commit sửa tương thích ngay trên staging, comment lên ticket kia để nhánh nó mang theo |
| Flow regression đã đỏ trước khi ticket deploy | Ghi `Đỏ sẵn` + bằng chứng vào PR, không chặn; SA soát lúc chốt. Flow của ticket không bao giờ được `Đỏ sẵn` |

Vẫn `blocked` chờ bạn khi thiếu thứ agent không có: billing GitHub Actions, secret/credential, tài khoản Apple/Google, OTP, máy tắt mà `ops` không cứu được.

Bạn vẫn tự dispatch tay được bất cứ lúc nào. Cơ chế dispatch, bỏ qua deploy, wipe, huỷ/chạy lại run: [`ARCHITECTURE.md` §6](ARCHITECTURE.md#6-staging-và-pipeline).

### Làm rõ yêu cầu: auto · ask

Hai cổng trước khi làm: **tạo task** (`/agentflow:task`) và **implement** (trước khi DEV code). Mỗi cổng chạy một trong hai chế độ, đọc từ `clarify.task` / `clarify.implement`; thiếu key thì mặc định **ask**.

| | auto | ask |
|---|---|---|
| `/agentflow:task` | Không hỏi theo từng mục: agent tự chọn phương án hợp tài liệu sản phẩm và hành vi đang chạy nhất, ghi mỗi quyết định kèm căn cứ vào section **Giả định (agent tự chọn)** của ticket. Vẫn hỏi bạn trước khi chuyển Ready | Hỏi bạn từng điểm mở, đưa các hướng sản phẩm kèm được/mất để bạn chọn, rồi in **Sẽ thực hiện** (issue nào tạo/sửa, type, số AC, field, cha/sub, liên kết) để bạn xác nhận trước khi ghi lên GitHub |
| Implement | SA tự chọn giải pháp tốt nhất và hợp stack nhất, quyết luôn điểm mơ hồ, ghi `mơ hồ → đã chọn → căn cứ` trong `[AF:SA] design` | Chỉ khi bạn chạy `/agentflow:do`: SA đăng `[AF:SA] options` (≤ 4 điểm cần chọn, phương án đề xuất đứng đầu) → bạn chọn trong terminal → SA viết thiết kế có mục **0. Sẽ thực hiện**. Chọn mọi đề xuất là xác nhận luôn, DEV bắt đầu; chọn khác đề xuất thì bạn xác nhận Sẽ thực hiện trước. Loop `agentflow-autorun` luôn tự quyết như auto |

DoR vẫn chặn ở cả hai chế độ; chỉ cảnh báo (thiếu trạng thái, chữ hiển thị chưa chính xác…) đi theo chế độ.

Điểm sản phẩm chốt lúc viết ticket: trước khi trình bản nháp, `/agentflow:task` cho SA (chỉ đọc) soát AC với code đang chạy, giới hạn nền tảng, luật repo (`CLAUDE.md`) và ticket mở khác; mỗi điểm lệch kèm bằng chứng và phương án — ask hỏi bạn, auto lấy đề xuất vào **Giả định**. Nhờ vậy SA lúc thiết kế ít phải hỏi lại. Thiết kế của SA phải qua `agentflow-board design-lint` (mọi AC có test case, kỳ vọng cụ thể, đủ mục, Regression trong trần) trước khi DEV nhận.

**Autopilot theo ticket** — mọi câu hỏi của agent về một ticket (trong `/agentflow:task`, `/agentflow:do`, cổng ask) có thêm option cuối **"Tự quyết theo đề xuất"**. Chọn nó (hoặc trả lời `AUTO` dưới `[AF:SA] options` trên GitHub, hoặc gõ `/agentflow:do #n --auto`) thì riêng ticket đó mang state `autopilot: on`, và agent tự quyết mọi cổng quyết định còn lại như thể bạn luôn chọn đề xuất:

- Chọn phương án, bỏ bước xác nhận "Sẽ thực hiện".
- DoR sửa được (AC lỗi lint, AC trái `CLAUDE.md`, lệch hành vi đang chạy, thiếu Size/nền tảng, lựa chọn làm đổi AC): SA tự viết lại AC kèm mục **Giả định (agent tự chọn)** rồi thiết kế.
- `/agentflow:task` tự chuyển Ready khi đạt cổng rồi chạy `/agentflow:do`.
- Ticket bị chặn bởi issue còn mở tự chạy tiếp khi issue đó đóng.

Mỗi quyết định ghi một dòng `điểm → chọn — căn cứ` trong design hoặc PR để bạn soát sau. Ticket khác vẫn hỏi như cũ. Tắt: `/agentflow:do #n --ask`. Autopilot vẫn dừng hỏi khi thiếu thứ không suy ra được (secret, OTP, billing, tài khoản, thiết bị thật, sự thật pháp lý/đối tác); QC tay và merge vẫn là của bạn.

### Flow regression

Sau mỗi deploy staging, agent chạy flow của ticket + tối đa `run.max_regression` (mặc định 6) flow có sẵn SA chọn; không bao giờ chạy cả suite. Flow UI không chứa path code backend, nên khai `e2e_map` để backend đổi thì flow đúng vùng được chạy lại:

```yaml
e2e_map:
  "backend/services/notification/**": [inbox]     # flow có tags: [inbox] chạy lại khi service notification đổi
```

### Loop

| Key | Mặc định | Ý nghĩa |
|---|---|---|
| `run.max_test_rounds` | 3 | Vòng DEV tự sửa khi flow fail; hết vòng → SA gỡ, DEV thêm một vòng, vẫn fail → lỗi block lên issue |
| `run.max_qc_rounds` | 2 | Số lần QC người fail trước khi escalate (`blocked` + mention PO) |

Model và effort của SA, DEV, Audit **không** khai trong `agentflow.yaml`: plugin quyết (frontmatter agent; effort theo rủi ro của ticket do code chọn mỗi lượt), nên nâng plugin là mọi repo đồng bộ. Session của loop dùng model + effort mặc định của Claude Code trên máy bạn. Đặt `CLAUDE_CODE_EFFORT_LEVEL` (env hay `settings.json`) là đè effort của mọi agent: doctor cảnh báo. Đổi model DEV cho một ticket: `/agentflow:do #<n> --model <model>`. Cách chọn: [`ARCHITECTURE.md` §2](ARCHITECTURE.md#2-vai).

## Kiểm thử và cải tiến: `/agentflow:audit-improve`

Một lệnh, hai dạng, một nơi giữ trạng thái: **issue chiến dịch** trên GitHub. Lệnh đi qua **từng tính năng** của sản phẩm (gom màn + nhóm API theo route). Với mỗi tính năng, tester **kiểm thử theo từng role** trên staging, hội đồng chuyên gia hội chẩn trên cùng bộ bằng chứng, rồi một biên tập gom các phát hiện thành **ticket cha + sub-issue** có bối cảnh lấy từ bằng chứng. Mỗi tính năng xong là được ghi ngay vào issue chiến dịch, nên chạy lại không audit lại vùng vừa test, không tạo trùng ticket; lệnh chết giữa chừng thì gõ lại để làm tiếp.

```
/agentflow:audit-improve                    # mọi tính năng còn việc: xác minh → chưa audit → đổi code
/agentflow:audit-improve --feature payment  # trọn một tính năng (tên ở bảng Tính năng của issue chiến dịch)
```

Lệnh trống bỏ qua tính năng còn ticket mở (đang sửa) và tính năng đã đạt. `--feature` chạy cả khi tính năng còn ticket mở. Ở `clarify.task: ask`, lệnh trình danh sách tính năng sẽ chạy và hỏi bạn **một lần** lúc đầu; sau đó chạy tới hết, không dừng hỏi.

| Lăng kính | Vai | Soát gì |
|---|---|---|
| `qa` | Tester automation | Lỗi chức năng, sai quyền, dữ liệu lộ chéo theo role; lỗi hiển thị thấy rõ; độ phủ + độ vững của flow (id chết, `optional`/`retry` che lỗi, chọn bằng chữ, chờ cứng…); flow thăm dò đã pass thì đề xuất giữ lại làm regression |
| `ux` | Expert UI/UX designer | Thứ bậc thị giác, nhịp/lưới, nhất quán component và token, trạng thái (loading/rỗng/lỗi), form, điều hướng, tiếp cận (tương phản, vùng chạm, nhãn), dark mode, dấu tiếng Việt; **mức production**: dấu vết prototype, design system, icon, asset, minh hoạ, nhận diện app (icon, splash, favicon), chữ chưa dịch hay trộn ngôn ngữ, so với hệ thiết kế trong code, chuẩn nền tảng (HIG, Material, WCAG) và app cùng lĩnh vực (`audit.benchmarks`); **sáng kiến đẹp hơn** chỉ dùng token/component sẵn có |
| `product` | Expert Product development | Ma sát của từng role trên lần đi thật (số bước, chờ, ngõ cụt), vòng giá trị, niềm tin, đo lường còn thiếu; ý tưởng ba tầm có JTBD, giả thuyết, RICE, Kano |
| `arch` | Expert engineering | **Nguyên nhân gốc** (`path:line`) của lỗi qa thấy, quyền chỉ kiểm ở client/thiếu kiểm chủ sở hữu, hotspot, phụ thuộc vòng, nuốt lỗi, N+1, CI thiếu check |

`qa` test trên staging + thiết bị khi có (thiếu `staging.url`, `maestro` hay thiết bị thì phần đó chỉ soát tĩnh). `ux`, `product`, `arch` đọc bằng chứng qa để lại. Tính năng không có màn chỉ chạy `qa` + `arch`; lượt xác minh sau khi ticket đóng chỉ chạy `qa`.

**Bạn nhận được**: ticket ở **Backlog**, mỗi ticket có bằng chứng (ảnh + state, log, flow tái hiện, `path:line`).
- **Gom theo mục tiêu người dùng**: các mục cùng hành trình, cùng màn hay cùng nguyên nhân gốc thành một **issue cha** (Vấn đề và mục tiêu, Bằng chứng, Ngoài phạm vi, danh sách việc con) với **2–5 sub-issue**. Mỗi sub 1–10 AC theo chuẩn `/agentflow:task`; cả nhóm vừa **một PR** (tổng effort ≤ 6 điểm, S=1 · M=2 · L=4). Mục lẻ thành ticket riêng.
- Code kiểm format trước khi tạo (`agentflow-audit tickets`): `ac-lint`, số sub, cỡ nhóm, mỗi mục cao/vừa nằm đúng một ticket hoặc có lý do không lên (trùng issue mở…). Biên tập lỗi thì mỗi mục cao/vừa thành một ticket riêng.
- Mục thấp không cùng nhóm với mục nào chỉ vào Sổ phát hiện.
- Priority theo mức độ, Size theo effort (không bao giờ option cuối). Ticket cấp trên là sub-issue của issue chiến dịch. Kéo issue cha sang Ready là làm cả nhóm trong một PR, một lượt test, một QC; hoàn thiện ticket trước khi kéo: `/agentflow:task #n`.

Body issue chiến dịch giữ:
- **Tính năng**: trạng thái (`chờ` → `đang sửa` → `xác minh` → `đạt`, `đổi code` khi file của nó đổi), lần audit, mức **Prototype** · **Beta** · **Production**, ticket.
- **Bản đồ phủ**: vùng × role. `✓` đạt · `✗ #n` lỗi (ticket) · `⛔` bị chặn đúng quyền · `·` chưa test · `—` không áp dụng. Cột Mức giữ tới lần vùng được test lại.
- **Sổ phát hiện**: lần chạy sau đọc lại để không tạo trùng và báo tái phát.

Cấu hình trong khối `improve` của `agentflow.yaml`:

- `improve.wip` (mặc định 3): số ticket cấp trên của chiến dịch chạy pipeline cùng lúc, cũng là số PR bạn phải QC/merge.
- `improve.auto_ready`: **bạn bật** để ticket khớp luật tự sang Ready, agent nhận ngay (comment `[AF:SPEC] auto-ready`). Luật mặc định:
  - Bug sev cao/vừa, effort S/M; issue cha đi khi mọi sub đều khớp;
  - không chạm auth, quyền, thanh toán, migration, xoá dữ liệu, admin;
  - AC qua `ac-lint`; có label nền tảng.

  Tắt (mặc định) thì mọi ticket chờ bạn kéo.
- `improve.features` gom thêm đoạn route/nhóm API vào một tính năng. `improve.max_areas`, `improve.lenses`, `improve.max_findings` chỉnh phạm vi mỗi tính năng.

**SA/DEV**: lệnh không chạy SA/DEV. Ticket nó đưa vào Ready do [loop](#loop-agentflow-autorun) nhận; loop chưa cài thì báo cáo cuối nhắc lệnh cài.

**Chuẩn bị**: tài khoản test cho từng role trong `staging.notes` (key `E2E_<ROLE>_EMAIL`…; role thiếu tài khoản thì lệnh chỉ đúng key cần thêm), thiết bị/simulator nếu muốn test mobile. Audit chỉ đọc repo và GitHub, không thanh toán/gửi thật trên staging. Dữ liệu nó tự tạo có tiền tố `af-audit-` và được dọn. Nó phải chờ khi DEV đang giữ thiết bị.

**Chi phí**: mỗi tính năng tối đa năm agent Opus (qa, ux, product, arch, biên tập); qa lâu nhất (build app, chạy ≤ 25 flow, ≤ 40 ảnh), ux đọc ≤ 40 ảnh. Lệnh trống chạy lần lượt mọi tính năng còn việc nên có thể kéo dài nhiều giờ: máy phải thức. Không có trần ngân sách; muốn dừng thì ngắt session, lần sau gõ lại lệnh là làm tiếp. Chạy song song với `agentflow-autorun` hay `/agentflow:do` được: mỗi ticket chỉ một session giữ (claim).

Lệnh làm gì bên trong: [`ARCHITECTURE.md` §9](ARCHITECTURE.md#9-agentflowaudit-improve-bên-trong).

## Token GitHub và secret

**Token GitHub là token của `gh`** (`$GH_TOKEN`, `$GITHUB_TOKEN`, rồi `gh auth token` — đúng thứ tự của `gh`), dùng chung cho script và GitHub MCP. `agentflow-board whoami` in đúng lệnh cần chạy: `gh auth login -h github.com -s <mọi scope>` hoặc `gh auth refresh -h github.com -s <scope thiếu>`. GitHub không cấp đủ qua `gh` thì tạo classic token theo link `whoami` in (ô tick sẵn) rồi `gh auth login -h github.com --with-token`.

MCP lấy token qua `headersHelper` (`scripts/mcp-headers.py`) mỗi lần connect: đổi tài khoản hoặc thêm scope bằng `gh auth login` / `gh auth refresh` → `/mcp` → `plugin:agentflow:github` → **Reconnect**, không cần restart.

Secret còn lại của plugin (Telegram) nằm trong block `env` của **`.claude/settings.local.json`** của từng repo (gitignored — init kiểm trước). Ghi bằng tool đi kèm để value không bao giờ hiện ra (guard chặn agent Read/Edit file này):

```bash
read -s T && printf '%s\n' "$T" | agentflow-settings set-secret TELEGRAM_BOT_TOKEN   # tương tự TELEGRAM_CHAT_ID
agentflow-settings show                                                             # cây key, value bị che
```

Giá trị vừa ghi có hiệu lực ngay, không cần restart Claude Code. Lệnh cần secret trong `env` chạy qua `agentflow-settings exec -- <lệnh>`: giá trị trong file đè lên env cũ của session và không hiện ra transcript. Bật Telegram thì init chỉ xong khi file có cặp `TELEGRAM_*`; `/agentflow:doctor` báo ✗ khi thiếu.

Plugin không đọc `env.GITHUB_TOKEN` / `env.GH_TOKEN` trong file này, nhưng Claude Code đưa chúng vào env của session nên chúng thắng tài khoản `gh` — `/agentflow:doctor` báo ⚠ khi có (`agentflow-settings unset GITHUB_TOKEN` để xoá).

App id và tài khoản test của staging **không** nằm trong `env`: chúng ở secret folder `staging.notes` (xem [Staging](#staging)).

## Loop: `agentflow-autorun`

AgentFlow có **một** cơ chế chạy hàng đợi: code đọc board, nhận **lần lượt từng ticket**, và mỗi ticket chạy trong **một session `claude -p` mới**. Không session nào ôm nhiều ticket, nên context không phình từ ticket này sang ticket khác; board không có việc thì không tốn token. `/loop` không chạy AgentFlow (guard chặn): một session ôm mọi nhịp sẽ phình dần.

```bash
! agentflow-autorun schedule install --every 15     # bạn tự cài: launchd, mỗi 15 phút và khi đăng nhập
! agentflow-autorun schedule status                 # đã cài chưa, ticket chờ thử lại, 12 dòng log cuối
! agentflow-autorun schedule uninstall
agentflow-autorun wake                              # xem thử: việc loop sẽ làm, theo thứ tự (không tốn token)
agentflow-autorun watch --every 15                  # Linux / không launchd: chạy tiền cảnh (tmux)
```

Một nhịp:

1. **Đọc board bằng code** (`wake`, vài giây, 0 token): việc dở trước (góp ý trên PR → QC người fail → chốt / SA gỡ / verify → DEV làm tiếp), rồi Ready theo Priority (DEV nhận việc đã thiết kế trước khi SA thiết kế việc mới), rồi số issue. Ticket chỉ chờ bạn (QC tay, merge, `needs-info`) không đánh thức nhịp.
2. **Việc chỉ cần ghi, làm bằng code** (không mở session): PR đã merge → Done; PR đóng mà chưa merge → `blocked`; QC tay pass → Ready to Merge; issue đang chờ đã đóng → gỡ `needs-info`; flow staging xanh trên head, không có màn → chốt (`agentflow-board finalize`, sang In QC thì phát bản cho QC).
3. **Preflight** (push được không) bằng code; hỏng ⇒ không mở session, ping Telegram một lần.
4. **Một session mới cho ticket đầu hàng**: `/agentflow:do #n --tick`, đi chain của ticket đó tới cổng của bạn, hoặc tới khi DEV giao flow cho staging. Xong, đọc lại board rồi ticket kế, tối đa `--max-sessions` (10) mỗi nhịp; chỉ một session chạy một lúc.
5. **Chờ flow staging bằng code**: trong lúc flow của ticket A chạy, loop làm ticket kế; flow xong thì A được chốt bằng code, hoặc có session DEV verify riêng trước mọi ticket mới.

Session không đổi gì trên ticket của nó ⇒ ticket đó chờ `--retry` phút (60) hoặc tới khi nó đổi (bạn trả lời, PR có góp ý); loop làm tiếp ticket khác.

Mỗi ticket chỉ một session Claude giữ một lúc (**claim**): bạn gõ `/agentflow:do #42` trong lúc lịch đang chạy thì nhịp nền bỏ qua #42, và ngược lại (guard chặn spawn và `transition` của session khác, báo `[AF:claim]`). Claim hết khi agent trả `RESULT`, khi session đó tắt, hoặc sau 6 giờ; `agentflow-autorun claims` liệt kê.

Lịch chạy không người nên cần quyền chạy sẵn (`--permission-mode`, mặc định `auto`; allow rule ở mục dưới); hook của plugin vẫn chặn merge, force-push, secret. `--max-budget-usd` đặt trần mỗi session. Máy phải thức. Plugin cập nhật thì lịch tự dùng bản mới Claude Code cài cho repo (`--plugin-dir` để ghim một thư mục). Log: `~/.claude/agentflow/autorun-<repo>.log`.

## Chạy không cần bạn

`/agentflow:init` đề nghị thêm allow rule để loop và subagent không dừng hỏi quyền — `--user` ghi vào `~/.claude/settings.json` cho mọi repo, bỏ `--user` thì chỉ `.claude/settings.local.json` của repo này. Plugin không tự cấp quyền được: `settings.json` của plugin và `permissionMode` trong frontmatter agent đều bị bỏ qua.

```bash
agentflow-settings allow --user Bash Read Edit Write WebFetch WebSearch Skill mcp__plugin_agentflow_github mcp__plugin_agentflow_figma
```

`permissions.defaultMode: "bypassPermissions"` trong settings của project **không có tác dụng**: Claude Code (đo trên 2.1.317) bỏ qua nó và chạy ở `default`, nên mọi tool chưa có trong allow list (vd tool của GitHub MCP) đều dừng hỏi. Muốn bypass hẳn thì mở bằng `claude --permission-mode bypassPermissions`. `/agentflow:doctor` báo ⚠ khi allow list thiếu rule.

Khi đó lớp chặn là **hook guard** của plugin: luôn chạy, kể cả bypass, chặn merge/approve PR, force-push, xoá nhánh remote, xoá repo/package, push nhánh protected, đọc/in secret… Guard là best-effort, không phải ranh giới bảo mật tuyệt đối: bật branch protection cho base nếu gói GitHub của bạn có (`/agentflow:doctor` báo khi base chưa bật). Guard chặn gì và giới hạn của nó: [`ARCHITECTURE.md` §12](ARCHITECTURE.md#12-lớp-an-toàn).

## Tự học

Agent tự ghi friction vào journal (`~/.claude/agentflow/journal.jsonl`) mỗi khi review/QC fail mà lẽ ra tự bắt được, call phải thử lại, bạn sửa convention, phải tự dò lệnh check… `/agentflow:status --metrics` cho thấy chỗ đau. Khi muốn plugin học, chạy `/agentflow:learn` (thêm bài học của bạn nếu có): lệnh đề xuất ≤ 5 diff nhỏ vào source plugin, **bạn duyệt rồi mới ghi**, sau đó bump version và chạy validate + unit test. Máy không giữ source plugin thì lệnh dừng và đề nghị gửi bài học qua issue/PR.

## Khi có lỗi

| Triệu chứng | Làm gì |
|---|---|
| Bất cứ lỗi cấu hình nào | `/agentflow:doctor` — chỉ cách sửa từng dòng ✗/⚠ |
| Thiếu scope, sai tài khoản GitHub | `agentflow-board whoami`, rồi Reconnect MCP (xem [Token GitHub và secret](#token-github-và-secret)) |
| Loop dừng hỏi quyền | Thêm allow rule (xem [Chạy không cần bạn](#chạy-không-cần-bạn)) |
| Ticket đứng yên | Xem label: `blocked` / `needs-info` → trả lời rồi bỏ label (xem [Việc của bạn trên board](#việc-của-bạn-trên-board)) |
| Staging lệch master nhiều (code chưa đạt của ticket khác) | Tự reset nhánh staging — agent chỉ merge dồn, không bao giờ reset |
| `blocked` vì cần wipe staging mà ticket khác đang In QC | Chờ QC xong rồi bỏ label, hoặc tự dispatch có wipe |
| Workflow staging vẫn chạy khi push | Bỏ trigger `on: push` khỏi workflow (doctor liệt kê) |

## Tài liệu khác

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — bên trong chạy thế nào: vai, vòng đời ticket, git, staging, test, guard, thành phần.
- [`DESIGN-NOTES.md`](DESIGN-NOTES.md) — mục tiêu, Non-goals, giới hạn đã biết.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — phát triển plugin, test, quy ước.
- [`PRIVACY.md`](PRIVACY.md) — dữ liệu đi đâu.
