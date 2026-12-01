using System.Text.Json;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using EnglishLearning.Api.Services;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Tests;

public sealed class GrammarLibraryTests
{
    private static readonly DateTime Day = new(2026, 12, 1, 9, 0, 0, DateTimeKind.Utc);

    [Fact]
    public void Mastery_follows_the_four_published_levels()
    {
        Assert.Equal("new", GrammarLibraryService.Mastery([]));
        Assert.Equal("familiar", GrammarLibraryService.Mastery([(40m, Day), (79.99m, Day)]));
        Assert.Equal("known", GrammarLibraryService.Mastery([(80m, Day)]));
        // Two high scores on the same day are not enough; they must be on different days.
        Assert.Equal("known", GrammarLibraryService.Mastery([(95m, Day), (100m, Day.AddHours(5))]));
        Assert.Equal("mastered", GrammarLibraryService.Mastery([(90m, Day), (60m, Day.AddDays(1)), (92m, Day.AddDays(3))]));
    }

    private static string Content(params string?[] tags) => JsonSerializer.Serialize(new LessonContentDocument(1, null, null, new GrammarContent
    {
        Topic = "Present simple", Rules = "Add -s with he, she, it.",
        Questions = tags.Select(tag => new GrammarQuestion { Prompt = "He ___ tea.", Options = ["like", "likes"], CorrectOptionIndex = 1, Tag = tag }).ToArray(),
    }), GrammarGradingService.JsonOptions);

    [Fact]
    public async Task Library_lists_the_published_system_course_with_this_learners_mastery_only()
    {
        await using var db = new EnglishLearningDbContext(new DbContextOptionsBuilder<EnglishLearningDbContext>()
            .UseInMemoryDatabase(Guid.NewGuid().ToString()).Options);
        var service = new GrammarLibraryService(db);
        Assert.Null((await service.GetAsync(1, CancellationToken.None)).CourseId);

        // A learner's own upload with the same title must not be mistaken for the library.
        db.Courses.Add(new Course { Title = GrammarLibraryService.CourseTitle, SourceType = "user_upload", CreatedBy = 1, IsPublished = true });
        var library = new Course { Title = GrammarLibraryService.CourseTitle, SourceType = "system", IsPublished = true };
        db.Courses.Add(library);
        await db.SaveChangesAsync();
        var first = new Lesson { CourseId = library.CourseId, Title = "Hiện tại đơn", SkillType = "grammar", DifficultyLevel = "A1", OrderIndex = 0,
            Content = Content("VERB:SVA, VERB:TENSE", "VERB:SVA") };
        var second = new Lesson { CourseId = library.CourseId, Title = "Mạo từ", SkillType = "grammar", DifficultyLevel = "A1", OrderIndex = 1, Content = Content("ARTICLE") };
        var broken = new Lesson { CourseId = library.CourseId, Title = "Hỏng", SkillType = "grammar", OrderIndex = 2, Content = "{}" };
        var hidden = new Lesson { CourseId = library.CourseId, Title = "Ẩn", SkillType = "grammar", OrderIndex = 3, IsActive = false, Content = Content("PREP") };
        db.Lessons.AddRange(first, second, broken, hidden);
        await db.SaveChangesAsync();
        db.ExerciseResults.AddRange(
            new ExerciseResult { UserId = 1, LessonId = first.LessonId, Score = 70, SubmittedAt = Day },
            new ExerciseResult { UserId = 1, LessonId = first.LessonId, Score = 85, SubmittedAt = Day.AddDays(1) },
            new ExerciseResult { UserId = 2, LessonId = second.LessonId, Score = 100, SubmittedAt = Day });
        await db.SaveChangesAsync();

        var result = await service.GetAsync(1, CancellationToken.None);
        Assert.Equal(library.CourseId, result.CourseId);
        Assert.Equal(new[] { "Hiện tại đơn", "Mạo từ" }, result.Points.Select(point => point.Title));
        var present = result.Points[0];
        Assert.Equal(new[] { "VERB:SVA", "VERB:TENSE" }, present.Tags);
        Assert.Equal(("known", 2, 85m, 2), (present.Mastery, present.Attempts, present.BestScore!.Value, present.QuestionCount));
        Assert.Equal(("new", 0), (result.Points[1].Mastery, result.Points[1].Attempts)); // learner 2's attempt is not ours
    }
}
