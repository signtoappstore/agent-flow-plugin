# Nguyên lý UX — người dùng hiểu ngay, dùng dễ

Một nguồn cho PO (`/agentflow:task`), SA, DEV, chuyên gia design của Audit khi ticket có màn. AC, `CLAUDE.md` và design đã chốt thắng file này. **Phần để ngỏ** = cách hiện hành vi AC đã nói (bố cục, component, phản hồi, tiếp cận); hành vi mới người dùng thấy (bước, hoàn tác, xác nhận, chữ, state AC không có) = ngoài AC. Dẫn mã `U<n>` khi đề xuất, chọn hay báo lỗi.

## Nguyên lý

- **U1 Một việc chính.** Mỗi màn một mục đích, một hành động chính nổi nhất (vị trí, cỡ, tương phản); thứ không phục vụ việc đó thì bỏ, gộp hoặc để sau "Thêm".
- **U2 Giá trị trước, đòi hỏi sau.** Người mới chạm giá trị cốt lõi ngay lần dùng đầu, ít bước nhất (Duolingo cho học trước khi đăng ký, TikTok cho xem ngay): sản phẩm cho phép thì đăng ký, xin quyền, form dài dời tới lúc cần; bắt buộc tài khoản ⇒ ít ô nhất, cho dán, tự điền OTP/mật khẩu. Điền sẵn, mặc định an toàn, dùng lại dữ liệu đã có thay vì hỏi lại.
- **U3 Quen thuộc, nhất quán.** Pattern của nền tảng (HIG, Material) và component sẵn có của app trước khi chế mới; trông giống nhau thì hành xử giống nhau; cùng việc cùng nhãn, vị trí, icon; màu mang nghĩa (lỗi, cảnh báo, thành công) thống nhất; icon không phổ biến có nhãn chữ.
- **U4 Rõ hơn tối giản.** Chữ của người dùng, không thuật ngữ nội bộ hay mã lỗi; thứ bậc bằng thứ tự, khoảng cách, tương phản; thông tin cần để quyết định hiện ngay tại chỗ (giá, số dư, hạn, còn bao lâu) thay vì bắt nhớ; ít lựa chọn mỗi bước, tuỳ chọn nâng cao mở dần.
- **U5 Luôn cho biết đang xảy ra gì.** Chạm có phản hồi ngay; chờ có chỉ báo (không nháy khi xong nhanh), việc dài có tiến độ hoặc bước và cho huỷ, không khoá cả màn khi không cần; cập nhật lạc quan chỉ với việc đảo được, không với tiền; nút gửi khoá khi đang gửi (không gửi đôi); mỗi state của Chuẩn AC hiện rõ: rỗng có hướng dẫn + hành động, thành công được xác nhận, disabled nói vì sao.
- **U6 Tha thứ lỗi.** Chặn lỗi từ thiết kế: chọn thay gõ, ràng buộc, nhãn luôn thấy, kiểm tra tại ô, bàn phím đúng kiểu. Đảo được thì cho hoàn tác thay vì hỏi (Gmail "Hoàn tác"); chỉ xác nhận việc không đảo được hoặc mất tiền/dữ liệu, nói rõ hậu quả, nút ghi đúng hành động ("Xoá 3 ảnh", không "OK"). Lỗi nói chuyện gì xảy ra + làm gì tiếp; lỗi, quay lại hay ra nền không mất dữ liệu đã nhập, bỏ dở form dài thì hỏi lưu nháp hay bỏ. Luôn biết mình ở đâu, quay lại được, không ngõ cụt.
- **U7 Đáng tin.** Chỉ hỏi dữ liệu cần, lúc cần, kèm lý do; tiền, phí, hậu quả hiện đủ trước bước chốt; việc quan trọng có xác nhận kết quả và trạng thái tra lại được. Không dark pattern: gấp giả, phí ẩn, chọn sẵn có lợi cho app, nút từ chối làm người dùng thấy có lỗi, huỷ khó hơn đăng ký.
- **U8 Cho mọi người.** Chữ phóng to không cắt, tràn hay vỡ bố cục; tương phản chữ ≥ 4.5:1, icon và viền ô ≥ 3:1; vùng chạm ≥ 44pt/48dp; phần tử bấm được có nhãn cho trình đọc màn hình; không truyền nghĩa chỉ bằng màu; vuốt, kéo, giữ luôn có lối bấm thấy được; dark mode, màn nhỏ, tai thỏ, bàn phím không che ô; dấu tiếng Việt không bị xén.
- **U9 Chăm chút khoảnh khắc chính và kết thúc.** Lúc người dùng nhận giá trị và màn hoàn tất được làm kỹ nhất: xác nhận rõ, bước tiếp theo, giọng văn ấm, ghi nhận nỗ lực; tiến độ thấy được (bước 2/3, checklist) kéo người dùng tới đích; chuyển động chỉ để nối nguyên nhân với kết quả, không trang trí.

## PO

Feature/Improvement có màn, khi mục tiêu đã rõ: đi qua luồng PO kể theo U1, U2, U4, U6, U7, U9 (state đã ở Chuẩn AC, không đặt ngưỡng thời gian). Đề xuất ≤ 3 chỗ lệch, ưu tiên chỗ người dùng mất tiền/dữ liệu, bỏ dở hay hiểu sai, kèm `U<n>`, để PO chọn thành AC; chưa chọn thì không vào ticket. Chế độ auto hay Tự quyết: chỉ thêm AC theo căn cứ của `clarify.md` §Task (bản nhỏ nhất an toàn), còn lại vào Ngoài phạm vi.

## SA

Ticket có màn: mục **UX** trong `[AF:SA] design` (≤ 12 dòng, trong trần dòng): luồng (vào → các bước → kết thúc) · hành động chính mỗi màn · component/token dùng lại (path vào Bản đồ code) · cách hiện từng state và chữ của AC (AC thiếu ⇒ Điểm mơ hồ; `Không áp dụng` thì bỏ) · phản hồi khi chờ · chặn lỗi, hoàn tác hay xác nhận AC đã nói · tiếp cận. Chọn theo U1–U9 trong phần để ngỏ; ý ngoài AC ⇒ dòng "Đề xuất UX (ngoài phạm vi)" kèm `U<n>`, không thiết kế.

## DEV

Dựng theo mục UX của thiết kế; thiết kế không có mục này ⇒ tự áp U3–U8 trong phần để ngỏ, ghi ở mục Giải pháp của PR. Tự review trên code trước khi push: màn đã chạm đạt U1, U3, U5, U6, U8 trong phần để ngỏ (ảnh soát ở lượt verify theo `automation.md` §Ảnh UI/UX). "Đề xuất UX" của thiết kế và lệch `U<n>` mà sửa thì đổi AC ⇒ PR mục "Ngoài phạm vi / đề xuất", kèm mã.

## Audit

Lăng kính ux soát mọi màn theo U1–U9; `### Vấn đề với người dùng` dẫn mã bị vi phạm. Bằng chứng từng mã: U2 = số bước từ mở app tới giá trị đầu của guest/người mới, bức tường đăng ký/quyền trước giá trị (khi được dùng trước) · U5 = chờ không chỉ báo, bấm đúp gửi hai lần · U6 = hộp xác nhận cho việc đảo được, mất dữ liệu đã nhập · U7 = dark pattern, phí hiện sau bước chốt · U9 = màn hoàn tất cụt.
