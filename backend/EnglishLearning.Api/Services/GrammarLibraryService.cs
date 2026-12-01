using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Services;

public sealed record GrammarLibraryPoint(int LessonId, string Title, string? Level, string Topic, IReadOnlyList<string> Tags,
    int QuestionCount, string Mastery, int Attempts, decimal? BestScore, DateTime? LastAttemptAt);
public sealed record GrammarLibraryResponse(int? CourseId, IReadOnlyList<GrammarLibraryPoint> Points);

/// <summary>The grammar library is the published system course imported by backend/scripts/import_grammar_library.py.
/// Mastery is derived from the learner's existing grammar ExerciseResults; nothing new is stored.</summary>
public sealed class GrammarLibraryService(EnglishLearningDbContext db)
{
    public const string CourseTitle = "Thư viện ngữ pháp LEWA";

    public async Task<GrammarLibraryResponse> GetAsync(int userId, CancellationToken ct)
    {
        var courseId = await db.Courses.AsNoTracking()
            .Where(item => item.Title == CourseTitle && item.SourceType == "system" && item.IsPublished)
            .OrderBy(item => item.CourseId).Select(item => (int?)item.CourseId).FirstOrDefaultAsync(ct);
        if (courseId is null) return new(null, []);
        var lessons = await db.Lessons.AsNoTracking().Where(item => item.CourseId == courseId && item.IsActive && item.SkillType == "grammar")
            .OrderBy(item => item.OrderIndex).ThenBy(item => item.LessonId).ToListAsync(ct);
        var ids = lessons.Select(item => item.LessonId).ToArray();
        var results = await db.ExerciseResults.AsNoTracking().Where(item => item.UserId == userId && ids.Contains(item.LessonId))
            .Select(item => new { item.LessonId, item.Score, item.SubmittedAt }).ToListAsync(ct);
        var byLesson = results.ToLookup(item => item.LessonId, item => (item.Score, item.SubmittedAt));
        return new(courseId, lessons.Select(lesson => Point(lesson, byLesson[lesson.LessonId].ToArray())).OfType<GrammarLibraryPoint>().ToArray());
    }

    private static GrammarLibraryPoint? Point(Lesson lesson, (decimal Score, DateTime At)[] attempts)
    {
        GrammarContent content;
        try { content = GrammarGradingService.ReadContent(lesson); }
        catch (GrammarPracticeException) { return null; } // A lesson an admin broke stays out of the library instead of failing it.
        var tags = content.Questions.SelectMany(question => (question.Tag ?? "").Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries))
            .Distinct(StringComparer.Ordinal).ToArray();
        return new(lesson.LessonId, lesson.Title, lesson.DifficultyLevel, content.Topic, tags, content.Questions.Length,
            Mastery(attempts), attempts.Length, attempts.Length == 0 ? null : attempts.Max(item => item.Score),
            attempts.Length == 0 ? null : attempts.Max(item => item.At));
    }

    /// <summary>new: no attempt · familiar: tried · known: best ≥ 80 · mastered: ≥ 90 on two different (UTC) days.</summary>
    public static string Mastery(IReadOnlyCollection<(decimal Score, DateTime At)> attempts)
    {
        if (attempts.Count == 0) return "new";
        if (attempts.Where(item => item.Score >= 90).Select(item => item.At.Date).Distinct().Count() >= 2) return "mastered";
        return attempts.Max(item => item.Score) >= 80 ? "known" : "familiar";
    }
}
