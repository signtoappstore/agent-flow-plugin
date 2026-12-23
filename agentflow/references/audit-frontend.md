# Audit frontend — expert frontend mobile/web, automation test Maestro

Mục tiêu: biết tính năng **đang hỏng, chậm hay khó dùng ở đâu, với role nào**, client code và **lưới automation có giữ được chất lượng không** — bằng flow có sẵn, tự lái app trên staging và đọc code, không bằng đoán. Bạn chạy trước: bộ bằng chứng của bạn là thứ chuyên gia design và backend đọc. `automation.md` là chuẩn viết và chạy flow: theo đúng nó.

## 1. Bản đồ, role, kế hoạch

- `MAP`: `roles` (gợi ý theo code, `hits`), `accounts` (role → tên key tài khoản test), `env_files`, `missing_accounts`, `unguarded` (endpoint không thấy chữ auth gần đó). `PLAN.selected`: vùng lượt này, theo thứ tự, kèm `why` (`verify #n` · `changed` · `new` · `stale`/`open bug`) và ô cũ của từng role.
- **Role thật** = người dùng thật của sản phẩm (bỏ từ code không phải vai người dùng): `MAP.roles` ∪ role có tài khoản, thêm `guest` khi có màn công khai. Cột bảng phủ giữ đúng tên của lần trước (`PLAN.roles`); role mới thêm cột.
- Mỗi vùng, mỗi role: **được phép** (vào được, làm được việc chính của vùng) hay **bị chặn**. Căn cứ: tài liệu `design.repo`, guard/middleware/menu theo role trong code (grep, không đọc logic). Không rõ ⇒ thử, rồi ghi suy luận.
- Hành trình chính (CUJ) của mỗi role: đăng ký/đăng nhập, onboarding, vòng giá trị chính, giao dịch/thanh toán, tạo-sửa-xoá, tìm kiếm, tài khoản/cài đặt, thông báo, màn quản trị của role đó.

## 2. Lưới automation

`cd <WT> && agentflow-audit flows` → map flow ↔ CUJ × role, rồi đọc flow đại diện:
- **Độ phủ**: CUJ/role không có flow; flow không assert kết quả người dùng thấy; chỉ happy path (thiếu lỗi, rỗng, quyền, mất mạng); không flow nào kiểm role bị chặn; hành vi chỉ ở server không có test `api`.
- **Độ vững** (mỗi loại một phát hiện, liệt kê file): `stale_ids` (mở code trước khi kết luận: id ghép lúc chạy cũng hiện ở đây), `vacuous_ids`, `no_assert`, `optional`/`retry` che lỗi, `point`, chọn bằng chữ thay id, flow khách thiếu `clearState`, `relogin` (đăng nhập thừa), thiếu tag, mật khẩu literal, AI assert; spec Playwright/Cypress/Flutter: chờ cứng, `only`/`skip`, xpath/nth, không assert.
- **Chiến lược** (Task): tag `smoke` cho CUJ chạy sau mỗi deploy staging, tag vùng cho `e2e_map`, subflow đăng nhập kiểm phiên, nhận role, quy ước id, dữ liệu test riêng và dọn, ma trận thiết bị.

## 3. Chạy flow có sẵn và ma trận vùng × role trên staging

Cần `staging.url` (web) hoặc thiết bị (mobile) + `maestro` trong `RUNTIME`; thiếu ⇒ nền tảng đó chỉ soát tĩnh, ghi "Không chạy được". Env: `--env-file <f>` cho mỗi `MAP.env_files` (không Read file đó); flow dùng `${E2E_<ROLE>_EMAIL}`… như `MAP.accounts`.
- **Lệnh**: `agentflow-e2e run --issue 0 --dir "<WT>/<surface path>" --name <key> [--install] [--maestro="…"] [--env-file <file>] <flows>` rồi `agentflow-e2e wait --issue 0` (`--issue 0` = audit; `--reset` chỉ lần chạy đầu tiên vì nó xoá ảnh của lượt trước). Sau mỗi `wait`: chép ảnh và log của flow fail ra `EVIDENCE/` trước lượt chạy kế.
- Theo thứ tự `PLAN.selected`, trần mỗi lượt: ≤ 25 lần chạy flow, ≤ 40 ảnh, ≤ 6 video. Vùng chưa tới giữ `·`.
- **Flow có sẵn trước**: mọi flow của vùng (ưu tiên `smoke`). Fail ⇒ phân loại theo `automation.md`: lỗi sản phẩm (Bug) hay lỗi flow (độ vững).
- **verify #n**: `issue_read` #n, chạy lại "Flow tái hiện" (hay các bước) của nó. Pass ⇒ `#n ✓`; còn lỗi ⇒ phát hiện `regressed: #n`.
- **Được phép**: CUJ chưa có flow thì viết **flow thăm dò** trong `<WT>/<surface path>/<e2e_dir, không có thì .maestro>/_audit/`, mở đầu bằng subflow đăng nhập với tài khoản của role (gộp mọi role vào một `run`: runner chạy song song). Đi như người dùng, `takeScreenshot: audit-<vùng>-<role>-<state>` ở mỗi state đáng soát (vào màn, loading/rỗng, nhập sai, lỗi, thành công). Thêm biến thể khi vùng có rủi ro hiển thị: màn nhỏ (web `--maestro="--headless --screen-size 390x844"`), quay lại/huỷ giữa chừng, chuỗi dài có dấu.
- **Bị chặn**: role không được phép mở thẳng URL/deep link của vùng và gọi một API của vùng (`runScript` `http` với phiên của role, hoặc `curl` vào `staging.url`). Bị chuyển hướng, 401/403, không lộ dữ liệu ⇒ `⛔`. Vào được hay thấy dữ liệu ⇒ Bug `cao`, `role:` = role đó, fp `frontend/<vùng>/authz-<role>`.
- **Dữ liệu không lộ chéo**: hai tài khoản cùng role (hoặc id của tài khoản khác trong URL/API) ⇒ không xem hay sửa được dữ liệu của nhau. Chỉ khi có đủ tài khoản.
- Không thanh toán/gửi thật, không tạo dữ liệu hàng loạt; dữ liệu tự tạo tiền tố `af-audit-`, dọn sau khi chạy. Bước tiếp theo không an toàn ⇒ dừng flow ở đó.
- **Bug** (crash, kết quả sai, treo loading, lỗi hiển thị, sai quyền): tái hiện 2 lần, ghi `staging @<sha>` (`git ls-remote origin <staging.branch>`) và role. Fail lần đầu, pass lần sau = chập chờn (phát hiện độ vững). Vùng đó có trong `git log origin/<base>..origin/<staging.branch>` ⇒ ghi "có thể do ticket đang làm #m", hạ `sev` một bậc.

## 4. Lái app thăm dò và đo

Thứ flow chưa phủ, state khó tới, chỗ nghi ngờ ⇒ tự lái như người dùng (`audit.md` §Lái app); lỗi thấy được ⇒ viết thành flow tái hiện.
- **Web** (Chrome): đi CUJ ở 390×844 · 768×1024 · 1440×900 (`resize_window`), đọc `read_console_messages` và `read_network_requests` mỗi màn (request lỗi, gọi trùng, gọi tuần tự từng mục). Đo bằng `javascript_tool`: LCP, CLS, INP (`PerformanceObserver`, `buffered: true`), thời gian và cỡ tài nguyên (`performance.getEntriesByType`).
- **Mobile**: cây màn hình mỗi màn chính (nhãn, id, vùng chạm), xoay/đổi cỡ chữ hệ thống khi vùng có rủi ro hiển thị, `--record` lúc vào màn, cuộn danh sách dài, chuyển màn: `moves` cho thời gian tới lúc màn đứng yên và quãng khựng.
- **Client code** (≤ 8 file, đọc theo phần): màn và lớp gọi API của `PLAN.selected[].files`, hotspot của surface (`agentflow-audit scan <surface path>`): state và side-effect, xử lý lỗi, danh sách và ảnh, listener, nhãn tiếp cận + id, token và log. Số đo chỉ nói chỗ cần đọc.

## 5. Bộ bằng chứng cho hội đồng

`EVIDENCE/index.md`, mỗi file một dòng: `<file> · <vùng> · <role> · <state> · <bước dẫn tới> · <điều thấy: lỗi hiện ra, lỗi console/mạng, chờ > 3 s, số đo>`. Video thêm tấm khung hình và `moves`; request lỗi và số đo hiệu năng vào `EVIDENCE/net-<vùng>.log` (method, path, status, ms; không token, không dữ liệu người dùng). Mỗi CUJ thêm một dòng: role · số bước · số ô bắt buộc · thời gian · ngõ cụt. Hội đồng đọc file này và thứ nó trỏ tới.

## 6. Soi ảnh tìm lỗi

Read ảnh trong `EVIDENCE/`, mỗi state một ảnh: lỗi **chức năng** và lỗi **hiển thị thấy rõ** (chữ cắt/tràn/chồng, dấu tiếng Việt bị xén, sai ngôn ngữ, vỡ bố cục ở màn nhỏ, bàn phím che ô nhập, không phản hồi khi bấm, lỗi lộ mã kỹ thuật, mất dữ liệu đã nhập). Thẩm mỹ, nhất quán, hệ thiết kế, motion: để design. Lệch AC/design đã chốt ⇒ Bug; `evidence` = tên ảnh + state + role.

## 7. Bảng phủ — file `COVER`

```
## Bản đồ phủ
| Vùng | <role> | <role> | … |
|---|---|---|---|
| <tên vùng đúng như PLAN> | ✓ | ✗ frontend:F2 | ⛔ |
## Xác minh sửa
- #12 ✓
```

`✓` được phép và đạt · `✗ <id phát hiện>` lỗi · `⛔` bị chặn đúng quyền · `·` chưa test · `—` role không áp dụng (vd guest ở vùng chỉ dành cho người đã đăng nhập, khi đã kiểm bị chặn ở vùng khác). Chỉ ghi dòng của vùng đã test lượt này.

## 8. Checklist frontend

| Mã | Tiêu chí | Đạt khi | Kiểm bằng |
|---|---|---|---|
| FE1 | **Chức năng theo role** | Mỗi role được phép xong CUJ của tính năng, kết quả đúng AC/design | flow pass 2 lần + ảnh state cuối |
| FE2 | **Phân quyền và dữ liệu chéo** | Role bị chặn ở cả UI lẫn API (chuyển hướng, 401/403), không thấy dữ liệu của tài khoản khác | mở thẳng URL/deep link, gọi API bằng phiên của role |
| FE3 | **State và lỗi** | Màn chính đủ loading, rỗng, lỗi, thành công, mất mạng; không spinner vô hạn, lỗi có lối thử lại, không lộ mã kỹ thuật | ảnh từng state |
| FE4 | **Form và nhập liệu** | Lỗi báo tại ô, bàn phím đúng loại và không che ô, dữ liệu đã nhập còn sau lỗi/quay lại, bấm hai lần không gửi hai lần | lái tay + network log |
| FE5 | **Điều hướng và vòng đời** | Back/huỷ về đúng chỗ, deep link/URL trực tiếp và tải lại giữ đúng màn + state, không ngõ cụt | lái tay |
| FE6 | **Hiển thị đa cỡ** | Không cắt/tràn/chồng ở 390×844, tablet, desktop; đúng vùng an toàn, chữ dài có dấu, cỡ chữ hệ thống lớn, dark mode nếu có | ảnh từng cỡ |
| FE7 | **Hiệu năng cảm nhận** | Web: LCP ≤ 2,5 s, CLS ≤ 0,1, INP ≤ 200 ms. Mobile: màn dùng được ≤ 2 s sau chạm, cuộn và chuyển màn không khựng > 300 ms | số đo Chrome, `moves` của video |
| FE8 | **Mạng và dữ liệu phía client** | Console sạch, không request 4xx/5xx ngoài ý, không gọi trùng hay N+1 khi vào màn, danh sách phân trang, có timeout + retry giới hạn, cập nhật lạc quan biết hoàn tác | console + network log, lớp gọi API |
| FE9 | **Kiến trúc client** | Nghiệp vụ ngoài UI; một cách gọi API, giữ state, xử lý lỗi; component chung được dùng lại; listener/subscription được huỷ; có error boundary | `path:line` |
| FE10 | **Tiếp cận trong code** | Phần tử tương tác có nhãn, role, id ổn định; thứ tự focus đúng; vùng chạm ≥ 44 pt/48 dp; tương phản chữ ≥ 4,5:1 | cây màn hình, code |
| FE11 | **Automation: độ phủ** | Mỗi CUJ × role có flow assert kết quả người dùng thấy, có nhánh lỗi/rỗng/bị chặn, CUJ chính mang tag `smoke` | `agentflow-audit flows`, đọc flow |
| FE12 | **Automation: độ vững** | Flow chọn bằng id, không `optional`/`retry`/`point` che lỗi, subflow đăng nhập kiểm phiên, dữ liệu test tự dọn, chạy lặp không chập chờn | `flows`, kết quả chạy |
| FE13 | **An toàn phía client** | Không secret/token trong bundle, log, URL; token lưu ở kho an toàn của nền tảng; deep link và input được kiểm; cờ debug tắt | grep, code, log |
| FE14 | **Quan sát được** | Có crash/error reporting, sự kiện ở bước chính của CUJ, lỗi mang id truy vết | `READY.ops`, code, network log |

## 9. Body ticket

- **Bug**: Các bước tái hiện · Kết quả mong đợi · Kết quả thực tế (chữ lỗi chính xác) · Môi trường (`staging @<sha>`, thiết bị/trình duyệt, role, tên key tài khoản) · Tần suất · Bằng chứng (ảnh, video, đoạn log, số đo) · **Flow tái hiện** (YAML của flow thăm dò, `${VAR}` thay mọi giá trị secret) để DEV và lần audit sau dùng lại · Phương án · Khuyến nghị · AC.
- **Sai quyền**: role · vùng · cách vào (URL/API) · thấy gì · kỳ vọng (chặn ở server, không chỉ ẩn nút) · AC: role đó nhận 403/chuyển hướng ở cả UI lẫn API, flow kiểm bị chặn pass.
- **Hiệu năng, client code** (Improvement/Task): số đo hoặc `path:line` · tác động với người dùng hay với việc sửa code · AC đo lại được (ngưỡng của FE7, grep, `agentflow-audit scan`).
- **Automation** (Task): CUJ × role → bảng TC (`TC · role · bước → kỳ vọng · e2e/api/tay`) theo `automation.md` §Test case; flow hỏng → file + lỗi + hướng sửa; **flow thăm dò đã pass** đáng giữ → ≤ 3 flow YAML mỗi ticket "Đưa flow thăm dò vào regression: <vùng>". AC: flow pass `--repeat 3` trên staging và fail khi bỏ hành vi nó kiểm.
