using System.Net.Http.Json;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using Microsoft.Extensions.DependencyInjection;

namespace EnglishLearning.Api.Tests;

public sealed partial class RegistrationSqlServerTests
{
    [SqlServerFact]
    public async Task Catalog_completion_includes_linked_reading_and_writing_results_without_other_users_or_hidden_lessons()
    {
        var fixture = await CreateCatalog();
        var courseId = fixture.Courses[0].CourseId;
        var otherUserId = fixture.Courses[3].CreatedBy!.Value;
        using var scope = factory.Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
        var lessons = new[]
        {
            new Lesson { CourseId = courseId, Title = "Own writing", SkillType = "writing" },
            new Lesson { CourseId = courseId, Title = "Other writing", SkillType = "writing" },
            new Lesson { CourseId = courseId, Title = "Own reading", SkillType = "reading" },
            new Lesson { CourseId = courseId, Title = "Other reading", SkillType = "reading" },
            new Lesson { CourseId = courseId, Title = "Hidden writing", SkillType = "writing", IsActive = false },
        };
        db.Lessons.AddRange(lessons);
        await db.SaveChangesAsync();
        db.WritingSubmissions.AddRange(
            new WritingSubmission { UserId = fixture.UserId, LessonId = lessons[0].LessonId, OriginalText = "First attempt." },
            new WritingSubmission { UserId = fixture.UserId, LessonId = lessons[0].LessonId, OriginalText = "Another attempt." },
            new WritingSubmission { UserId = otherUserId, LessonId = lessons[1].LessonId, OriginalText = "Another learner." },
            new WritingSubmission { UserId = fixture.UserId, LessonId = lessons[4].LessonId, OriginalText = "Hidden lesson." },
            new WritingSubmission { UserId = fixture.UserId, OriginalText = "Free writing without a course lesson." });
        db.ExerciseResults.AddRange(
            new ExerciseResult { UserId = fixture.UserId, LessonId = lessons[2].LessonId, Score = 0, TotalQuestions = 1 },
            new ExerciseResult { UserId = otherUserId, LessonId = lessons[3].LessonId, Score = 100, CorrectAnswers = 1, TotalQuestions = 1 });
        await db.SaveChangesAsync();

        var detail = (await client.GetFromJsonAsync<CourseDetailResponse>($"/api/v1/courses/{courseId}"))!;
        var completed = detail.Lessons.Where(lesson => lesson.HasAttempted).Select(lesson => lesson.LessonId).Order().ToArray();
        Assert.Equal(new[] { lessons[0].LessonId, lessons[2].LessonId }.Order(), completed);
        Assert.Equal(6, detail.Lessons.Count);
        Assert.DoesNotContain(detail.Lessons, lesson => lesson.LessonId == lessons[4].LessonId);
        var catalog = (await client.GetFromJsonAsync<CourseListResponse>($"/api/v1/courses?search={fixture.Prefix}"))!;
        var card = catalog.Items.Single(item => item.CourseId == courseId);
        Assert.Equal(new CourseEnrollment("in_progress", 33.33m, 2), card.Enrollment);
        Assert.Equal(card.Enrollment, detail.Course.Enrollment);
    }

    [SqlServerFact]
    public async Task Catalog_updates_completion_summary_and_filters_when_the_last_lesson_is_attempted()
    {
        var fixture = await CreateCatalog();
        var courseId = fixture.Courses[2].CourseId;
        using var scope = factory.Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
        var speaking = new Lesson { CourseId = courseId, Title = "Speaking", SkillType = "speaking" };
        var reading = new Lesson { CourseId = courseId, Title = "Reading", SkillType = "reading" };
        db.Lessons.AddRange(speaking, reading);
        await db.SaveChangesAsync();
        async Task<CourseListResponse> List(string status) => (await client.GetFromJsonAsync<CourseListResponse>(
            $"/api/v1/courses?search={fixture.Prefix}&source=user_upload&status={status}"))!;

        var before = await List("not_started");
        Assert.Null(Assert.Single(before.Items).Enrollment);
        db.SpeakingAttempts.Add(new SpeakingAttempt { UserId = fixture.UserId, LessonId = speaking.LessonId,
            AudioUrl = "https://example.test/audio.wav", OverallScore = 0 });
        await db.SaveChangesAsync();
        var started = await List("in_progress");
        Assert.Equal(new CourseEnrollment("in_progress", 50m, 1), Assert.Single(started.Items).Enrollment);
        Assert.Empty((await List("not_started")).Items);
        Assert.Equal(before.Summary.InProgress + 1, started.Summary.InProgress);

        db.UserCourses.Add(new UserCourse { UserId = fixture.UserId, CourseId = courseId });
        db.ExerciseResults.Add(new ExerciseResult { UserId = fixture.UserId, LessonId = reading.LessonId, TotalQuestions = 1 });
        await db.SaveChangesAsync();
        var finished = await List("completed");
        Assert.Equal(new CourseEnrollment("completed", 100m, 2), Assert.Single(finished.Items).Enrollment);
        Assert.Equal(before.Summary.Completed + 1, finished.Summary.Completed);
        Assert.Equal(before.Summary.InProgress, finished.Summary.InProgress);
        Assert.Empty((await List("in_progress")).Items);
        var detail = (await client.GetFromJsonAsync<CourseDetailResponse>($"/api/v1/courses/{courseId}"))!;
        Assert.Equal(finished.Items[0].Enrollment, detail.Course.Enrollment);
    }

    [SqlServerFact]
    public async Task Catalog_lesson_attempt_flags_use_own_saved_results_for_all_practice_types_even_when_score_is_zero()
    {
        await EnableGrammarInTestTransaction();
        var fixture = await CreateCatalog();
        var courseId = fixture.Courses[0].CourseId;
        var otherUserId = fixture.Courses[3].CreatedBy!.Value;
        using var scope = factory.Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
        var lessons = new[]
        {
            new Lesson { CourseId = courseId, Title = "Own listening", SkillType = "listening" },
            new Lesson { CourseId = courseId, Title = "Own grammar", SkillType = "grammar" },
            new Lesson { CourseId = courseId, Title = "Own speaking", SkillType = "speaking" },
            new Lesson { CourseId = courseId, Title = "Other listening", SkillType = "listening" },
            new Lesson { CourseId = courseId, Title = "Other grammar", SkillType = "grammar" },
            new Lesson { CourseId = courseId, Title = "Other speaking", SkillType = "speaking" },
        };
        db.Lessons.AddRange(lessons);
        await db.SaveChangesAsync();

        var url = $"/api/v1/courses/{courseId}";
        var initial = (await client.GetFromJsonAsync<CourseDetailResponse>(url))!;
        // Enrollment and course progress alone do not mean that a particular lesson was attempted.
        Assert.All(initial.Lessons, lesson => Assert.False(lesson.HasAttempted));

        foreach (var index in new[] { 0, 1, 3, 4 })
            db.ExerciseResults.Add(new ExerciseResult
            {
                UserId = index < 3 ? fixture.UserId : otherUserId, LessonId = lessons[index].LessonId,
                Score = 0, CorrectAnswers = 0, TotalQuestions = 1
            });
        foreach (var index in new[] { 2, 5 })
            db.SpeakingAttempts.Add(new SpeakingAttempt
            {
                UserId = index < 3 ? fixture.UserId : otherUserId, LessonId = lessons[index].LessonId,
                AudioUrl = "https://example.test/attempt.wav", OverallScore = 0
            });
        await db.SaveChangesAsync();

        var updated = (await client.GetFromJsonAsync<CourseDetailResponse>(url))!;
        var ownIds = lessons.Take(3).Select(lesson => lesson.LessonId).ToHashSet();
        Assert.All(updated.Lessons, lesson => Assert.Equal(ownIds.Contains(lesson.LessonId), lesson.HasAttempted));
        Assert.NotNull(updated.Lessons.Single(lesson => lesson.LessonId == lessons[0].LessonId).ListeningStatus);
        Assert.Null(updated.Lessons.Single(lesson => lesson.LessonId == lessons[1].LessonId).ListeningStatus);
        Assert.Equal(1, updated.ListeningProgress!.CompletedLessons);
        Assert.Equal(2, updated.ListeningProgress.TotalLessons);
    }
}
