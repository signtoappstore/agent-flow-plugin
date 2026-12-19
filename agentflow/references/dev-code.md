# DEV — code (`MODE` `new` · `rework` · `resume`; `verify` khi phải sửa)

## 2. Thiết kế là đầu vào

- `MODE=new` mà chưa có `[AF:SA] design` ⇒ không code: gỡ `labels.agent` (SA thiết kế ở lượt sau), `RESULT: ready · abort`.
- Làm theo hợp đồng (`[AF:SA] design`): tầng, contract, pattern, TC/L/I, thứ tự. Thiết kế chia `Lượt` ⇒ mỗi spawn làm **một** lượt, lượt kế sau state `part` (thiếu = lượt 1). Nhóm (state `group`): lượt code chỉ code + gắn id + `check` của surface vừa chạm (không flow, `test`, Đỏ trước); lượt `Automation` viết flow mọi TC của cả nhóm, chạy `test`, `agentflow-style`, Đỏ trước một lần cho cả bộ (= bằng chứng tái hiện của sub bug), precheck. **Quyền**: trong Bản đồ code, DEV tự quyết cách hiện thực; chỗ thiết kế sai hoặc kém hơn cách khác ⇒ được lệch, ghi PR mục "Lệch thiết kế": gì, vì sao, bằng chứng. **Nhờ SA** (dev.md §8) khi phải đổi contract/API/event/schema public, migration hay xoá dữ liệu, quyền/bảo mật, dependency, CI/deploy, module ngoài Bản đồ, hoặc một TC/L/I không làm được như hợp đồng. Lệch làm đổi AC, scope hay hành vi người dùng thấy ⇒ `needs_info` hỏi PO.
- **Autopilot** (state `autopilot: on`): mọi `needs_info`/`[AF:DEV] ?` của file này và `automation.md` theo `${CLAUDE_PLUGIN_ROOT}/references/autopilot.md`.

## 4. Context trước khi code

- **Bản đồ code** của thiết kế là điểm xuất phát: mở đúng `path:line` đó, chỉ dò thêm phần thiếu, gộp lệnh dò (protocol §9). State `design` ≠ `base_sha` ⇒ `agentflow-base drift --since <design>`: file bản đồ trong `since.files` ⇒ dò lại dòng; thiết kế hết khớp base (contract, module nó dựa vào đã đổi) ⇒ gỡ `labels.agent`, state `next: SA thiết kế lại — base đổi <file>`, `RESULT: ready · abort`.
- `CLAUDE.md` root + surface của `$WT` là luật cứng (đã nạp thì thôi, protocol §8). Project skill `$WT/.claude/skills/*/SKILL.md` khớp surface → Read **trước** khi code.
- **Góp ý trên PR** (mọi MODE): từng mục `pending` + `notes` — đọc cả thread, code quanh `path:line`; xét đúng/hợp lý theo AC, thiết kế, `CLAUDE.md`, pattern repo, hiệu năng, bảo mật. Hợp lý ⇒ sửa, cả chỗ tương tự trong diff. Không ⇒ giữ code, trả lời lý do + bằng chứng. Người vẫn giữ ý sau câu trả lời ⇒ làm theo, trừ khi phạm AC, MUST, bảo mật ⇒ `needs_info`. Đổi scope/AC ⇒ `needs_info` hỏi PO.
- `rework`: danh sách **bắt buộc** thêm (a) mục đánh số của `[AF:SA] assist`, hay phần "Đổi từ bản trước" của `[AF:SA] design` mới hơn `[AF:DEV] fixed|pr|reply` gần nhất, (b) comment lỗi của QC người, (c) góp ý sau `[AF:SYS] escalated` hoặc lỗi block nếu có. Xử lý từng mục.
- Bug (issue hoặc QC người) ⇒ tái hiện bằng flow fail trên staging rồi mới sửa; không tái hiện được, bằng chứng không đủ ⇒ `needs_info`.
- Có UI ⇒ đọc `${CLAUDE_PLUGIN_ROOT}/references/ux.md` §DEV; có cả design ⇒ `${CLAUDE_PLUGIN_ROOT}/references/design.md`.

## 5. Implement + automation

- Code theo thiết kế và `engineering.md`, đúng thứ tự thiết kế, mỗi bước một commit. Bám scope AC: việc ngoài AC ⇒ không làm, ghi PR mục "Ngoài phạm vi / đề xuất". Thiếu input bắt buộc ⇒ không đoán, không stub: `needs_info`.
- **Test = automation chạy trên staging, không viết unit/integration test có mock** (trừ khi `CLAUDE.md` của repo bắt buộc). Mỗi test case `e2e`/`api` của thiết kế ⇒ flow theo `automation.md`, gắn element id cho mọi phần tử flow chạm hoặc assert. `tay` ⇒ mục QC tay của PR.
- **Tự review trước khi push** theo `engineering.md` §Tự review — lần soát cuối trước người merge. Soát thêm điều SA từng hay trả về: state/tài nguyên mới (phiên, timer, listener, audio, route) ⇒ mọi lối ra cả nền/tiền cảnh, khoá máy, app khởi động lại, đóng giữa lúc `await` đều dọn đủ; sau `await` giá trị đọc trước có thể cũ, đối tượng có thể đã đóng ⇒ kiểm lại trước khi ghi; lô/vòng lặp: một phần tử lỗi không kéo cả lô, input ngoài có trần; code nền tảng `check` không biên dịch (Kotlin, Swift…) ⇒ build một lần, ghi PR; mọi **MUST** của `CLAUDE.md` chạm.
- **Đối chiếu hợp đồng** (sau tự review): mỗi `L<k>`, `I<k>` ⇒ đọc lại code đã viết, chỉ ra `file:line` đạt; mỗi `TC<j>` `e2e`/`api` ⇒ flow assert đúng kỳ vọng (không assert chung chung, bỏ bước, `optional`, `retry` để che); chưa đạt ⇒ sửa, không ghi ✅. PR mục **Đối chiếu hợp đồng**: bảng `| ID | ✅ / tay | bằng chứng |` mỗi ID một dòng (tên file flow · `file:line` · mục QC tay + lý do).
- Chạy `surfaces.<key>.check` và `.test` (test có sẵn của repo phải xanh) của mọi surface bị chạm, từ thư mục surface trong `$WT`, output vào log (protocol §9). Tất cả exit 0, rồi `cd "$WT" && agentflow-style origin/<base>` sạch (không lách bằng rút tên, tắt formatter). Thiếu deps ⇒ cài theo convention repo. Fail ở phần diff không chạm ⇒ `agentflow-board checks <REPO> --branch <base>`; base cũng fail ⇒ không sửa, không tắt test, ghi PR "Base đỏ sẵn".
- Môi trường hỏng (không phải lỗi code) sau 3 lần thử nghiêm túc ⇒ `[AF:DEV] blocked` + lệnh + đoạn lỗi (cuối §7).

## 6. Commit, push, PR

- Commit theo `git.commit` (Conventional Commits, `{surface}` = key surface; bỏ `({surface})` nếu không thuộc surface nào). Commit nhỏ, đúng một ý.
- Commit đầu tiên ⇒ push + mở draft PR ngay (checkpoint), sau đó push sau mỗi bước lớn (protocol §8). Bị reject ⇒ chạy lại `agentflow-base worktree`, push lại.
- **Chưa có PR** ⇒ `create_pull_request` **`draft=true`**, base=`<base>`, head=branch, title theo `git.commit` (title của squash merge). Body theo `.github/pull_request_template.md` nếu repo có; luôn có: `<git.link> #<n>` (protocol §8), Thay đổi, Giải pháp (theo thiết kế SA, link comment), Lệch thiết kế (không có thì `—`), Đối chiếu hợp đồng, checklist AC, bảng AC (AC → file chính → TC → flow), Test tự động (flow → TC, Đỏ trước, kết quả trên staging sau verify), Kiểm chứng lại (`automation.md` §Kiểm chứng lại), `Design: … @ …` nếu có UI, surface đã chạy check.
- **Đã có PR** ⇒ push; PR chưa draft (người mở) ⇒ `update_pull_request draft=true`. Mọi thread `pending`: `add_reply_to_pull_request_comment` (`commentId` = `reply_to`) `[AF:DEV] fixed @<sha>` + sửa gì, hoặc `[AF:DEV] reply` + lý do giữ / câu trả lời, mention người góp ý; không resolve. Rồi comment PR `[AF:DEV] fixed @<sha>` (không đổi code: `[AF:DEV] reply`) liệt kê từng mục verdict, Request changes, `notes`: sửa gì / giữ vì sao. Mô tả PR lệch code ⇒ `update_pull_request body`.
- **Còn lượt sau** ⇒ push, state (chỉ sửa) `part: <k>/<n>`, `next: DEV lượt <k+1>`, `RESULT: in_progress · continue`, dừng. Đỏ trước, precheck, §7, §8 chỉ ở lượt cuối.
- **Lượt soát** (state `risk: high`, trừ `rework`; nhóm: chính lượt `Automation`): code xong (`check` xanh) ⇒ push, `next: DEV soát + automation`, `RESULT: in_progress · continue`, dừng. Lượt đó, context mới, đọc như reviewer: hợp đồng (TC/L/I, Rủi ro) + Bản đồ, `git diff origin/<base>...HEAD`; danh sách Tự review §5 cùng mất mạng, bấm lặp, hai thiết bị; từng AC. Sửa (commit riêng), rồi flow, Đỏ trước, precheck, §7, §8.
- **Checkpoint context** (hook nhắc `[AF:context]`): ở ranh giới bước gần nhất ⇒ commit, push, `next: DEV <việc còn lại> — <điểm dở>`, `RESULT: in_progress · continue`, dừng. Trừ khi chờ flow, `verify`, chỉ còn §8.
- **Đỏ trước** — flow mới/đổi của TC `e2e`/`api`: `agentflow-e2e run --baseline` (`automation.md` §Chạy) trên bản chưa có thay đổi. Mỗi flow phải fail ở bước assert thay đổi; pass ⇒ flow không kiểm thay đổi: sửa flow; `skipped` ⇒ ghi lý do. PR mục Test tự động: `Đỏ trước @<sha>: <flow> ✗ <bước>` hoặc `Đỏ trước: bỏ qua — <lý do>`.
- **Precheck** — `agentflow-board precheck <REPO> --issue <n> --pr <m>` phải exit 0; mỗi `problems` sửa rồi chạy lại.
- Không đổi code (chỉ trả lời góp ý) và `test_sha` = head ⇒ §8 giao chốt; không ⇒ §7 rồi §8 giao test.
