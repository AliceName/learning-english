# Dữ liệu khóa học TKKH

`tkkh.json` chứa nội dung đã chuẩn hóa từ thư mục TKKH do người dùng cung cấp, theo các DTO quản trị hiện có. Import tạo **4 khóa nháp**, không xuất bản, không thay đổi schema và không cập nhật các khóa đã có ngoài lượt import này.

| Khóa | Trình độ | Số bài | Câu hỏi có đáp án |
| --- | --- | ---: | ---: |
| Around You | A1 | 10 | 33 |
| English Foundation | A2 | 9 | 31 |
| Advice for Exams | B1 | 1 | 10 |
| Jobs and Dreams | C1 | 9 | 55 |
| Tổng | | 29 | 129 |

Vocabulary được lưu trong `reading.vocabulary`: 10 mục A1, 15 mục A2 và 29 mục C1. Các câu mẫu Speaking dùng bộ chuyển IPA sẵn có của API. Tài liệu B1 Grammar trống nên không tạo bài rỗng. Hai ảnh bài đọc A1 đã được chuyển thành văn bản để sử dụng với định dạng Reading hiện tại.

## Nhập dữ liệu

Cần Python 3.9 trở lên, API local đang chạy, database hiện có và tài khoản admin đã được cấu hình bằng `Initialize-Admin.ps1`. Script dùng thư viện chuẩn Python; không cần cài thêm package. Đăng nhập bằng thông tin admin đã lưu trong .NET User Secrets, không ghi mật khẩu/token vào file kết quả.

Từ thư mục gốc repository, kiểm tra gói dữ liệu và SHA-256 của 6 file MP3 trước:

```powershell
python -X utf8 backend/scripts/import_course_data.py --source-root 'C:\Users\NGA\OneDrive\Máy tính\DACN\TKKH'
```

Khi Cloudinary đã cấu hình, thêm `--apply` để upload audio và nhập dữ liệu:

```powershell
python -X utf8 backend/scripts/import_course_data.py --source-root 'C:\Users\NGA\OneDrive\Máy tính\DACN\TKKH' --apply
```

Nếu chưa có Cloudinary, dùng `--apply --defer-audio`: nội dung vẫn được nhập nhưng các bài nghe chưa có audio đều tắt kích hoạt. Sau khi chạy `backend/scripts/Set-CloudinarySecrets.ps1` và khởi động lại API, chạy lại lệnh với `--apply` và **bỏ `--defer-audio`** để gắn audio vào đúng các bài đã tạo. Hai bài C1 vẫn tắt vì còn thiếu transcript.

Checkpoint nằm trong `reports/course-import/`, gắn với package và địa chỉ API. Giữ file này để tiếp tục lượt nhập mà không tạo trùng. Không chỉnh manifest giữa một lượt nhập. Nếu khóa hoặc bài đã được chỉnh sửa/xuất bản sau khi nhập, script dừng để tránh ghi đè. Các thao tác API lưu theo từng bước; nếu có lỗi, chạy lại cùng lệnh để tiếp tục từ checkpoint. Không chạy nhiều lượt import đồng thời. Import không nằm trong một transaction chung cho cả 4 khóa.

## Nội dung cần rà soát

- Chưa có ảnh bìa trong nguồn; tất cả các khóa được giữ nháp.
- C1 Listening thiếu transcript ở cả hai bài. Bài Campus Safety chỉ nhập 4 câu có đáp án rõ; 6 câu số 11, 12, 15, 17, 19, 20 nằm trong `pendingQuestions` của manifest vì nguồn chỉ ghi “Correct”. Không suy đoán đáp án cho các câu này.
- Registration Form có trường “Material of stolen purse” nhưng đáp án nguồn là “Silver-Colored”; cần rà soát nội dung gốc. Ba câu có đáp án số/chữ tương đương được đổi sang trắc nghiệm do bộ chấm Listening hiện chỉ nhận một đáp án điền từ chính xác.
- A1 Jobs at University of Hoburn: đề tuyển huấn luyện viên bóng đá nhưng bài mẫu hỏi việc ở sports café; bài này tắt kích hoạt để chỉnh lại. Bài mẫu email pen pal dài hơn yêu cầu 50–70 từ; giữ giới hạn theo đề, giữ bài mẫu gốc.
- C1 Reading chưa có bảng đáp án. Đáp án trong gói được biên soạn từ đoạn đọc và cần giáo viên kiểm tra, nhất là câu về thí nghiệm chuột trong Memory and Age. A1 Grammar và các câu True/False/Reading chưa có bảng đáp án riêng cũng được đối chiếu từ lý thuyết, transcript hoặc ảnh vé tàu.
- Rubric Writing được bổ sung 4 tiêu chí với trọng số bằng nhau. Khi nguồn không quy định số từ, dùng 30–120 từ cho A1/A2 và 250–500 từ cho C1; cần kiểm tra trước khi xuất bản.
- Chỉnh các lỗi định dạng nhỏ: thêm ô trống bị thiếu trong câu “ambulance driver”, diễn đạt a/an theo âm đầu, đổi “In the beach” thành “On the beach”, bỏ dấu `-` biểu thị zero article trong câu mẫu A2. Không thêm kỹ năng mới hoặc bảng/cột database.

Chi tiết nguồn và các ghi chú nằm trong `sourceFiles`, `reviewNotes`, `skippedSources`, `notes` và `pendingQuestions` của manifest. Các trường này chỉ phục vụ quá trình nhập/rà soát, không được gửi vào request tạo bài học.

## Thư viện ngữ pháp LEWA (`grammar-library-*.json`)

Bốn tệp `grammar-library-a.json` … `grammar-library-d.json` chứa 24 điểm ngữ pháp A1–B2 (6 điểm mỗi cấp, 10 câu mỗi điểm). Lời giải thích, lỗi hay gặp và câu hỏi do nhóm LEWA tự biên soạn; danh sách điểm chọn theo các mục ngữ pháp phổ biến của từng cấp CEFR, không sao chép từ nguồn khác. `tags` là mã lỗi ERRANT (`VERB:SVA`, `ARTICLE`, `PREP`…), được ghi vào `tag` của từng câu để trang Writing gợi ý đúng điểm ngữ pháp. Ở dạng `error_correction`, các lựa chọn là các phần của câu, đáp án là phần chứa lỗi và `correction` là phần đã sửa.

Nhập trên máy mới (API đang chạy ở `localhost:5000`, đã khởi tạo admin bằng User Secrets):

```powershell
python backend/scripts/import_grammar_library.py
python backend/scripts/import_grammar_library.py --apply
```

Lệnh đầu chỉ kiểm tra tệp. `--apply` tạo khóa hệ thống “Thư viện ngữ pháp LEWA”, tải ảnh bìa, thêm 24 bài và xuất bản. Chạy lại an toàn: tiếp tục lượt dở dang, hoặc báo đã nhập. Sau khi sửa nội dung trong các tệp JSON, chạy `--apply --update` để ghi đè các bài của khóa đã xuất bản (chỉ khi tên bài không đổi). Trang học viên: `/grammar`; mức thành thạo tính từ kết quả bài ngữ pháp sẵn có (`GET api/v1/grammar-library`), không thêm bảng mới.

## Bộ từ vựng theo trình độ (CEFR-J)

Nguồn từ: CEFR-J Wordlist v1.5 (Yukio Tono, Tokyo University of Foreign Studies), tệp `cefrj-vocabulary-profile-1.5.csv` trong <https://github.com/openlanguageprofiles/olp-en-cefrj>. Dùng miễn phí khi ghi nguồn; trang cefr-j.org đề nghị liên hệ nhóm CEFR-J (tonolab.tufs at gmail.com) để xin phép, nên nhóm cần làm việc này trước khi công bố rộng. Tệp CSV không nằm trong repo: tải về `data/cefr-j/` (thư mục không commit) bằng lệnh bên dưới.

Nghĩa tiếng Việt do Gemini dịch (chỉ gửi danh sách từ + từ loại, không có dữ liệu người học), lưu ở `backend/course-data/cefr-j-meanings-vi.json` (có trong repo) để mọi máy nhập ra cùng một nội dung và để rà soát, sửa tay khi cần. Mô tả mỗi bộ thẻ ghi rõ nguồn và việc nghĩa do AI dịch.

Máy mới trong team chỉ cần tải CSV rồi nhập; không cần dịch lại:

```powershell
New-Item -ItemType Directory -Force data/cefr-j
Invoke-WebRequest https://raw.githubusercontent.com/openlanguageprofiles/olp-en-cefrj/master/cefrj-vocabulary-profile-1.5.csv -OutFile data/cefr-j/cefrj-vocabulary-profile-1.5.csv
python backend/scripts/import_cefr_decks.py apply
python backend/scripts/import_cefr_decks.py apply --apply
```

Chỉ chạy `python backend/scripts/import_cefr_decks.py translate` khi cần dịch các từ còn thiếu nghĩa (ví dụ khi đổi phiên bản wordlist): lệnh này giữ nguyên nghĩa đã có. `translate` dùng khóa Gemini trong User Secrets (`CourseGenerationAi:ApiKey`) và chạy tiếp được nếu bị ngắt. `apply` chỉ in kế hoạch; `--apply` tạo các bộ thẻ thuộc tài khoản admin (tối đa 500 thẻ mỗi bộ, tên dạng “Từ vựng A1 · CEFR-J · phần 1/3”), được chia sẻ chỉ-đọc cho mọi học viên ở mục “Bộ từ theo trình độ” của trang Flashcards. Học viên bấm “Tạo bản sao để ôn” để có lịch ôn riêng. Chạy lại an toàn: bộ đã có thì chỉ thêm thẻ còn thiếu.

## Giọng đọc Chép chính tả (Kokoro-82M → kho media)

Câu chép chính tả lấy từ `backend/speaking-ai/cefr-practice/courses.json` (CEFR-SP). Giọng đọc được tạo sẵn một lần bằng mô hình mở Kokoro-82M (Apache-2.0, qua `kokoro-onnx`, MIT), rồi tải lên kho media (Cloudinary khi bật). Server khi deploy **không** cần Kokoro.

1. Áp dụng `backend/database/007_add_dictation.sql` và khởi động API.
2. Chỉ máy tạo audio mới cần cài Kokoro, trong một môi trường Python riêng có `kokoro-onnx==0.6.1`. Tải `kokoro-v1.0.onnx` và `voices-v1.0.bin` từ <https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0> vào `%LOCALAPPDATA%\lewa-tts\models`. Máy cần có `ffmpeg` trên PATH.
3. Tạo mp3 vào `data/dictation-audio/` (ngoài git; chạy lại sẽ tiếp tục):
   `<python có kokoro> backend/scripts/import_dictation_audio.py generate`
4. Tải lên và gắn vào câu cho **từng môi trường** (chạy thử trước, thêm `--apply` để ghi):
   `python backend/scripts/import_dictation_audio.py upload --apply`
   Với môi trường deploy: `--base-url https://<api>`, kèm biến môi trường `LEWA_ADMIN_EMAIL` / `LEWA_ADMIN_PASSWORD`.

Giọng `us` = `af_heart`, `gb` = `bf_emma`. Câu chưa có audio thì trình duyệt tự đọc bằng `speechSynthesis`.

## Gõ câu theo ngữ pháp (`sentence-builder/`)

- `plan.json`: 24 điểm ngữ pháp của thư viện được chia thành 75 bài nhỏ, có bài ôn tập. Mỗi bài có tiêu đề, tóm tắt hiển thị cho học viên, và trọng tâm dùng để viết prompt.
- `<point>/<lesson>.json`: câu của từng bài, gồm câu tiếng Anh, nghĩa, đáp án chấp nhận, từ loại, cụm và vai trò, từ khóa, ghi chú. Nội dung do ChatGPT viết theo prompt, script kiểm tra, sau đó **người duyệt** bằng lệnh `approve`.
- **Chỉ bài `approved` hiện cho học viên.** Riêng môi trường Development hiện cả bản nháp; cấu hình qua `SentenceBuilder:IncludeDrafts`.

Quy trình cho một bài:

1. `python backend/scripts/sentence_builder.py prompt b1-present-perfect for-since --copy`: in prompt vào `data/sentence-builder-prompts/` và chép vào clipboard.
2. Dán prompt vào ChatGPT, lưu câu trả lời thành tệp, ví dụ `data/replies/for-since.txt`.
3. `python backend/scripts/sentence_builder.py add data/replies/for-since.txt`: kiểm tra rồi lưu thành bản nháp. Script báo lỗi theo từng câu, ví dụ cụm không nằm trong câu, sai từ loại, hoặc nghĩa tiếng Việt thiếu dấu.
4. Đọc lại từng câu. Khi đã đạt: `python backend/scripts/sentence_builder.py approve b1-present-perfect for-since --by "<tên người duyệt>"`.
5. Tạo audio cho từ, cụm và câu mới bằng chính quy trình giọng đọc Chép chính tả (`import_dictation_audio.py generate`, rồi `upload --apply`).

Lệnh `status` liệt kê bài nào còn thiếu, bài nào là nháp, bài nào đã duyệt. Tiến độ học viên lưu chung bảng `DictationAttempts`. Hoàn thành một bài ở độ khó Nâng cao thì ghi thêm một `ExerciseResult` vào bài tương ứng của Thư viện ngữ pháp, để tính mức thành thạo.
