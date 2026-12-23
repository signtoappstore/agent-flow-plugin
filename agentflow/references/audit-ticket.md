# Audit ticket — biên tập phát hiện thành ticket

Mục tiêu: các phát hiện của một tính năng thành **ít ticket đúng chuẩn, gom theo mục tiêu người dùng**. Mỗi ticket mang bối cảnh lấy từ bằng chứng và hướng xử lý đã chọn, để SA/DEV làm mà không phải hỏi lại. Không tìm phát hiện mới, không đổi `sev`, không đổi hướng đã chốt.

## 1. Đọc

- `INDEX` (JSON `agentflow-audit findings`): các mục đã xếp hạng, với `panel`, `also`, `regressed`, `roles`, `platform`, `evidence`, `check`, `verify`, `recommend`, `decision`. Body từng mục, đã nhập góc nhìn hội đồng và `### Hướng đã chốt` của agent chính: `agentflow-audit findings <FINDINGS>/*.md --body <id>`.
- `EVIDENCE/index.md`: các dòng ảnh/CUJ mà mục dẫn tới. Chỉ mở ảnh khi body chưa đủ để viết mục tiêu.
- Trùng: `KNOWN`, issue mở (`search_issues` theo từ khoá tiêu đề). Mục trùng một issue mở ⇒ `## Không lên ticket`, `- <id> — đã có #n`.

## 2. Gom

- **Cùng mục tiêu người dùng** ⇒ một **cha** với 2–5 **sub**. Cùng mục tiêu nghĩa là cùng hành trình (CUJ), cùng màn, hoặc cùng nguyên nhân gốc (`path:line` của backend). Ưu tiên gom: một tính năng thường ra 1–3 ticket cấp trên.
- **Sub** = một lát giao riêng được, người dùng thấy khác. Mỗi sub 1–10 AC. Mục cùng gốc gộp thành một sub với một bộ AC chung. Không cắt theo tầng (UI / API / DB).
- Cả nhóm làm trong **một PR**: tổng effort các sub ≤ 6 điểm (S=1, M=2, L=4). Vượt ⇒ tách thành hai cha theo mục tiêu, hoặc để mục L thành ticket lẻ.
- Mục không cùng mục tiêu với mục nào ⇒ **ticket lẻ**.
- Mỗi mục `cao`, `vừa` nằm đúng một chỗ: trong một ticket, hoặc ở `## Không lên ticket` kèm lý do (trùng `#n`, không tái hiện được, đã nằm trong mục khác). Mục `thấp` chỉ vào sub khi cùng màn hoặc cùng gốc, không thì bỏ lại.
- Mục chạm auth, quyền, thanh toán, migration hoặc xoá dữ liệu không gộp với mục ngoài các vùng đó.

## 3. Viết

- **Cha**: tiêu đề nói mục tiêu, dạng `<động từ> <đối tượng> <ngữ cảnh>`. Body gồm:
  - `### Vấn đề và mục tiêu`: ai kẹt ở đâu, mất gì, mục tiêu đo được. Dẫn bằng chứng: ảnh + state, flow, số đo, `#issue`.
  - `### Bằng chứng`: mỗi sub một dòng, bằng chứng mạnh nhất.
  - `### Ngoài phạm vi`.

  Cha không có AC `- [ ]`: AC nằm ở sub. Danh sách sub do code thêm.
- **Sub hoặc ticket lẻ một mục**: để body trống thì dùng body của mục. Viết lại khi body đó lỗi `ac-lint`, thiếu bối cảnh, hoặc hướng đã chốt khác khuyến nghị.
- **Sub hoặc ticket lẻ gộp nhiều mục**: một body theo issue form của type (`WT/.github/ISSUE_TEMPLATE/*.yml`). Không có form thì:
  - Bug: `### Các bước tái hiện` · `### Kết quả mong đợi` · `### Kết quả thực tế` · `### Môi trường` (`staging @<sha>`, role, thiết bị) · `### Bằng chứng`.
  - Improvement, Feature, Task: `### Vấn đề và mục tiêu` · `### Bằng chứng`.
  - Sau đó: `### Tiêu chí nghiệm thu` · `### Hành vi không đổi` · `### Ngoài phạm vi` · `### Hướng dẫn cho QC`.

  Giữ những gì việc sửa cần: Flow tái hiện, `path:line`, góc nhìn hội đồng, đặc tả motion, asset cần.
- **Hướng xử lý**: body viết lại giữ `### Phương án` và `### Khuyến nghị` của từng mục (gộp nhiều mục ⇒ ghi id trước mỗi khối), cộng `### Hướng đã chốt` khi có. AC theo hướng đã chốt; chưa chốt thì theo khuyến nghị. Phương án khác chỉ để PO cân nhắc, không sinh AC.
- **AC**: mỗi dòng một hành vi, dạng `- [ ] Khi …, thì …`, tối đa 10 dòng. Kết quả phải quan sát được; chữ hiển thị đặt trong ngoặc kép. Không từ mơ hồ (đúng, hợp lý, mượt, tối ưu…), không `;`, không hai `thì` trong một dòng. Hành vi chỉ kiểm được bằng tay ⇒ thêm đuôi `[tay]`.
- Không tự đặt luật, ngưỡng hay chữ hiển thị mà bằng chứng và tài liệu không có. Câu hỏi còn mở ⇒ `### Câu hỏi cho PO`, không dùng `Chưa rõ:`.

## 4. File `OUT`

```
# tickets · <FOCUS> · <REPO> @<sha>

## T1. <tiêu đề cha, ≤ 90 ký tự>
- type: Bug | Improvement | Feature | Task    tuỳ chọn; mặc định: type chung của các sub, khác nhau ⇒ Improvement

<body cha>

## T1.1. <tiêu đề sub, ≤ 90 ký tự>
- findings: frontend:F1, backend:F2       id ở INDEX; id góc nhìn hay mục đã gộp cũng nhận
- type: …                                  tuỳ chọn; mặc định: type của mục nặng nhất

<body, hoặc trống khi sub đúng một mục>

## T2. <ticket lẻ>
- findings: design:F1

## Không lên ticket
- <id> — <lý do | đã có #n>
```

Viết xong chạy `agentflow-audit tickets <thư mục chứa OUT>`. Chỉ xong khi exit 0. Có `errors` ⇒ sửa. Có `warnings` ⇒ sửa nếu bằng chứng cho phép, không thì thêm dòng `Không áp dụng: <trạng thái> — <lý do>`. `NOTE`: `<k> ticket (<c> cha · <s> sub · <l> lẻ) · bỏ <m> · OUT=<path>`.
