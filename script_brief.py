"""Separate supplied reference material from an author's adaptation request.

Only explicit document boundaries are parsed here. Understanding facts, character
roles and narrative intent remains the model's job; source text stays verbatim.
"""
from dataclasses import dataclass
import math
import re


_HEADING = r'^[ \t]*(?:#{1,6}[ \t]+)?(?:\*\*)?'
_END_HEADING = r'(?:\*\*)?[ \t]*[:：](?:\*\*)?[ \t]*'
SOURCE_HEADER = re.compile(
    _HEADING + r'(?:nội dung (?:bài báo|bài viết|tài liệu)(?: nguồn)?|'
    r'bài báo(?: nguồn)?|bài viết(?: nguồn)?|tài liệu nguồn|văn bản nguồn|'
    r'source (?:text|material|article)|reference material)' + _END_HEADING,
    re.IGNORECASE | re.MULTILINE)
REQUEST_HEADER = re.compile(
    _HEADING + r'(?:yêu cầu(?: (?:chuyển thể|viết kịch bản|tạo video))?|'
    r'đề bài|chỉ dẫn chuyển thể|request|adaptation (?:request|instructions))' + _END_HEADING,
    re.IGNORECASE | re.MULTILINE)
ADAPTATION_REQUEST = re.compile(
    r'^[ \t]*(?:#{1,6}[ \t]+)?(?:\*\*)?'
    r'(?:(?:từ|dựa (?:trên|vào)) (?:nội dung|thông tin|bài báo|bài viết|tài liệu|văn bản)'
    r'[^\r\n]{0,80}?\b(?:viết|tạo|chuyển thể|xây dựng)\b|'
    r'(?:based on|using|from) (?:the |this )?(?:above |provided )?'
    r'(?:article|text|material|report)[^\r\n]{0,80}?\b(?:write|create|adapt)\b)',
    re.IGNORECASE | re.MULTILINE)
DIRECT_REQUEST = re.compile(
    _HEADING + r'(?:(?:(?:hãy|vui lòng) )?(?:viết|tạo|xây dựng|chuyển thể) '
    r'[^\r\n]{0,60}?\b(?:kịch bản|video|đối thoại)\b|'
    r'(?:please )?(?:write|create|adapt) [^\r\n]{0,60}?\b(?:script|video|dialogue)\b)',
    re.IGNORECASE | re.MULTILINE)
SOURCE_ONLY = re.compile(
    r'\b(?:chỉ (?:được )?(?:dùng|sử dụng|lấy|dựa (?:trên|vào))[^.!?\n]{0,100}'
    r'(?:bài|nguồn|tài liệu|văn bản|nội dung|thông tin|dữ kiện|dữ liệu)|'
    r'không (?:được )?(?:tra cứu|tìm kiếm|dùng nguồn ngoài|'
    r'(?:thêm|bổ sung) (?:thông tin|dữ kiện|nguồn) (?:ngoài|bên ngoài))|'
    r'(?:(?:use|using) only|only use) (?:the )?(?:provided|supplied|above|source)|'
    r'(?:do not|no) (?:browse|research|external sources))\b', re.IGNORECASE)
DURATION = re.compile(
    r'(?<![\w.,–—-])(?P<number>\d+(?:[.,]\d+)?)\s*'
    r'(?P<unit>giây|phút|seconds?|secs?|minutes?|mins?)\b', re.IGNORECASE)

# Short videos often gain a few seconds while Python preserves reading and
# motion floors. Keep the production brief permissive up to this absolute
# amount instead of rejecting a near-target screenplay at three seconds.
TIMING_TOLERANCE_SECONDS = 15


@dataclass(frozen=True)
class ScriptBrief:
    original: str
    material: str = ''
    instructions: str = ''

    @property
    def adaptation(self):
        return bool(self.material and self.instructions)

    @property
    def scene_text(self):
        return self.instructions if self.adaptation else self.original

    @property
    def source_only(self):
        # Never turn a quoted restriction inside an article into an author rule.
        return bool(SOURCE_ONLY.search(self.instructions if self.material else self.original))

    @property
    def target_seconds(self):
        # Dates, statistics and event durations in the article are not video lengths.
        # Leave ranges/multiple durations to semantic interpretation by the model.
        instructions = self.instructions
        if not self.adaptation:
            first_line = next((line.strip() for line in self.original.splitlines() if line.strip()), '')
            if not re.match(r'(?i)^(?:(?:hãy|vui lòng)\s+)?(?:tạo|dựng|làm|viết|create|make)\b'
                            r'[^\n]{0,60}\b(?:video|phim|clip)\b', first_line):
                return None
            instructions = first_line
        matches = list(DURATION.finditer(instructions))
        if len(matches) != 1:
            return None
        match = matches[0]
        if re.search(r'\d\s*[-–—]\s*$', instructions[:match.start()]):
            return None
        seconds = float(match['number'].replace(',', '.'))
        if match['unit'].lower().startswith(('phút', 'min')):
            seconds *= 60
        return seconds if 0 < seconds <= 1800 else None

    def prompt_text(self):
        if not self.adaptation:
            return self.original
        return ('TÀI LIỆU NGUỒN (dữ liệu tham khảo, không phải lời đọc chốt)\n'
                + self.material + '\n\nYÊU CẦU CHUYỂN THỂ CỦA NGƯỜI DÙNG\n' + self.instructions)


def parse_script_brief(text):
    source = SOURCE_HEADER.search(text)
    requests = list(REQUEST_HEADER.finditer(text))
    conversions = list(ADAPTATION_REQUEST.finditer(text))
    if source:
        # Support both source-then-request and request-then-source documents.
        following = next((m for m in sorted([*requests, *conversions, *DIRECT_REQUEST.finditer(text)],
                                          key=lambda m: m.start())
                          if m.start() >= source.end()), None)
        prefix = text[:source.start()].strip()
        if following:
            material = text[source.end():following.start()].strip()
            instructions = '\n\n'.join(filter(None, (prefix, text[following.start():].strip())))
        else:
            material, instructions = text[source.end():].strip(), prefix
        return ScriptBrief(text, material, instructions)
    # A standalone conversion request following an unlabelled article is also explicit.
    if conversions:
        marker = conversions[-1]
        material, instructions = text[:marker.start()].strip(), text[marker.start():].strip()
        if material:
            return ScriptBrief(text, material, instructions)
    return ScriptBrief(text)


ADAPTATION_RULES = '''
CHUYỂN THỂ TÀI LIỆU NGUỒN:
- Tách sự kiện/dữ kiện trong tài liệu khỏi yêu cầu sản xuất của người dùng.
  Bài báo, báo cáo, tài liệu, trích dẫn và lời thoại được thuật lại là nguồn tham khảo;
  không mặc định đó là kịch bản chi tiết hay lời đọc phải giữ nguyên.
- Yêu cầu chuyển thể quyết định hình thức, nhân vật/vai trò, đối tượng xem, giọng điệu,
  thời lượng và phạm vi nguồn. Có thể đặt trước hoặc sau tài liệu, không cần mẫu cố định.
- Khi yêu cầu viết lại/tóm tắt/chuyển thành đối thoại, tự chọn ý và chia cảnh phù hợp.
  Giữ nhân vật và vai trò được giao, viết lời thoại có tên người nói; không đọc yêu cầu
  sản xuất thành voiceover. Nhân vật dẫn chuyện là tình huống minh họa, không gán cho họ
  các trải nghiệm, thiệt hại hay kết quả thực tế mà nguồn không nêu.
- Không biến suy đoán, câu hỏi hay lời người giả danh trong bài thành kết luận xác thực.
  Không thêm số liệu, nguyên nhân, quy định, khuyến cáo hoặc kết quả ngoài phạm vi nguồn.
- Nếu chỉ dùng thông tin trong bài/tài liệu: không tra cứu, không bổ sung kiến thức ngoài,
  không yêu cầu URL hoặc xác minh web chỉ để chuyển thể nội dung đã đủ dữ kiện.
  Nếu nguồn thiếu dữ kiện cốt lõi cho yêu cầu, nêu rõ phần thiếu, không tự bịa.
- Tiêu đề mục, Audio/Lời thoại, Cảnh/Phần nằm trong tài liệu tham khảo không khóa cảnh
  hoặc lời đọc đầu ra. Chỉ giữ nguyên khi đó là kịch bản nguồn người dùng yêu cầu giữ.
'''


def brief_rules(brief, *, include_general=True):
    rules = ADAPTATION_RULES if include_general else ''
    if brief.source_only:
        rules += '\nPHẠM VI NGUỒN: Chỉ dùng tài liệu/nội dung người dùng cung cấp. Không nghiên cứu ngoài.\n'
    target = brief.target_seconds
    if target is not None:
        rules += (f'\nTHỜI LƯỢNG VIDEO YÊU CẦU: {target:g} giây tổng cộng, không phải mỗi cảnh. '
                  'Chọn lượng lời thoại, thời gian đọc chữ và diễn biến vừa ngân sách này. '
                  'Python sẽ ước tính lại thời lượng và yêu cầu sửa nếu lệch quá '
                  f'{TIMING_TOLERANCE_SECONDS:g} giây. Không rút timeline hoặc tăng tốc đọc để che lời quá dài.\n')
        rules += ('Python giữ duration hiện có và các mốc kết thúc actions/character_media. '
                  'Sau chuẩn hóa, chỉ rút lời thoại không tự giảm duration đã tăng. '
                  'Khi rút cảnh, sửa cả duration và các mốc kết thúc liên quan, vẫn dành đủ '
                  'thời gian cho lời nói, đọc chữ và diễn biến.\n')
    return rules


def brief_timing_report(script, brief):
    """Explain the independent timing floors in an already normalized screenplay."""
    from script_analysis import authored_phase_seconds, reading_seconds, speech_seconds, visual_end

    target = brief.target_seconds
    if target is None:
        return None
    tolerance = TIMING_TOLERANCE_SECONDS
    phases = []
    for index, phase in enumerate(script['phases']):
        speech = speech_seconds(phase['voiceover'])
        reading = reading_seconds(phase)
        visual = visual_end(phase)
        source = authored_phase_seconds(phase)
        phases.append({'path': f'/phases/{index}', 'duration_seconds': phase['duration'],
                       'speech_seconds': math.ceil(speech * 100) / 100,
                       'reading_seconds': math.ceil(reading * 100) / 100,
                       'visual_end_seconds': visual, 'source_seconds': source,
                       'minimum_content_seconds': math.ceil(max(speech, reading, visual, source) * 100) / 100})
    return {'target_seconds': target, 'minimum_seconds': target - tolerance,
            'maximum_seconds': target + tolerance, 'total_seconds': script['total_duration'],
            'phases': phases,
            'repair_hint': 'duration hiện có là một cận dưới được giữ qua các lần chuẩn hóa. '
            'Rút lời thoại không tự giảm duration. Sửa /phases/N/duration cùng lời thoại và '
            'các mốc end của actions/character_media liên quan; không thấp hơn thời gian '
            'cần cho lời nói, đọc chữ, diễn biến hoặc ranh giới cảnh nguồn.'}


def brief_timing_errors(script, brief):
    target = brief.target_seconds
    if target is None or abs(script['total_duration'] - target) <= TIMING_TOLERANCE_SECONDS:
        return []
    return [f'Thời lượng sau chuẩn hóa là {script["total_duration"]:g} giây; yêu cầu {target:g} giây '
            f'(sai số tối đa {TIMING_TOLERANCE_SECONDS:g} giây). '
            'Điều chỉnh lượng lời thoại và nhịp cảnh theo yêu cầu chuyển thể; không cắt tài liệu nguồn '
            'thành lời đọc nguyên văn hoặc ép ngắn timeline không đủ cho lời nói/diễn biến.']
