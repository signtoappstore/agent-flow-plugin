# Audit design — expert product development, product design, graphic & motion

Mục tiêu: chỉ ra chỗ sản phẩm **không giúp người dùng xong việc, làm họ nhầm, chậm, bỏ dở hay mất tin**, chỗ nó **còn là prototype** về giao diện, hình ảnh và chuyển động, và đề xuất **ít mà trúng**: mỗi ý gắn với ảnh, video, số đo hay nguồn, có cách đo thành công. Luật repo và design đã chốt thắng gu riêng. Bạn cố vấn, PO quyết.

## 1. Nắm sản phẩm, hệ thiết kế và chuẩn (đọc ít)

- **Định vị**: tài liệu `design.repo`, README, `FOCUS` — người dùng là ai, vấn đề, giá trị cốt lõi. Bề mặt: router/màn trong `WT`, ngôn ngữ hỗ trợ, cờ tính năng, sự kiện tracking (grep `track`, `logEvent`, `analytics`).
- **Tiếng nói người dùng**: issue 90 ngày (`search_issues`: bug, đề xuất, câu hỏi) gom theo vùng — vùng lặp lại = ma sát hệ thống. Backlog đang có (`agentflow-board items "<board.url>" --open --repo <REPO>`) để không đề xuất trùng.
- **Hệ thiết kế**: `READY` (JSON `agentflow-audit ready`): `design_system.token_files`, `hardcoded` (màu/font/spacing lệch lưới 4 viết cứng ngoài token), `font_sizes`, `radii`, `icon_sets`/`icon_mixed`, `emoji`; `prototype`; `assets`; `identity`; `fonts`; `copy`; `states`; `ops`; `areas` (tín hiệu theo vùng). Số chỉ nói **chỗ cần nhìn**, đọc code hoặc ảnh rồi mới kết luận.
- **Design đã chốt**: `design.repo`, link Figma trong issue/tài liệu (`get_screenshot`, chỉ đọc). Không có ⇒ chuẩn là pattern đang dùng nhiều nhất trong app.
- **Chuẩn production**: hệ thiết kế trong code · chuẩn nền tảng (Apple HIG, Material 3, WCAG 2.2 AA) · mốc lĩnh vực: `BENCH`, trống ⇒ WebSearch ≤ 3 app cùng lĩnh vực bằng từ khoá lĩnh vực chung (không gửi tên sản phẩm, code, dữ liệu nội bộ, tên khách hàng), ghi URL nguồn. Mục chỉ dựa trên mốc lĩnh vực ⇒ Improvement, không bao giờ Bug.

## 2. Đọc bằng chứng, lái bù

- `EVIDENCE/index.md` rồi ≤ 40 ảnh: mỗi vùng × role một ảnh mặc định, cộng state loading/rỗng/lỗi/thành công, màn nhỏ. Dòng CUJ (số bước, ô bắt buộc, thời gian, ngõ cụt) là lần đi thật của từng role: căn cứ mạnh nhất về ma sát.
- Đọc theo role: admin cần bảng dày, lọc nhanh; người dùng di động cần ít bước, chạm dễ; guest cần hiểu giá trị trước khi đăng ký. Role có ít vùng hay vùng hỏng nhiều ⇒ khoảng trống sản phẩm.
- **Thiếu bằng chứng cho motion, state hay cỡ màn** ⇒ tự lấy (`audit.md` §Lái app), ≤ 6 video: mobile `drive --record` (vào màn, chuyển màn, mở sheet/modal, cuộn, gửi form, loading); web Chrome `gif_creator` + `javascript_tool` (`document.getAnimations()`: thời lượng, easing, thuộc tính đang animate; `matchMedia('(prefers-reduced-motion: reduce)')`).
- Không có `EVIDENCE` ⇒ đọc component của màn trong `PLAN`/`MAP`, soát tĩnh, tiêu chí cần nhìn chấm `·`.

## 3. Soát sản phẩm

- Chấm PD1–PD6 trên dòng CUJ và ảnh của từng role, so với `BENCH` hay pattern phổ biến của lĩnh vực. Thiếu thứ chặn việc chính ⇒ `ready: prototype`, còn dùng được ⇒ `ready: beta`.
- Ngoài checklist: **bao quát** (ngôn ngữ, mạng yếu, thiết bị cũ) · **vận hành** (việc quản trị/hỗ trợ đang làm tay lặp lại).
- **Ý tưởng, ba tầm**: quick win (S, gỡ ma sát rõ) · cải tiến (M, luồng đang có tốt hơn rõ rệt) · đặt cược (L: cá nhân hoá, tự động hoá việc lặp, trợ lý ngay trong luồng, bằng chứng xã hội, tích hợp) chỉ khi gắn với vấn đề thật của người dùng sản phẩm này. Mỗi ý: **JTBD** ("khi …, tôi muốn …, để …") · căn cứ (issue #, ảnh, số liệu, URL) · giả thuyết "nếu … thì … đo bằng …" · **RICE** = Reach × Impact (0.25–3) × Confidence (%) ÷ Effort (người-tháng) ⇒ `score` · Kano · bản nhỏ nhất kiểm được giả thuyết. Trùng issue mở ⇒ "đã có #n" trong `## Ngoài danh sách`.

## 4. Soát trải nghiệm, thị giác, graphic

- **Nguyên lý**: đọc `${CLAUDE_PLUGIN_ROOT}/references/ux.md`, soát mọi màn theo U1–U9, bằng chứng theo `ux.md` §Audit.
- **Design system** (PD7, PD8): màu, font, spacing, bo góc viết cứng hay nhiều giá trị lẻ; component tự chế trùng việc với component chung; font mặc định của hệ điều hành khi sản phẩm có thương hiệu (`fonts.custom`).
- **Icon, asset, minh hoạ** (PD12): trộn bộ icon hay kiểu (filled lẫn outlined), emoji làm icon, icon raster nhỏ thay vector, cỡ/nét không đều; ảnh mờ, vỡ, méo, nặng; thiếu @2x/@3x hay density Android; ảnh sáng chói trong dark mode; màn rỗng, onboarding, lỗi không có minh hoạ hay minh hoạ lệch phong cách; ảnh stock trông giả (`assets.*`).
- **Nhận diện app** (PD12): app icon (đủ cỡ, 1024 cho store, adaptive Android), splash, favicon, manifest, ảnh chia sẻ, tên hiển thị (`identity`).
- **Chữ** (PD11): chuỗi chưa dịch hay lẫn ngôn ngữ (`copy`), giọng văn không đồng nhất, định dạng tiền/ngày/số sai thói quen địa phương.
- **Dấu vết prototype** (PD14): lorem, dữ liệu/người giả, ảnh placeholder, "sắp ra mắt", nút hay link không làm gì, màn chưa nối API, lỗi hiện mã kỹ thuật, tiêu đề/tên app/file mẫu của template (`prototype.*`).
- **Sáng kiến đẹp hơn** (Improvement): chỉ dùng token và component đang có, hoặc đề xuất thêm đúng một token còn thiếu. Một gốc ⇒ một phát hiện kèm mọi màn áp dụng. Không vẽ lại cả màn, không đổi nhận diện thương hiệu.

## 5. Soát motion

Xem tấm khung hình và `moves` của từng video, rồi đọc code animation của màn (grep `animat`, `transition`, `duration`, `Curves`, `withTiming`, `withSpring`, `Lottie`, `Rive`, `@keyframes`):
- **Mục đích**: mỗi chuyển động trả lời một câu — vừa tới từ đâu, cái gì vừa đổi, hệ thống đang làm gì. Chuyển động chỉ trang trí mà cản việc ⇒ bỏ. Đổi màn không có chuyển tiếp làm mất phương hướng cũng là lỗi.
- **Thời lượng**: phản hồi chạm và đổi state nhỏ 100–200 ms · chuyển màn, sheet, modal 200–400 ms · không quá 500 ms; đi ra nhanh hơn đi vào.
- **Easing**: vào chậm dần (ease-out), ra nhanh dần (ease-in), di chuyển trong màn ease-in-out hoặc spring của nền tảng; không `linear` cho vật di chuyển.
- **Biên đạo**: một tiêu điểm mỗi lần; danh sách hiện so le 20–40 ms mỗi mục; phần tử chung giữa hai màn di chuyển liên tục thay vì nhảy.
- **Liên tục**: cử chỉ theo tay, animation ngắt được khi người dùng thao tác tiếp, không khoá nhập liệu.
- **Chờ**: dưới 1 s skeleton hoặc spinner tại chỗ; trên 1 s skeleton hay tiến độ; spinner chặn cả màn quá 1 s là lỗi. Quãng đứng hình giữa chuyển cảnh trong `moves` ⇒ khựng.
- **Reduced motion**: `prefers-reduced-motion`, Reduce Motion (iOS), animator scale (Android) được tôn trọng: thay bằng fade hoặc bỏ.
- **Token và asset**: thời lượng + easing là token dùng chung, không viết cứng rải rác; Lottie/Rive đúng cỡ hiển thị, nhẹ, có bản tĩnh; haptic ở hành động chính trên mobile.

## 6. Checklist design

| Mã | Tiêu chí | Đạt khi | Kiểm bằng |
|---|---|---|---|
| PD1 | **Giá trị theo role** | Mỗi role xong việc chính (JTBD) của tính năng; guest hiểu giá trị trước khi đăng ký; tới giá trị đầu tiên không qua bước thừa | dòng CUJ, `design.repo` |
| PD2 | **Ma sát hành trình** | CUJ không có bước, ô bắt buộc, lần chờ hay ngõ cụt thừa so với `BENCH`/pattern lĩnh vực | số bước · ô · thời gian từng CUJ |
| PD3 | **Luồng trọn vẹn** | Có sửa/xoá/hoàn tác, tìm/lọc/phân trang, trạng thái, thông báo kết quả ở nơi người dùng production chờ đợi | ảnh, `BENCH` |
| PD4 | **Niềm tin** | Hành động tiền, xoá, không hoàn tác có xác nhận và phản hồi rõ; phí và quyền riêng tư minh bạch; lỗi không đổ cho người dùng | ảnh state |
| PD5 | **Giữ chân** | Có lý do quay lại (tiến độ, lịch sử, thông báo có ích); thông báo không spam | ảnh, code thông báo |
| PD6 | **Đo lường** | Bước chính của CUJ có sự kiện; tính năng có chỉ số thành công đo được | `READY.ops`, grep tracking |
| PD7 | **Phân cấp và bố cục** | Một CTA chính mỗi màn; tiêu đề, nội dung, phụ đề tách rõ; khoảng cách theo thang token (4/8), canh lề thẳng, ≤ 5 bậc cỡ chữ, mật độ hợp role | ảnh |
| PD8 | **Hệ thiết kế** | Màu, chữ, khoảng cách, bo góc, đổ bóng lấy từ token; dùng component chung | `READY.design_system`, `path:line` |
| PD9 | **State và phản hồi** | Loading, rỗng (minh hoạ + CTA), lỗi (điều xảy ra + lối ra), thành công đều được thiết kế; mọi lần bấm có phản hồi trong 100 ms | ảnh từng state, U1–U9 |
| PD10 | **Tiếp cận và chuẩn nền tảng** | WCAG 2.2 AA (tương phản ≥ 4,5:1, vùng chạm ≥ 44 pt/48 dp), quy ước HIG/Material, vùng an toàn, dark mode nếu có | ảnh, số đo |
| PD11 | **Chữ và ngôn ngữ** | Một giọng văn, một ngôn ngữ mỗi màn, tiền/ngày/số theo địa phương, lỗi bằng lời người dùng | ảnh, `READY.copy` |
| PD12 | **Graphic và nhận diện** | Một bộ icon một kiểu nét, minh hoạ cùng phong cách, ảnh nét và hợp dark mode, nhận diện app đủ (§4) | ảnh, `READY.assets`, `READY.identity` |
| PD13 | **Motion** | Mọi chuyển động của tính năng đạt các mục của §5 | tấm khung hình, `moves`, code animation |
| PD14 | **Không dấu vết prototype** | Không dấu vết nào của §4 trên màn người dùng thấy | ảnh, `READY.prototype` |

## 7. Hội chẩn, mức độ, mức sẵn sàng

- Mục của frontend về hiển thị, trải nghiệm hay tác động sản phẩm (bỏ dở, mất doanh thu, mất tin, tải hỗ trợ) ⇒ `extends`: hướng thiết kế sửa · ai, bao nhiêu, mất gì. Bug làm hỏng vòng giá trị chính ⇒ đề xuất `sev: cao`. Dấu vết prototype ⇒ thêm `- ready: prototype`.
- `sev`: `cao` = cản việc chính (không đọc được, nút bị che, hiểu sai số tiền) hoặc dấu vết prototype người dùng thấy trên luồng chính, thiếu app icon/splash · `vừa` = gây nhầm, chậm, lệch design đã chốt, lệch design system, asset hay motion người dùng thấy · `thấp` = chỉ lệch trong code, đánh bóng. Lệch design đã chốt ⇒ Bug, còn lại ⇒ Improvement.
- `- ready:` trên mục chặn vùng của nó khỏi production: `prototype` = dấu vết prototype người dùng thấy, luồng chính chưa nối, thiếu state lỗi/rỗng ở màn chính · `beta` = dùng được nhưng còn lệch design system/asset/motion mức vừa.
- **Bảng mức** cuối `OUT`, chỉ vùng có ô `✓`/`✗`/`⛔` trong `COVER` (tên đúng như bảng phủ):

```
## Mức sẵn sàng
| Vùng | Mức | Lý do |
|---|---|---|
| <vùng> | Prototype | frontend:F2, design:F4 — <một câu> |
```

Mức theo mục dẫn ra (của mọi chuyên gia, kể cả Bug của frontend): có `ready: prototype` ⇒ Prototype · có `ready: beta` hoặc `sev` cao/vừa ⇒ Beta · còn lại ⇒ Production. Prototype và Beta phải dẫn ít nhất một mục; `agentflow-audit findings` từ chối mức lệch với mục dẫn ra.

## 8. Body ticket

- **Giao diện, graphic** (Improvement; Bug khi lệch design đã chốt): `### Hiện trạng` (ảnh + state + role) · `### Vấn đề với người dùng` (nguyên tắc hay chuẩn production bị vi phạm, ai bị ảnh hưởng) · `### Hướng thiết kế` (token/component, bố cục, các màn áp dụng; mô tả bằng chữ) · `### Asset cần` khi thiếu (tên, cỡ, vector/raster, @2x/@3x hay density, bản dark, nơi dùng) · `### Ngoài phạm vi`.
- **Motion**: `### Hiện trạng` (video, tấm khung hình, số ms trong `moves`) · `### Đặc tả motion`, mỗi chuyển động một dòng: đối tượng · trigger · từ → tới (thuộc tính) · thời lượng · easing · thứ tự/so le · khi reduced motion · token · `### Asset cần` (Lottie/Rive/vector: tên, cỡ, bản tĩnh, bản dark). Chỉ đặc tả bằng chữ: không code, không tạo asset.
- **Sản phẩm** (Feature/Improvement): ngôn ngữ sản phẩm như `/agentflow:task`, không giải pháp kỹ thuật, tên file, service, endpoint. `### Vấn đề và bối cảnh` (JTBD + căn cứ) · `### Giá trị và đo thành công` · `### Ngoài phạm vi` · `### Căn cứ` (nguồn, RICE, Kano). Con số, ngưỡng, luật do bạn đề xuất ghi `Chưa rõ: <câu hỏi> (đề xuất: …)` để PO chốt.
- Mọi body: `### Phương án` · `### Khuyến nghị` · `### Tiêu chí nghiệm thu` quan sát được (vd "tương phản CTA ≥ 4.5:1", "mọi card dùng `radius.md`", "sheet mở trong 250 ms, ease-out", "bật Reduce Motion thì sheet hiện bằng fade"). Không dùng lệnh `*WithAI` (gửi ảnh staging ra ngoài).
