# Báo cáo lỗi dựng video — 29/12/2026

## Kết luận

**Giả thuyết đúng một phần về kiến trúc, nhưng dữ liệu không ủng hộ kết luận lỗi chủ yếu do AI viết TSX.** `scene_prompt()` yêu cầu một file TSX hoàn chỉnh, có contract/style/tài nguyên ràng buộc; `recover_scene()` gọi AI → compile → kiểm tra trình duyệt/ảnh, tối đa 4 lượt, riêng visual chỉ cho sửa một lần ([motion_canvas_motion.py:136](../motion_canvas_motion.py#L136), [606](../motion_canvas_motion.py#L606)).

- PostgreSQL tại **08:31:42 UTC, 29/12/2026**: 103 job, 138 attempt, 1.039 event. Trong 23 job video: 4 completed, 13 failed, 5 cancelled, 1 interrupted. **12/13 job video đang failed dừng tại `script`, chỉ 1 tại `graphics`**. Có 28/63 job kịch bản completed; không phải mọi kịch bản mới đều lỗi. Nguồn: SELECT ở cuối báo cáo, `jobs.kind/status/stage`.
- Bỏ lỗi lặp ở video cha: **46 attempt lỗi/từ chối/gián đoạn** của job con; nổi bật là schema/ngữ nghĩa kịch bản (9), dừng/restart (7), bản đồ (5), CLI (5), visual review (4). Không cộng 86 event có trường error vào số này.
- Trong **29 file lỗi cảnh còn lưu** (không phải toàn bộ lịch sử), chỉ **4/29 (13,8%)** là lỗi cú pháp/kiểu TSX; thêm 4 lỗi tại cổng compile là **đầu vào pipeline mâu thuẫn**, xảy ra trước khi đọc TSX. Visual 8, trình duyệt 5, HTTP/CLI 6, tiếp xúc nhân vật 2. Nguồn: bảng B.

Chưa có bằng chứng dựng ổn định với input báo chí bất kỳ: tập dữ liệu nhỏ, có bản chạy thử, có job bị hủy và code/log thuộc nhiều thời điểm. Đọc code ở working tree nhánh `feat/studio-codex-cli` đang có thay đổi sẵn; **không coi code hiện tại là phiên bản đã gây mọi lỗi cũ**. Chỉ đọc dữ liệu, không chạy job/AI/test/render, không sửa code hoặc commit.

## Phạm vi và cách đếm

Đã duyệt `storage/` (6.065 file ở đầu lần kiểm kê), cấu hình `VIDEO_STORAGE_DIR` hiệu lực là `storage`; PostgreSQL được đọc trực tiếp bằng kết nối `default_transaction_read_only=on`, chỉ SELECT. Tìm được 29 error, 1 repair, 70 response; 6 report và 6 event stream của script agent, trong đó một cặp thuộc `debug_retry`, không tính thành job độc lập.

Các tên viết tắt dưới đây là **đường dẫn thật**, dùng để rút gọn dẫn chứng. Các log lỗi `.txt` và JSON một dòng được dẫn ở dòng 1 nếu không ghi khác.

| Tên | Thư mục dưới `storage/previews/` | Style lưu trong `render_config.json` |
|---|---|---|
| D | `15d2a814bdfa49538fd0e84fdd25ec09/` | data-visualization |
| W | `ban-tin-du-bao-thoi-tiet-ngay-24-12-2026--b4b9fb81c02f400ea5e8e66e80f2328e/` | character-cartoon |
| V | `canh-giac-cuoc-goi-cap-nhat-vneid-cho-con--cecbdacb1bf04ece84818105050e4722/` | storytelling-cartoon-2d |
| H | `ha-noi-han-che-xe-xang-trong-vung-phat-thai-thap-nhu-the-nao--8c622e7dcf964c95bc2f4452e0842f7a/` | animated-map-infographics-2d |
| A | `kham-pha-suc-manh-ai-vai-1-3-cua-viettel--b9e1bdb59d62489e99c6e142f6f7eee1/` | character-cartoon |
| N29 | `muoi-tin-noi-bat-ngay-29-12-2026--8e7d7841d4c344fca7aa7235d62f6d04/` | character-cartoon, xeko_whiteboard_v1 |
| N28 | `tin-noi-bat-ngay-28-thang-12-nam-2026--99d73be421f444c0ba7ce7a5fa7cb922/` | character-cartoon, xeko_whiteboard_v1 |

## A. Lỗi kết thúc attempt trong PostgreSQL

Đơn vị: một `(job_id, number)` có status `failed/interrupted/rejected`, bỏ `kind=videos`. Mỗi attempt vào một hàng; phân loại theo thông báo lỗi. CC = character-cartoon; ST = storytelling-cartoon-2d; MAP = animated-map-infographics-2d; `?` = không có style trong request/state. ID dưới đây viết không có gạch nối, tương đương UUID trong DB. **DB là dẫn chứng trực tiếp khi không còn file log**, không suy ra nội dung log đã mất. Cột hàm chỉ nơi kiểm tra/phát lỗi, không mặc nhiên là bug.

| Loại lỗi | Số lần | Số job | Style | Một ví dụ cụ thể | File:hàm phát hiện/phát lỗi | Retry tự sửa? |
|---|---:|---:|---|---|---|---|
| Kịch bản: schema/ngữ nghĩa | 9 | 9 | ST 5, MAP 3, CC 1 | DB `b8620954e9ca4d85aa10df526cfe33f0:1`: `group` là list; không còn log file | `style_capabilities.py:185 VisualRequirement`; `scene_design.py:324 design_errors`; `character_composition.py:276 validate_plan` | Chưa có bằng chứng cùng job tự sửa |
| Hạ tầng: dừng/restart | 7 | 7 | MAP 2, ST 1, ? 4 | DB `c649e86f31304e5cb8029a7344d9e3ea:1`; `storage/scripts/c649e86f31304e5cb8029a7344d9e3ea/script_agent_events.jsonl:12` đã `completed=true` nhưng attempt interrupted | `backend/scripts.py:89 __init__`, `:265 close` | Có job sau này completed; không chứng minh tự resume |
| Bản đồ: thiếu dữ liệu/nguồn, waypoint, GeoJSON | 5 | 5 | MAP | `storage/scripts/f2cba6e77cdc446faf7ac79aae73f56e/script_agent_report.json:1`: không đọc được `osm` | `map_scene.py:143 load_dataset`, `:191 validate_map_script`; `map_routes.py:35 _route_spec`, `:163 prepare_routes` | f2c hết 4 vòng kiểm tra, chưa đạt |
| Hạ tầng: CLI/không nộp kết quả | 5 | 5 | CC 4, ST 1 | DB `cecbdacb1bf04ece84818105050e4722:2`; `V/prompts/phase_2_error_1.txt:1` | `backend/codex_cli.py:526`; `backend/codex_task_session.py:205 execute_task` | V đạt ở job attempt 4; đã qua cả sửa pipeline, không quy hết cho retry AI |
| Visual review | 4 | 2 | CC; edit không lưu style, nguồn N29 | DB `8e7d7841d4c344fca7aa7235d62f6d04:3`; `storage/graphics/8e7d7841d4c344fca7aa7235d62f6d04/worker.log` | `cartoon_review.py:121 review_plan`, `:187 check_verdict` | N29 completed ở attempt 5; edit `4d8a…:1` vẫn failed |
| Kịch bản: từ chối input | 3 | 3 | CC | DB `4f0db0658629429b8a78642f7aa82675:1`: từ chối khẩu hình; không còn log file | `style_capabilities.py:176 rejection`; kiểm tra input trong `plant_kurzge.py:351 validate_input` | Không có log tự sửa; rejected không đồng nghĩa bug |
| Nhân vật: kit thiếu/ảnh sinh sai tỷ lệ hoặc vị trí | 3 | 2 | CC 2 lượt, ST 1 | DB `b4b9fb81c02f400ea5e8e66e80f2328e:1–2`; `ad0a4ae4031e4b5bbf3e26151f079976:1` thiếu kit An | `character_media.py:219 bind_script`; `:517 review_failure_detail` | W kết thúc cancelled, không coi là thành công |
| Lỗi tổng quát chưa truy được | 3 | 3 | MAP, CC, ? | DB `094b13e2813940278e39e39cc7f03fc4:1`; hai lỗi script không còn worker.log | `backend/scripts.py:243 run`; `backend/graphics.py:417 run` che exception bằng thông báo chung | Không đủ dữ liệu |
| Hạ tầng: HTTP/kết nối AI | 2 | 2 | CC, MAP | DB `b4b9fb81c02f400ea5e8e66e80f2328e:3` HTTP 502; `047d6ca122ca44539301ccc35cf40561:1` không kết nối | `plant_kurzge.py:318 request_text`; backend ánh xạ lỗi provider | Không có bằng chứng tự phục hồi |
| Kịch bản: thời lượng/hết vòng sửa | 2 | 2 | ST, MAP | `storage/scripts/200cadc4d8e94c4881035efe5f049fff/script_agent_report.json:1`: 63,64s so với 60±3s; DB `2114905a48c74a38a847a1cb6efbe00f:1`: 67,99s | `script_brief.py:190 brief_timing_errors`; `backend/script_agent.py:295 validate` | Job gốc chưa đạt; `debug_retry` đạt là phiên chẩn đoán riêng |
| Ảnh nền: review không ánh xạ được target | 1 | 1 | CC | DB `b9e1bdb59d62489e99c6e142f6f7eee1:1`: “Không xác định được ảnh được kiểm duyệt…” | `png_assets.py:481 _check_layers`, nhánh `:583` | A vẫn failed; đây còn là lỗi hợp đồng review target, không chỉ chất lượng ảnh |
| Compile: tài nguyên ngoài cảnh code-only | 1 | 1 | ST | DB `cecbdacb1bf04ece84818105050e4722:3`; `V/prompts/phase_3_error_4.txt` | `motion_canvas_motion.py:108 phase_resources`; `build.mjs:170 compileScene` | Sau này V completed; sửa TSX đơn thuần không xử lý được guard này |
| Kịch bản: quá giới hạn công cụ | 1 | 1 | MAP | DB `ffadbc5b56ba4900a5dca2df35f06cb2:1`; không còn log chi tiết | `backend/codex_script_session.py:111` | Không có bằng chứng tự sửa |

Tổng **46**; số job giữa các hàng có giao nhau. Bốn export trong DB đều completed; không có attempt export lỗi trong DB.

## B. Lỗi bên trong quá trình dựng cảnh

Không cộng bảng này với A: một lỗi có thể xuất hiện ở cả error file, attempt và event. “Số job” ở đây là số thư mục preview, gồm dữ liệu ngoài DB hiện tại.

| Loại lỗi | Số lần | Số job | Style | Ví dụ file | File:hàm liên quan | Retry có tự sửa? |
|---|---:|---:|---|---|---|---|
| Visual review | 8 | 3 | CC, ST | `N28/prompts/phase_2_error_1.txt`; `N29/checks/phase_5/attempt_1/cartoon-review.json` | `cartoon_review.py:187 check_verdict` | N28 bốn cảnh lỗi đều đạt ở response 2; N29 có trường hợp review lại mã cũ |
| Compile TSX: API/kiểu/import/cú pháp | 4 | 3 | data-visualization, CC | `D/prompts/phase_1_error_1.txt` Polygon không có `points`; D phase 2 thiếu Circle; W phase 3 lượt 2 truyền hàm thay number; A phase 5 lỗi JSX | `build.mjs:20 validateSource`, `:170 compileScene` | Cả 4 cảnh hiện có `check.passed=true`; chưa chứng minh cả 4 do AI tự sửa vì source D/W khác mọi response còn lưu |
| Guard compile: images + codeOnly | 4 | 1 | ST | `V/prompts/phase_3_error_1.txt` đến `_4.txt` | `build.mjs:171 compileScene` | Không sửa được trong 4 lượt đó; sau này cùng code response 1 đạt |
| HTTP 500 | 4 | 1 | CC | `W/prompts/phase_2_error_1.txt` đến `_4.txt` | `motion_canvas_motion.py:643 recover_scene` → request | Đã hết lượt; hiện cảnh đạt từ một lần chạy sau |
| Trình duyệt: seek không tái lập cùng frame | 3 | 1 | CC | `A/prompts/phase_6_error_2.txt` đến `_4.txt`; `phase_6_repair.json` | `frontend/scripts/check-motion-canvas.cjs:128 main` | Không; checkpoint còn lỗi, chưa có phase 6 được công bố |
| Trình duyệt: màu `none` không hợp lệ | 2 | 2 | CC, MAP | `A/prompts/phase_6_error_1.txt`; `H/prompts/phase_1_error_1.txt` | `motion_canvas_motion.py:387 check_page` → checker mount/runtime | H đạt ở response 2; A chuyển sang lỗi seek, chưa đạt |
| CLI không nộp kết quả | 2 | 1 | ST | `V/prompts/phase_2_error_1.txt`, `_2.txt` | `backend/codex_task_session.py:205 execute_task` | V phase 2 đạt ở response 4 sau thêm một lỗi visual |
| Tiếp xúc nhân vật: đổi tỷ lệ/trượt chân | 2 | 1 | CC | `W/prompts/phase_3_error_1.txt`, `_3.txt`; `checks/phase_3/attempt_3/contacts.json` | `contact_alignment.py:485 _review_frames` | Hiện đạt; source cuối khác response lưu, chưa xác nhận sửa tự động |

## C. Chẩn đoán bổ sung, không cộng vào hai bảng trên

| Công đoạn | Số lần / số job | Style | Dẫn chứng, hàm và kết quả |
|---|---|---|---|
| Kịch bản: gọi tool sai/thất bại | 16 / 5 job script | ST, MAP, CC | `script_agent_events.jsonl`: 200cad… dòng 4,5,24; c649… dòng 4; 5e1f… dòng 4,5; f2cb… dòng 3,5,6,10,11,12,14; 39d0… dòng 4,5,7. `backend/script_agent.py:384 call`. Chỉ lưu `ValueError` và tên tool, thiếu thông báo; 3/5 report cuối valid |
| Kịch bản: vòng validation chưa đạt | 10 / 3 job script | ST, MAP | 200cad… dòng 9,12,16,22; c649… dòng 6,8; f2cb… dòng 16,18,20,22. `backend/script_agent.py:295 validate`. Đây là số vòng, không phải số issue; c649 đạt ở vòng 3 nhưng DB interrupted |
| Audio / hạ tầng | 2 traceback gốc / 1 graphics job H | MAP | `storage/graphics/8c622e7dcf964c95bc2f4452e0842f7a/worker.log:28,80`: BrokenPipe khi ghi usage, sau đó bị bọc thành lỗi VieNeu. `token_usage.py:350 capture`, `backend/graphics_worker.py:22 emit`, `backend/narration.py:91 synthesize`. Không có bằng chứng TTS infer hỏng; job cuối cancelled |
| Ảnh: lời gọi thất bại, thiếu lý do | 1 / 1 graphics job N29 | CC | `N29/usage_calls.jsonl:125`: `stage=images, operation=props_0, outcome=failed`, không có error. Sau này job completed; không xác định được đây có phải lỗi tổng quát ở A hay không |
| Export / restart, chế độ file | 1 / 1 export job | Chưa xác định | `storage/exports/48d4161493314c73ac91ff9632c2938b/job.json:1`; `backend/jobs.py:43 __init__`. Không có job này trong DB; 18 export job.json khác succeeded. Không suy ra lần xuất khác là retry của cùng job |
| Benchmark: HTTP trước TSX | 28 / không có job ID, 30 lượt script + 2 lượt dựng | CC, data-visualization, art-svg | 26 sample script HTTP 500 trong 10 `storage/benchmarks/script-quality-20261223/{before,after}/*/result.json`; `before/movement/result.json:renders[0]` HTTP 500 ở character_plan; `before/presentation/result.json:renders[0]` ảnh map_vn HTTP 502. `plant_kurzge.py:318 request_text`, `PNGAssetLibrary.prepare`. Không có retry phục hồi được ghi nhận cho các lượt lỗi; không nhập vào tỷ lệ production |
| Server thử nghiệm tĩnh | 1 reset + 1 HTTP 404 / không có job ID | Không rõ | `storage/previews/procedural-generator/server.log:37,42`: client reset lúc copyfile và favicon không tồn tại. Ngoài worker video; không suy ra job dựng thất bại |

Các `usage_calls` failed còn lại trùng công đoạn script/animation/review đã nêu hoặc không đủ định danh để ghép một-một; không cộng như lỗi độc lập. Không tìm thấy log xác nhận quota/429 hoặc timeout riêng; HTTP 500 kéo dài không đủ để kết luận timeout.

## Năm nhóm phổ biến nhất trong A: nguyên nhân gốc

1. **Schema/ngữ nghĩa — 9 attempt.** Hai lỗi `VisualRequirement` là dữ liệu AI trả sai schema (`group` list, `mode='bỏ qua'`), không liên quan TSX. Các lỗi còn lại: layers thiếu/sai (1), gộp cue motion (1), thiếu speech (1), đồ cất chưa hidden (1), smile chưa ở cue cuối (1), tự khai báo Xeko (1), số phase không giữ đúng 4 (1). Kiểm tra tương ứng: [style_capabilities.py:185](../style_capabilities.py#L185), [scene_design.py:324](../scene_design.py#L324), [character_media.py:312](../character_media.py#L312), [character_composition.py:304](../character_composition.py#L304), [whiteboard.py:95](../whiteboard.py#L95). Đây là lỗi hợp đồng/kế hoạch trước dựng; **không đủ log kết luận các kiểm tra ngữ nghĩa quá chặt**. Lỗi giữ 4 phase chưa truy được đúng hàm lịch sử. Code hiện có `_expand_visual_groups()` tại dòng 207 để chuẩn hóa một số biến thể; chưa chạy xác minh hiệu lực.
2. **Dừng/restart — 7 attempt.** Manager chủ động kết thúc trạng thái ACTIVE khi startup/close ([backend/scripts.py:89](../backend/scripts.py#L89), [265](../backend/scripts.py#L265)). Trường hợp c649 đã có event agent hoàn tất nhưng DB vẫn interrupted chứng minh thành công của agent chưa bảo đảm job công bố thành công. **Hạ tầng/vòng đời pipeline**, không phải TSX; thiếu log tiến trình/OS để biết vì sao máy chủ dừng.
3. **Bản đồ — 5 attempt.** Hai input bị từ chối vì thiếu dữ liệu GIS/nguồn; một waypoint không đúng trích đoạn (`42b290…:1`), một địa danh không định vị được (`7f32ab…:1`), một dataset `osm` không tải được (`f2cb…:1`). Candidate cuối của f2cb tại `script_agent_candidate.json:draft.map` có region TP HCM và `views.city=[0,0,0,0]`; report vẫn báo thiếu GeoJSON. **Trộn lỗi dữ liệu AI/nguồn với nhánh chuẩn bị dữ liệu pipeline**, không quy cả nhóm cho AI hay validator. Code hiện tại có nhánh lấy bản đồ theo region trước validation ([map_scene.py:203](../map_scene.py#L203)); không có log chạy sau thay đổi để xác nhận đã hết lỗi. Không đọc được phản hồi geocoder của lượt lịch sử.
4. **CLI/result — 5 attempt.** Bốn lỗi “CLI không hoàn thành” là thông báo chung tại [backend/codex_cli.py:526](../backend/codex_cli.py#L526), thiếu stderr gốc. V có lỗi “did not submit” ở guard không có ready/failed ([backend/codex_task_session.py:204](../backend/codex_task_session.py#L204)); guard này độc lập với guard timeout/budget. **Lỗi giao thức nộp kết quả hoặc hạ tầng chưa xác định**, chưa có bằng chứng quota hay TSX sai.
5. **Visual — 4 attempt kết thúc, 8 error file nội bộ.** Có lỗi nội dung/bố cục cụ thể: N28 phase 2 số đè nhiệt kế, phase 9 mũi tên chỉ sai đích; N29 phase 4 vẽ đứng thay vì ngồi. Nhưng **có dấu hiệu bộ duyệt chặn quá mức**: `N29/checks/phase_5/attempt_1/cartoon-review.json` trả `passed=false`, chỉ một issue severity warning; `check_verdict()` vẫn chặn chỉ vì passed=false ([cartoon_review.py:187](../cartoon_review.py#L187)). N29 DB attempt 3/worker.log còn chặn với nhận xét “truyền đạt đúng nội dung… Không có cue lời dẫn”. N29 phase 1 có review chỉ dựa mốc chuyển trang báo thiếu nội dung, trong khi một review khác công nhận bố cục hai trang. **Không thể coi cả nhóm là code AI sai**; cần phân biệt nội dung, chọn frame và sự nhất quán verdict. Không chạy xem lại ảnh nên chưa kết luận mọi nhận xét visual đúng/sai.

**Hai lỗi kỹ thuật cần tách riêng:** V phase 3 lặp 4 lần “Images and overlays…” tại `compileScene`, **trước `validateSource`**, chứng minh mâu thuẫn `codeOnly` với assets/media/overlays do caller cung cấp, không do TSX. Hiện `phase_resources()` lọc `phase_ids`; ROOM chỉ thuộc phase 1,2,4 trong `V/png_assets.json`, phase 3 chỉ có layer code. Cảnh cuối bằng code của `phase_3.response_1.txt` nhưng đã passed: không gọi đó là AI sửa thành công. Với A phase 6, checker so hash frame bằng tuyệt đối ([check-motion-canvas.cjs:128](../frontend/scripts/check-motion-canvas.cjs#L128)); ba lần seek sai chưa đủ phân định code AI có trạng thái không tái lập, runtime KitMedia hay kiểm tra quá nhạy. Thiếu cặp frame/hash sai để truy sâu.

## Tỷ lệ cảnh

Mẫu: 7 preview có response/error Motion Canvas, 44 cảnh trong `kich_ban.json`, **37 cảnh có dấu vết đã thử**. “Đạt” = có `phase_N.check.json` với `passed=true`; không chạy xác nhận lại artifact/fingerprint. Không dùng sự tồn tại HTML thay cho passed.

| Preview | Đạt, không thấy lỗi trước đó | Đã từng lỗi rồi đạt | Hết lượt, chưa có kết quả đạt | Chưa thấy thử |
|---|---:|---:|---:|---:|
| D | 6 | 2 | 0 | 0 |
| W | 1 | 2 | 0 | 0 |
| V | 2 | 2 | 0 | 0 |
| H | 0 | 1 | 0 | 6 |
| A | 4 | 1 | 1 | 1 |
| N29 | 2 | 3 | 0 | 0 |
| N28 | 6 | 4 | 0 | 0 |
| **Tổng / 37 cảnh đã thử** | **21 — 56,8%** | **15 — 40,5%** | **1 — 2,7%** | **7, ngoài mẫu** |

Đây là **tỷ lệ quan sát từ artifact còn lưu**, chưa phải tỷ lệ chính xác “đạt ngay lần đầu / tự sửa qua retry / thất bại vĩnh viễn”. `recover_scene()` ghi đè response/error cùng số lượt qua các lần chạy ([motion_canvas_motion.py:648](../motion_canvas_motion.py#L648), [669](../motion_canvas_motion.py#L669)); lưu `passed` sau cùng ở [942](../motion_canvas_motion.py#L942). Ví dụ W phase 2 còn đủ 4 error nhưng chỉ có response 1 và check passed; V phase 3/N29 phase 1 có source cuối bằng response 1 dù giữ log lỗi. D/W có source cuối khác các response. Không đủ dữ liệu xác định đã can thiệp thủ công hay runtime đổi. Cảnh A6 hết 4 lượt và còn repair là **thất bại của lần dựng quan sát**, chưa chứng minh không thể sửa về sau.

## Nhánh riêng và `previews/hanoi/`

- **Riêng style CC/Xeko:** `whiteboard.py:6–20` cố định ID, tọa độ bảng, host bên trái; `enabled():32`, `layout_issue():48`, `presenter():63` bắt buộc đúng một kit Xeko; `validate_plan():95` cấm AI tự khai báo lại host. `backend/script_worker.py:45,89` gắn presenter/stage; `motion_canvas_motion.py:147` loại host/nền khỏi phần AI vẽ. Đây là ràng buộc style, không phải bộ dựng chung cho mọi bố cục.
- **Riêng chất lượng CC:** `render_style.py:115` bật/tắt visual-design/character-motion theo `VIDEO_CARTOON_QUALITY`; không có cùng chế độ duyệt ở mọi style. `cartoon_review.py:121` chọn review theo design/motion/CLI.
- **Riêng map_v1/editorial:** `motion_canvas_motion.py:185,202` yêu cầu MapBase/MapFeature hoặc đúng một MapStory; `map_routes.py:262` kế thừa palette và chia 36%/64% từ Hà Nội; `runtime/map.tsx:70,131` đặt kích thước riêng. `maps/` hiện chỉ có `hanoi-center.geojson`, `hanoi-lez.geojson`; catalog ở `map_scene.py:89` đọc registry này. Đó là dữ liệu mẫu địa lý cụ thể, không chứng minh mọi input dùng mặc định Hà Nội; acquisition theo region nằm ở `map_scene.py:356`.
- **Riêng kịch bản/thử nghiệm, ngoài đường chạy chính:** `scripts/run_vneid_thread_trial.py:16,68` cố định preview nguồn, model/effort và dừng sau cảnh 2; `scripts/bake_metro_basemap.mjs:13,18` cố định preview metro và tâm TP HCM; `scripts/mix_metro_narration.py:17,36` cố định project/video và lead-in riêng cảnh 2. Không thấy backend gọi ba script này trong tìm kiếm toàn repo.
- **`previews/hanoi/` có tồn tại, nhưng không tìm thấy backend/pipeline tham chiếu hay nhập nó.** `previews/hanoi/SPEC.md:1` là phim 60s cụ thể với atlas/assets riêng. Backend tạo preview trong `storage/previews/<slug>--<UUID>` ([backend/graphics.py:265](../backend/graphics.py#L265)); resolver chỉ nhận UUID ([backend/output_paths.py:13](../backend/output_paths.py#L13), [25](../backend/output_paths.py#L25)). Không có `storage/previews/hanoi/`. Tìm toàn repo, kể cả file bị gitignore, chuỗi đường dẫn `previews/hanoi`, `hanoi…index.html`, `atlas.js` ngoài chính thư mục đó không có kết quả. **Không có bằng chứng pipeline gọi bản phim này**; map runtime hiện dùng GeoJSON và component, chỉ kế thừa một số quy tắc bố cục. Không có process trace để bác bỏ một lần gọi CLI thủ công trong quá khứ.

## Ba việc nên làm trước

Xếp theo số attempt trong **cùng bảng A** có liên quan; đây là phạm vi lỗi cần xử lý, **không phải cam kết số lỗi chắc chắn hết khi chưa sửa và kiểm thử**.

1. **Ổn định vòng đời job và giao thức provider — 14 attempt** (restart 7 + CLI 5 + HTTP 2). Giữ checkpoint và công bố kết quả sau agent hoàn tất; phân biệt mất kết nối với không nộp kết quả, lưu stderr/termination, khôi phục đúng bước sau restart. Bằng chứng: c649 agent complete nhưng job interrupted; V missing result; W HTTP.
2. **Chuẩn hóa và phản hồi lỗi kế hoạch trước dựng — 11 attempt** (schema/ngữ nghĩa 9 + thời lượng 2). Đảm bảo dữ liệu theo schema, chỉ sửa đúng trường lỗi; trả timing tối thiểu và duration cần đổi cho agent. Đối chiếu các nhánh chuẩn hóa đã có trước khi thêm luật; không thêm điều kiện theo tên bài. Bằng chứng: `group` list/`bỏ qua`, 200cad hết 4 vòng vẫn 63,64s. Với 5 lỗi map, cần thêm dữ liệu geocoder/acquisition để chọn cách xử lý, chưa tính là số sẽ giải quyết.
3. **Làm nhất quán hợp đồng compiler và verdict visual — 5 attempt** (visual 4 + guard compile 1; tương ứng 12 error file nội bộ). Kiểm tra tài nguyên/cờ codeOnly trước khi gọi AI; chỉ chặn lỗi visual có bằng chứng/frame đúng cửa sổ, xử lý mâu thuẫn `passed=false` nhưng chỉ warning. Bằng chứng: V phase 3 lặp guard 4 lần; N29 phase 5 warning; không quy cho AI để viết lại toàn cảnh.

## Chưa xác minh / dữ liệu còn thiếu

Thiếu lịch sử response/error bất biến theo `(job, attempt, scene, try)`, phiên bản code/config lúc chạy và đánh dấu can thiệp thủ công nên **không tính được first-pass/retry tự động chính xác**. Thiếu stderr CLI/HTTP response gốc, log shutdown/OS, phản hồi geocoder, cặp frame/hash seek lỗi, và raw review các lần cũ. Ba lỗi tổng quát chưa rõ nguyên nhân. Không chạy lại ảnh/browser/export, nên trạng thái passed được lấy từ log, không phải chứng nhận hình ảnh/video hiện tại. Những kết quả benchmark/file/preview ngoài DB được tách riêng vì không có liên kết job đáng tin cậy.

## SELECT đối soát

Snapshot trên; truy vấn không đọc key/token. `jobs` chứa trạng thái cuối, `job_attempts` là lịch sử từng lượt; `job_events` có thể lặp cùng lỗi ở job cha/con.

```sql
SELECT kind,status,count(*) FROM jobs GROUP BY kind,status;
SELECT stage,count(*) FROM jobs
WHERE kind='videos' AND status='failed' GROUP BY stage; -- script=12, graphics=1
SELECT count(*) FROM jobs;         -- 103
SELECT count(*) FROM job_attempts; -- 138
SELECT count(*) FROM job_events;   -- 1039
SELECT count(*) FROM job_events WHERE data->>'error' IS NOT NULL; -- 86

-- Tập 46 bản ghi làm bảng A; nhóm theo thông báo như từng hàng bảng.
SELECT a.job_id,a.number,a.status,a.error,j.kind,
       coalesce(j.request->>'styleId',j.state->>'styleId') AS style
FROM job_attempts a JOIN jobs j ON j.id=a.job_id
WHERE j.kind<>'videos' AND a.status IN ('failed','interrupted','rejected');

-- Tra một lỗi bằng UUID và nối với event, không cộng event như attempt mới.
SELECT job_id,seq,attempt,type,data->>'stage' AS stage,data->>'error' AS error
FROM job_events
WHERE job_id='cecbdacb-1bf0-4ece-8481-8105050e4722' AND data->>'error' IS NOT NULL;
```
