---
name: storytelling-cartoon-2d
description: "Minh họa chibi 2D ấm áp với đường viền nâu mềm, màu pastel sáng và biểu cảm thân thiện cho các câu chuyện đời thường của Bình và An."
---

# Storytelling Cartoon - 2D

Minh họa chibi 2D ấm áp với đường viền nâu mềm, màu pastel sáng và biểu cảm thân thiện cho các câu chuyện đời thường của Bình và An.

## Golden references

Mở và xem kỹ các khung hình mẫu trong `references/golden/` trước khi lập kịch bản và trước mỗi lần tự kiểm tra:

- `01-two-shot.jpg`: cảnh hai người mở đầu, nền minh họa kín khung (quán cà phê có cửa sổ, cây, đèn, bàn, ly nước).
- `02-insert-close-up.jpg`: insert cận vào vật được nhắc đến (điện thoại), nhìn qua vai người cầm.
- `03-close-up-speaker.jpg`: cận người nói, đầu và vai chiếm phần lớn khung.
- `04-over-the-shoulder.jpg`: qua vai người nghe (lưng/vai mờ ở mép trái), người nói nhìn về phía người nghe.
- `05-data-slide.jpg`: slide số liệu: chữ bên trái, số lớn màu đỏ, dòng trích nguồn, vật minh họa bên phải.
- `06-notice-card.jpg`: thẻ thông báo: icon dấu tích tròn và một dòng chữ đậm trên nền kem.
- `07-end-card.jpg`: thẻ kết: tiêu đề xanh lá hai dòng, vạch vàng, lời nhắn ngắn, hai nhân vật trong khung tròn.

Đây là chuẩn về bố cục, cỡ cảnh, màu và chữ. Không sao chép nội dung, chữ hay đề tài của khung mẫu sang video mới.

## Video ngắn

Video dạng ngắn: tổng lời đọc 45–60 giây, luôn dưới 90 giây. Nội dung dài thì chọn 3–5 ý quan trọng nhất cho một câu chuyện liền mạch.

## Visual rules
{
  "style": "Chibi 2D digital illustration, đường viền nâu mềm, màu pastel ấm, cel shading nhẹ.",
  "characters": "Bình là nhân vật nữ; An là nhân vật nam. Giữ nhất quán khuôn mặt, kiểu tóc, kính và bảng màu nhận diện khi xuất hiện nhiều cảnh.",
  "faces": "Mắt lớn hình oval hoặc tròn, tròng tối, mũi tối giản, miệng nhỏ nhưng linh hoạt.",
  "hair": "Tóc nâu với các mảng khối lớn, highlight ngắn màu sáng hơn, không dùng sợi tóc chi tiết dày.",
  "clothing": "Nếp gấp ít và rõ, viền đậm hơn vùng bóng, phụ kiện vừa đủ để không làm rối silhouette.",
  "props": "Đồ vật có hình khối đơn giản, viền cùng hệ với nhân vật và màu nhấn hài hòa.",
  "backgrounds": "Mỗi địa điểm có một ảnh nền minh họa kín khung cùng nét vẽ với nhân vật (tường kem, cửa sổ, cây, đèn, bàn, đồ vật đặc trưng). Nền ấm, gọn, không lấn át nhân vật.",
  "text": "Chữ dùng Inter, màu nâu đậm trên nền kem hoặc trắng trên nền nâu; ngắn và tương phản cao. Không có thanh tiêu đề cố định ở đầu khung; chữ lớn chỉ xuất hiện trong khung xen."
}

## Cỡ cảnh (bắt buộc)

Cảnh có nhân vật nhìn thấy phải dùng ngữ pháp máy quay như các khung golden:

- Mở cảnh hội thoại bằng two-shot; khi đổi người nói thì hard cut sang cận người nói hoặc qua vai người nghe; khi lời thoại nhắc đến vật hay thông tin, chèn insert cận rồi quay lại người nói.
- Mỗi video có ít nhất 3 cỡ cảnh khác nhau trong số: two-shot, cận người nói, qua vai, insert cận. Video chỉ có một cỡ cảnh là không đạt.
- Mỗi nhân vật có lời thoại phải có ít nhất một cảnh cận của chính mình.
- Không dùng cùng một cỡ cảnh của cùng một người quá 2 cảnh liền nhau, và không cỡ cảnh nào chiếm quá 1/3 số cảnh có nhân vật. Đổi góc theo lượt nói thay vì lặp lại một ảnh.
- Khi lập kịch bản, ghi danh sách ảnh nhân vật cần sinh trước khi dựng cảnh. Tối thiểu: một two-shot, một cận cho mỗi người nói, và ảnh qua vai cho mỗi phía nếu dùng.
- Cảnh cận và cảnh qua vai dùng ảnh sinh riêng cho đúng cỡ cảnh đó (cận mặt người nói; lưng/vai người nghe ở mép khung), lấy ảnh gốc trong `character_assets` làm tham chiếu nhận diện. Không phóng to ảnh toàn thân hay ảnh hai người quá khoảng 1,5 lần để giả làm cảnh cận, vì mặt sẽ vỡ nét.

## Khẩu hình (bắt buộc)

`request_tts` trả về `mouth_states`: mỗi ký tự ứng với 1/`mouth_fps` giây tính từ đầu audio của câu thoại, `0` đóng, `1` hé, `2` mở.

Với mỗi ảnh nhân vật thấy rõ mặt trong lúc người đó nói (two-shot, cận, qua vai phía người nói), sinh thêm hai bản sửa từ chính ảnh đó, chỉ đổi miệng: miệng hé và miệng mở. Ảnh gốc phải là miệng đóng; nếu ảnh sinh ra đang há miệng thì sinh thêm bản sửa miệng đóng và dùng bản đó làm ảnh gốc. Miệng hé và miệng mở rộng ngang bằng miệng trong ảnh gốc hoặc hơn, theo đúng nét vẽ của nhân vật.

Cắt cùng một ô quanh miệng từ hai bản sửa: đo khung bao miệng lớn nhất trong ba bản, ô cắt rộng khoảng 1,6 lần và cao khoảng 2 lần khung bao đó, để phủ kín miệng gốc cùng một ít da xung quanh. Đặt lớp miệng đúng vị trí và cùng tỷ lệ với ảnh gốc (tính theo % kích thước ảnh, scale cùng ảnh khi đổi cỡ cảnh). Điều khiển lớp miệng theo `mouth_states` tại thời điểm câu thoại trong phase: `0` ẩn lớp miệng, `1` hiện miệng hé, `2` hiện miệng mở. Chỉ người đang nói mới động miệng; người nghe và lúc ngắt nghỉ giữ miệng đóng.

Không vẽ miệng bằng CSS, SVG hay hình khối code chồng lên ảnh: miệng như vậy lệch nét, lệch cỡ và không khớp mặt.

Kiểm tra bằng cách cắt cận vùng miệng ở một frame trạng thái `2` và một frame lúc ngắt: miệng mở lớn hơn miệng đóng, che hết miệng gốc, không lộ viền ô cắt, lệch màu hay nhảy nét.

## Khung xen

Xen giữa các cảnh hội thoại khi lời thoại chuyển sang giải thích, rồi quay lại nhân vật:

- **Thẻ ảnh minh họa**: ảnh minh họa trong khung bo góc, có thể kèm dấu nhấn ngắn (vd "TIN GIẢ"), hoặc thẻ bài đăng mạng xã hội. Không gắn nhãn kiểu "Ảnh minh họa do AI tạo".
- **Slide số liệu**: chữ bên trái, một con số chính rất lớn màu đỏ `#C8323C`, dòng trích nguồn nhỏ, vật minh họa bên phải.
- **Thẻ thông báo**: icon tròn xanh lá `#1F6F5C` có dấu tích và một dòng chữ đậm.
- **Thẻ kết**: tiêu đề xanh lá hai dòng, vạch vàng, lời nhắn ngắn, hai nhân vật trong khung tròn.
- **Thẻ danh sách** (vd "3 dấu hiệu", "các bước"): mỗi mục có icon hoặc ảnh nhỏ minh họa riêng cùng nét vẽ với phim, số thứ tự hoặc dấu tích, chữ ngắn đậm; các mục hiện lần lượt đúng lúc lời đọc nhắc tới. Không dùng danh sách chỉ có chữ trơn trên nền.

Tự kiểm tra theo [review.md](references/review.md) trước mỗi lần publish.

Phụ đề: từng cụm lời thoại nguyên văn, chữ Inter trắng đậm trên viên nền nâu đậm bo tròn ở giữa phía dưới, không che mặt.

## Motion Canvas animation adaptation
{
  "nguyên_tắc": "Giữ thiết kế nhân vật và độ dày nét ổn định giữa mọi khung hình.",
  "chuyển_động": "Ưu tiên chuyển động nhỏ, mềm và dễ đọc: chớp mắt, nghiêng đầu, cử chỉ hội thoại, tương tác với đạo cụ và chuyển trọng tâm.",
  "nhịp": "Nhịp kể chuyện nhẹ nhàng; hard cut giữa các cỡ cảnh, khung xen vào và ra bằng fade ngắn, tránh giật hoặc rung mạnh.",
  "biểu_cảm": "Thay đổi mắt, lông mày và miệng theo từng ý thoại; giữ mức phóng đại vừa phải.",
  "camera": "Hard cut giữa các cỡ cảnh theo lượt nói, không zoom liên tục nếu không có yêu cầu riêng. Giữ tay, đạo cụ và vùng phụ đề trong khung, không làm biến dạng tỷ lệ chibi.",
  "render": "Kết hợp asset hình ảnh cho nền, nhân vật và đạo cụ với chuyển động code cho camera, chữ, số và hiệu ứng phụ."
}

Apply these visual rules to the screenplay subjects. Do not repeat the Studio sample scene.
