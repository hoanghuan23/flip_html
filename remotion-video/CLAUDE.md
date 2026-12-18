# Remotion video project

Project tạo video bằng React (Remotion 4) + Claude Code.

## Lệnh
- `npm run dev` — mở Remotion Studio (preview, chỉnh props)
- `npx remotion render <CompositionId> out/<name>.mp4` — render video
- `npx remotion still <CompositionId> out/<name>.png --frame=<N>` — render 1 frame để kiểm tra
- `npm run lint` — eslint + tsc

## Render bằng Docker (cách render chính)
- `docker compose build` — build image (chỉ cần lại khi đổi `package.json`/`Dockerfile`)
- `docker compose run --rm render render <Id> out/<name>.mp4` — render video
- `docker compose run --rm render still <Id> out/<name>.png --frame=<N>` — render 1 frame
- `src/`, `public/`, `out/` được mount vào container → sửa code không cần build lại.
- Font: dùng `@remotion/google-fonts` (vd. Inter, subset `vietnamese`), không dùng font hệ thống
  vì container không có font Windows.

## Cấu trúc
- `src/Root.tsx` — đăng ký mọi `<Composition>`
- `src/templates/` — template tái sử dụng (vd. `SceneVideo`: video dựng từ JSON scenes)
- `src/videos/<slug>/` — mỗi video một thư mục
- `briefs/<slug>.md` — brief + kịch bản của từng video
- `public/` — asset, load bằng `staticFile()`
- `out/` — file render (đã gitignore)

## Skills
- `/make-video` — quy trình tạo video từ prompt (skill riêng của project)
- `remotion-*` — skill chính thức của Remotion (cài bằng `npx skills add remotion-dev/skills`).
  Bản gốc ở `.agents/skills/`, bản Claude Code đọc ở `.claude/skills/`. Sau khi cập nhật skill
  (`npx skills update`), copy lại sang `.claude/skills/`.

## Quy tắc
- Animation chỉ dựa trên frame (`useCurrentFrame`, `interpolate`, `spring`), không dùng CSS animation.
- Luôn render still để tự kiểm tra trước khi render MP4.
- Không ghi đè thay đổi người dùng tự sửa trong code/Studio.
