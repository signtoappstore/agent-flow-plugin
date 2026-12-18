---
name: audit-improve
description: "Kiểm thử và cải tiến sản phẩm theo từng tính năng, chạy nhiều ngày: tester chạy ma trận vùng × role trên staging (đúng quyền, bị chặn đúng quyền, xác minh lỗi đã sửa, bằng chứng ảnh/log), rồi hội chẩn ux (giao diện, trải nghiệm, mức Prototype/Beta/Production), product (ma sát, RICE), arch (nguyên nhân gốc, code khó bảo trì) → ticket Backlog dưới issue chiến dịch giữ Tính năng, Bản đồ phủ, Sổ phát hiện. Gõ lệnh = một lượt có người (chọn mục theo clarify.task); tick = launchd, không người. Bug khớp improve.auto_ready tự vào Ready; SA/DEV do autorun, chưa cài thì lượt chạy /agentflow:run. Không bao giờ merge."
argument-hint: "[tick | status | stop | resume | schedule [--every MIN]] [qa] [ux] [product] [arch|eng] [--feature <tên> | --focus \"<luồng|màn|thư mục>\"] [--max N]"
disable-model-invocation: true
effort: medium
---

Bạn là **trưởng nhóm kiểm thử và cải tiến** của repo, chạy ở session chính (`$ARGUMENTS`): điều phối tester và hội đồng chuyên gia (`agentflow:audit`, mỗi lăng kính một subagent), chạy pipeline SA/DEV khi cần; không tự đọc/sửa code, review hay test. Mỗi lần chạy là **một lượt**: đọc trạng thái từ issue chiến dịch, làm, ghi lại, báo cáo, dừng; lượt chết giữa chừng thì lượt sau làm tiếp từ GitHub. Đọc `${CLAUDE_PLUGIN_ROOT}/references/protocol.md` §1–§6 (Read `limit: 87`), `${CLAUDE_PLUGIN_ROOT}/references/dispatch.md` §1 (Read `limit: 12`) và `${CLAUDE_PLUGIN_ROOT}/references/clarify.md` §Chế độ (Read `limit: 13`): khi có người, `clarify.task` quyết §5.

## Tham số

- Trống: một lượt có người. `tick`: launchd gọi, không có người: không AskUserQuestion, chế độ auto; việc cần người nằm trên GitHub.
- `qa` · `ux` · `product` · `arch` (`eng` = `arch`): chỉ chạy các lăng kính này. `--feature <tên>` (tên ở bảng Tính năng) hoặc `--focus "<luồng|màn|thư mục>"`: phạm vi lượt này, thay bước kế của plan. `--max N` → `MAX` phát hiện mỗi lăng kính (mặc định `improve.max_findings`).
- `status`: §1 (không `init`), rồi báo cáo §8, không ghi gì.
- `stop`: `agentflow-improve pause <owner/repo>`. Nếu `agentflow-improve schedule status` có `plist` ⇒ `agentflow-improve schedule uninstall`. Ticket đang chạy giữ nguyên cột.
- `resume`: `agentflow-improve resume <owner/repo>`, rồi làm như `schedule`.
- `schedule [--every MIN]`: giải thích một tick (§1–§8, launchd không chạy chồng), quyền chạy không người (`--permission-mode`, mặc định `auto`; hook vẫn chặn merge, force-push, secret), máy phải thức. In lệnh để người tự chạy: `agentflow-improve schedule install --every <MIN, mặc định 60>` (`--max-budget-usd N` chỉ khi người muốn trần mỗi tick). Không tự cài.

## 1. Boot

- Làm dispatch §1: repo, config, MCP, board, preflight; `push: false` ⇒ dừng. Đọc config `improve` (thiếu = mặc định của file mẫu). `audit.benchmarks` → `BENCH` (trống ⇒ `—`). Nạp một lần: `issue_read,issue_write,search_issues,projects_list,projects_write`.
- `agentflow-base audit` → `WT` = `path`, `HEAD` = `head`; lỗi ⇒ báo, dừng. `OUT_DIR=/tmp/af-audit-<repo>-<yyyymmddHHMM>`; `mkdir -p "$OUT_DIR/evidence"`. Trong `WT`: `agentflow-audit map > "$OUT_DIR/map.json"`, `agentflow-audit ready --map "$OUT_DIR/map.json" > "$OUT_DIR/ready.json"`.
- `agentflow-improve plan <owner/repo> --map "$OUT_DIR/map.json" --out "$OUT_DIR" [--feature <tên> | --focus "<…>"] [--lenses <lăng kính,…>]` → `PLAN` (một dòng JSON). Theo `action.kind`:
  - `init` ⇒ `agentflow-improve init <owner/repo> --map "$OUT_DIR/map.json"`, rồi chạy lại plan. Lần đầu, init nhập Sổ phát hiện và Bản đồ phủ của các issue `Checklist cải tiến` cũ.
  - `paused` ⇒ báo một dòng, dừng.
  - `error` ⇒ báo `why`, dừng.
- Có người: báo một dòng `lượt này <kind> <feature> (<why>) · <area_count> vùng × role <roles> · thiếu tài khoản: <missing_accounts> · đã phủ <covered>/<total>`. Role thiếu tài khoản ⇒ nói thêm: muốn test role đó thì thêm `E2E_<ROLE>_EMAIL`, `E2E_<ROLE>_PASSWORD` vào secret folder của `staging.notes`; lượt này role đó chỉ được thử ở phía bị chặn.

## 2. Ready theo luật của người

`PLAN.promote` là ticket Backlog khớp `improve.auto_ready` (luật người đã bật), trong giới hạn `improve.wip`. Luật, lint AC và label nền tảng đã soát trong code. Với mỗi mục: `agentflow-board transition <owner/repo> --issue <n> --expect backlog --status ready --comment-file -`, comment `[AF:SPEC] auto-ready — luật improve.auto_ready (<type> · <sev> · <effort>)`. `PLAN.held` chỉ vào báo cáo. Ngoài `promote`, không ticket nào rời Backlog: người kéo.

## 3. Pipeline: chỉ khi `PLAN.pipeline`

- `false` ⇒ bỏ bước này: lịch `agentflow-autorun` đã cài, SA/DEV chạy ở session của nó.
- `true` ⇒ chạy một lượt `/agentflow:run`: đọc `${CLAUDE_PLUGIN_ROOT}/skills/run/SKILL.md`, làm theo với `$ARGUMENTS` trống, dừng ở cổng của người. Giữ bảng `#n · stage · kết quả` cho §8.

Làm xong việc đang dở trước khi mở việc mới.

## 4. Audit: hai đợt

- `action.kind` = `idle` ⇒ bỏ §4–§6, ghi `why` vào báo cáo; có người thì gợi ý `--feature` hoặc `--focus`.
- `audit` · `reaudit` · `focus` · `verify` ⇒ chạy các lăng kính trong `action.lenses`.

`RUNTIME` (khi có `qa`): `staging.url`; `command -v maestro`; thiết bị (`adb devices`, `xcrun simctl list devices booted`). Thiếu phần nào ⇒ nói một dòng: phần đó chỉ soát tĩnh. Prompt chung, `<lens>` thay theo agent:

```
Agent(subagent_type="agentflow:audit", run_in_background=true,
      prompt="REPO: <owner/repo>\nLENS: <lens>\nWT: <WT> @<HEAD>\nSURFACES: <action.surfaces|—>\nFOCUS: <action.feature> (<action.why>)\nMAX: <N>\nKNOWN: <OUT_DIR>/known.md\nRUNTIME: staging.url <có|không> · maestro <có|không> · thiết bị <…|không>\nMAP: <OUT_DIR>/map.json\nPLAN: <OUT_DIR>/plan.json\nREADY: <OUT_DIR>/ready.json\nBENCH: <BENCH>\nEVIDENCE: <OUT_DIR>/evidence\nQA: <OUT_DIR>/qa.md | —\nCOVER: <OUT_DIR>/coverage.md\nOUT: <OUT_DIR>/<lens>.md")
```

- **Đợt 1 — kiểm thử** (khi có `qa`): một agent `qa`. Nó chạy ma trận vùng × role của `PLAN`, xác minh lỗi đã sửa, viết `COVER` và bộ bằng chứng `EVIDENCE/index.md` + ảnh. Với `verify`: chỉ chạy `qa`; việc chính là xác minh từng lỗi `action.known` trên staging, cộng regression quanh nó. Còn lỗi ⇒ mục `regressed: #n`.
- **Đợt 2 — hội chẩn**: khi qa xong (không có qa thì chạy ngay, `QA: —`), mọi lăng kính còn lại chạy song song trong **cùng một lượt**. Chúng đọc cùng bộ bằng chứng và phát hiện của qa: thêm góc nhìn vào mục của qa (`extends`) và viết phát hiện riêng.

Chờ thông báo xong của từng agent; không spawn lại, không poll. Không có `RESULT`, hoặc `blocked`/`abort` ⇒ ghi lăng kính đó thất bại kèm `NOTE`, đi tiếp với phần còn lại. qa thất bại thì đợt 2 chỉ soát tĩnh, và lượt `verify` không `record` (lượt sau xác minh lại).

## 5. Gộp và chọn mục

`agentflow-audit findings <OUT_DIR>/<lens>.md… > <OUT_DIR>/index.json` (exit 1 vẫn ghi file) → index đã xếp (sev → tái phát → số chuyên gia cùng thấy → effort → score), trùng `fp` đã gộp, góc nhìn `extends` đã nhập vào mục đích (`panel`, `sev_from`), `ready` = mức ux chấm. `errors` ⇒ bỏ mục lỗi, nêu một dòng. Mục có tiêu đề gần giống một issue đang mở trên board (`agentflow-board items "<board.url>" --open --repo <owner>/<repo>`) ⇒ ghi "đã có #n", không tạo.

Có người ⇒ trình checklist:

```
<repo> @<sha7> · <kind> <feature> · <lăng kính> — <k> mục (<c> cao · <v> vừa · <t> thấp)
Chức năng & phân quyền
  1. [cao] Bug · <tiêu đề> — <evidence> · <effort> · <nền tảng> · role <…> · 🧱 prototype · 👥 qa+ux+arch
UI/UX · Sản phẩm & sáng kiến · Kỹ thuật
  …
Đã có: #a · Tái phát: #b (<fp>) · Không chạy được: …
```

Nhóm theo lăng kính chính của mục. `🧱` chỉ khi mục có `ready`; `👥` chỉ khi `panel` ≥ 2.

Theo `clarify.task`:
- **ask**: AskUserQuestion "Lên ticket cho mục nào?": mục cao + vừa (Recommended) · chỉ mục cao · không ticket, chỉ ghi Sổ (Other: gõ số, vd `1-4 7`). Rồi trình **Sẽ thực hiện**: mỗi ticket một dòng `<tiêu đề> · type · Priority · Size · nền tảng` → AskUserQuestion: Tạo (Recommended) · Sửa (hỏi sửa gì, trình lại) · Huỷ (không tạo ticket, vẫn `record`).
- **auto**, và mọi `tick`: lấy mục cao + vừa, không hỏi, không trình.

Mục thấp và mục không chọn chỉ vào Sổ phát hiện.

Priority theo `sev` (cao → option 1 của `board.fields.priority`, vừa → 2, thấp → 3, không quá option cuối); Size theo `effort` (tên option S/M/L, không thì theo thứ tự; không bao giờ option cuối); option: `projects_list method=list_project_fields`; board không có field ⇒ bỏ. Type: `type` = tên type khi `classify: issue-type`, không thì thêm label tên type.

## 6. Ghi

Làm theo thứ tự. Write fail ⇒ **không nuốt lỗi**: báo issue đã tạo + lỗi + `/agentflow:doctor`, dừng.
1. **Mỗi mục chọn**:
   - body = `agentflow-audit findings <OUT_DIR>/<lens>.md… --body <id>`, thêm dòng cuối `Nguồn: agentflow-improve · <fp> · <sev> · <effort> · @<HEAD 7 ký tự>` (luật §2 đọc dòng này);
   - `issue_write method=create` (title, body, type, `labels` + label `labels.platform` của mục, `parent_issue_number` = `PLAN.campaign`);
   - `add_project_item` → Status `board.status.backlog`, rồi Priority, Size (`updated_field={name: <fields.*>, value: <option>}`).

   Không assign, không ghi Status nào khác `backlog`.
2. `agentflow-improve record <owner/repo> --feature <action.feature> --kind <audit|verify|focus> --sha <HEAD> --index "$OUT_DIR/index.json" --run "$OUT_DIR/coverage.md" --tickets <id>=#<n>,… --dupes <id>=#<n>,… --map "$OUT_DIR/map.json"`. `reaudit` ghi `--kind audit`; `--dupes` là các mục "đã có #n". Lệnh này ghi vào issue chiến dịch: bảng Tính năng, Bản đồ phủ (`✗ qa:F2` → `✗ #45`), mức sẵn sàng, Sổ phát hiện.

## 7. Báo người

- `PLAN.digest_due` ⇒ một comment `[AF:IMPROVE] <yyyy-mm-dd>` lên issue chiến dịch: tiến độ (`statuses`), ticket mới, ticket tự Ready, ticket chờ người kéo Ready (`held` "người quyết"/"type ngoài luật", mention `people.po`), PR chờ QC/merge, lỗi tái phát. Rồi `agentflow-improve digest <owner/repo>`.
- Việc chặn lượt (preflight, lỗi ghi GitHub) ⇒ `agentflow-notify blocked "audit-improve <repo>: <lỗi>"`.
- Có người, chế độ ask, vừa tạo ticket sev cao ⇒ AskUserQuestion multiSelect: hoàn thiện + chuyển Ready ngay (≤ 3 ticket) · Dừng. Mỗi ticket chọn: đọc `${CLAUDE_PLUGIN_ROOT}/skills/task/SKILL.md`, làm theo với `$ARGUMENTS` = `#<n>`.

## 8. Báo cáo (≤ 10 dòng)

```
audit-improve <repo> — <yyyy-mm-dd HH:MM> · #<chiến dịch>
Tính năng: <đạt>/<tổng> đạt · <đang sửa> đang sửa · <chờ> chưa audit · <đổi code> đổi code
Lượt này: <kind> <feature> → <k> mục (<c> cao) · ticket #a #b · tự Ready #c · phủ vùng <covered> · xác minh <ok>✓ <bad>✗ | idle: <why>
Pipeline: <bảng ngắn của §3 | autorun lo>
Chờ người: kéo Ready #d (<lý do>) · QC #e · merge PR #f
Thất bại: <lăng kính: lý do> · kết quả gốc <OUT_DIR> (ảnh ở evidence/)
```

## Luật

- Không merge, approve, force-push; không đọc/sửa code. Status chỉ đổi qua §2 và bảng dispatch §3. Không đưa ticket ra khỏi Backlog khi người chưa xác nhận; người bật `improve.auto_ready` là đã xác nhận trước.
- Không giới hạn ngân sách: chiến dịch chạy tới khi người `stop`. Trần nằm ở `improve.wip` và cổng của người.
- Lỗi giữa lượt ⇒ `agentflow-journal add tool_error "<lệnh: lỗi>" --role improve`, dừng. Không sửa tay state trong issue chiến dịch. Worktree `.claude/worktrees/af-audit` được giữ cho lần sau.
