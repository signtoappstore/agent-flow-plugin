# AgentFlow

Plugin Claude Code biến một repo GitHub thành **team agent có kỷ luật**, tự chạy ticket trên GitHub Projects board **tới cổng của con người**:

| Vai | Làm gì cho bạn |
|---|---|
| **PO** | Hỏi bạn tới khi ticket đủ để agent làm xong mà không phải đoán. Không code |
| **SA** | Chặn ticket chưa đủ, chọn giải pháp hợp stack, viết cho DEV một **hợp đồng kiểm được**; vào gỡ khi DEV kẹt. Không review code |
| **DEV** | Code theo hợp đồng, viết flow automation (Maestro), deploy staging, chạy flow, tự sửa tới khi pass |
| **Audit** | Kiểm thử sản phẩm theo từng tính năng và role, biến phát hiện thành ticket có bằng chứng, xác minh lại khi sửa xong |

Bạn chỉ làm ba việc: **chốt việc** (đưa ticket Backlog → Ready), **QC tay** khi PR cần, và **merge**.

> Tài liệu này nói **cách dùng**. Bên trong chạy thế nào: [`ARCHITECTURE.md`](ARCHITECTURE.md). Mục tiêu, bất biến và giới hạn: [`DESIGN-NOTES.md`](DESIGN-NOTES.md).

## Yêu cầu

| Thứ | Ghi chú |
|---|---|
| Claude Code ≥ 2.1.295 | plugin dùng skills, `bin/`, hooks `onFailure` (đã test trên 2.1.314) |
| `git`, `python3` ≥ 3.9, `jq` | `jq` cho `/agentflow:learn` và init |
| Nhánh staging + pipeline | Deploy staging phải báo check về commit (GitHub Actions hoặc CI ngoài có commit status). Xem [Staging](#staging) |
| GitHub CLI `gh` đã đăng nhập, token **full scope** | Mọi scope của classic token trừ `delete_repo`, `admin:enterprise`; thiếu scope nào thì `/agentflow:doctor` ✗. Xem [Token GitHub và secret](#token-github-và-secret) |
| Maestro (khuyến nghị) | DEV test UI mobile và web như người dùng: `curl -fsSL https://get.maestro.mobile.dev \| bash`, `maestro` phải nằm trong PATH; mobile cần emulator/simulator đang chạy, hoặc `e2e_lanes` ≥ 2. Plugin tự nối MCP của Maestro (`/mcp` → maestro), chỉ khởi động khi agent gọi tới |
| `ffmpeg` (tuỳ chọn) | `/agentflow:audit-improve` cắt video chuyển động thành tấm khung hình và đo từng quãng chuyển động: `brew install ffmpeg`. Thiếu thì chỉ có video |
| Claude in Chrome (khuyến nghị cho web) | Extension trên Chrome của **máy chạy agent**, cùng tài khoản claude.ai với Claude Code; bật bằng `/chrome` hoặc `claude --chrome`. Xem [Chrome của máy](#chrome-của-máy) |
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

`/agentflow:init` là wizard: kiểm token + scope, link board có sẵn (map cột, thêm cột thiếu mà **không mất card**) hoặc tạo board theo preset, tạo label, issue type, issue form + PR template, đọc convention git + lệnh check từ repo, cấu hình Figma, Telegram, people, permission mode, rồi smoke test. Kết quả là `agentflow.yaml` ở root repo (commit được, không chứa secret).

**Nâng plugin**: `claude plugin marketplace update` + `claude plugin update agentflow@agent-flow-plugins` + restart, rồi `/agentflow:doctor` ở mỗi repo. Plugin chỉ chạy theo bản mới nhất, không đọc config hay ticket theo cách của bản trước — repo đổi theo plugin:

- `schema` lệch ⇒ chạy lại `/agentflow:init`.
- `key lạ` ⇒ xoá khỏi `agentflow.yaml`.
- Ticket đang dở bị đánh `stuck` ⇒ đóng, hoặc gỡ `agentflow` + `blocked` rồi kéo về Ready.

## Bắt đầu nhanh

1. `/agentflow:init` rồi `/agentflow:doctor` — mọi dòng ✓.
2. `/agentflow:task <mô tả>` — PO hỏi tới khi ticket đủ, ghi vào **Backlog**, đạt cổng Ready thì hỏi bạn chuyển **Ready**.
3. `/agentflow:do #n` — chạy một ticket tới cổng của bạn. Cả hàng đợi: [`agentflow-autorun`](#loop-agentflow-autorun).
4. PR có mục **QC tay** → ticket ở **In QC**: bạn test, tick, kéo card. Không có → thẳng **Ready to Merge**.
5. Bạn merge.

## Lệnh

| Lệnh | Việc |
|---|---|
| `/agentflow:init` | Wizard cài đặt cho repo ([Cài đặt](#cài-đặt)) |
| `/agentflow:task <mô tả>` · `#n` | Viết ticket mới, hoặc hoàn thiện ticket có sẵn ([chi tiết](#viết-ticket-agentflowtask)) |
| `/agentflow:do #n` | Chạy **một** ticket tới cổng của bạn ([chi tiết](#chạy-một-ticket-agentflowdo)) |
| `! agentflow-autorun start` · `stop` | Loop nền chạy cả hàng đợi, từng ticket một. Là lệnh shell, không phải slash command ([chi tiết](#loop-agentflow-autorun)) |
| `/agentflow:audit-improve` | Kiểm thử và đề xuất cải tiến theo từng tính năng ([chi tiết](#kiểm-thử-và-cải-tiến-agentflowaudit-improve)) |
| `/agentflow:status` | Đếm theo stage, việc chờ người, bất thường. `--metrics`: cycle time, first-pass yield, aging, token + phút agent mỗi ticket/bước, thống kê journal |
| `/agentflow:doctor` | Kiểm config, token, board, MCP, hook, loop, độ dài `CLAUDE.md` — chỉ cách sửa từng lỗi |
| `/agentflow:learn [bài học]` | Biến friction thành diff nhỏ vào plugin, bạn duyệt rồi mới ghi ([Tự học](#tự-học)) |

Lệnh chỉ chạy khi bạn gõ, không tự kích hoạt bằng ngôn ngữ tự nhiên. Agent của plugin cũng chỉ chạy trong một lệnh `/agentflow:*`: sau `/goal`, `/loop`, lệnh khác hay `/clear` thì flow đóng. Riêng workflow staging (`agentflow-board workflows|dispatch|rerun|cancel`) chạy được trong mọi session của repo, vẫn chỉ trên nhánh staging và workflow khai trong `staging.workflows`.

### Viết ticket: `/agentflow:task`

- **PO hỏi lần lượt**: vấn đề → mục tiêu → người dùng → phạm vi → tiêu chí nghiệm thu (AC) → luật nghiệp vụ, trường hợp biên → hành vi không đổi. Mọi ý trong ticket do bạn nói hoặc xác nhận; bạn nói bằng giải pháp thì PO hỏi ngược ra nhu cầu.
- **PO nắm sản phẩm** qua tài liệu thiết kế (`design.repo`), Figma, ảnh, issue mở (tìm trùng), không đọc code. Trước khi trình bản nháp, SA soát nó với code đang chạy, giới hạn nền tảng, luật repo và ticket mở khác; điểm nào lệch thì hỏi bạn ngay.
- **Chuẩn AC**: ≤ 10 dòng, mỗi dòng một hành vi `Khi …, thì …`, kết quả cụ thể (chữ hiển thị chính xác), không từ mơ hồ, phủ lỗi/rỗng/loading/nhập sai/quyền (hoặc `Không áp dụng — lý do`).
- **Ticket có màn**: PO đề xuất AC cho luồng (bước tới giá trị đầu, hoàn tác, xác nhận, phí trước bước chốt…) theo [bộ nguyên lý UX](references/ux.md); chỉ ý bạn chọn mới vào ticket.
- **Việc lớn hay nhiều việc**: bạn chọn một ticket, issue cha + sub-issue, hay các ticket độc lập. Issue cha làm chung một PR (cha sang Ready khi mọi sub đạt cổng) hoặc giao từng sub (cha ở Backlog).
- **Cổng Ready**: AC qua lint và phán được đúng/sai, có Priority, Size, label nền tảng, assignee, milestone nếu repo có. Đạt thì PO hỏi bạn chuyển Ready, rồi hỏi chạy `/agentflow:do`.
- `#n` nhận issue ở Backlog, hoặc ở Ready khi DEV chưa nhận (kể cả `needs-info`).

### Chạy một ticket: `/agentflow:do`

SA viết hợp đồng → DEV code + flow, deploy staging, chạy flow → flow xanh và đủ đối chiếu hợp đồng thì chốt. Flow fail thì DEV tự sửa; kẹt thì SA gỡ, DEV thêm một vòng, vẫn fail mới `blocked`.

- **Issue cha** = mọi sub-issue chung một PR, một lượt test, một lượt QC. Cha ở Backlog: lệnh đề xuất gộp, bạn chọn. Gõ số của sub thuộc nhóm đang chạy thì lệnh chỉ sang cha.
- **Ticket làm dở**: lệnh in **Nhận lại #n** (dừng ở đâu, dùng lại được gì, base đi bao xa, bước sẽ chạy) rồi chỉ chạy phần còn thiếu. Conflict với base thì DEV tự gỡ; ở In QC / Ready to Merge thì hỏi bạn trước.
- **Ticket Done mở lại** thành lượt mới: PR mới, SA thiết kế phần còn thiếu.
- **Cờ**: `--auto` / `--ask` bật, tắt [autopilot](#autopilot-theo-ticket) của ticket; `--model sonnet|opus` đổi model DEV của ticket.

## Việc của bạn trên board

Agent dùng token của bạn, nên comment của agent mang tiền tố `[AF:ROLE]` để bạn phân biệt. Ticket chờ bạn luôn mang một label hoặc nằm ở một cột của người:

| Bạn thấy | Nghĩa là | Bạn làm |
|---|---|---|
| `/agentflow:task` hỏi chuyển Ready | Ticket đạt cổng Ready | Xác nhận, hoặc tự kéo card Backlog → Ready |
| `[AF:SA] ?` + `needs-info`, ticket ở Ready | SA thấy ticket chưa đủ | Sửa bằng `/agentflow:task #n` rồi bỏ label |
| `[AF:SA] options` + `needs-info` | `/agentflow:do` dừng giữa cổng chọn phương án | Gõ lại `/agentflow:do #n` để chọn, hoặc trả lời `1A 2B` (`OK` = theo mọi đề xuất; `AUTO` = như `OK` và bật autopilot) rồi bỏ label; điểm chưa trả lời theo đề xuất |
| `[AF:SA] design` "Xác nhận: bỏ label" + `needs-info` | `/agentflow:do` dừng ở bước xác nhận **0. Sẽ thực hiện** | Bỏ label = xác nhận; muốn sửa thì comment trước khi bỏ label |
| `[AF:DEV] blocked` + `blocked` | Flow vẫn fail sau khi SA đã gỡ, hoặc lỗi hạ tầng / ticket khác | Đọc lỗi từng test case (bước, kỳ vọng/thực tế, bằng chứng, nghi vấn `file:line`), xử lý, bỏ label |
| `[AF:SYS] stuck` + `blocked` | Agent chạy mà ticket không tiến triển, hoặc code không chốt được (vd một flow regression đã đỏ sẵn trên staging) | Đọc lý do trong comment, xử lý, bỏ label |
| `[AF:SYS] escalated` + `blocked` | QC người fail quá `run.max_qc_rounds` lần | Góp ý hướng đi rồi bỏ label (số vòng đếm lại) |
| **In QC** + `qc-manual` | PR còn mục QC tay; có bản build cho QC thì `[AF:SYS] qc-build` mention `people.qc` | Pass: tick + kéo card sang Ready to Merge. Fail: gắn `qc-failed` + comment → DEV tái hiện bằng flow, sửa trước việc mới |
| **Ready to Merge** | Flow xanh trên head, đủ đối chiếu hợp đồng (bảng trong PR). **Chưa ai review code**: lần bạn đọc lúc merge là lần soát code duy nhất | Merge → Done |
| PR `fix/staging-…` (draft) + `[AF:DEV] staging-fix` | DEV sửa pipeline staging đỏ do code/config đã có trên base | Review rồi merge vào base |

**Góp ý trên PR** đưa ticket về In Progress (PR về draft): comment trên dòng code hoặc Request changes (ở In Review, In QC, Ready to Merge), gắn `changes-requested` (ở Ready to Merge). DEV xét từng góp ý: hợp lý thì sửa, không thì trả lời lý do trong thread; bạn vẫn giữ ý thì DEV làm theo. Comment thường chỉ được đọc kèm, không kéo ticket về. Bạn tự resolve thread.

**Mục Kiểm chứng lại của PR**: *QC tay* chặn merge (case không tự động được); *Đề xuất kiểm chứng thêm* không chặn (vùng rủi ro mà flow không phủ).

Kéo card qua `changes-requested` thì gỡ luôn label đó, không thì mỗi lượt loop đưa ticket về DEV.

## Cấu hình `agentflow.yaml`

Tên cột, label, nhánh, lệnh check của từng repo nằm trong `agentflow.yaml`. `/agentflow:init` điền file, mọi key có chú thích ngay trong [file mẫu](agentflow.yaml), `/agentflow:doctor` kiểm. Các phần bạn hay chỉnh:

### Luật riêng của repo: `CLAUDE.md`, skill, lệnh

Plugin giữ **quy trình** và chuẩn kỹ thuật chung. Cách code và test **của riêng repo** viết ở repo; luật của repo thắng chuẩn chung của plugin. Câu nào sang repo khác mà sai thì để ở repo:

| Nội dung | Để ở đâu |
|---|---|
| Luật ngắn cho mọi task, bản đồ + path tới tài liệu | `CLAUDE.md` root và từng surface. Agent nạp nguyên file mỗi lần chạy: giữ ngắn (`doctor` báo file trên 12k ký tự), mô tả tính năng để ở README/docs của module |
| Khuôn code, cấu trúc thư mục, ví dụ, lỗi hay lặp | Skill mỗi surface, vd `.claude/skills/web-feature/SKILL.md` |
| Cách viết flow của app: selector, subflow đăng nhập, mẹo thiết bị | Skill về test, vd `.claude/skills/e2e-flow/SKILL.md` |
| Lệnh `check`, `test`, `install`, thư mục flow | `surfaces.<key>` trong `agentflow.yaml` |

- SA và DEV đọc skill khớp vùng ticket chạm trước khi thiết kế và code: đặt tên theo surface, `description` nói rõ skill dùng cho thư mục nào.
- Agent đọc luật từ `origin`, không từ checkout của bạn: `CLAUDE.md` và skill phải được push lên `git.base`.
- Skill không định nghĩa lại quy trình của plugin (đỏ trước, deploy, số flow regression, chốt). Nhất là flow của ticket phải chạy qua `agentflow-e2e`: chỉ lượt chạy đó được tính khi chốt ticket.

### Board và nền tảng

- `board.status` map stage của plugin sang **tên cột thật** của board (khớp từng ký tự). Đổi tên cột trên GitHub thì sửa luôn ở đây.
- **Nền tảng** (mobile, web, backend) là label `labels.platform`, một ticket gắn được nhiều label: PO chốt theo nơi người dùng dùng; SA thêm khi thiết kế chạm nền tảng khác (thường là backend).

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

| Key | Cần biết |
|---|---|
| `branch` | Bắt buộc, khác `git.base`. Chỉ để build test: DEV merge dồn `git.base` và nhánh ticket vào đó, không bao giờ reset |
| `url` | Cho flow web và test API; trống thì các case đó thành mục QC tay |
| `notes` | Secret folder (gitignored) chứa app id và tài khoản test, không nằm trong `forbidden`. Tài khoản theo role đặt key `E2E_<ROLE>_EMAIL`… để `/agentflow:audit-improve` tìm được |
| `workflows` | Workflow agent **được phép** chạy trên staging, mỗi file cần trigger `workflow_dispatch` và không nên còn trigger push. Agent đọc các ô (input boolean + mô tả) rồi **tự chọn, không hỏi bạn**: mô tả ô rõ thì chọn đúng. Repo deploy bằng CI tự chạy khi push (Vercel, CircleCI…) thì để trống |
| `ops` | Lệnh **bạn** khai để agent tự cứu staging (`health`, `restart`, `seed` là tên agent tìm). Chạy từ root repo với `env` của `.claude/settings.local.json`, mỗi lệnh dưới 160 giây (lệnh dài tự chạy nền), output che secret |

- **Xoá dữ liệu**: ô wipe được nhận ra theo tên hay mô tả kiểu wipe, drop, xoá — đặt tên lạ thì không được bảo vệ. Agent chỉ wipe khi ticket cần dữ liệu sạch, không bao giờ khi ticket khác đang In QC.
- **Mobile**: `surfaces.<key>.install` là lệnh build + cài bản trỏ server staging lên emulator/simulator; agent không build mobile trên CI để chạy flow.
- **Chạy nhiều Chrome/simulator**: `surfaces.<key>.e2e_lanes` là số máy chạy flow cùng lúc. Web để trống thì tự tính theo CPU. Staging giới hạn request theo IP (flow đỏ vì 429) thì khai `staging.lanes`: trần chung cho mọi surface và ticket trên máy. Mobile đặt 2 trở lên (tối đa 5) thì chạy trên simulator iOS của dự án, `install` phải cài lên `$AF_DEVICE` và bỏ bước build khi có `AF_BUILT`. Mỗi role một tài khoản là chạy song song được theo role; muốn chia cả flow của một role thì khai thêm bộ tài khoản, mỗi bộ một file env trong `staging.notes`.
- **Simulator theo dự án**: mỗi repo có bộ máy riêng mang tên repo, `<repo>-1` … `<repo>-5` (repo `shop` dùng `shop-1` … `shop-5`), chung cho mọi worktree và mọi lượt test của repo đó. Plugin dùng lại máy có sẵn, chỉ tạo khi chưa đủ, chạy xong thì tắt chứ không xoá. Có sẵn simulator thì đổi tên (`xcrun simctl rename <udid> shop-1`) là plugin dùng luôn; hoa thường và chữ `s` cuối tên repo không tính, `microservice-1` là máy của repo `microservices`. Máy bạn tự bật thì plugin không lấy và không tắt. Script riêng của repo có lái simulator thì đứng trong repo mà mượn bằng `agentflow-e2e lend -- <lệnh>` (udid ở `$AF_DEVICE`) thay cho `xcrun simctl create`; script cần giữ nhiều máy thì chạy `lend` không kèm lệnh, đọc `{"device": "<udid>"}` ở stdout và đóng stdin của nó khi dùng xong.
- **Đăng nhập một lần**: các flow cùng tài khoản chạy nối nhau và dùng chung phiên. Subflow đăng nhập phải xem phiên đang mở (vd email ở màn hồ sơ) và chỉ gõ khi khác tài khoản; flow không đăng xuất ở cuối. `/agentflow:audit-improve` chỉ ra flow và subflow chưa làm vậy (`relogin`).
- **Staging lỗi không do ticket** thì DEV tự gỡ (dữ liệu test, server sập, pipeline đỏ), ghi `[AF:DEV] staging-fix` trên issue và không tính vòng sửa. Vẫn `blocked` chờ bạn khi thiếu thứ agent không có: billing GitHub Actions, secret, tài khoản Apple/Google, OTP, máy tắt mà `ops` không cứu được.

Cơ chế dispatch, bỏ qua deploy, wipe, tự gỡ: [`ARCHITECTURE.md` §6](ARCHITECTURE.md#6-staging-và-pipeline).

### Chrome của máy

Agent dùng Chrome bạn đang mở (với phiên đăng nhập sẵn có) để xem UI lúc code trên `localhost`, lấy element id, debug flow web fail bằng console và network, và cấu hình trên trang web ticket cần. Pass/fail vẫn do flow Maestro.

- Bật một lần: cài extension, `/chrome` → bật mặc định. Loop tự mở session với `--chrome`. Không có Chrome thì agent làm tiếp bằng flow và log.
- Agent chỉ dùng Chrome của chính máy đang chạy: nó mở một trang `127.0.0.1` có mã ngẫu nhiên (`agentflow-e2e here`), Chrome nào không hiện đúng mã thì bỏ.
- Agent thấy mọi trang bạn đã đăng nhập ở profile đó: nên cài extension ở một profile riêng cho test. Gặp màn đăng nhập, OTP, CAPTCHA thì nó không gõ mật khẩu.

### Làm rõ yêu cầu: auto · ask

Hai cổng, mỗi cổng một chế độ; thiếu key thì **ask**:

| | auto | ask |
|---|---|---|
| `clarify.task` (`/agentflow:task`) | Agent tự chọn phương án hợp tài liệu và hành vi đang chạy nhất, ghi căn cứ vào section **Giả định (agent tự chọn)**. Vẫn hỏi bạn trước khi chuyển Ready | Hỏi bạn từng điểm mở kèm được/mất, rồi in **Sẽ thực hiện** để bạn xác nhận trước khi ghi lên GitHub |
| `clarify.implement` (trước khi DEV code) | SA tự chọn giải pháp và quyết điểm mơ hồ, ghi `mơ hồ → đã chọn → căn cứ` trong `[AF:SA] design` | Khi bạn chạy `/agentflow:do`: SA đưa ≤ 4 điểm cần chọn. Chọn mọi đề xuất là xác nhận luôn; chọn khác thì bạn xác nhận **Sẽ thực hiện** trước khi DEV bắt đầu |

Loop `agentflow-autorun` luôn tự quyết như auto. Ticket chưa đạt chuẩn (thiếu AC, AC mơ hồ hay mâu thuẫn…) bị chặn ở cả hai chế độ; ticket [autopilot](#autopilot-theo-ticket) thì agent tự sửa AC rồi làm.

#### Autopilot theo ticket

Chọn **"Tự quyết theo đề xuất"** ở bất kỳ câu hỏi nào về ticket, trả lời `AUTO` dưới `[AF:SA] options`, hoặc gõ `/agentflow:do #n --auto`: từ đó agent tự quyết mọi cổng còn lại **của riêng ticket đó** như thể bạn luôn chọn đề xuất — chọn phương án, bỏ bước xác nhận, viết lại AC chưa đạt (kèm mục Giả định), tự chuyển Ready rồi chạy, tự chạy tiếp khi issue chặn nó đóng. Mỗi quyết định ghi một dòng `điểm → chọn — căn cứ` để bạn soát sau. Tắt: `/agentflow:do #n --ask`.

Autopilot vẫn dừng hỏi khi thiếu thứ không suy ra được (secret, OTP, billing, tài khoản, thiết bị thật, sự thật pháp lý/đối tác); QC tay và merge vẫn là của bạn.

#### Autopilot cho cả hàng đợi

`! agentflow-autorun start --auto`: loop bật autopilot cho từng ticket **ngay trước khi làm ticket đó** (ghi `[AF:SYS] decision — AUTO`), nên ticket chưa tới lượt vẫn giữ nguyên cổng.

- Ticket đang chờ `needs-info` được nhận lại **một lần**. Bật rồi mà agent vẫn hỏi thì đó là thứ chỉ bạn có: ticket chờ bạn, loop làm ticket kế.
- Ticket chờ issue khác đóng (bạn chưa merge PR của issue đó) vẫn mang `needs-info`; loop tự gỡ khi issue kia đóng.
- Loop không động vào ticket ở Backlog, ticket `blocked`, ticket assign cho người khác mà agent chưa nhận, và ticket bạn đã tắt bằng `/agentflow:do #n --ask`.
- Xem trước ticket nào sẽ được bật (`"auto": true`): `agentflow-autorun wake --auto`. Loop đang chạy không có `--auto` thì `stop`, chờ dừng rồi `start --auto`.

### Flow regression

Sau mỗi deploy staging, agent chạy flow của ticket + tối đa `run.max_regression` (mặc định 6) flow có sẵn SA chọn; không bao giờ chạy cả suite. Flow UI không chứa path code backend, nên khai `e2e_map` để backend đổi thì flow đúng vùng được chạy lại:

```yaml
e2e_map:
  "backend/services/notification/**": [inbox]     # flow có tags: [inbox] chạy lại khi service notification đổi
```

### Số vòng sửa và model

| Key | Mặc định | Ý nghĩa |
|---|---|---|
| `run.max_test_rounds` | 3 | Vòng DEV tự sửa khi flow fail; hết vòng → SA gỡ, DEV thêm một vòng, vẫn fail → `blocked` |
| `run.max_qc_rounds` | 2 | Số lần QC người fail trước khi escalate (`blocked` + mention PO) |

Model và effort do plugin quyết, không khai trong `agentflow.yaml` ([cách chọn](ARCHITECTURE.md#2-vai)). Session của loop dùng model + effort mặc định của Claude Code trên máy bạn. Đặt `CLAUDE_CODE_EFFORT_LEVEL` (env hay `settings.json`) là đè effort của mọi agent: `doctor` cảnh báo.

## Kiểm thử và cải tiến: `/agentflow:audit-improve`

Lệnh đi qua **từng tính năng** của sản phẩm với ba chuyên gia: frontend chạy flow automation có sẵn và tự lái web, mobile trên staging theo từng role để lấy bằng chứng; design và backend hội chẩn trên bộ bằng chứng đó, tự lấy phần còn thiếu. Mỗi chuyên gia chấm một **checklist cố định**; mỗi phát hiện kèm bằng chứng, cách xác minh, **các phương án và một khuyến nghị**. Agent chính chốt hướng, biên tập gom phát hiện thành ticket ở **Backlog**. Trạng thái nằm ở một **issue chiến dịch** trên GitHub, mỗi tính năng xong là ghi ngay: chạy lại không audit lại vùng vừa test, không tạo trùng ticket; lệnh chết giữa chừng thì gõ lại để làm tiếp.

```
/agentflow:audit-improve                    # mọi tính năng còn việc: xác minh → chưa audit → đổi code
/agentflow:audit-improve --feature payment  # trọn một tính năng (tên ở bảng Tính năng của issue chiến dịch), kể cả khi còn ticket mở
```

Ở `clarify.task: ask`, lệnh trình danh sách tính năng sẽ chạy và hỏi bạn **một lần** lúc đầu, sau đó chạy tới hết.

| Chuyên gia | Vai | Checklist | Lấy bằng chứng bằng |
|---|---|---|---|
| `frontend` | Frontend mobile, web, automation test Maestro | FE1–FE14: chức năng theo role, phân quyền và dữ liệu chéo, state và lỗi, form, điều hướng, hiển thị đa cỡ, hiệu năng cảm nhận, mạng phía client, kiến trúc client, tiếp cận, độ phủ và độ vững của automation, an toàn phía client, quan sát được | Flow có sẵn + flow thăm dò trên staging, Chrome của máy (console, network, LCP/CLS/INP), thiết bị qua Maestro (cây màn hình, ảnh, video), đọc client code |
| `design` | Product development, product design, graphic, motion | PD1–PD14: giá trị theo role, ma sát hành trình, luồng trọn vẹn, niềm tin, giữ chân, đo lường, bố cục, hệ thiết kế, state và phản hồi, tiếp cận và chuẩn nền tảng, chữ, graphic và nhận diện, motion, dấu vết prototype | Bộ bằng chứng của frontend; quay thêm video chuyển động (tấm khung hình + số ms từng quãng), đọc code animation, so với `audit.benchmarks` |
| `backend` | Solution architect, backend microservice | BE1–BE14: ranh giới service, hợp đồng API, phân quyền ở server, kiểm input, nhất quán và giao dịch, chịu lỗi, idempotency, hiệu năng, schema và migration, sự kiện và tác vụ nền, quan sát, cấu hình và triển khai, cấu trúc trong service, kiểm chứng được | Lỗi và log mạng của frontend lần tới `path:line`; radar code; gọi thử API staging (hợp đồng, input sai, độ trễ, gọi lặp); đọc code ở nhánh gốc |

**Mỗi phát hiện** ghi rõ:

- **Cách xác minh**: `tái hiện` (tự làm nó xảy ra trên staging, có file ảnh/video/log) · `code` (chỉ đúng `path:line`) · `suy luận` (chỉ có dấu hiệu gián tiếp). Code kiểm file và dòng đó có thật; mục mức cao không được là suy luận.
- **Phương án và khuyến nghị**: ít nhất hai phương án với lợi, giá, rủi ro, effort, và phương án chuyên gia chọn kèm lý do. Chuyên gia khác có thể chọn phương án khác (ticket ghi rõ ai chọn gì). Agent chính chốt cho mục mức cao và mục còn tranh luận; ticket có `### Phương án`, `### Khuyến nghị`, `### Hướng đã chốt`: muốn hướng khác thì sửa ticket trước khi kéo sang Ready.
- **Motion**: đặc tả bằng chữ (đối tượng, trigger, thời lượng, easing, thứ tự, khi bật giảm chuyển động, token) và danh sách asset cần. Lệnh không viết code animation, không tạo asset.

**Bạn nhận được**

- **Ticket** có bằng chứng (ảnh, video, log, flow tái hiện, `path:line`): các mục cùng mục tiêu người dùng gom thành một issue cha + 2–5 sub vừa **một PR**, mục lẻ thành ticket riêng. Mục mức thấp chỉ vào Sổ phát hiện. Kéo issue cha sang Ready là làm cả nhóm; muốn hoàn thiện trước khi kéo: `/agentflow:task #n`.
- **Issue chiến dịch** với bảng **Tính năng** (trạng thái, mức **Prototype** · **Beta** · **Production**, ticket), bảng **Checklist chuyên gia** (mỗi tính năng: số tiêu chí đạt trên số áp dụng, mã tiêu chí hỏng `✗` và chưa kiểm được `⋯`; so được giữa các lần chạy), **Bản đồ phủ** vùng × role (`✓` đạt · `✗ #n` lỗi · `⛔` bị chặn đúng quyền · `·` chưa test · `—` không áp dụng) và **Sổ phát hiện**. Mỗi lần audit một tính năng thêm một comment liệt kê từng tiêu chí với kết quả, bằng chứng và ticket của tiêu chí hỏng.

Lệnh không chạy SA/DEV: ticket vào Ready do [loop](#loop-agentflow-autorun) nhận.

**Cấu hình** trong khối `improve`:

- `wip` (mặc định 3): số ticket cấp trên của chiến dịch chạy pipeline cùng lúc, cũng là số PR bạn phải QC/merge.
- `auto_ready` (mặc định tắt): bật thì ticket khớp luật tự sang Ready. Luật mặc định: Bug mức cao/vừa, effort S/M, AC qua lint, có label nền tảng, không chạm auth, quyền, thanh toán, migration, xoá dữ liệu, admin; issue cha đi khi mọi sub đều khớp.
- `features` gom thêm đoạn route/nhóm API vào một tính năng; `max_areas`, `experts` (mặc định cả ba), `max_findings` chỉnh phạm vi mỗi tính năng.

**Chuẩn bị**: tài khoản test cho từng role trong `staging.notes` (thiếu role nào lệnh chỉ đúng key cần thêm), simulator/emulator đang boot nếu muốn lái mobile, Chrome có extension Claude nếu muốn lái web. Thiếu `staging.url` thì chỉ soát tĩnh; thiếu `maestro` hay thiết bị thì không lái mobile; thiếu `ffmpeg` thì video không có tấm khung hình. Tiêu chí không kiểm được ghi `⋯` kèm lý do, không tính là đạt.

**An toàn**: chỉ đọc repo; trên staging không thanh toán/gửi thật, dữ liệu tự tạo có tiền tố `af-audit-` và được dọn; log gọi thử API chỉ ghi method, path, status, thời gian (luật của prompt; guard chặn lệnh in secret). Chuyên gia giữ máy bằng `agentflow-e2e drive` trước khi lái: lượt chạy flow của ticket khác không bị chen, và MCP Maestro chỉ mở năm công cụ chạy trên máy này (không có công cụ đẩy app lên Maestro Cloud).

**Chi phí**: mỗi tính năng tối đa bốn agent Opus ở effort cao nhất (ba chuyên gia + biên tập), frontend lâu nhất. Lệnh trống có thể kéo dài nhiều giờ, không có trần ngân sách; máy phải thức. Muốn dừng thì ngắt session. Chạy song song với loop hay `/agentflow:do` được.

Bên trong: [`ARCHITECTURE.md` §9](ARCHITECTURE.md#9-agentflowaudit-improve-bên-trong).

## Loop: `agentflow-autorun`

Chạy cả hàng đợi: **từng ticket một, tới cổng của bạn rồi mới sang ticket kế**. Việc dở đi trước (góp ý PR → QC người fail → chốt / SA gỡ / verify → DEV làm tiếp), rồi Ready theo Priority, rồi số issue. Mỗi bước là một session `claude -p` mới nên context không phình; đọc board và chờ flow bằng code nên không có việc thì không tốn token.

```bash
! agentflow-autorun start              # chạy nền tới khi bạn dừng; đóng terminal hay Claude Code vẫn chạy
! agentflow-autorun start --auto       # như trên, ticket nào tới lượt cũng tự quyết, không dừng ở needs-info vì AC hay phương án
! agentflow-autorun status             # đang chạy không, ticket và bước hiện tại, ticket chờ thử lại, 12 dòng log cuối
! agentflow-autorun stop               # dừng khi ticket đang chạy tới cổng của bạn (không có ticket dở: dừng ngay)
! agentflow-autorun stop --now         # dừng ngay, kể cả session đang chạy; lần start sau ticket đó được nhận lại
agentflow-autorun wake                 # xem thử: việc loop sẽ làm, theo thứ tự (không tốn token)
```

| Cờ của `start` | Mặc định | Ý nghĩa |
|---|---|---|
| `--auto` | tắt | Bật [autopilot](#autopilot-cho-cả-hàng-đợi) cho từng ticket ngay trước khi loop làm nó |
| `--every` | 5 phút | Nhịp đọc lại board khi hết việc |
| `--retry` | 60 phút | Chờ trước khi mở lại ticket mà session trước không đổi gì (ticket đổi thì mở ngay) |
| `--wait-flows` | 240 phút | Flow staging chạy quá mức này thì ping bạn một lần, loop vẫn chờ |
| `--session-timeout` | 360 phút | Cắt session treo |
| `--permission-mode` | `auto` | Quyền của session; cần allow rule ở [Chạy không cần bạn](#chạy-không-cần-bạn) |
| `--max-budget-usd` | không trần | Trần chi phí mỗi session |
| `--plugin-dir` | bản đang cài | Ghim một thư mục plugin; không ghim thì giữa hai ticket loop tự chuyển sang bản đang cài cho repo |

- **Cần** lệnh `claude` trong PATH và plugin cài cho repo; `/agentflow:doctor` kiểm ở dòng `loop` (`agentflow-autorun check` in riêng phần này). Máy phải thức.
- **Mỗi repo một loop, mỗi ticket một session**: bạn gõ `/agentflow:do #42` lúc loop chạy thì loop bỏ qua #42, và ngược lại (`[AF:claim]`). `agentflow-autorun claims` liệt kê ticket đang bị giữ.
- `stop --now` không dừng flow staging đang chạy: lần `start` sau chờ nó xong.
- `/loop` không chạy AgentFlow (guard chặn).
- Log: `~/.claude/agentflow/autorun-<repo>.log`.

Bên trong: [`ARCHITECTURE.md` §10](ARCHITECTURE.md#10-loop-agentflow-autorun).

## Token GitHub và secret

**Token GitHub là token của `gh`** (`$GH_TOKEN`, `$GITHUB_TOKEN`, rồi `gh auth token` — đúng thứ tự của `gh`), dùng chung cho script và GitHub MCP; plugin không lưu bản sao. `agentflow-board whoami` in đúng lệnh cần chạy khi thiếu scope (`gh auth login` hoặc `gh auth refresh`). GitHub không cấp đủ qua `gh` thì tạo classic token theo link `whoami` in (ô tick sẵn) rồi `gh auth login -h github.com --with-token`.

Đổi tài khoản hoặc thêm scope xong: `/mcp` → `plugin:agentflow:github` → **Reconnect**, không cần restart.

Secret còn lại của plugin (Telegram) nằm trong block `env` của **`.claude/settings.local.json`** của từng repo (gitignored — init kiểm trước). Ghi bằng tool đi kèm để value không bao giờ hiện ra (guard chặn agent Read/Edit file này); giá trị có hiệu lực ngay:

```bash
read -s T && printf '%s\n' "$T" | agentflow-settings set-secret TELEGRAM_BOT_TOKEN   # tương tự TELEGRAM_CHAT_ID
agentflow-settings show                                                             # cây key, value bị che
agentflow-settings exec -- <lệnh>                                                   # chạy lệnh cần secret trong env, không hiện ra transcript
```

Đừng để `GITHUB_TOKEN` / `GH_TOKEN` trong block `env` đó: Claude Code đưa chúng vào session nên chúng thắng tài khoản `gh`. `/agentflow:doctor` báo ⚠ khi có; xoá bằng `agentflow-settings unset GITHUB_TOKEN`.

App id và tài khoản test của staging **không** nằm trong `env`: chúng ở secret folder `staging.notes` ([Staging](#staging)).

## Chạy không cần bạn

`/agentflow:init` đề nghị thêm allow rule để loop và subagent không dừng hỏi quyền — `--user` ghi vào `~/.claude/settings.json` cho mọi repo, bỏ `--user` thì chỉ `.claude/settings.local.json` của repo này:

```bash
agentflow-settings allow --user Bash Read Edit Write WebFetch WebSearch Skill mcp__plugin_agentflow_github mcp__plugin_agentflow_figma mcp__plugin_agentflow_maestro mcp__claude-in-chrome
```

`permissions.defaultMode: "bypassPermissions"` trong settings của project **không có tác dụng**: Claude Code (đo trên 2.1.317) bỏ qua nó và chạy ở `default`, nên mọi tool chưa có trong allow list đều dừng hỏi. Muốn bypass hẳn thì mở bằng `claude --permission-mode bypassPermissions`. `/agentflow:doctor` báo ⚠ khi allow list thiếu rule.

**Chạy workflow và tạo release**: agent làm khi bạn, AC của ticket hay `CLAUDE.md` yêu cầu, kể cả workflow deploy production; loop không tự phát hành sau khi bạn merge. Session của loop chạy ở permission mode `auto`: Claude Code bỏ qua rule rộng như `Bash` và cho bộ phân loại xét từng lệnh, mặc định chặn deploy production và release trên repo public. Muốn loop làm được thì thêm rule hẹp:

```bash
agentflow-settings allow --user 'Bash(gh workflow run *)' 'Bash(gh release create *)'
```

Lớp chặn riêng của plugin là **hook guard**: luôn chạy, kể cả bypass, chặn approve PR, force-push, xoá nhánh remote, xoá repo/package, push nhánh protected, đọc/in secret… Merge PR và rerun/cancel run chỉ session chính làm được, khi bạn yêu cầu; subagent bị chặn, flow và loop vẫn dừng ở Ready to Merge chờ bạn. Guard là best-effort, không phải ranh giới bảo mật tuyệt đối: bật branch protection cho base nếu gói GitHub của bạn có. Chi tiết: [`ARCHITECTURE.md` §12](ARCHITECTURE.md#12-lớp-an-toàn).

## Tự học

Agent tự ghi friction vào journal (`~/.claude/agentflow/journal.jsonl`): QC fail mà lẽ ra tự bắt được, call phải thử lại, bạn sửa convention, phải tự dò lệnh check… `/agentflow:status --metrics` cho thấy chỗ đau. Chạy `/agentflow:learn` (thêm bài học của bạn nếu có): lệnh đề xuất ≤ 5 diff nhỏ vào source plugin, **bạn duyệt rồi mới ghi**, sau đó bump version và chạy validate + unit test. Bài học chỉ đúng với một repo thì lệnh đề xuất sửa `CLAUDE.md` / `agentflow.yaml` của repo đó. Máy không giữ source plugin thì lệnh dừng và đề nghị gửi bài học qua issue/PR.

## Khi có lỗi

| Triệu chứng | Làm gì |
|---|---|
| Bất cứ lỗi cấu hình nào | `/agentflow:doctor` — chỉ cách sửa từng dòng ✗/⚠ |
| Thiếu scope, sai tài khoản GitHub | `agentflow-board whoami`, rồi Reconnect MCP ([Token GitHub và secret](#token-github-và-secret)) |
| Loop dừng hỏi quyền | Thêm allow rule ([Chạy không cần bạn](#chạy-không-cần-bạn)) |
| Ticket đứng yên | Xem label: `blocked` / `needs-info` → trả lời rồi bỏ label ([Việc của bạn trên board](#việc-của-bạn-trên-board)) |
| Staging lệch base nhiều (code chưa đạt của ticket khác) | Tự reset nhánh staging — agent chỉ merge dồn, không bao giờ reset |
| `blocked` vì cần wipe staging mà ticket khác đang In QC | Chờ QC xong rồi bỏ label, hoặc tự dispatch có wipe |
| Workflow staging vẫn chạy khi push | Bỏ trigger `on: push` khỏi workflow (doctor liệt kê) |

## Tài liệu khác

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — bên trong chạy thế nào: vai, vòng đời ticket, git, staging, test, guard, thành phần.
- [`DESIGN-NOTES.md`](DESIGN-NOTES.md) — mục tiêu, Non-goals, giới hạn đã biết.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — phát triển plugin, test, quy ước.
- [`PRIVACY.md`](PRIVACY.md) — dữ liệu đi đâu.
