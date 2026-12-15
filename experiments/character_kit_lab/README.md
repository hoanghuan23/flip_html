# Character Kit Lab

Giao diện cục bộ để tạo tư thế và chuyển động từ ảnh nhân vật. Luồng tạo mới dùng **ảnh nhân vật hoàn chỉnh**, không tách đầu, thân, tay, chân hoặc đo điểm gắn.

## Chạy giao diện

Từ root repository:

```bash
python3 experiments/character_kit_lab/serve.py
```

Mở **http://127.0.0.1:8766**. Có thể dùng `--port 8767 --runs /tmp/character-kit-tests` để chạy một bộ dữ liệu riêng. Giao diện dùng FastAPI/Uvicorn và JavaScript thuần, không cần build frontend.

Tải tối đa bốn ảnh của cùng một nhân vật: trước (bắt buộc), sau, trái và phải (tùy chọn). PNG/JPG/WEBP tĩnh, tối đa 5 MB/ảnh. Các ảnh bổ sung giúp giữ nhận diện và trang phục; đầu ra giữ góc nhìn yêu cầu, không ghép các góc thành nhiều nhân vật.

Prompt phân tích, tạo dáng và tạo chu kỳ dùng ảnh gốc làm chuẩn cho vóc dáng: tỷ lệ đầu–thân, chiều dài và độ đầy của thân, hông, chiều dài và độ dày tay chân. Khi đổi sang góc nghiêng, giữ thể tích ngực/bụng/lưng theo cùng cơ thể; dùng ảnh ngang nếu có, hoặc suy ra thận trọng từ vóc dáng gốc. Bước kiểm tra đối chiếu với ảnh gốc để báo lỗi nếu thân bị thu nhỏ hoặc gầy đi ngoài yêu cầu, kể cả khi các khung chạy nhất quán với nhau. Đây là ràng buộc prompt và đánh giá thị giác, không phải phép đo hay bảo đảm hình học.

## Quy trình

**Tạo nhân vật:** phân tích nhận diện/trang phục rồi sinh dáng chuẩn. Tối đa **1 lượt phân tích + 1 lượt sinh ảnh** khi chưa có cache. Sau đó mô tả yêu cầu trong chat.

**Tạo hoặc chỉnh một tư thế:** lập kế hoạch → sinh một ảnh hoàn chỉnh → kiểm tra kết quả. Tối đa **3 lượt gọi AI**, gồm một lượt sinh ảnh. Chọn một tư thế hoặc khung chạy làm tham chiếu để chỉnh tiếp. Các ảnh trước đó được giữ nguyên.

**Góc nhìn:** hỗ trợ chính diện, từ phía sau và nghiêng trái/phải. Ví dụ “nhân vật góc nhìn từ phía sau”, “quay lưng lại” hoặc “tạo chu kỳ chạy nhìn từ sau”. Ảnh gốc góc sau, nếu có, được dùng để giữ chi tiết tóc, trang phục và phụ kiện; nếu chỉ có ảnh trước, AI dựng phần sau nhất quán từ các chi tiết đã thấy. Góc sau giữ đúng tỷ lệ cơ thể, trái/phải theo nhân vật và che mặt tự nhiên. Khi chỉnh tiếp một tư thế, giữ góc nhìn đã chọn trừ khi yêu cầu đổi.

**Đạo cụ và trang phục:** yêu cầu trực tiếp trong chat, ví dụ “nhân vật mặt cười, tay trái cầm sách, tay phải cầm kính lúp” hoặc “đổi sang áo blouse trắng, giữ tư thế hiện tại”. Trái/phải là của nhân vật. AI vẽ đạo cụ và trang phục trong cùng ảnh hoàn chỉnh, rồi kiểm tra đủ vật dụng, đúng tay và đúng trang phục. Chọn ảnh đã tạo trong **Dựa trên** để chỉnh tiếp, thêm/bỏ đạo cụ hay thay đồ; các chi tiết không được yêu cầu đổi sẽ được giữ theo ảnh này. Áp dụng cả khi tạo chuyển động, không thêm lượt gọi AI.

**Tạo chuyển động:** mô tả hành động bất kỳ, ví dụ đi bộ, chạy, nhảy, vẫy tay liên tục, ngồi xuống, đứng lên, xoay người, nhảy múa hoặc tung một cú đấm. Đây là ví dụ, không phải danh sách hành động cố định. AI chia pha và chọn **2–12 khung hình** tùy độ phức tạp; nếu chỉ định số khung trong khoảng này thì dùng đúng số đó. Yêu cầu trên 12 được giới hạn ở 12; yêu cầu một ảnh vẫn tạo tư thế tĩnh.

Luồng xử lý: lập kế hoạch các pha → sinh một sprite sheet → Python cắt các ô → kiểm tra chuyển động → phát xem trước. Tối đa **3 lượt gọi AI**, gồm một lượt sinh sheet; không gọi AI cho từng khung hoặc bộ phận. Hành động lặp như đi bộ/chạy/vẫy tay liên tục được phát lặp. Hành động một lần như nhảy, ngồi xuống hoặc tung một cú đấm được phát một lần và dừng ở tư thế cuối; có thể bấm **Phát lại**. Có thể yêu cầu lặp lại một hành động cụ thể.

Các khung dùng chung canvas, camera, tỷ lệ cơ thể và mặt đất, với chuyển vị phù hợp hành động: nhảy lên rồi hạ xuống, ngồi làm hông thấp xuống, xoay người đổi hướng. Kiểm tra cục bộ phát hiện khung rỗng, cắt cụt và khung trùng lặp ngoài ý muốn; tư thế đầu/cuối giống nhau được phép với hành động một lần trở về trạng thái nghỉ. AI kiểm tra đúng pha và cơ học của hành động đã yêu cầu; chỉ kiểm tra đoạn nối cuối về đầu khi phát lặp. Kết quả có lỗi vẫn xem được nhưng mang trạng thái **Cần chỉnh sửa**.

Prompt chuyển động giữ tay gắn đúng vai, chiều dài cánh tay/cẳng tay ổn định và
cổ tay đi theo cung liên tục; tay gần/xa không đổi bên khi đánh tay. Bước duyệt
ưu tiên hành động dễ hiểu khi phát: lệch nhịp tay–chân nhẹ, biên độ tay nhỏ,
khung nghiêng giống nhau hoặc sai lệch nhỏ ở cổ tay/khuỷu tay chỉ là cảnh báo.
Chỉ chặn lỗi rõ làm kết quả không dùng được, như sai hoặc thiếu hành động chính,
tay chân thừa/rời, đổi nhận diện nghiêm trọng, thiếu đồ vật bắt buộc hoặc cắt cụt.

Trước khi cắt, kiểm tra đường chia ô có đi qua nhân vật không. Nếu model vẽ lưới
khác kế hoạch nhưng có khoảng trong suốt phân tách rõ ràng, dùng lưới thực tế và
lấy các pha cách đều để giữ số khung đã yêu cầu; mọi khung được đặt trên cùng
canvas với cùng tỷ lệ. Lưới không xác định được sẽ báo lỗi thay vì xuất khung
chứa nhiều nhân vật hoặc mảnh nhân vật. Manifest ghi lại `sourceGrid` để đối chiếu.

Đây là đánh giá ảnh và chuỗi khung, không bảo đảm chất lượng hoạt hình chỉ từ việc API trả thành công.

## Chạy tiếp và cache

Nếu một lượt bị gián đoạn, bấm **Chạy tiếp** để dùng lại kế hoạch và ảnh đã lưu của chính lượt đó. Ảnh tư thế hoặc sprite sheet đã có sẽ được tái sử dụng; phần kiểm tra chưa xong được thực hiện tiếp. Gửi một tin nhắn mới tạo lượt mới với cache riêng.

Kết quả chỉ được đăng ký vào danh sách tư thế sau khi hoàn tất kiểm tra. Mỗi lượt lưu một kết quả riêng và không ghi đè ảnh cũ. Token usage được lưu theo số liệu dịch vụ trả về; trường không đủ dữ liệu được ghi là null.

## Token cho từng yêu cầu

`kit/_internal/token_usage.json` chỉ giữ một dòng thống kê cho mỗi request:

- `character_kit_lab.master`: lượt tạo dáng chuẩn.
- `character_chat.<turn-id>`: từng yêu cầu chat; đối chiếu nội dung ở `chat_requests/<turn-id>.json` bên ngoài kit.

Mỗi request chỉ có sáu trường:

| Trường | Ý nghĩa |
|---|---|
| `input_tokens` | Tổng token đầu vào, đã bao gồm cache |
| `output_tokens` | Tổng token đầu ra |
| `cached_input_tokens` | Phần input được cache |
| `generation_attempts` | Số lần thực sự gửi yêu cầu sinh ảnh |
| `generation_failures` | Số lần sinh ảnh lỗi API, phản hồi hoặc PNG không hợp lệ |
| `generation_retries` | Số lần tạo thêm sau lần đầu: `max(generation_attempts - 1, 0)` |

Token bao gồm các bước lập kế hoạch, sinh ảnh và kiểm tra, kể cả request lỗi nếu dịch vụ trả usage. Dùng lại cache không tăng token hoặc số lần tạo. Một sheet sáu khung tính là một lần tạo ảnh. Kết quả bị đánh giá `needs_revision` không tự tính là lỗi sinh ảnh; chỉ đếm lỗi khiến bước sinh ảnh không hoàn tất.

`null` nghĩa là thiếu dữ liệu, không phải bằng 0. Với dữ liệu cũ chưa tách từng lượt, tổng được giữ dưới `unattributed`; bộ đếm lỗi không suy ra được sẽ là `null`. Khi chạy tiếp cùng request, các số liệu mới được cộng dồn. Nếu một request không có usage, các trường token của lượt đó là `null` vì không xác định được tổng chính xác.

## Dữ liệu

```text
runs/web/<job-id>/
├── input.png                    # Ảnh chính chuẩn hóa
├── inputs/                      # Các góc ảnh đầu vào nếu có
├── job.json
├── chat.json
├── chat_requests/
└── kit/
    ├── source.png
    ├── master.png
    ├── previews/                # Ảnh tư thế và các khung chuyển động
    │   └── animations/<turn>/   # sprites.png, contact_sheet.png, animation.json
    ├── character_presets.json
    ├── report.json
    └── _internal/               # Kế hoạch, sheet nguồn, cache, prompt, phản hồi, usage
```

Preset mới có `kind: "image"` và `image` trỏ tới PNG hoàn chỉnh. Manifest chuyển động lưu thứ tự khung, pha, thời lượng, fps, kích thước ô và đường dẫn sprite.

Trong Character Kit Lab, chỉ PNG tư thế hoàn chỉnh được hiển thị và dùng làm ảnh tham chiếu.

## CLI tạo dáng chuẩn

```bash
python3 experiments/character_kit_lab/run.py \
  --image /duong/dan/nhan-vat.png \
  --output experiments/character_kit_lab/runs/demo \
  --id nhan-vat-demo --name "Nhân vật demo"
```

Dùng `--resume` để tận dụng cache; `--regenerate master` hoặc `--regenerate identity` để tạo lại bước tương ứng. Các tham số `--pack` và `--stage all` được nhận để tương thích lệnh cũ, nhưng không tạo bộ phận. Mô tả tư thế và chuyển động qua giao diện chat.

## Kiểm tra không gọi AI thật

```bash
python3 -m unittest discover -s experiments/character_kit_lab -t . -q
node experiments/character_kit_lab/browser_test.cjs
```

Các fixture kiểm tra số lượt gọi, cắt khung đúng pixel, sprite playback, chỉnh ảnh tiếp, chạy tiếp từ sheet có sẵn, lỗi kiểm tra, dữ liệu cũ, API và giao diện desktop/mobile. Chúng không chứng minh model thật giữ được nhận diện hoặc tạo chuyển động đẹp.
