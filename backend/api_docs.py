"""Metadata shown in Swagger for the Studio workflows."""

STYLE_CATALOG = 'Phong cách đồ họa'
STYLE_DRAFTS = 'Tạo và chỉnh sửa phong cách'
CHARACTER_KITS = 'Thư viện nhân vật'
PROJECTS = 'Dự án'
VIDEOS = 'Tạo video tự động'
SCRIPTS = 'Tạo và sửa kịch bản'
GRAPHICS = 'Đồ họa và animation'
PREVIEWS = 'Xem trước animation'
EXPORTS = 'Xuất và tải MP4'
SKILL_IMPROVEMENTS = 'Cải tiến Skill phong cách'
PROVIDERS = 'Cấu hình nhà cung cấp AI'
SYSTEM = 'Kiểm tra hệ thống'
LEGACY = 'API tương thích'

API_DESCRIPTION = """
**Bắt đầu theo việc bạn muốn làm**

- **Tạo video từ nội dung.** Chọn `categoryId` và `styleId` từ `GET /api/style-config`,
  gọi `POST /api/videos`, rồi dùng `GET /api/videos/{video_id}` để theo dõi.
  Khi hoàn tất, mở `export.result.videoUrl` hoặc `export.result.downloadUrl`.
- **Duyệt từng bước trước khi xuất.** Tạo kịch bản bằng `POST /api/scripts`, đợi kịch bản hoàn tất,
  rồi dùng nhóm **Đồ họa và animation** để tạo ảnh, duyệt ảnh và dựng animation.
  Dùng nhóm **Xuất và tải MP4** khi đã có bản xem trước hoàn chỉnh.
- **Tạo phong cách hoặc nhân vật.** Mở nhóm **Tạo và chỉnh sửa phong cách** hoặc **Thư viện nhân vật**
  để xem các bước và endpoint tương ứng.

Với các thao tác trả về HTTP `202`, dùng API đọc trạng thái trong cùng nhóm để biết tác vụ đã chạy xong chưa.

Mở endpoint rồi chọn **Try it out** để thử. Phần **Request body** có JSON mẫu và tab **Schema**
giải thích từng trường. Thay ID mẫu bằng ID từ dự án hoặc phản hồi của bước trước. Với endpoint
chỉ có **Parameters**, điền giá trị vào các ô tham số.
"""

OPENAPI_TAGS = [
    {'name': STYLE_CATALOG, 'description': (
        'Chọn nhóm chủ đề và phong cách có sẵn trước khi tạo video. '
        'Lấy ID từ danh mục rồi mở ảnh mẫu của phong cách muốn dùng.')},
    {'name': STYLE_DRAFTS, 'description': (
        'Tạo hoặc mở bản nháp → gửi mô tả hoặc ảnh → đọc bản nháp để theo dõi tiến độ '
        '→ xem ảnh mẫu → lưu vào danh mục. Dùng `revision` mới nhất khi chỉnh sửa hoặc lưu.')},
    {'name': CHARACTER_KITS, 'description': (
        'Chọn bộ kit có sẵn hoặc tải ảnh tham chiếu qua `kit-references` để tạo với AI. '
        'Dùng `id` trả về làm `kit_id`, gửi mô tả qua `chat`, rồi đọc chi tiết bộ kit để xem tiến độ và kết quả.')},
    {'name': PROJECTS, 'description': (
        'Mở lại dự án đã lưu, tải ảnh đầu vào và theo dõi trạng thái hiện tại của dự án.')},
    {'name': VIDEOS, 'description': (
        'Tạo một tác vụ để Studio tự điều phối kịch bản, đồ họa, animation và xuất MP4. '
        'Theo dõi bằng ID tác vụ video hoặc bằng trạng thái dự án.')},
    {'name': SCRIPTS, 'description': (
        'Tạo kịch bản hoặc sửa bản đã lưu, sau đó đọc tác vụ bằng `GET /api/scripts/{script_id}`. '
        'Dùng ID của kịch bản đã hoàn tất để tạo đồ họa hoặc dựng video.')},
    {'name': GRAPHICS, 'description': (
        'Tạo đồ họa từ kịch bản đã hoàn tất → theo dõi tiến độ và xem ảnh PNG '
        '→ xác nhận khi tác vụ ở trạng thái `awaiting_confirmation` → đọc kết quả animation.')},
    {'name': PREVIEWS, 'description': (
        'Dùng ID bản xem trước để đọc danh sách các đoạn (phase), mở trình phát HTML hoặc xem từng đoạn.')},
    {'name': EXPORTS, 'description': (
        'Gửi `snapshotId` của bản xem trước hoàn chỉnh → theo dõi tác vụ xuất bằng `job_id` '
        '→ phát hoặc tải MP4 khi `status` là `succeeded`.')},
    {'name': SKILL_IMPROVEMENTS, 'description': (
        'Mở phiên từ một bản xem trước đủ điều kiện để duyệt tư thế PNG, GIF mới và trao đổi về phong cách. '
        'Dùng `mediaReview.id` khi quyết định lưu hoặc bỏ kết quả nhân vật. '
        'Phân tích lại khi bản xem trước hoặc lịch sử chỉnh sửa đã thay đổi.')},
    {'name': PROVIDERS, 'description': (
        'Xem, thêm hoặc xóa cấu hình model và API key. Nhóm này cần cấu hình PostgreSQL.')},
    {'name': SYSTEM, 'description': 'Kiểm tra các công cụ cần thiết để dựng và xuất video.'},
    {'name': LEGACY, 'description': 'Các đường dẫn cũ và API đọc lại phiên chỉnh sửa từng đoạn đã lưu.'},
]


SAMPLE_PROJECT = 'vi-du-he-mat-troi'
SAMPLE_SCRIPT = '1a2b3c4d' * 4
SAMPLE_SNAPSHOT = '2b3c4d5e' * 4
SAMPLE_IMAGE = '3c4d5e6f' * 4
SAMPLE_ANALYSIS = '4d5e6f7a' * 4
SAMPLE_REQUEST = '5e6f7a8b' * 4
SAMPLE_STYLE = 'character-cartoon'
SAMPLE_CATEGORY = 'all_styles'
SAMPLE_PNG = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91Jpz'
              'AAAAEklEQVR4nGNkaJ/EwMDAxAAGAAzEAR3DrLI1AAAAAElFTkSuQmCC')

SAMPLE_SOURCE = {
    'projectId': SAMPLE_PROJECT,
    'content': 'Giải thích vì sao Trái Đất có ngày và đêm bằng một video 30 giây cho học sinh tiểu học.',
    'styleId': SAMPLE_STYLE,
}
SAMPLE_SOURCE_WITH_IMAGE = {
    **SAMPLE_SOURCE,
    'content': 'Dùng ảnh @image_1 để minh họa Trái Đất tự quay quanh trục và tạo ra ngày, đêm.',
    'images': [{'number': 1, 'kind': 'illustration', 'imageId': SAMPLE_IMAGE}],
}
SAMPLE_PREVIEW = {'projectId': SAMPLE_PROJECT, 'snapshotId': SAMPLE_SNAPSHOT}
SAMPLE_UPLOAD = {'filename': 'anh-mau.png', 'dataUrl': SAMPLE_PNG}


def request_example(summary, value):
    return {'summary': summary, 'value': value}


BODY_EXAMPLES = {
    'ScriptRequest': {
        'text': request_example('Tạo kịch bản từ văn bản', SAMPLE_SOURCE),
        'image': request_example('Tạo kịch bản có ảnh minh họa', SAMPLE_SOURCE_WITH_IMAGE),
    },
    'VideoRequest': {
        'text': request_example('Tạo video từ văn bản', {**SAMPLE_SOURCE, 'categoryId': SAMPLE_CATEGORY}),
        'image': request_example('Tạo video có ảnh minh họa', {
            **SAMPLE_SOURCE_WITH_IMAGE, 'categoryId': SAMPLE_CATEGORY,
        }),
        'script': request_example('Dùng kịch bản đã hoàn tất', {
            **SAMPLE_SOURCE, 'categoryId': SAMPLE_CATEGORY, 'scriptId': SAMPLE_SCRIPT,
        }),
    },
    'GraphicsRequest': {
        'review': request_example('Tạo ảnh để duyệt trước', {
            'projectId': SAMPLE_PROJECT, 'scriptId': SAMPLE_SCRIPT, 'categoryId': SAMPLE_CATEGORY,
            'styleId': SAMPLE_STYLE, 'previewOnly': True,
        }),
        'render': request_example('Dựng animation ngay', {
            'projectId': SAMPLE_PROJECT, 'scriptId': SAMPLE_SCRIPT, 'categoryId': SAMPLE_CATEGORY,
            'styleId': SAMPLE_STYLE, 'previewOnly': False,
        }),
    },
    'ScriptRevisionRequest': {'edit': request_example('Sửa kịch bản hiện tại', {
        'projectId': SAMPLE_PROJECT, 'baseScriptId': SAMPLE_SCRIPT, 'requestId': SAMPLE_REQUEST,
        'instruction': 'Rút gọn lời dẫn ở cảnh mở đầu và giữ ví dụ Trái Đất tự quay.',
    })},
    'AnimationEditRequest': {
        'text': request_example('Sửa animation bằng mô tả', {
            'projectId': SAMPLE_PROJECT, 'baseSnapshotId': SAMPLE_SNAPSHOT, 'requestId': 'sua-animation-01',
            'instruction': 'Tăng cỡ chữ tiêu đề ở đoạn mở đầu và làm Trái Đất quay chậm hơn.',
        }),
        'image': request_example('Sửa animation theo ảnh tham chiếu', {
            'projectId': SAMPLE_PROJECT, 'baseSnapshotId': SAMPLE_SNAPSHOT, 'requestId': 'sua-animation-02',
            'instruction': 'Dùng bảng màu của ảnh tham chiếu cho nền của đoạn cuối.',
            'referenceImageIds': [SAMPLE_IMAGE],
        }),
    },
    'ExportRequest': {'mp4': request_example('Xuất MP4 30 fps', {
        'snapshotId': SAMPLE_SNAPSHOT, 'config': {'filename': 'ngay-va-dem.mp4', 'fps': 30, 'quality': 'delivery'},
    })},
    'ImageUpload': {
        'illustration': request_example('Tải ảnh minh họa dùng với @image_1', {
            'projectId': SAMPLE_PROJECT, 'number': 1, 'kind': 'illustration', **SAMPLE_UPLOAD,
        }),
        'reference': request_example('Tải ảnh tham chiếu', {
            'projectId': SAMPLE_PROJECT, 'number': 1, 'kind': 'reference', **SAMPLE_UPLOAD,
        }),
    },
    'DraftRequest': {'new': request_example('Tạo hoặc mở bản nháp phong cách', {
        'projectId': SAMPLE_PROJECT, 'categoryId': SAMPLE_CATEGORY,
    })},
    'MessageRequest': {
        'text': request_example('Mô tả phong cách cho AI', {
            'revision': 0, 'text': 'Minh họa 2D nét tròn, nền xanh đậm, dùng màu vàng để nhấn các chi tiết.',
        }),
        'image': request_example('Gửi mô tả kèm ảnh tham khảo', {
            'revision': 0, 'text': 'Dùng màu xanh của ảnh tham khảo cho nền.', 'images': [SAMPLE_UPLOAD],
        }),
    },
    'RevisionRequest': {'regenerate': request_example('Tạo lại ảnh mẫu từ phiên bản hiện tại', {'revision': 1})},
    'NameRequest': {'rename': request_example('Đổi tên bản nháp', {'revision': 1, 'name': 'Hoạt hình Vũ trụ'})},
    'SaveRequest': {'save': request_example('Lưu phong cách mới', {'revision': 1, 'name': 'Hoạt hình Vũ trụ'})},
    'KitUpload': {'png': request_example('Tải ảnh nhân vật PNG', {
        **SAMPLE_UPLOAD, 'filename': 'phi-hanh-gia.png',
    })},
    'KitName': {'rename': request_example('Đặt tên mới', {'name': 'Phi hành gia vẫy tay'})},
    'KitChat': {'pose': request_example('Yêu cầu AI tạo tư thế', {
        'text': 'Tạo tư thế đứng nhìn thẳng, tay phải giơ lên vẫy chào và giữ nguyên trang phục.',
    })},
    'OpenImprovement': {'analyze': request_example('Phân tích một preview hoàn chỉnh', SAMPLE_PREVIEW)},
    'ImprovementRevision': {'reanalyze': request_example('Phân tích lại preview', {
        'revision': 1, 'requestId': SAMPLE_REQUEST,
    })},
    'ImprovementMessage': {'message': request_example('Trao đổi về phân tích mới nhất', {
        'revision': 1, 'requestId': SAMPLE_REQUEST, 'analysisId': SAMPLE_ANALYSIS,
        'text': 'Giải thích vì sao các nhãn trong cảnh mở đầu khó đọc và đề xuất điều chỉnh Skill.',
    })},
    'ProviderConfigRequest': {'provider': request_example('Lưu cấu hình AI cho agent video', {
        'name': 'Agent video', 'model': 'TEN_MODEL_CUA_BAN', 'apiKey': 'THAY_BANG_API_KEY_CUA_BAN',
        'endpointId': 'default', 'isDefault': False, 'agentId': 'video',
    })},
    'OpenEdit': {'legacy': request_example('Body của API cũ (HTTP 410)', SAMPLE_PREVIEW)},
    'EditMessage': {'legacy': request_example('Body của API cũ (HTTP 410)', {
        'revision': 1, 'requestId': SAMPLE_REQUEST, 'text': 'Tăng cỡ chữ tiêu đề.', 'time': 2.5,
    })},
}

COMMON_FIELDS = {
    'projectId': 'Mã dự án. Dùng `projects[].id` từ `GET /api/projects` hoặc tự đặt mã cho dự án mới '
                 'ở bước tạo đầu tiên. Chỉ dùng chữ cái, chữ số, dấu gạch ngang và gạch dưới.',
    'categoryId': 'Mã nhóm chủ đề từ `categories[].id` trong `GET /api/style-config`.',
    'styleId': 'Mã phong cách từ `GET /api/style-config`. Khi chọn nhóm, dùng mã trong `allowed_styles` của nhóm đó.',
    'scriptId': 'ID của kịch bản đã hoàn tất (`status: succeeded`) thuộc cùng dự án.',
    'snapshotId': 'ID bản xem trước. Lấy từ `preview.id` trong trạng thái dự án hoặc `result.id` của tác vụ đồ họa.',
    'content': 'Văn bản nguồn hoặc mô tả video. Dùng `@image_1`, `@image_2` để nhắc tới ảnh trong `images`.',
    'number': 'Số thứ tự của ảnh, ví dụ `1` tương ứng với `@image_1` trong nội dung.',
    'kind': 'Dùng `illustration` cho ảnh minh họa hoặc `reference` cho ảnh tham chiếu.',
    'requestId': 'Tự tạo mã gồm 32 ký tự hex thường cho mỗi yêu cầu mới. Giữ nguyên mã khi gửi lại cùng yêu cầu.',
    'revision': 'Số phiên bản hiện tại từ phản hồi của endpoint đọc bản nháp hoặc phiên làm việc.',
    'filename': 'Tên tệp gồm phần mở rộng, ví dụ `anh-mau.png`.',
    'dataUrl': 'Nội dung ảnh JPG, PNG hoặc WebP dạng Data URL Base64, ví dụ `data:image/png;base64,...`. '
               'Dung lượng ảnh tối đa 5 MB. Có thể dùng nguyên ảnh PNG nhỏ trong mẫu để thử.',
}

IMAGE_BINDINGS = 'Danh sách ảnh đã tải qua `POST /api/images`. Bỏ qua hoặc dùng `[]` khi không có ảnh.'
FIELD_DESCRIPTIONS = {
    'AnimationEditRequest': {
        'baseSnapshotId': 'Lấy `preview.id` của bản animation hoàn chỉnh hiện tại trong trạng thái dự án.',
        'requestId': 'Tự đặt mã cho mỗi yêu cầu mới. Dùng chữ cái, chữ số, dấu gạch ngang hoặc gạch dưới. '
                     'Giữ nguyên mã khi gửi lại cùng yêu cầu.',
        'instruction': 'Mô tả các thay đổi cần áp dụng lên animation, có thể chỉ rõ đoạn cần sửa.',
        'referenceImageIds': 'Tối đa 4 ID ảnh từ `POST /api/images` với `kind: reference` và cùng dự án.',
    },
    'DraftRequest': {
        'sourceStyleId': 'Chỉ điền khi sửa phong cách do người dùng tạo. Lấy `styles[].id` của mục có '
                         '`user_created: true` từ `GET /api/style-config`.',
        'fresh': 'Dùng `true` để bắt đầu bản nháp mới. Mặc định có thể mở lại bản nháp phù hợp đã lưu.',
    },
    'EditMessage': {
        'text': 'Mô tả yêu cầu chỉnh sửa từng đoạn trong API cũ.',
        'time': 'Thời điểm tính bằng giây từ đầu đoạn trong API cũ.',
    },
    'ExportConfig': {
        'filename': 'Tên tệp MP4 khi tải xuống. Có thể bỏ đuôi `.mp4`.',
        'fps': 'Tốc độ khung hình. API hỗ trợ `30` fps.',
        'quality': 'Chất lượng xuất. Dùng `delivery`.',
    },
    'ExportRequest': {'config': 'Cấu hình MP4. Gửi `{}` để dùng toàn bộ giá trị mặc định.'},
    'GraphicsRequest': {
        'previewOnly': 'Dùng `true` để duyệt ảnh thành phần nếu có hoặc `false` để dựng animation ngay.',
    },
    'ImageBinding': {
        'number': 'Dùng đúng `number` trả về khi tải ảnh. Ví dụ `1` tương ứng với `@image_1`.',
        'kind': 'Dùng đúng `kind` trả về khi tải ảnh.',
        'imageId': 'Dùng `id` từ `POST /api/images` của cùng dự án.',
    },
    'ImprovementMessage': {
        'analysisId': 'Điền `analysis.id` từ `GET /api/skill-improvements/{session_id}` khi trao đổi về phong cách.',
        'mediaReviewId': 'Điền `mediaReview.id` của danh sách tư thế và GIF đang xem khi quyết định lưu hoặc bỏ.',
        'text': 'Câu hỏi, yêu cầu cập nhật Skill hoặc quyết định lưu/bỏ tư thế và GIF đang chờ.',
    },
    'KitChat': {
        'text': 'Mô tả tư thế hoặc chuyển động bạn muốn tạo cho nhân vật.',
        'basePresetId': 'Để dùng một tư thế có sẵn làm tham chiếu, lấy `presets[].id` từ chi tiết bộ kit.',
    },
    'KitName': {'name': 'Tên hiển thị mới cho bộ kit hoặc kết quả trong bộ kit.'},
    'KitUpload': {'dataUrl': COMMON_FIELDS['dataUrl'] + ' Kit cũng hỗ trợ SVG tĩnh dưới dạng `data:image/svg+xml;base64,...`.'},
    'MessageRequest': {
        'text': 'Mô tả phong cách hoặc yêu cầu chỉnh sửa. Có thể bỏ qua nếu gửi ảnh tham khảo.',
        'images': 'Ảnh tham khảo đính kèm dưới dạng `filename` và `dataUrl`. Mỗi phong cách nhận tối đa 5 ảnh.',
    },
    'NameRequest': {'name': 'Tên hiển thị của bản nháp.'},
    'ProviderConfigRequest': {
        'name': 'Tên hiển thị để nhận biết cấu hình này.',
        'model': 'Tên model thực tế mà máy chủ AI đã chọn hỗ trợ.',
        'apiKey': 'API key do máy chủ AI của bạn cấp. Thay chuỗi mẫu bằng key thật khi thử cấu hình.',
        'endpointId': 'Chọn một mã trong `endpoints` từ `GET /api/provider-configs`.',
        'isDefault': 'Dùng `true` để đặt cấu hình làm mặc định cho phạm vi `agentId` đã chọn.',
        'agentId': 'Chọn `video`, `style` hoặc `character`. Bỏ qua hoặc dùng `null` để áp dụng chung.',
    },
    'SaveRequest': {
        'name': 'Tên phong cách hiển thị trong danh mục.',
        'baseStyleRevision': 'Khi cập nhật phong cách có sẵn, lấy giá trị này từ bản nháp. '
                             'Khi lưu phong cách mới có thể bỏ qua hoặc dùng `null`.',
    },
    'ScriptRequest': {'images': IMAGE_BINDINGS},
    'ScriptRevisionRequest': {
        'baseScriptId': 'ID kịch bản thành công mới nhất của cùng dự án. Có thể lấy từ `script.id` trong trạng thái dự án.',
        'instruction': 'Bắt buộc mô tả nội dung cần sửa. AI dựa vào mô tả để xác định các cảnh bị ảnh hưởng.',
        'scope': 'Có thể bỏ qua. Mặc định `all` cho phép AI đọc toàn bộ kịch bản và chọn các cảnh cần sửa.',
        'sceneId': 'Trường của luồng sửa từng cảnh cũ. Hãy nêu tên cảnh trong `instruction`.',
        'operation': 'Thao tác sửa có giá trị `edit`, được dùng mặc định.',
    },
    'VideoRequest': {
        'content': 'Văn bản nguồn hoặc mô tả video. Trường này vẫn bắt buộc khi dùng lại `scriptId`. '
                   'Dùng `@image_1`, `@image_2` để nhắc tới ảnh trong `images`.',
        'images': IMAGE_BINDINGS,
        'scriptId': 'Để dùng lại kịch bản, lấy `id` từ tác vụ kịch bản đã hoàn tất của cùng dự án. '
                    'Bỏ qua khi tạo kịch bản mới từ `content`.',
    },
}

PARAMETER_DESCRIPTIONS = {
    'project_id': 'Dùng `projects[].id` từ `GET /api/projects` hoặc ID đã gửi trong `projectId`.',
    'draft_id': 'Dùng `id` trả về từ `POST /api/style-drafts`.',
    'style_id': 'Dùng mã phong cách từ `GET /api/style-config`, hoặc `shared` cho thư viện nhân vật chung.',
    'image_id': 'Dùng `id` ảnh trong `messages[].images[]` của bản nháp phong cách.',
    'revision': 'Dùng số phiên bản trong `preview.revision` từ chi tiết bản nháp.',
    'origin': 'Chọn `upload` cho ảnh tải lên hoặc `ai` cho bộ kit do AI tạo.',
    'kit_id': 'Dùng `id` từ bước tải ảnh, tạo ảnh tham chiếu hoặc từ danh sách bộ kit hay phiên tạo kit.',
    'output_id': 'Dùng `outputs[].outputId` của bộ kit trong danh sách `GET /api/styles/{style_id}/kits?origin=ai`.',
    'relative': 'Phần đường dẫn sau `/files/` trong URL ảnh hoặc chuyển động của chi tiết bộ kit.',
    'config_id': 'Dùng UUID từ `configs[].id` trong `GET /api/provider-configs`.',
    'session_id': 'Dùng `id` trả về từ `POST /api/skill-improvements`.',
    'phase_id': 'ID đoạn trong thông tin phiên sửa cũ.',
    'video_id': 'Dùng `id` trả về từ `POST /api/videos`.',
    'script_id': 'Dùng `id` trả về từ `POST /api/scripts` hoặc `POST /api/script-revisions`.',
    'graphics_id': 'Dùng `id` trả về từ `POST /api/graphics`.',
    'snapshot_id': COMMON_FIELDS['snapshotId'],
    'asset_path': 'Phần đường dẫn sau `/assets/` trong URL tài nguyên do HTML của preview sử dụng.',
    'job_id': 'Dùng `id` trả về từ `POST /api/exports`.',
    'download': 'Dùng `true` để tải tệp hoặc `false` để phát trong trình duyệt.',
}

PATH_PARAMETER_DESCRIPTIONS = {
    '/api/styles/{style_id}/preview': {'style_id': 'Dùng `styles[].id` từ `GET /api/style-config`.'},
    '/api/style-drafts/{draft_id}/versions/{revision}/{filename}': {
        'filename': 'Tên ảnh mẫu từ `preview.imageUrl`, hiện dùng `preview_style.png`.',
    },
    '/api/graphics/{graphics_id}/previews/{filename}': {
        'filename': 'Phần cuối của URL ảnh trong `previews[].assets[].url`, gồm cả đuôi `.png`.',
    },
    '/api/previews/{snapshot_id}/{filename}': {
        'filename': 'Tên tệp từ `phases[].url` của preview, ví dụ `phase_1.html`.',
    },
    '/api/phase-edits/{session_id}': {'session_id': 'ID của phiên sửa từng đoạn đã lưu.'},
    '/api/phase-edits/{session_id}/phases/{phase_id}/messages': {'session_id': 'ID của phiên sửa từng đoạn đã lưu.'},
}


def install_request_docs(app):
    generate_openapi = app.openapi

    def openapi():
        if app.openapi_schema is not None:
            return app.openapi_schema

        schema = generate_openapi()
        models = schema['components']['schemas']
        request_models = BODY_EXAMPLES.keys() | {'ExportConfig', 'ImageBinding', 'ReferenceUpload'}
        for name in request_models & models.keys():
            descriptions = {**COMMON_FIELDS, **FIELD_DESCRIPTIONS.get(name, {})}
            for field, property_schema in models[name]['properties'].items():
                if field in descriptions:
                    property_schema['description'] = descriptions[field]

        for path, methods in schema['paths'].items():
            descriptions = {**PARAMETER_DESCRIPTIONS, **PATH_PARAMETER_DESCRIPTIONS.get(path, {})}
            for operation in methods.values():
                body = operation.get('requestBody', {}).get('content', {}).get('application/json')
                if body:
                    model_name = body.get('schema', {}).get('$ref', '').rsplit('/', 1)[-1]
                    if model_name in BODY_EXAMPLES:
                        body['examples'] = BODY_EXAMPLES[model_name]

                for parameter in operation.get('parameters', []):
                    name = parameter['name']
                    if name in descriptions:
                        parameter['description'] = descriptions[name]

        return schema

    app.openapi = openapi
