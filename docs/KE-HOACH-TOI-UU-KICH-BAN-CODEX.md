# Kế hoạch tối ưu sinh kịch bản bằng Codex Agent

Ngày đối chiếu: 28/12/2026. Cập nhật sau khi thống nhất: **triển khai code và test offline; không chạy AI thực tế hoặc benchmark theo yêu cầu người dùng**.

Luồng mới dùng công cụ native và `isolatedDynamicTools`, đã đối chiếu schema experimental của CLI cục bộ. Cấu hình bật/tắt, giới hạn và artifact chẩn đoán được mô tả tại [README](../README.md). Các mục đánh giá A/B bên dưới là kế hoạch để người dùng tự đánh giá sau; không phải kết quả đã đo. Bộ đếm vòng sửa/công cụ được ghi riêng; số bước model chưa đo được vẫn để unknown, không suy ra từ thông báo token.

Phạm vi chính là sinh kịch bản bằng backend `codex-cli`. Giữ tương thích backend HTTP, kịch bản đã lưu và luồng dựng ảnh/animation. Việc sửa kịch bản theo yêu cầu mới của người dùng trong `script_revision_worker.py` có phạm vi ngữ nghĩa khác với tự sửa lỗi validator; chưa thay hành vi đó trong đợt này.

## 1. Nguyên tắc bắt buộc

- Python tiếp tục làm các việc có quy tắc: phân tích cấu trúc nguồn, tính toán, chuẩn hóa, bổ sung trường xác định được, ràng buộc dữ liệu nguồn, tìm/lọc preset, quản lý cache, kiểm tra và lưu kết quả.
- Codex sáng tạo nội dung, hiểu yêu cầu hình ảnh và sửa những lỗi còn lại cần suy luận. Agent gọi công cụ Python để nhận kết quả xử lý; không viết lại thuật toán Python bằng lời nhắc hoặc bằng code tự sinh.
- Ưu tiên một tác vụ Codex cho phân loại ngữ nghĩa, tạo bản nháp và sửa bản nháp. Một tác vụ vẫn có thể gồm nhiều bước model/công cụ; phải đo riêng các đơn vị này.
- Lỗi cục bộ được sửa trên bản JSON hiện có trong cùng tác vụ. Không gửi lại prompt ban đầu hoặc yêu cầu sinh lại toàn bộ kịch bản để xử lý lỗi đó.
- Python là bên quyết định đầu ra hợp lệ. Không giảm kiểm tra, cắt bớt cảnh/lời thoại hay thu hẹp khả năng phong cách để đạt số đo đẹp hơn.

## 2. Kết quả đối chiếu code hiện tại

| Nhóm | Logic hiện tại | Quyết định |
| --- | --- | --- |
| Cấu trúc nguồn | `parse_detailed`, `check_source_limits`, `split_input`, `document_footer`, giữ ranh giới/tên cảnh và lời đọc nguồn | Giữ; dùng kết quả một lần cho cả tác vụ |
| Chuẩn hóa bản nháp | `_normalize_draft`, `normalize_asset_ids`, `separate_voiceover_requirements`, `normalize_shot_metadata`, `complete_shot_layers`, `normalize_annotation_actions`, `normalize_cues` | Giữ thuật toán và thứ tự phụ thuộc; trích thành pipeline Python dùng chung với validator của agent |
| Thời lượng | `normalize_timing`, `speech_seconds`, `extend_pose_holds`, `limit_errors` | Giữ; AI không tính lại thời lượng, không rút timeline chỉ để qua kiểm tra |
| Phạm vi phong cách | `input_issues`, `visual_issues`, `complete_pose_modes`, `screenplay_issues`, `speech_plan_issues` | Giữ; Python xét khả năng, Codex chỉ cung cấp bằng chứng yêu cầu/ngữ nghĩa |
| Nhân vật | `script_prompt`, `bind_script`, `validate_cues`, `validate_motion_cues`, presenter/whiteboard | Giữ danh tính Kit, diễn biến, continuity và ràng buộc lời thoại |
| Preset/thư viện | `KitMediaCatalog`, lọc kind/view/status/composition, khớp chính xác, `rank_entries`, shortlist 12, kiểm tra file, tái sử dụng kết quả | Giữ; không đưa catalog đầy đủ cho agent. Chọn tương đồng ngữ nghĩa trên shortlist vẫn theo cơ chế hiện tại |
| Style Skill | `load_render_style`, `script_planning_rules`, engine contract, cấu hình capabilities, tài liệu theo `phase_topics` | Giữ nguồn và nội dung quy tắc; Python đóng gói đúng tài liệu cho giai đoạn, không dùng AI tóm tắt thay thế |
| Nguồn/nghiên cứu | `saved_step`, `research_topic`, dữ liệu bản đồ/cache và nguồn đã xác minh | Giữ luồng điều phối Python. `research_topic` hiện có gọi AI; không biến nó thành nhiệm vụ tra cứu tự do của script agent |
| Kiểm tra/lưu cuối | `validate_generated`, `validate_for_ui`, `attach_events`, `validate_events`, `project_script`, gán giọng và lưu nguyên tử | Giữ; đưa cả kiểm tra hậu xử lý vào hợp đồng hoàn tất |
| Gộp phân loại | `SCRIPT_DETAILED_SINGLE_CALL` đã có, nhưng yêu cầu mọi cảnh có `explicit_visual` | Mở rộng có kiểm soát để cả mô tả trực tiếp dưới tiêu đề cảnh được đánh giá trong lượt sinh |
| Retry | Phân loại gửi lại nội dung; nhiều lỗi kịch bản gửi lại prompt đầy đủ; mới có bản vá riêng cho text và một số lỗi motion | Thay ở luồng Codex mới bằng sửa candidate tại chỗ. Giữ các quy tắc giới hạn phạm vi của bản vá hiện có |
| Phiên/công cụ | Một thread dùng chung nhiều tác vụ video; agent đọc file, gọi shell để ghi và đánh dấu hoàn tất | Tách ngữ cảnh tác vụ kịch bản; dùng công cụ hẹp do Python phục vụ; không truyền lịch sử phân loại/sửa lỗi sang dựng hình |
| Giao thức | `VideoAgentSession.handle_event` đang trả `Unsupported request` cho mọi server request có `id` | Kiểm tra capability và phân loại request trước khi thêm validator/tool bridge; không nới chấp thuận mọi request |
| Usage | Đã lấy delta tổng thread; thiếu bước model/công cụ và cờ retry chính xác trong planner | Giữ delta; bổ sung đo và phân biệt retry hạ tầng, sửa nội dung, tác vụ ứng dụng, turn, bước model |

Các nguồn chính: [planner](../plant_kurzge.py), [worker](../backend/script_worker.py), [Codex transport](../backend/codex_cli.py), [phân tích nguồn](../script_analysis.py), [Style Skill loader](../render_style.py), [capabilities](../style_capabilities.py), [preset lookup](../backend/character_kit/lookup.py), [character media](../character_media.py).

## 3. Điều tra riêng job hơn 1,2 triệu input token ở phân loại

Job: `fafa14753aa9423194c28c956f220877`. Dữ liệu ứng dụng tại [usage_calls.jsonl](../storage/scripts/fafa14753aa9423194c28c956f220877/usage_calls.jsonl).

| Lượt phân loại | Kết quả tác vụ | Tổng input, đã gồm cache | Cached input | Input mới | Số bước model quan sát trong log | Lần gọi công cụ quan sát |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | failed | 504.389 | 482.756 | 21.633 | 21 | 20 |
| 2 | failed | 344.850 | 335.329 | 9.521 | 9 | 8 |
| 3 | completed | 427.648 | 418.883 | 8.765 | 9 | 8 |
| Tổng | | **1.276.887** | **1.236.968** | **39.919** | **39** | **36** |

Thời gian ba tác vụ cộng lại là 305.169,71 ms, khoảng 5 phút 5 giây; output là 9.465 token. Không cộng cached lần nữa vào cột tổng input.

Bằng chứng bổ sung từ SQLite log Codex cục bộ, được đọc ở chế độ chỉ đọc:

- Nguồn: `/home/vc/.codex/logs_2.sqlite`, thread `01a2bbc6-416a-7132-a6f3-a9ff042af754`, workspace `/tmp/flip-codex-my5r9fir`, khớp thời điểm tác vụ 08:31–08:36 UTC ngày 28/12/2026.
- Đếm bản ghi `codex_core::history_item_count`: 21/9/9 cho ba turn phân loại. Lịch sử tăng từ 10 mục lúc đầu lên 127 mục ở cuối bước phân loại.
- Đếm `codex_core::tools::parallel`: 20/8/8 lần gọi, đều là công cụ `exec` trong phần log còn lại.
- Bản ghi `codex_code_mode::timing` tương ứng đều ghi `outcome="interrupted"`. Đây là tín hiệu cần điều tra đường thực thi công cụ, không thể coi mọi lần gọi công cụ là thành công.
- Chạy lại **parser Python, không gọi AI** với `input.txt` cũ: nhận đúng 4 cảnh, nhưng cả 4 có `explicit_visual` rỗng; `animation` đã có nội dung 390/506/455/308 ký tự. Điều kiện gộp hiện tại vì thế không được thỏa mãn.
- Tái dựng prompt phân loại bằng code hiện tại và `render_config.json` đã lưu cho khoảng 13.972 byte UTF-8. Đây là số đo tái dựng, không phải bản prompt nguyên gốc được lưu từ phiên cũ.

Kết luận có bằng chứng: mức input lớn đi cùng nhiều bước model/công cụ và lịch sử tích lũy trong cùng thread; đây không phải ba lần xử lý đơn giản một prompt ngắn. Điều kiện gộp cũng đã bỏ qua được một trường hợp có cấu trúc nguồn rõ.

Chưa đủ bằng chứng để kết luận vì sao từng lệnh bị ngắt hoặc hai tác vụ đầu failed: log còn lại không chứa đầy đủ câu lệnh, kết quả công cụ và lỗi trả về. Code hiện trả lỗi cho mọi server request là một điểm phải kiểm tra, **chưa được khẳng định là nguyên nhân trực tiếp** của phiên cũ. Chưa xác định riêng bao nhiêu token do đọc lặp file, instructions, tool catalog hay retry bên trong transport.

Việc cần làm khi được triển khai:

1. Lưu telemetry giao thức có cấu trúc: method, request/turn/task/call ID, thời gian, trạng thái, mã lỗi, loại công cụ và usage; giữ lỗi nguyên bản phù hợp cho debug trước khi rút gọn thông báo UI.
2. Ghi fingerprint/kích thước input, các tài liệu được cung cấp và lượt đọc thông qua công cụ. Không lưu private reasoning, thông tin đăng nhập hoặc toàn bộ dữ liệu ngoài job.
3. Kiểm chứng helper đọc/ghi/validate/complete trên đúng phiên bản CLI; phân biệt lỗi cấp quyền, request không được hỗ trợ, runtime công cụ, timeout và lỗi nội dung.
4. Tái hiện bằng đúng input/phong cách/model/effort của job. Chụp số bước, lỗi công cụ và mức tăng ngữ cảnh; không dùng một lần chạy mới để khẳng định chắc nguyên nhân lịch sử chưa có log.

## 4. Luồng mới đề xuất

```mermaid
sequenceDiagram
    participant W as Python worker
    participant A as Codex script agent
    participant V as Công cụ Python theo job
    W->>W: Parse nguồn, kiểm tra xác định được, lấy style và dữ liệu cần thiết
    W->>A: Một task với brief, contract và manifest theo phạm vi
    A->>V: Ghi bản nháp và kết quả hiểu nội dung
    loop Khi còn lỗi cần suy luận và còn ngân sách sửa
        A->>V: Validate candidate
        V->>V: Chuẩn hóa, tự sửa theo quy tắc, kiểm tra
        V-->>A: Phiên bản candidate, lỗi có vị trí và ngữ cảnh cần thiết
        A->>V: Sửa các phần JSON liên quan
    end
    A->>V: Yêu cầu hoàn tất phiên bản đã kiểm tra
    V->>V: Kiểm tra cuối và hậu xử lý đầy đủ
    V-->>W: Kết quả hợp lệ hoặc lỗi cụ thể
    W->>W: Lưu kich_ban.json nguyên tử
```

### 4.1. Chuẩn bị bằng Python

- Tạo một preparation context bất biến cho nguồn, cảnh, lời đọc, yêu cầu sản xuất, style/capabilities, Kit, uploads và dữ liệu nguồn liên quan. Không phân tích lại toàn bộ nguồn sau mỗi lỗi.
- Giữ quyết định có quy tắc ở Python; không thay phân loại ngữ nghĩa bằng heuristics thiếu căn cứ. Nội dung được mô tả trực tiếp dưới tiêu đề cảnh có thể được Codex đánh giá và dựng trong cùng task, không cần nhãn `Hoạt ảnh:` chỉ để đủ điều kiện gộp.
- Khi cần đánh giá ngữ nghĩa, agent trả verdict/`visual_requirements` cùng bản nháp; Python kiểm tra evidence và khả năng phong cách. Không lặp lại một tác vụ phân loại riêng sau khi đã có verdict hợp lệ.
- Đầu vào thiếu dữ kiện hoặc ngoài phạm vi được từ chối với lý do theo hợp đồng hiện tại; không sửa nội dung nguồn để biến thành hợp lệ.
- Giữ cache classify/research hợp lệ theo identity/version. Không tái sử dụng kết quả từ chối hoặc lỗi hạ tầng như kết quả thành công.

### 4.2. Một tác vụ với công cụ Python hẹp

Hợp đồng công cụ đề xuất, tên có thể điều chỉnh khi triển khai:

| Công cụ | Chức năng | Giới hạn |
| --- | --- | --- |
| `script_read` | Đọc input/tài liệu đã được manifest cho phép hoặc một phần candidate | Chọn tài nguyên/section theo ID cố định, không nhận đường dẫn tùy ý; kết quả có giới hạn và phân trang |
| `script_write` | Ghi candidate ban đầu; về sau áp dụng sửa ở các đường dẫn JSON liên quan | Kiểm tra job, phiên bản, kích thước, phạm vi sửa và các trường được bảo vệ |
| `script_validate` | Chạy pipeline Python hiện có | Python chuẩn hóa/tự sửa trước, trả lỗi còn lại; không gọi lại AI từ bên trong validator |
| `script_complete` | Yêu cầu hoàn tất candidate | Chỉ chấp nhận phiên bản mới nhất đã qua toàn bộ kiểm tra; agent không tự đánh dấu thành công |

Agent thực sự sửa JSON của candidate qua công cụ ghi/sửa, không phải yêu cầu worker khởi động một lượt sinh lại. Python chỉ thực thi thao tác và bảo vệ phạm vi; lựa chọn nội dung cần suy luận vẫn do Codex.

Không cho Codex đọc/import source repository để tự tìm validator. Công cụ Python gọi trực tiếp các hàm đáng tin cậy trong worker. Dùng hàng đợi/handler riêng phục vụ công cụ khi worker đang chờ tác vụ; không chặn thread đọc sự kiện và không tạo vòng đợi giữa worker với app-server.

**Cổng kiểm chứng giao thức trước khi chốt transport:** schema App Server cục bộ có `DynamicToolCallParams`, nhưng schema `ThreadStartParams` ổn định đã xem chưa có `dynamicTools`; code hiện tại cũng chưa xử lý các tool request dạng này. Không giả định chỉ thêm tên tool vào prompt là chạy được. Probe không gọi model trước để xác định phiên bản/capability, đăng ký công cụ và cấu hình giới hạn công cụ thực sự được hỗ trợ. Ưu tiên công cụ đăng ký trực tiếp nếu hỗ trợ; nếu không, dùng service Python MCP stdio cục bộ với cùng hợp đồng. Không chuyển sang shell không giới hạn khi đăng ký tool thất bại.

Luồng dự phòng cho CLI cũ phải dùng cùng validator và cùng giới hạn task, được kiểm tra riêng. Nếu không đáp ứng hợp đồng, báo lỗi phiên bản/capability rõ ràng hoặc giữ luồng legacy theo cấu hình riêng; không âm thầm đổi trong một phép benchmark.

### 4.3. Validator và vòng sửa

- Trích pipeline dùng chung từ planner/worker thay vì sao chép một validator thứ hai. Bảo toàn thứ tự hiện tại và các mutation hợp lệ của `bind_script`, chuẩn hóa pose/timeline, gán giọng, sự kiện minh họa và presenter.
- Python quản lý candidate/version và bản chuẩn hóa tương ứng. Công cụ trả phiên bản và ánh xạ ID khi có thay đổi; bản vá phải áp vào đúng phiên bản. Kiểm tra việc chạy chuẩn hóa lặp không làm trôi dữ liệu hoặc ghi đè sửa hợp lệ.
- Lỗi trả về gồm mã, JSON path/phase/asset, mức cục bộ hoặc liên cảnh, dữ kiện liên quan và phần Python đã tự sửa. Ban đầu bọc được lỗi chuỗi hiện có; không suy đoán phạm vi bằng regex nếu không xác định chắc.
- Gom các lỗi cùng nguyên nhân trong một lượt phản hồi. Giữ đầy đủ danh sách vị trí cần sửa nhưng chỉ trả chi tiết/ngữ cảnh cần thiết; cho đọc thêm chi tiết có mục tiêu thay vì in toàn bộ kịch bản mỗi lần.
- Các ràng buộc source speech, dữ liệu, danh tính Kit, Style Skill và cảnh không bị ảnh hưởng được bảo vệ. Nếu lỗi liên quan asset dùng chung hoặc continuity, Python cung cấp quan hệ phụ thuộc; Codex được sửa phần liên quan thực sự, không bị giới hạn sai vào một field đơn lẻ.
- Khi bản vá sai định dạng/ngoài phạm vi, trả lỗi của bản vá trong cùng task; không fallback sang prompt sinh toàn bộ.
- Dùng ngân sách vòng sửa, bước model/công cụ và thời gian có giới hạn; phát hiện lỗi lặp/candidate không thay đổi. Giá trị ngân sách chốt từ đo thực tế. Chạm giới hạn phải ghi failure rõ, không giảm kiểm tra hay nhận kết quả chưa đạt.
- Phân biệt lỗi hạ tầng với lỗi nội dung: phục hồi công cụ/transport hoặc resume task khi phù hợp, không yêu cầu model viết lại kịch bản vì lệnh đọc/ghi bị lỗi.

### 4.4. Trường hợp cần nghiên cứu

Gộp khi dữ liệu cần thiết đã có. Với topic/nguồn cần tra cứu, Python tiếp tục điều phối cơ chế hiện có, chuẩn bị snapshot nguồn và chỉ cung cấp dữ liệu liên quan cho script agent. Nếu phải có quyết định ngữ nghĩa trước bước nghiên cứu, có thể cần một bước phụ thuộc riêng và resume bằng trạng thái ngắn; không hứa mọi đầu vào chỉ có một turn hoặc một lần gọi model.

Không cho script agent tự tìm preset, duyệt web hoặc gọi ảnh để thay phần chuẩn bị. Nếu `research_topic` cần AI theo cơ chế cũ, đo riêng tác vụ đó và tránh gọi lồng vào chính thread đang chờ validator, gây deadlock. Đợt tối ưu này không đổi semantics, chất lượng nguồn hoặc provider nghiên cứu.

## 5. Giới hạn dữ liệu và ngữ cảnh

- Session/thread kịch bản có phạm vi một script job, giữ các lượt sửa trong đó. Các bước ảnh/animation hiện có nhận kịch bản đã duyệt và dữ liệu phong cách cần thiết; không mang theo lịch sử lỗi/phân loại. Không thay cơ chế tái sử dụng ảnh/preset của các bước đó.
- Manifest chỉ chứa brief, scene/source mapping, schema/contract dùng cho planning, quy tắc style đang chọn, metadata Kit/ảnh liên quan và candidate/report. Không chứa toàn bộ `storage`, repository, job cũ, thư viện preset hoặc tài liệu dựng hình chưa cần.
- Python chọn tài liệu theo giai đoạn và `phase_topics`, khử bản sao nguyên văn theo identity. Giữ đầy đủ quy tắc planning, capabilities và engine liên quan; lập bảng ánh xạ rule → tài liệu được cung cấp để rà soát chất lượng.
- Không sửa nội dung Style Skill, `style.json` hay capabilities để giảm token; không loại quy tắc chỉ vì dài. Các phong cách tùy biến cũng giữ hợp đồng hiện tại.
- Hạn chế **đọc** bằng công cụ có allowlist và cấu hình công cụ/isolation đã kiểm chứng. `workspace-write` hiện tại chủ yếu là ranh giới ghi, không đủ để khẳng định agent không thể đọc ngoài workspace. Chỉ dặn trong prompt không được coi là biện pháp cưỡng chế.
- Script session chỉ có bộ công cụ cần cho script; vô hiệu công cụ shell, network, ảnh và catalog plugin không liên quan nếu runtime hỗ trợ. Nếu không thể cưỡng chế giới hạn bằng cấu hình đã hỗ trợ, bổ sung isolation thực hoặc chưa bật luồng mới; không ghi nhận giới hạn đọc là đã đạt chỉ bằng hướng dẫn.
- Trả ACK ngắn cho thao tác ghi/validate; không echo lại toàn bộ input hoặc candidate. Việc chuyển giai đoạn dùng artifact chuẩn, không nhờ model viết bản tóm tắt mất dữ kiện.

## 6. Benchmark bằng AI thực tế

### 6.1. Baseline và điều kiện công bằng

- Baseline là **working tree hiện tại**, gồm các tối ưu và thay đổi chưa commit đang có, không mặc định là `HEAD`. Sau khi thống nhất kế hoạch, đóng băng snapshot riêng trước khi sửa code; không reset/stash thay đổi của người dùng.
- Cùng model `gpt-6-sol`, effort `medium` khi khả dụng cho tái hiện job cũ; dùng cùng model/effort thực tế cho cả hai nhánh. Nếu model cũ không còn khả dụng, ghi rõ và chạy lại cả hai nhánh bằng model chung, không gọi đó là tái hiện chính xác.
- Cùng phiên bản CLI, style snapshot, Kit/preset snapshot, dữ liệu nguồn, renderer, giới hạn tài nguyên và đầu vào. Không dùng `cartoon-variant` loại bớt quy tắc trong phép so sánh chính.
- Luồng cũ dùng cấu hình production hiện tại, kể cả nhánh gộp đã có. `--single-call=0` chỉ là một phép đo phụ được ghi tên rõ, không dùng để làm baseline yếu hơn thực tế.
- Tách cold application cache và warm `saved_step`/resource cache. Cache phía model khó kiểm soát hoàn toàn: chạy cặp A/B và B/A xen kẽ, cùng thời điểm gần nhau; báo riêng fresh/cached/total thay vì suy luận cache đã bị xóa.
- Không trộn lịch sử giữa sample/variant. Mỗi mẫu có job/workspace riêng; baseline vẫn giữ việc dùng chung thread giữa các bước bên trong job nếu đó là hành vi cũ.

### 6.2. Bộ ca đề xuất

- 12 ca trên 4 phong cách đăng ký hiện tại: `character-cartoon`, `data-visualization`, `storytelling-cartoon-2d`, `animated-map-infographics-2d`; mỗi style có 2 đầu vào hợp lệ và 1 đầu vào cần từ chối/yêu cầu bổ sung.
- Phải có đúng job cũ 4 cảnh; mô tả hình ảnh không có nhãn `Hoạt ảnh:`; thoại nhiều người/Kit; hành động cần giữ continuity; dữ liệu số có đơn vị; topic cần research; map có nguồn; ảnh tham chiếu; yêu cầu ngoài capabilities. Một ca có thể phủ nhiều đặc điểm.
- Mỗi ca chạy 3 lần/nhánh: 72 lượt đo script thực tế. Đây là đề xuất quy mô ban đầu, chỉ chạy sau khi thống nhất kế hoạch; không lấy 3 lần lặp làm bằng chứng thống kê mạnh cho mọi style.
- Thêm suite sửa có kiểm soát: 6 bản nháp gieo lỗi cục bộ, mỗi bản 3 lần/nhánh, 36 lượt sửa thực tế. Chọn lỗi text, cue/motion, tham chiếu và continuity; cùng draft/defect cho hai nhánh. Báo riêng suite này, không trộn với thành công sinh tự nhiên.
- Kiểm tra offline các lỗi transport, JSON, ID, capability, phạm vi file và chuẩn hóa. Không thay suite AI thật bằng mock; mock dùng để xác nhận hợp đồng và chống regression.

### 6.3. Chỉ số và tiêu chí chấp nhận

| Nhóm | Đo và báo cáo |
| --- | --- |
| Token | Input đã gồm cache, cached input, fresh input, output, tổng; theo preparation/research/generation/repair và toàn job |
| Thời gian | End-to-end, khởi tạo session, chờ model, Python chuẩn hóa/validate, research, sửa; p50/p95 và từng ca, ghi rõ cỡ mẫu |
| Số lần | Tác vụ ứng dụng, turn, bước model, tool call, validation round, semantic repair, transport retry; không dùng một chỉ số thay cho tất cả |
| Kết quả | Tỷ lệ đầu vào hợp lệ ra script đạt kiểm tra; tỷ lệ đúng ngay bản nháp đầu; tỷ lệ sửa thành công; tỷ lệ từ chối đúng; từ chối sai/timeout/lỗi hạ tầng |
| Chất lượng | Giữ nội dung/lời thoại/số liệu, ranh giới cảnh, bố cục, diễn biến, continuity, timeline, nhân vật và khả năng riêng của style |
| Ngữ cảnh | Kích thước prompt/tài liệu ban đầu, lượt và byte đọc qua bridge, tăng history/context khi runtime cung cấp, lỗi/công cụ không được hỗ trợ |

- Python validator và tiêu chí chất lượng giữ cùng chuẩn cho hai nhánh; nếu cần sửa bug validator thì áp dụng cùng phiên bản cho cả hai trước khi so sánh hoặc tách thí nghiệm.
- Chấm chất lượng theo rubric định sẵn, ẩn tên nhánh khi review; kiểm tra cả bản script và preview. Không chỉ dùng `JSON hợp lệ` làm tiêu chuẩn chất lượng.
- Render smoke test các ca hợp lệ cho cả hai nhánh với engine/style thực, kiểm tra ảnh/cảnh và thoại; chi phí AI/render đo riêng và cộng thêm vào báo cáo toàn pipeline khi có phát sinh. Không chọn lại output đẹp nhất sau nhiều lần mà bỏ qua các failure.
- Báo toàn bộ thất bại và dữ liệu thiếu; token không đo được là unknown, không phải 0. Correct rejection không tính chung với successful screenplay.
- Chỉ chọn luồng mới khi giảm token/thời gian có bằng chứng, không xuất hiện regression về nội dung/capabilities và tỷ lệ đạt chuẩn không suy giảm trên bộ ca. Nếu chênh lệch nhỏ hoặc biến động, tăng mẫu trước khi kết luận; chưa cam kết phần trăm tiết kiệm trước khi đo.

### 6.4. Cập nhật bộ đo hiện có

`benchmark_script.py` đã có token/time/first-pass, lưu script và render, nên mở rộng thay vì viết lại. Các điểm phải sửa khi triển khai:

- Kiểm tra cấu hình phải nhận `codex-cli`, không bắt buộc đủ HTTP URL/token như hiện tại.
- Không mặc định ép `--single-call=0` cho phép đo production; ghi rõ effective config.
- Chạy đúng orchestration/validator của worker, kể cả upload/presenter/final checks, thay vì duy trì bản mô phỏng thiếu bước.
- Cô lập session mỗi mẫu; thêm đo nội bộ agent. `measure()` hiện đo quanh `request_text`, nên sẽ không tự thấy các vòng sửa qua công cụ của một task nếu không bổ sung telemetry.
- Sửa cờ retry cho cả phân loại và sinh; phân biệt request trả kết quả với script đã đạt validator.
- Có manifest nguồn, hash artifact/config và log sự kiện đã lọc; xuất báo cáo từng ca và tổng hợp A/B có thể chạy lại. Không ghi private reasoning hoặc credential vào artifact benchmark.

## 7. Thứ tự triển khai và điểm dừng để đánh giá

1. **Đóng băng baseline, telemetry và probe giao thức.** Xác nhận đọc/ghi/công cụ hoạt động; điều tra `interrupted`, đo lại riêng job cũ. Chưa bật tối ưu rộng khi tool path vẫn lỗi.
2. **Trích pipeline Python dùng chung.** Giữ behavior qua fixture/regression tests cho source, chuẩn hóa, thời lượng, style/capability, Kit, ảnh và presenter. Bổ sung kiểm tra chạy lặp an toàn, version candidate và hoàn tất đúng bản đã validate.
3. **Thêm script agent theo job và bridge có giới hạn.** Một candidate, agent tự gọi validator, sửa theo lỗi; timeout/cancel/expiry vẫn được worker quản lý. Chưa thay logic ảnh/animation.
4. **Mở rộng gộp phân loại/sinh, bỏ retry sinh toàn bộ vì lỗi cục bộ ở nhánh mới.** Giữ các đường research/rejection và cache cần thiết; không đổi backend HTTP hoặc chức năng sửa theo yêu cầu mới của người dùng.
5. **Chạy benchmark A/B AI thật và review chất lượng.** Công bố kết quả lẫn failure; xác nhận khả năng từng style qua script và preview.
6. **Bật có kiểm soát.** Feature flag cho nhánh mới; giữ baseline để rollback khi chưa đạt chuẩn. Không xem cắt validator hoặc tự động chuyển sang luồng khác trong khi đo là cách cải thiện thành công.

Các file dự kiến chịu tác động: `backend/codex_cli.py`, `plant_kurzge.py`, `backend/script_worker.py`, một module/service validator Python dùng chung, `token_usage.py`, `benchmark_script.py` và các test tương ứng. Chỉ mở rộng UI usage nếu cần hiển thị đúng đơn vị đo; không đổi Style Skill hoặc thuật toán preset lookup trong phạm vi này.

## 8. Mốc code đã đối chiếu

Fingerprint SHA-256 rút gọn để nhận biết working tree lúc lập kế hoạch, không thay cho snapshot baseline đầy đủ:

| File | Fingerprint |
| --- | --- |
| `backend/codex_cli.py` | `5be3cdbf94427bfa` |
| `plant_kurzge.py` | `c514b296b9796924` |
| `backend/script_worker.py` | `75bded34547ee955` |
| `script_analysis.py` | `a1c9e84e7ec54956` |
| `render_style.py` | `40e9c3bc89f734ea` |
| `style_capabilities.py` | `211ec0a2b8d93741` |
| `benchmark_script.py` | `b50faa23956336e3` |
| `character_media.py` | `16af5b09c912531c` |
| `backend/character_kit/lookup.py` | `2012ac43faf083f5` |
| `backend/character_kit/chat.py` | `79a1c1a6786eb492` |

Fingerprint trên thuộc thời điểm lập kế hoạch trước khi triển khai, giữ lại để nhận biết baseline. Lượt triển khai chỉ sửa code, tài liệu cấu hình và test; chưa đo mức tiết kiệm token/thời gian hoặc chất lượng bằng AI thực tế.
