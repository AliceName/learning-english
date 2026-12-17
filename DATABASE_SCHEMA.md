# DATABASE_SCHEMA.md — English Learning System

> **Nguồn cho Code First:** `ThietKeHeThong(2).doc`, mục **THIẾT KẾ CƠ SỞ DỮ LIỆU**, trang 14–27, cùng các thay đổi được người dùng phê duyệt ghi trong file này.
>
> **BẮT BUỘC:** Đọc cùng `DATABASE_RULES.md`. Không tự thêm/xóa/đổi tên bảng hoặc cột. Khi tài liệu không nói rõ, báo `CHƯA XÁC ĐỊNH` và hỏi người dùng trước khi quyết định.

## 1. Danh sách bảng được phép (19 bảng)

`Users`, `Courses`, `UserCourses`, `Lessons`, `SpeakingAttempts`, `WritingSubmissions`, `ExerciseResults`, `ErrorLogs`, `FlashcardDecks`, `Flashcards`, `Bookmarks`, `LearningProgress`, `UploadedDocuments`.

Phản xạ dịch bổ sung `TranslationPrompts`, `TranslationAcceptedAnswers` và `UserTranslationPromptExposures` theo yêu cầu triển khai kế hoạch ngày 10/11/2026.

Chuỗi ngày học bổ sung `UserLearningDays` theo phê duyệt ngày 17/11/2026.

Chép chính tả bổ sung `DictationAttempts` và `DictationAudio` theo phê duyệt ngày 01/12/2026.

**Cấm tự tạo thêm bảng**, kể cả `Roles`, `Permissions`, `Questions`, `Answers`, `Notifications`, `RefreshTokens`, `AuditLogs`, `Categories` hoặc bảng AI phụ trợ, nếu chưa được duyệt. Không suy luận từ chức năng, giao diện hay API rằng phải có bảng mới.

## 2. Từ điển dữ liệu chính thức

Ký hiệu: `PK` khóa chính; `FK` khóa ngoại; `NN` NOT NULL; `NULL` cho phép NULL; `UQ` UNIQUE. Các trường `INT IDENTITY(1,1)` là khóa chính tự tăng. `DATETIME2` dùng mặc định `SYSDATETIME()` **chỉ khi ghi rõ**. Dùng `NVARCHAR` để hỗ trợ Unicode SQL Server.

### 2.1. Users (trang 15–16)

Ngày 17/12/2026, người dùng duyệt cả hai đợt ở mục 4 của kế hoạch đăng nhập Google, tạo migration và áp dụng trên SQL Server phát triển sau kiểm thử. Script `008_google_subject.sql` thêm GoogleSubject và chỉ mục duy nhất `UX_Users_GoogleSubject` với điều kiện `GoogleSubject IS NOT NULL`. Script `009_google_password.sql` cho phép PasswordHash nhận NULL và thêm `CK_Users_LoginMethod` yêu cầu ít nhất một trong hai giá trị có nội dung. Không thêm mặc định, không tự ghép theo email. Giữ nguyên PK, FK, email duy nhất, dữ liệu tài khoản cũ và mọi cột khác.

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| UserId | INT | PK, IDENTITY(1,1), NN |
| Email | NVARCHAR(255) | NN, UQ |
| PasswordHash | NVARCHAR(255) | NULL từ đợt 2, CHECK phương thức đăng nhập |
| GoogleSubject | NVARCHAR(255) | NULL, COLLATE Latin1_General_100_BIN2, UNIQUE khi khác NULL |
| FullName | NVARCHAR(150) | NN |
| Role | NVARCHAR(20) | NN, DEFAULT 'user', CHECK admin/user (phân biệt hoa thường) |
| AvatarUrl | NVARCHAR(500) | NULL |
| TargetLevel | NVARCHAR(10) | NULL, CHECK A1/A2/B1/B2/C1/C2 |
| PhoneNumber | NVARCHAR(25) | NULL |
| DateOfBirth | DATE | NULL |
| Address | NVARCHAR(500) | NULL |
| LearningPurpose | NVARCHAR(20) | NULL |
| PreferredSkill | NVARCHAR(20) | NULL |
| DailyGoalMinutes | INT | NULL |
| AuthVersion | INT | NN, DEFAULT 0 |
| CurrentStreak | INT | NN, DEFAULT 0 |
| LongestStreak | INT | NN, DEFAULT 0 |
| LastStudyDate | DATE | NULL |
| IsActive | BIT | NN, DEFAULT 1 |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |
| UpdatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

**Thay đổi được duyệt ngày 2026-10-21:** người dùng yêu cầu thêm role `admin`/`user` và tạo một admin mặc định. Migration `002_add_user_role.sql` thêm `Users.Role`, default `user` cho tài khoản hiện có và tài khoản mới; CHECK chỉ chấp nhận hai role chữ thường. PK/FK/UQ và các cột khác giữ nguyên. Admin được tạo bằng lệnh bootstrap riêng, mật khẩu băm PBKDF2; không lưu mật khẩu trong SQL hoặc repository.

**Thay đổi được duyệt ngày 2026-11-10:** người dùng yêu cầu triển khai đề xuất hoàn thiện hồ sơ, thông tin cá nhân, mục tiêu học, avatar và bảo mật; hoãn thống kê đến khi Writing/Listening hoàn thành. Migration `004_profile_details_and_security.sql` chỉ thêm bảy cột trên vào `Users`, không thêm bảng/quan hệ/index hay dữ liệu mẫu. Sáu trường thông tin/mục tiêu không bắt buộc, mặc định NULL. `AuthVersion` mặc định 0, dùng thu hồi JWT cũ khi đổi mật khẩu/đăng xuất các phiên khác, không trả ra API. Ứng dụng kiểm tra điện thoại 8–15 chữ số (có thể có dấu +), ngày sinh từ 1900 đến hôm nay; mục đích communication/work/study/exam; kỹ năng speaking/listening/writing/reading/grammar; mục tiêu 5–180 phút/ngày. Các PK/FK/UQ/CHECK hiện tại giữ nguyên. Migration được áp dụng riêng, không chạy khi API khởi động.

| Đối tượng | Hiện trạng | Thay đổi | Nguồn phê duyệt |
|---|---|---|---|
| Users.PhoneNumber / DateOfBirth / Address | Chưa có | Thêm NVARCHAR(25) / DATE / NVARCHAR(500), NULL | Yêu cầu thông tin cá nhân và chấp thuận triển khai hồ sơ ngày 2026-11-10 |
| Users.LearningPurpose / PreferredSkill / DailyGoalMinutes | Chưa có | Thêm NVARCHAR(20) / NVARCHAR(20) / INT, NULL | Chấp thuận đề xuất mục tiêu học ngày 2026-11-10 |
| Users.AuthVersion | Chưa có | Thêm INT NOT NULL DEFAULT 0, concurrency token EF | Chấp thuận đề xuất đổi mật khẩu/đăng xuất phiên khác ngày 2026-11-10 |

### 2.2. Courses (trang 16)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| CourseId | INT | PK, IDENTITY(1,1), NN |
| Title | NVARCHAR(255) | NN |
| Description | NVARCHAR(MAX) | NULL |
| SourceType | NVARCHAR(20) | NN, DEFAULT 'system', CHECK system/user_upload |
| CoverImageUrl | NVARCHAR(500) | NULL |
| CreatedBy | INT | NULL, FK → Users.UserId |
| IsPublished | BIT | NN, DEFAULT 1 |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |
| UpdatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

### 2.3. UserCourses (trang 17)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| UserCourseId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId |
| CourseId | INT | NN, FK → Courses.CourseId |
| EnrolledAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |
| Status | NVARCHAR(20) | NN, DEFAULT 'in_progress', CHECK in_progress/completed/abandoned |
| ProgressPercent | DECIMAL(5,2) | NN, DEFAULT 0, CHECK 0–100 |

**UQ(UserId, CourseId).**

### 2.4. Lessons (trang 17–18)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| LessonId | INT | PK, IDENTITY(1,1), NN |
| CourseId | INT | NN, FK → Courses.CourseId, ON DELETE CASCADE |
| Title | NVARCHAR(255) | NN |
| SkillType | NVARCHAR(20) | NN, CHECK speaking/writing/listening/reading/grammar |
| Content | NVARCHAR(MAX) | NULL |
| AudioUrl | NVARCHAR(500) | NULL |
| OrderIndex | INT | NN, DEFAULT 0 |
| DifficultyLevel | NVARCHAR(10) | NULL, CHECK A1/A2/B1/B2/C1/C2 |
| EstimatedMinutes | INT | NULL |
| IsActive | BIT | NN, DEFAULT 1 |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

**Thay đổi theo yêu cầu ngày 2026-10-22:** bổ sung loại bài học `grammar`. Script `003_add_grammar_lesson_type.sql` mở rộng riêng `CK_Lessons_SkillType`; giữ nguyên cột, kiểu dữ liệu, PK/FK, default và dữ liệu hiện có. Nội dung Grammar lưu JSON trong `Lessons.Content`. Không mở rộng `ErrorLogs.SkillType` trong phạm vi biên soạn bài học này. Script được áp dụng riêng, không chạy khi API khởi động.

### 2.5. SpeakingAttempts (trang 19)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| AttemptId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId |
| LessonId | INT | NN, FK → Lessons.LessonId |
| AudioUrl | NVARCHAR(500) | NN |
| OverallScore | DECIMAL(5,2) | NULL, CHECK 0–100 |
| PhonemeScores | NVARCHAR(MAX) | NULL; lưu chuỗi JSON |
| Feedback | NVARCHAR(MAX) | NULL |
| DurationSeconds | INT | NULL |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

### 2.6. WritingSubmissions (trang 20)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| SubmissionId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId |
| LessonId | INT | NULL, FK → Lessons.LessonId |
| Topic | NVARCHAR(500) | NULL |
| OriginalText | NVARCHAR(MAX) | NN |
| CorrectedText | NVARCHAR(MAX) | NULL |
| CefrLevel | NVARCHAR(10) | NULL, CHECK A1/A2/B1/B2/C1/C2 |
| ErrorsJson | NVARCHAR(MAX) | NULL; lưu chuỗi JSON |
| Feedback | NVARCHAR(MAX) | NULL |
| Score | DECIMAL(5,2) | NULL; tài liệu không quy định CHECK |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |
| UpdatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

### 2.7. ExerciseResults (trang 21)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| ResultId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId |
| LessonId | INT | NN, FK → Lessons.LessonId |
| Score | DECIMAL(5,2) | NN, CHECK 0–100 |
| TotalQuestions | INT | NN |
| CorrectAnswers | INT | NN |
| WrongAnswersJson | NVARCHAR(MAX) | NULL; lưu chuỗi JSON |
| TimeSpentSeconds | INT | NULL |
| SubmittedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

### 2.8. ErrorLogs (trang 21–22)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| ErrorLogId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId |
| SkillType | NVARCHAR(20) | NN, CHECK speaking/writing/listening/reading |
| LessonId | INT | NULL, FK → Lessons.LessonId |
| QuestionRef | NVARCHAR(255) | NULL |
| UserAnswer | NVARCHAR(MAX) | NULL |
| CorrectAnswer | NVARCHAR(MAX) | NULL |
| Explanation | NVARCHAR(MAX) | NULL |
| Status | NVARCHAR(20) | NN, DEFAULT 'unresolved', CHECK unresolved/resolved |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |
| ResolvedAt | DATETIME2 | NULL |

### 2.9. FlashcardDecks (trang 22–23)

Mở rộng được người dùng phê duyệt ngày 14/11/2026: `CourseId INT NULL`, FK → `Courses.CourseId`, `ON DELETE NO ACTION`. Script `backend/database/005_link_flashcard_decks_to_courses.sql` được áp dụng riêng trước khi chạy phiên bản API này; không chạy tự động khi khởi động. `NULL` giữ hành vi bộ thẻ độc lập hiện có. Không thêm index hoặc cascade delete.

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| DeckId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId |
| CourseId | INT | NULL, FK → Courses.CourseId, ON DELETE NO ACTION; mở rộng được duyệt 14/11/2026 |
| Title | NVARCHAR(255) | NN |
| Description | NVARCHAR(500) | NULL |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |
| UpdatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

### 2.10. Flashcards (trang 23–24)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| CardId | INT | PK, IDENTITY(1,1), NN |
| DeckId | INT | NN, FK → FlashcardDecks.DeckId, ON DELETE CASCADE |
| FrontText | NVARCHAR(500) | NN |
| BackText | NVARCHAR(1000) | NN |
| ExampleSentence | NVARCHAR(1000) | NULL |
| AudioUrl | NVARCHAR(500) | NULL |
| ImageUrl | NVARCHAR(500) | NULL |
| EaseFactor | DECIMAL(4,2) | NN, DEFAULT 2.50 |
| IntervalDays | INT | NN, DEFAULT 0 |
| Repetition | INT | NN, DEFAULT 0 |
| NextReviewAt | DATETIME2 | NULL |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |
| UpdatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

### 2.11. Bookmarks (trang 24–25)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| BookmarkId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId |
| TargetType | NVARCHAR(30) | NN, CHECK lesson/writing/flashcard/course/vocabulary |
| TargetId | INT | NN; **không có FK cố định** do polymorphic |
| Note | NVARCHAR(500) | NULL |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

**UQ(UserId, TargetType, TargetId).** Không tự tạo các bảng riêng cho từng loại bookmark.

### 2.12. LearningProgress (trang 25–26)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| ProgressId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId |
| CourseId | INT | NN, FK → Courses.CourseId |
| LastLessonId | INT | NULL, FK → Lessons.LessonId |
| LastPosition | NVARCHAR(100) | NULL |
| UpdatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |

**UQ(UserId, CourseId).**

### 2.13. UploadedDocuments (trang 26–27)

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| DocumentId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId |
| OriginalFileName | NVARCHAR(255) | NN |
| FileUrl | NVARCHAR(500) | NN |
| FileType | NVARCHAR(20) | NN, CHECK pdf/png/jpg/jpeg/docx |
| ExtractedText | NVARCHAR(MAX) | NULL |
| Summary | NVARCHAR(MAX) | NULL |
| GeneratedCourseId | INT | NULL, FK → Courses.CourseId |
| Status | NVARCHAR(20) | NN, DEFAULT 'processing', CHECK processing/completed/failed |
| CreatedAt | DATETIME2 | NN, DEFAULT SYSDATETIME() |
| ProcessedAt | DATETIME2 | NULL |

### 2.14. TranslationPrompts

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| PromptId | INT | PK, IDENTITY(1,1), NN |
| RotationKey | UNIQUEIDENTIFIER | NN, dùng chung giữa các bản của một đề |
| VietnameseText | NVARCHAR(500) | NN |
| CefrLevel | NVARCHAR(10) | NN, CHECK A1/A2/B1 |
| Topic | NVARCHAR(80) | NN |
| MeaningNotesJson | NVARCHAR(MAX) | NN, danh sách ý cần giữ khi dịch |
| NormalizedVietnameseHash | BINARY(32) | NN |
| Availability | NVARCHAR(16) | NN, CHECK active/retired/blocked |

`UX_TranslationPrompts_ActiveHash` và `UX_TranslationPrompts_ActiveRotation` là unique index có lọc `Availability = 'active'` trên `NormalizedVietnameseHash` và `RotationKey`. `active` được phát và chấm. `retired` chỉ chấm lượt đã cấp. `blocked` dừng cả hai.

### 2.15. TranslationAcceptedAnswers

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| AnswerId | INT | PK, IDENTITY(1,1), NN |
| PromptId | INT | NN, FK → TranslationPrompts.PromptId |
| EnglishText | NVARCHAR(500) | NN |
| NormalizedEnglishHash | BINARY(32) | NN |
| Source | NVARCHAR(16) | NN, CHECK original/student |
| ReviewStatus | NVARCHAR(16) | NN, CHECK pending/approved/rejected |

`UX_TranslationAcceptedAnswers_PromptHash` bảo đảm duy nhất trên `(PromptId, NormalizedEnglishHash)`. `UX_TranslationAcceptedAnswers_Original` bảo đảm tối đa một câu gốc trên `PromptId` với `Source = 'original'`. Lệnh phát hành lưu đề và câu gốc đã duyệt cùng giao dịch. Kho đáp án dùng chung lưu câu tiếng Anh, tách khỏi tài khoản người nộp.

### 2.16. UserTranslationPromptExposures

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| UserId | INT | PK ghép, NN, FK → Users.UserId |
| RotationKey | UNIQUEIDENTIFIER | PK ghép, NN |
| LastShownAtUtc | DATETIME2 | NN, ứng dụng ghi thời điểm UTC |

`RotationKey` là mã chung của các bản đề. Một dòng lưu lần phát gần nhất của cặp tài khoản và mã đề. Các FK ở mục 2.14–2.16 dùng `NO ACTION`. Áp dụng [script 004](backend/database/004_add_translation_practice.sql) tường minh sau các script hiện có.

### 2.17. UserLearningDays

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| UserId | INT | PK ghép, NN, FK → Users.UserId, ON DELETE NO ACTION |
| StudyDate | DATE | PK ghép, NN, tính theo giờ Việt Nam |
| Kind | INT | PK ghép, NN, CHECK từ 1 đến 8 |

Mỗi loại hoạt động được ghi một lần trên mỗi tài khoản và ngày. Giá trị `Kind` lần lượt là Nghe, Nói, Đọc, Viết, Ngữ pháp, Flashcards, Phiên dịch và Từ vựng. Áp dụng [script 006](backend/database/006_add_learning_activity.sql) tường minh. Script không nhập lại dữ liệu học cũ. API tính streak từ các ngày được ghi nhận trong bảng này.

### 2.18. DictationAttempts

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| AttemptId | INT | PK, IDENTITY(1,1), NN |
| UserId | INT | NN, FK → Users.UserId, ON DELETE NO ACTION |
| CefrLevel | NVARCHAR(10) | NN, CHECK A1/A2/B1/B2/C1 |
| SentenceHash | BINARY(32) | NN, SHA-256 của câu hiển thị |
| CorrectWords | INT | NN, CHECK 0 ≤ CorrectWords ≤ TotalWords |
| TotalWords | INT | NN, CHECK từ 1 đến 100 |
| SubmittedAtUtc | DATETIME2 | NN, ứng dụng ghi thời điểm UTC |

Mỗi dòng là một câu chép chính tả đã bấm Kiểm tra. Câu nằm trong kho CEFR-SP (file, không phải bảng), nên được nhận diện bằng hash nội dung; API kiểm tra hash có trong kho và lấy cấp độ từ kho, không tin cấp do trình duyệt gửi. Áp dụng [script 007](backend/database/007_add_dictation.sql) tường minh.

### 2.19. DictationAudio

| Cột | SQL Server type | Ràng buộc |
|---|---|---|
| SentenceHash | BINARY(32) | PK ghép, NN |
| Voice | NVARCHAR(10) | PK ghép, NN, CHECK us/gb |
| AudioUrl | NVARCHAR(500) | NN, đường dẫn `/api/media/…` trong kho media |
| CreatedAtUtc | DATETIME2 | NN, ứng dụng ghi thời điểm UTC |

Giọng đọc tạo sẵn cho từng câu (Kokoro-82M, chạy offline trên máy quản trị) và tải lên kho media qua `admin/uploads`. Mỗi môi trường (dev, deploy) có kho media riêng nên ghi bảng này riêng bằng `backend/scripts/import_dictation_audio.py`. Câu chưa có audio thì trình duyệt tự đọc bằng `speechSynthesis`. Hai bảng 2.18–2.19 được người dùng duyệt ngày 01/12/2026 và áp dụng cùng [script 007](backend/database/007_add_dictation.sql).

## 3. Các ràng buộc Code First không được vi phạm

1. **Giữ nguyên tên bảng số nhiều và tên PK theo tài liệu**, ví dụ `Users.UserId`, `Courses.CourseId`. Không tự đổi thành `User.Id` hoặc `Course.Id` theo quy ước chung.
2. Dùng Entity Framework Core 9 cho SQL Server theo lựa chọn backend ASP.NET Core của dự án; `NVARCHAR(MAX)` và `DATETIME2` giữ nguyên kiểu dữ liệu theo tài liệu. Baseline CSDL được lưu trong `backend/database/001_initial_schema.sql`.
3. Chỉ tạo `CHECK`, `UNIQUE`, `DEFAULT`, `FOREIGN KEY`, `CASCADE` đã được tài liệu xác định. Không tự thêm `ON DELETE CASCADE` cho FK khác.
4. `CreatedAt` và `UpdatedAt` chỉ có ở những bảng đã liệt kê. Không tự thêm `DeletedAt`, `RowVersion`, `Level`, `Slug`, `TotalLessons`, `IsDeleted` hay trường nào khác. `Users.Role` là ngoại lệ đã được duyệt tại mục 2.1.
5. Không tự thêm `Questions`, `Options`, `AnswerKeys` để hỗ trợ bài nghe/đọc. Nếu cần cấu trúc câu hỏi chưa được tài liệu mô tả, **dừng và xin duyệt**.
6. Chỉ dùng `Users.Role` với hai giá trị `admin`/`user` đã được duyệt. Không tự thêm bảng Roles/Permissions hoặc quan hệ phân quyền khác.
7. Không tạo FK từ `Bookmarks.TargetId` đến một bảng cố định; quan hệ polymorphic cần kiểm tra trong logic ứng dụng.
8. Không biến các trường JSON text (`PhonemeScores`, `ErrorsJson`, `WrongAnswersJson`) thành bảng riêng hoặc cột bổ sung khi chưa duyệt.
9. Mọi migration hoặc script SQL sinh từ model phải được kiểm tra bằng tay trước khi áp dụng. Không tự chạy migration thay đổi DB nếu người dùng chưa yêu cầu.

## 4. Điểm tài liệu chưa xác định hoặc cần xác nhận

- **Phân quyền Admin:** đã được người dùng duyệt ngày 2026-10-21 bằng cột `Users.Role` (mục 2.1); không cần bảng Roles.
- **Nội dung câu hỏi Listening/Reading:** tài liệu có `Lessons.Content` và `ExerciseResults`, nhưng không định nghĩa cấu trúc câu hỏi/đáp án dưới dạng bảng riêng. **Không tự tạo bảng.**
- **Bookmark `TargetType=vocabulary`:** không có bảng SQL Server `Vocabulary`. Cần xác nhận cách tham chiếu trước khi triển khai chức năng đó.
- **`UpdatedAt`:** tài liệu nêu default khi tạo bản ghi, không quy định trigger hoặc tự cập nhật mỗi lần sửa. **Không tự thêm trigger hoặc `onupdate` nếu chưa được duyệt.**
- **Tên cụ thể của các constraint và index không được tài liệu nêu:** không tự đặt thêm index ngoài PK, FK và UNIQUE đã mô tả; tên constraint do framework/SQL Server tạo có thể khác nhưng nội dung phải đúng.

## 5. Quy trình bắt buộc cho AI coding agent

Trước khi viết model hoặc migration:

1. Đọc `DATABASE_RULES.md` và `DATABASE_SCHEMA.md`.
2. Trích đúng các cột từ mục 2, đối chiếu với tài liệu gốc trang 14–27.
3. Liệt kê mọi thay đổi schema dự kiến; nếu xuất hiện cột/bảng không có trong file này, **dừng và hỏi người dùng**.
4. Chỉ triển khai phần được yêu cầu; không chủ động thêm tính năng hoặc thay đổi database để phục vụ UI/API.
5. Sau khi tạo code, báo cáo danh sách bảng/cột/constraint đã tạo và đối chiếu với file này.

**Quy tắc cuối:** Không có trong schema đã duyệt = **không được tự tạo**.
