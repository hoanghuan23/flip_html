---
name: make-video
description: Tạo một video mới trong project này từ ý tưởng/prompt của người dùng (kịch bản → composition Remotion → preview → render MP4). Dùng khi người dùng nói "làm video", "tạo video", "make a video", hoặc gõ /make-video.
---

# Make video (quy trình của project)

Đọc thêm `remotion-best-practices` (router) và `remotion-markup` trước khi viết code animation.

## 1. Chốt brief
Từ prompt, xác định (hỏi lại chỉ khi thiếu thông tin quan trọng):
- Mục đích & nội dung chính, ngôn ngữ (mặc định tiếng Việt)
- Tỉ lệ khung: 16:9 (1920×1080, mặc định), 9:16 (1080×1920 cho TikTok/Reels/Shorts), 1:1 (1080×1080)
- Thời lượng, phong cách màu/font, có nhạc/voice/phụ đề không

Nhân vật/thương hiệu có bản quyền (vd. nhân vật hoạt hình nổi tiếng): không vẽ lại. Tạo nhân vật
nguyên bản có tên, hình dáng, màu sắc riêng và nói rõ với người dùng.

Ghi brief + kịch bản theo scene vào `briefs/<slug>.md` (slug dạng kebab-case).

## 2. Chọn cách dựng
- **Video chữ/slide đơn giản** → KHÔNG viết component mới. Dùng template `SceneVideo`
  (`src/templates/SceneVideo.tsx`): tạo file `src/videos/<slug>/props.ts` export props, rồi đăng ký
  `<Composition id="<PascalSlug>" component={SceneVideo} schema={sceneVideoSchema} calculateMetadata=... />`.
- **Video có animation riêng / hoạt hình** → tạo `src/videos/<slug>/index.tsx` (component chính) + các
  scene, nhân vật (SVG component có prop tư thế) trong cùng thư mục. Mỗi scene là một `<Sequence>`;
  mọi animation dựa trên `useCurrentFrame()`, `interpolate`, `spring` — không dùng CSS
  transition/animation hay `setTimeout`.
- Asset (ảnh, nhạc, font) đặt trong `public/<slug>/` và load bằng `staticFile()`.
- Font: luôn load bằng `@remotion/google-fonts` (subset `vietnamese`), không dựa vào font hệ thống.

Đăng ký composition trong `src/Root.tsx`, dưới comment `VIDEOS`.

## 3. Kiểm tra
1. `npx tsc --noEmit` phải sạch lỗi.
2. Render frame tĩnh để tự xem: `npx remotion still <Id> out/<slug>-f<N>.png --frame=<N>`
   (chọn frame giữa mỗi scene và các khoảnh khắc quan trọng), mở ảnh ra xem: bố cục, chữ tràn,
   nhân vật đè nhau, màu.
3. Sửa đến khi ổn.

## 4. Render (qua Docker)
`docker compose run --rm render render <Id> out/<slug>.mp4` (thêm `--props=<file.json>` nếu muốn đổi nội dung).
Nếu vừa thêm package mới vào `package.json`: `docker compose build` trước.
Báo cho người dùng: đường dẫn file, thời lượng, và lệnh `npm run dev` để xem/chỉnh trong Remotion Studio.
