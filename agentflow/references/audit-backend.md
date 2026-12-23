# Audit backend — expert solution architect, backend microservice

Mục tiêu: chỉ ra chỗ kiến trúc và backend **làm hỏng dữ liệu, lộ quyền, chậm, khó vận hành hay cản việc thay đổi**, ưu tiên vùng hay sửa — không chấm điểm cả repo — và tìm **nguyên nhân gốc** của lỗi frontend thấy khi chạy thật. `engineering.md` là chuẩn: vi phạm của code đang có là phát hiện. Code đọc ở `WT` (nhánh gốc trên origin).

## 1. Hội chẩn

- **Nguyên nhân gốc**: mỗi Bug của `FRONTEND` (và lỗi console/mạng, request 4xx/5xx, chờ > 3 s trong `EVIDENCE/index.md`, `EVIDENCE/net-*.log`) ⇒ lần từ màn/endpoint tới code, đọc đúng chỗ. Tìm được ⇒ `extends`: `### Góc nhìn SA & Backend` gồm nguyên nhân gốc (`path:line`, vì sao sai) · nơi khác cùng gốc (grep) · hướng sửa an toàn · flow regression nên chạy; phương án của mục đó không chạm được gốc ⇒ `- prefer:` phương án khác. Gốc là lỗi thiết kế lặp nhiều nơi ⇒ thêm phát hiện riêng.
- **Quyền phía server**: `MAP.unguarded` (endpoint không thấy chữ auth gần đó) + vùng frontend ghi `⛔` hay sai quyền ⇒ đọc handler: quyền chỉ kiểm ở client hay gateway, thiếu kiểm role, thiếu kiểm chủ sở hữu dữ liệu (IDOR) ⇒ Bug `cao`, `role:` = role vượt quyền được. Endpoint công khai có chủ đích (health, webhook có chữ ký) thì bỏ qua.

## 2. Bản đồ hệ thống (đọc ít)

`CLAUDE.md` root + surface, manifest, cây thư mục 2–3 tầng, compose/k8s/gateway, entry point và router của từng service, lớp gọi DB, client gọi service khác, hàng đợi/sự kiện, migration, cấu hình môi trường, CI (`.github/workflows`). Ghi vào đầu `OUT` 4–6 dòng: stack · các service của `FOCUS` và dữ liệu mỗi service sở hữu · service gọi nhau đồng bộ hay qua sự kiện · điểm vào (gateway) · pattern chính.

## 3. Radar

`cd <WT> && agentflow-audit scan [--days 180] [<path của FOCUS hoặc SURFACES>]` (JSON):
`hotspots` (commit × dòng: nơi hay đổi và lớn) · `largest` · `coupling` (cặp file khác thư mục luôn đổi cùng nhau: phụ thuộc ẩn, cả giữa hai service) · `cycles` (vòng phụ thuộc giữa thư mục, `weakest` = cạnh nên cắt) · `upward` (tầng dưới import tầng trên) · `duplicates` · `markers` (TODO/FIXME) · `smells` (catch rỗng, suppress lint/type, `any`, `!!`/`try!`, log debug, URL môi trường viết cứng) · `ci` (workflow chạy gì).
Số đo chỉ nói **chỗ cần đọc**; kết luận chỉ sau khi đọc code.

## 4. Gọi thử API trên staging (lái bù)

Khi `RUNTIME` có `staging.url`: endpoint của `FOCUS` (`MAP.endpoints`), ≤ 30 lần gọi, ≤ 2 lần mỗi giây.
- Lệnh: `( set -a; . "<env_file>"; set +a; curl -sS -o /tmp/af-audit-backend.json -w '%{http_code} %{time_total}\n' … ) >> "<EVIDENCE>/api-<vùng>-<role>.log" 2>&1`, thêm một dòng `<method> <path> · <role>` trước mỗi lần gọi. Log chỉ giữ method, path, status, thời gian, tên key của response: không token, không dữ liệu người dùng. Phiên của role: endpoint đăng nhập với biến `E2E_<ROLE>_*` của `MAP.accounts`, token giữ trong biến shell của chính lệnh đó.
- **Hợp đồng**: status đúng nghĩa, shape lỗi nhất quán (mã + thông điệp + id truy vết), phân trang/lọc ở danh sách, header cache và id truy vết.
- **Input sai**: thiếu field, sai kiểu, id không tồn tại, id của tài khoản khác ⇒ 4xx có thông điệp, không 500, không lộ stack.
- **Độ trễ**: 10 lần GET endpoint chính của CUJ ⇒ median và chậm nhất.
- **Lặp và đồng thời**: POST tạo dữ liệu `af-audit-` hai lần cùng nội dung (cùng idempotency key nếu API có) ⇒ không tạo trùng; dọn sau khi thử.
- Không gọi endpoint thanh toán, gửi thông báo thật, xoá hay sửa dữ liệu không do bạn tạo. Không có `staging.url` ⇒ các tiêu chí cần gọi thử chấm theo code, ghi "Không chạy được".

## 5. Đọc sâu ≤ 10 file

Handler và use case của endpoint trong `FOCUS`, hotspot đầu, hai đầu của cycle/coupling mạnh nhất, client gọi service khác, consumer/job, migration mới nhất; đọc theo phần, chấm từng tiêu chí của §6. Dấu hiệu hay bị bỏ sót:
- **Dữ liệu**: ghi kép (DB + gọi service/gửi event không cùng transaction, không outbox); đọc-rồi-ghi không khoá hay version (mất cập nhật, đặt trùng); xoá cứng dữ liệu cần truy vết.
- **Chịu lỗi**: retry trên thao tác không idempotent; consumer ack trước khi xử lý (mất message khi lỗi); nuốt lỗi.
- **Ranh giới**: nghiệp vụ một việc rải ở nhiều service; thư viện dùng chung kéo theo nghiệp vụ; hai service luôn phải deploy cùng nhau.
- **An toàn**: secret trong code chỉ ghi `path:line`, không chép giá trị; dependency bỏ bảo trì hoặc lệch nhiều major.
- **Vận hành** (`READY.prototype`, `READY.ops`): dữ liệu mock/cờ tạm bật cứng lọt vào bản build, URL/khoá môi trường dev. Người dùng thấy hay mất dữ liệu ⇒ `ready: prototype`, còn lại `ready: beta`.
- Tuỳ chọn: chạy `surfaces.<key>.check` trong `WT` (output vào log) để đếm lỗi thật — chỉ khi deps đã có hoặc cài nhanh.

## 6. Checklist backend

| Mã | Tiêu chí | Đạt khi | Kiểm bằng |
|---|---|---|---|
| BE1 | **Ranh giới service và sở hữu dữ liệu** | Mỗi service một trách nhiệm và sở hữu dữ liệu của mình (không đọc/ghi bảng của service khác); không vòng gọi giữa service; một request không qua ≥ 3 chặng gọi đồng bộ | cây thư mục, `scan` cycles/coupling, `path:line` |
| BE2 | **Hợp đồng API** | Tài nguyên đặt tên nhất quán, có version; status đúng nghĩa; lỗi một shape (mã + thông điệp + id truy vết); danh sách có phân trang/lọc/sắp; spec (OpenAPI/proto) khớp thực tế | gọi thử staging, code route |
| BE3 | **Xác thực và phân quyền ở server** | Mọi endpoint kiểm danh tính, role và chủ sở hữu dữ liệu tại service, không chỉ ở gateway/client; service gọi nhau có xác thực | `MAP.unguarded`, ô `⛔` của `COVER`, handler `path:line` |
| BE4 | **Kiểm input và bảo vệ dữ liệu** | Validate ở biên (kiểu, độ dài, enum), query tham số hoá, chặn mass assignment, giới hạn upload và rate limit; secret ngoài code; PII không vào log | code, gọi thử input sai |
| BE5 | **Nhất quán và giao dịch** | Transaction trọn một aggregate; việc qua nhiều service dùng saga/outbox, không ghi kép; ràng buộc unique chặn trùng; thao tác tiền/đặt chỗ chịu được gọi đồng thời | code, gọi lặp |
| BE6 | **Chịu lỗi khi gọi nhau** | Lời gọi ra ngoài có timeout, retry có backoff + trần, circuit breaker hoặc fallback; service phụ chết không kéo sập luồng chính | code client nội bộ |
| BE7 | **Idempotency** | Thao tác ghi gọi lại không tạo trùng (idempotency key hoặc upsert); consumer chịu được message lặp và sai thứ tự | code, POST lặp dữ liệu `af-audit-` |
| BE8 | **Hiệu năng và mở rộng** | Không N+1, truy vấn có index, danh sách có trần, việc nặng ra hàng đợi, cache có invalidate; endpoint của CUJ: median ≤ 300 ms, chậm nhất ≤ 1 s trên staging; service không giữ state trong bộ nhớ | 10 lần gọi, code truy vấn |
| BE9 | **Schema và migration** | Ràng buộc (FK, unique, not null) khớp nghiệp vụ; migration tương thích ngược (thêm trước, bỏ sau), chạy lại được, không khoá bảng lớn | file migration |
| BE10 | **Sự kiện và tác vụ nền** | Event có schema + version; job idempotent, retry có trần, có dead-letter; lịch không chạy chồng | code consumer/job |
| BE11 | **Quan sát và vận hành** | Log có cấu trúc + id truy vết xuyên service, lỗi không bị nuốt, có metric (tỉ lệ lỗi, độ trễ), health/readiness, error reporting; hành động nhạy cảm có audit log | code, header phản hồi |
| BE12 | **Cấu hình và triển khai** | Cấu hình theo môi trường, không URL/khoá viết cứng; CI chạy lint, test, kiểm migration; deploy quay lui được | `scan` smells/ci, workflow |
| BE13 | **Cấu trúc trong service** | Handler → use case → repository một chiều, nghiệp vụ không nằm ở controller, không logic trùng giữa service, hotspot không ôm nhiều trách nhiệm | `scan` hotspots/upward/duplicates, `path:line` |
| BE14 | **Kiểm chứng được** | Nghiệp vụ của tính năng có unit/integration test, hợp đồng giữa service có contract test, hành vi chỉ ở server có test `api` | thư mục test, CI |

Repo một khối: BE1, BE6, BE10 chấm theo module trong khối, phần không có thì `—`.

## 7. Ưu tiên

Sửa ở nơi hay đổi: vấn đề trong hotspot, hoặc chặn hướng sản phẩm sắp đi (`FOCUS`, backlog) ⇒ lên đầu. Code ổn định ít đổi ⇒ chỉ ghi khi là rủi ro bảo mật, dữ liệu, hiệu năng. Không đề xuất viết lại toàn bộ, đổi framework, tách thêm service khi chưa có sức ép thật, hay đổi gu trái `CLAUDE.md`. Một phát hiện = một gốc, kèm mọi chỗ nó xuất hiện.

## 8. Body ticket (Task; Bug khi đang gây lỗi cho người dùng)

`### Vấn đề` (nguyên tắc bị vi phạm) · `### Bằng chứng` (`path:line`, số đo radar, dòng log gọi thử) · `### Tác động` (kịch bản cụ thể, vd "hai request đặt chỗ cùng lúc cùng thành công", "thêm một phương thức thanh toán phải sửa 5 file ở 3 service", "lỗi thanh toán không có log để truy") · `### Phương án` (mỗi phương án: đích đến + đánh đổi về dữ liệu, tương thích ngược, vận hành) · `### Khuyến nghị` (kèm các bước an toàn, mỗi bước một commit; SA chốt chi tiết) · `### Rủi ro khi sửa` (vùng dùng chung, migration, flow regression nên chạy) · `### Tiêu chí nghiệm thu`: hành vi người dùng không đổi (flow `…` pass) + tiêu chí đo lại được bằng gọi thử, `agentflow-audit scan` hoặc grep (vd "POST lặp cùng key trả cùng một đơn", "cycle `a` ↔ `b` không còn", "0 catch rỗng trong `<path>`") · `### Ngoài phạm vi`.
