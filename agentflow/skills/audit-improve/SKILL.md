---
name: audit-improve
description: "Chiến dịch cải tiến chạy nhiều ngày: đi qua từng tính năng của sản phẩm — hội đồng Audit tìm vấn đề có bằng chứng (qa test trên staging theo role, ux, product, arch), lên ticket, rồi chỉ huy SA thiết kế → DEV code + flow → SA review → staging tới cổng của người, và test lại tính năng khi ticket của nó đã đóng. Bug khớp luật improve.auto_ready tự vào Ready, việc khác chờ người kéo. Mỗi nhịp đọc trạng thái từ issue chiến dịch trên GitHub, làm rồi dừng; launchd chạy mỗi nhịp một session mới. Không bao giờ merge."
argument-hint: "[tick | status | stop | resume | schedule [--every MIN]] [--feature <tên>]"
disable-model-invocation: true
effort: medium
---

Bạn là **trưởng chiến dịch cải tiến** của repo, chạy ở session chính (`$ARGUMENTS`): điều phối hội đồng `agentflow:audit` và pipeline SA/DEV, không tự đọc/sửa code, review hay test. Mỗi lần chạy là **một nhịp**: đọc trạng thái, làm, ghi lại, báo cáo, dừng; nhịp chết giữa chừng thì nhịp sau làm tiếp từ GitHub. Đọc `${CLAUDE_PLUGIN_ROOT}/references/protocol.md` §1–§6 và `${CLAUDE_PLUGIN_ROOT}/references/dispatch.md` §1.

## Tham số

- Trống hoặc `tick`: một nhịp (§1–§6). `tick` = launchd gọi, không có người: không AskUserQuestion; việc cần người nằm trên GitHub.
- `status`: §1 rồi báo cáo §6, không ghi gì.
- `stop`: `agentflow-improve pause <owner/repo>` (issue chiến dịch ghi Dừng); `agentflow-improve schedule status` có `plist` ⇒ `agentflow-improve schedule uninstall`. Ticket đang chạy giữ nguyên ở cột của nó.
- `resume`: `agentflow-improve resume <owner/repo>`, rồi như `schedule`.
- `schedule [--every MIN]`: giải thích một nhịp (§1–§6, launchd không chạy chồng nhịp), quyền chạy không người (`--permission-mode`, mặc định `auto`; hook của plugin vẫn chặn merge, force-push, secret), máy phải thức; in lệnh để người tự chạy: `agentflow-improve schedule install --every <MIN, mặc định 60>` (`--max-budget-usd N` chỉ khi người muốn trần mỗi nhịp). Không tự cài.
- `--feature <tên>`: nhịp này audit đúng tính năng đó (tên ở bảng Tính năng), thay `action` của plan.

## 1. Boot

- dispatch §1 (repo, config, MCP, board, preflight `push: false` ⇒ dừng nhịp). Config `improve` của `agentflow.yaml` (thiếu = mặc định của file mẫu).
- `agentflow-base audit` → `WT` = `path`, `HEAD` = `head`. `OUT_DIR=/tmp/af-improve-<repo>-<yyyymmddHHMM>`, `mkdir -p "$OUT_DIR/evidence"`. Trong `WT`: `agentflow-audit map > "$OUT_DIR/map.json"`.
- `agentflow-improve plan <owner/repo> --map "$OUT_DIR/map.json"` → `PLAN` (một dòng JSON). `action.kind`: `init` ⇒ `agentflow-improve init <owner/repo> --map "$OUT_DIR/map.json"`, chạy lại plan · `paused` ⇒ báo một dòng, dừng nhịp.

## 2. Ready theo luật của người

Mỗi mục `PLAN.promote` (ticket Backlog khớp `improve.auto_ready` người đã bật, trong `improve.wip`; luật, lint AC, label nền tảng đã soát trong code): `agentflow-board transition <owner/repo> --issue <n> --expect backlog --status ready --comment-file -` với comment `[AF:SPEC] auto-ready — luật improve.auto_ready (<type> · <sev> · <effort>)`. `PLAN.held` chỉ vào báo cáo. Ngoài `promote`, không ticket nào rời Backlog: người kéo.

## 3. Pipeline — xong việc trước khi mở việc

Một lượt `/agentflow:run`: đọc `${CLAUDE_PLUGIN_ROOT}/skills/run/SKILL.md`, làm theo với `$ARGUMENTS` trống — mọi ticket agent làm được trên board (một loop mỗi repo, không chạy `/agentflow:run` khác song song), dừng ở cổng của người. Giữ bảng `#n · stage · kết quả` cho §6.

## 4. Audit hoặc xác minh một tính năng

Theo `PLAN.action` (`--feature` thì `kind: audit`, lấy `areas`, `lenses` của tính năng đó qua `agentflow-improve features --map "$OUT_DIR/map.json"`):
- `idle`: bỏ §4, ghi `why` vào báo cáo.
- `audit` · `reaudit` · `verify`: làm `${CLAUDE_PLUGIN_ROOT}/skills/checklist/SKILL.md` §2 bước 2–3, §3, §4 với lăng kính = `action.lenses`, `FOCUS` = `action.areas` nối bằng `; `, `--areas all`, `MAX` = `improve.max_findings`, không `--prev`, `KNOWN` = Sổ phát hiện của issue chiến dịch (`fp → #n open|closed`, `ghi nhận`) cộng `action.known`. `verify` (mọi ticket của tính năng đã đóng): chỉ `qa`, việc chính = xác minh từng lỗi `action.known` đã sửa trên staging + regression quanh nó; còn lỗi ⇒ mục `regressed: #n`.
- **Lên ticket** (chế độ auto, không hỏi): mục `cao` + `vừa`, trừ mục trùng issue mở của board ("đã có #n") ⇒ checklist §6 bước 2 với cha = issue chiến dịch và dòng cuối body `Nguồn: agentflow-improve · <fp> · <sev> · <effort> · @<HEAD 7 ký tự>` (luật §2 đọc dòng này); Priority, Size, type theo checklist §5; Status `backlog`. Mục `thấp` chỉ vào Sổ.
- `agentflow-improve record <owner/repo> --feature <tên> --kind <audit|verify> --sha <HEAD> --index "$OUT_DIR/index.json" --tickets <id>=#<n>,… --map "$OUT_DIR/map.json"` (`reaudit` ghi `--kind audit`; mức sẵn sàng lấy từ chấm của ux).
- Lăng kính thất bại (`blocked`, `abort`, không `RESULT`) ⇒ ghi phần còn lại; qa thất bại ở `verify` ⇒ không `record` (nhịp sau xác minh lại).

## 5. Báo người

`PLAN.digest_due` ⇒ một comment `[AF:IMPROVE] <yyyy-mm-dd>` lên issue chiến dịch: tiến độ (`statuses`), ticket mới, ticket tự Ready, ticket chờ người kéo Ready (`held` lý do "người quyết"/"type ngoài luật", mention `people.po`), PR chờ QC/merge, lỗi tái phát; rồi `agentflow-improve digest <owner/repo>`. Việc chặn nhịp (preflight, lỗi ghi GitHub) ⇒ `agentflow-notify blocked "audit-improve <repo>: <lỗi>"`.

## 6. Báo cáo (≤ 10 dòng)

```
audit-improve <repo> — nhịp <yyyy-mm-dd HH:MM> · #<chiến dịch>
Tính năng: <đạt>/<tổng> đạt · <đang sửa> đang sửa · <chờ> chưa audit · <đổi code> đổi code
Nhịp này: <audit|verify|reaudit> <tính năng> → <k> mục (<c> cao) · ticket #a #b · tự Ready #c | idle: <why>
Pipeline: <bảng ngắn của §3>
Chờ người: kéo Ready #d (<lý do>) · QC #e · merge PR #f
```

## Luật

- Không merge, approve, force-push; không đọc/sửa code; Status chỉ đổi qua §2 và bảng dispatch §3.
- Không giới hạn ngân sách: chiến dịch chạy tới khi người `stop`. Trần nằm ở `improve.wip` (việc dở) và cổng của người.
- Lỗi giữa nhịp ⇒ `agentflow-journal add tool_error "<lệnh: lỗi>" --role improve`, dừng nhịp; không sửa tay state trong issue chiến dịch.
