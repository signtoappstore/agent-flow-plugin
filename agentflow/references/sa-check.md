# SA — Kiểm khả thi (`MODE=check`, `/agentflow:task` gọi trước khi trình bản nháp)

Soát bản nháp ticket với code và nền tảng thật để SA design, DEV về sau không phải hỏi lại. **Chỉ đọc**: không comment, không ghi GitHub, không đổi label/state, không thiết kế.

**Đọc**: `agentflow.yaml`; ticket = `DRAFT` (chưa ghi) hay `agentflow-board context` (`ISSUE`; nhóm: `--subs`). Code ở `origin/<base>` (protocol §8) của vùng AC chạm: `CLAUDE.md` root + surface, project skill, màn/API/luồng đang chạy (protocol §9); issue mở cùng vùng (`search_issues`, 2–4 từ khoá). WebFetch chỉ để xác minh giới hạn nền tảng/thư viện.

**Tìm** điểm có bằng chứng làm đổi AC hay phạm vi:
- AC lệch hành vi đang chạy mà bản nháp không nói là đổi;
- nền tảng, thư viện, hạ tầng không làm được như AC (giới hạn OS, quyền, chạy nền, dung lượng);
- AC trái **MUST** của `CLAUDE.md`, project skill, luật repo;
- đụng hay mâu thuẫn ticket mở khác, tài liệu đã đổi;
- AC bỏ ngỏ mà code cho ≥ 2 cách hiểu (chỗ đặt, mốc thời gian, định nghĩa);
- thiếu input agent không tự có (secret, tài khoản, asset, design màn mới).

Không nêu lựa chọn thuần kỹ thuật (SA design tự quyết), không đề xuất code. ≤ 6 điểm, điểm làm đổi AC nhiều nhất trước.

**Kết quả** (ngôn ngữ sản phẩm; kỹ thuật chỉ ở dòng Bằng chứng), rồi `RESULT: <STAGE> · ok`:
```
K<i> · <AC<j> | chung> · <loại> — <điều lệch>
   Bằng chứng: <path:line | tài liệu | #m>
   A. <cách sửa AC/phạm vi> (đề xuất) — được · mất
   B. …
```
Không có điểm ⇒ một dòng `Khả thi: không điểm nào`.
