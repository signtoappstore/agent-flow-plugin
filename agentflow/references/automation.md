# Automation test — SA lập test case, DEV viết flow và chạy trên staging

Luật repo thắng file này: `CLAUDE.md` của surface, project skill về test, flow có sẵn trong `e2e_dir` (đọc vài flow trước khi viết).

## Test case

Viết từ AC, user flow, design và rủi ro — không từ code. Mỗi AC:
- Case: happy path · biên (rỗng, tối đa, ký tự đặc biệt, nhiều trang) · input sai rồi sửa · lỗi (mạng, server, hết phiên) · quyền / vai trò · trạng thái (loading, rỗng, disabled) · quay lại, huỷ, dữ liệu đã nhập còn giữ — chỉ những case AC hoặc rủi ro chạm.
- Mỗi case: điểm vào thật → bước → kết quả người dùng thấy, và mức: `e2e` (flow UI) · `api` (gọi API staging) · `tay` (thiết bị thật, cảm quan, dịch vụ ngoài, không tự động được; ghi nơi test: web · app `<nền tảng>`). Một hành vi một mức.
- Bug: case tái hiện đúng bước trong issue, fail trên code hiện tại.

## Element id

- Mỗi phần tử flow chạm hoặc assert có id ổn định; theo quy ước id sẵn có của repo, không có thì `<màn>_<phần tử>` (vd `checkout_pay_button`), không chứa dữ liệu động hay chữ dịch.
- React Native `testID` · Flutter `Key('…')` (hoặc `Semantics(identifier: '…')` cho Maestro) · iOS `accessibilityIdentifier` · Android `resource-id` / Compose `Modifier.testTag` · web `data-testid`.
- Gắn id chỉ thêm thuộc tính: không đổi layout, logic, chữ. Flow chọn bằng id; assert bằng chữ người dùng thấy khi AC nói về nội dung.

## Phiên đăng nhập

Runner chạy nhiều Chrome/simulator cùng lúc, mỗi tài khoản một làn: flow đầu đăng nhập, flow sau dùng tiếp phiên.
- Flow cần đăng nhập ⇒ mở đầu bằng subflow đăng nhập của surface, `env:` là tài khoản của role. Subflow mở màn hiện email, khác email mới `clearState` + gõ (`runFlow` `when: notVisible: ${EMAIL}`); chưa vậy ⇒ sửa subflow.
- Không đăng xuất cuối flow, không `clearState` trước subflow, trừ khi AC là về phiên hay cần dữ liệu máy sạch. Flow khách mở đầu `launchApp` `clearState: true`.
- Nhiều role một flow ⇒ xong hết bước role này mới sang role kia; role chỉ để dựng dữ liệu ⇒ gọi API (`runScript`).
- Cùng ghi thứ dùng chung ngoài tài khoản ⇒ tag `serial-<tên>`; đổi công tắc cả staging dùng ⇒ tag `exclusive`.
- `run` trả `sessions` = chỗ đăng nhập/xuất thừa: của ticket ⇒ sửa; có sẵn ⇒ journal `slow`.

## Flow

**Maestro trước**, cho mọi case UI, mobile lẫn web (flow web dùng `url:` thay `appId:`). Framework khác chỉ khi `e2e_dir` đang là framework đó, hoặc case cần thứ Maestro không làm được (giả lập network).

- Mỗi case `e2e` ⇒ một flow trong `<surface>/<e2e_dir>`, tên có số issue + TC (vd `af-42-tc2-export-csv.yaml`), `tags: [af-<n>]`. Đi trọn luồng từ điểm vào thật (màn trước, deep link).
- Case `api` ⇒ test chạy lại được trong `e2e_dir` (Maestro: `runScript` dùng `http`, `assertTrue`): status + body + side effect. Surface không có `e2e_dir` ⇒ `curl` vào `staging.url`, ghi lệnh + kết quả vào PR, thêm vào "Đề xuất kiểm chứng thêm".
- Assert điều người dùng thấy (nội dung, thông báo, màn kế).
- Độc lập, chạy lại được: dữ liệu tự tạo tiền tố `af-<n>-`, tự dọn; không phụ thuộc thứ tự flow, không thao tác hàng loạt.
- Không chờ cố định: `extendedWaitUntil`, `assertVisible` / `assertNotVisible` sau mỗi hành động có kết quả; danh sách dài ⇒ `scrollUntilVisible`.
- Dùng lại subflow, script, fixture sẵn có; mới chỉ khi ≥ 2 flow dùng.
- Nhánh `runFlow when:` ⇒ chạy được cả hai nhánh (đổi điều kiện thì đổi nhánh sau). Case layout ⇒ chạy đúng cỡ thiết bị AC/thiết kế ghi (thiếu thì tạo simulator).
- Không thêm dependency, không sửa config framework hay CI.

## Chạy

- **Chọn flow liên quan**: flow của ticket (`tags: [af-<n>]`) + đúng mục **Regression** của `[AF:SA] design`. Diff thật chạm vùng thiết kế không nói ⇒ `agentflow-e2e select --diff origin/<base>...origin/<branch> --issue <n>`, thêm flow cần, ghi PR mục "Lệch thiết kế". Không chạy cả suite.
- Flow mới chạy 1 lần khi viết/sửa. Lượt nền ở head giao đi: flow của ticket `--repeat-own 2`, flow có sẵn 1 lần; pass hết ở đúng head đó mới tính pass.
- **Mobile**: `run --install` build + cài `surfaces.<key>.install` (bản trỏ server staging; `$AF_DEVICE` = udid) khi thiết bị chưa có đúng bản này. Nhiều bộ tài khoản (`staging.notes`) ⇒ mỗi bộ một `--shard-env <file>`, mỗi làn một bộ. Thiếu key ⇒ dò cách build theo `CLAUDE.md`, journal `slow` đề xuất key. `queued` = DEV khác đang giữ thiết bị; không chờ release mobile. Không có thiết bị, `maestro` hay `staging.url` ⇒ case đó thành QC tay, không phải fail.
- **Đỏ trước**: `agentflow-e2e run --baseline --issue <n> --dir "$WT/<surface path>" --name <key> <flow mới/đổi>` (cờ `--maestro`, `--env-file` như dưới) chạy trên bản chưa có thay đổi (web/API: staging hiện tại; mobile: bản đang cài). Lệnh tự trả `skipped` + lý do khi bản đó đã có commit của ticket hay thiết bị chưa có bản cài. `wait` như dưới; mong đợi mọi flow fail ở bước assert thay đổi.
- **Chạy**: `agentflow-e2e run --issue <n> --dir "$WT/<surface path>" --name <key> [--install] [--maestro="<cờ của surfaces.<key>.e2e>"] [--env-file <file>] <flows>` (trả ngay; mỗi surface một lượt, song song; lượt đầu thêm `--reset`), rồi `agentflow-e2e wait --issue <n>` (Bash `timeout: 170000`, gọi lại khi exit 2). Chỉ đọc log của flow fail.

## Phân định fail

- Do test (selector, chờ, dữ liệu, thiếu id) ⇒ sửa flow, gắn id. Dò phần tử: `out/**/screen-hierarchy` của lượt fail. Không bỏ bước, không làm yếu assert, không thêm `retry`/`optional` để che.
- Chập chờn ⇒ chạy lại 2 lần, đọc log: do test ⇒ sửa cách chờ/selector; do app (race, timeout) ⇒ sửa code.
- Sai hành vi so với AC ⇒ sửa code.
- Head staging đổi so với lúc bắt đầu chạy (ticket khác deploy giữa chừng) ⇒ chờ deploy đó xong, chạy lại flow fail, không tính vòng. Vẫn fail do ticket khác, dữ liệu hay hạ tầng ⇒ không sửa code mình: `${CLAUDE_PLUGIN_ROOT}/references/staging.md`.
- Flow Regression (không phải `af-<n>`) đã đỏ trước khi ticket deploy — fail cùng bước ở lượt chạy trước đó hay `--baseline`, hoặc bước fail ngoài vùng diff chạm và nguyên nhân ngoài ticket đã thử gỡ — ⇒ PR mục Test tự động `Đỏ sẵn: <flow> ✗ <bước> — <bằng chứng>`, không chặn ticket. Flow của ticket không bao giờ `Đỏ sẵn`.
- AC mơ hồ, không phán được đúng sai ⇒ `[AF:DEV] ?` + `@<people.po>`, gắn `needs_info`, giữ cột.

## Ảnh UI/UX

Flow `takeScreenshot: af-<n>-tc<j>` ở state cuối mỗi case UI (ảnh ở `out` của lượt chạy). Chỉ mở ảnh (Read) khi flow fail, cộng **một** ảnh cuối mỗi AC UI để soát lệch rõ so với design/AC (chữ cắt, tràn, chồng, sai ngôn ngữ, bố cục, thiếu trạng thái); do ticket ⇒ sửa. Góp ý cảm quan ⇒ "Đề xuất kiểm chứng thêm". Không dùng lệnh `*WithAI` (gửi ảnh staging ra ngoài). `assertScreenshot` chỉ khi repo đã có ảnh chuẩn.

## Maestro

- Header: `appId: ${APP_ID}` / `url: ${STAGING_URL}`, `name:`, `tags: [af-<n>]`, rồi `---`. Mobile: `launchApp` kèm `permissions: { all: allow }`.
- App id, tài khoản test: file KEY=VALUE theo `staging.notes` của `<repo root>` (không phải worktree) ⇒ `--env-file`, không Read; không có thì `-e K=V`. Flow dùng `${VAR}`. Không ghi value vào file, PR, comment.

## Framework khác của repo

Surface đã dùng Playwright, Cypress, Detox… trong `e2e_dir` ⇒ đúng framework đó, cùng nguyên tắc: test id, không `waitForTimeout`, dữ liệu riêng, nhắm `staging.url`, phiên lưu theo role (`storageState`), lặp như §Chạy, chờ bằng `agentflow-e2e wait --log`; Đỏ trước = chạy test mới trước khi deploy.

## Kiểm chứng lại (mục của PR)

- **QC tay** (chặn merge, QC người làm trên staging): `- [ ]` mỗi case `tay` và mỗi case không chạy được (thiếu thiết bị, công cụ, dữ liệu thật): bước + `Kỳ vọng:` + nơi test + link frame design nếu có.
- **Bản cài cho QC** (`qc_release`): ô build app chỉ cho mục QC tay phải làm trên app mà simulator không thay được — thiết bị thật (push, mua trong app, camera, vị trí, màn khoá/widget, chạy nền, cảm biến, hiệu năng, icon) hay người soát UI app; chỉ nền tảng đó. Còn lại `—`.
- **Đề xuất kiểm chứng thêm** (không chặn): regression ở vùng rủi ro SA nêu và phần diff thật chạm mà flow không phủ, góp ý UX. Mỗi dòng: vùng → vì sao → cách kiểm.
- Rework sau khi QC người báo fail (`qc_round` > 0) ⇒ QC tay **luôn** có `- [ ] Xác nhận lại lỗi QC đã báo: <bước của họ>`. Mục đã có chỉ bỏ khi flow phủ đúng case đó (ghi lý do).
- Không có mục ⇒ `QC tay: —`.
