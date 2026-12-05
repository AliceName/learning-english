using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text.Json;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Controllers;

public sealed record SbDifficultyProgress(int Done, int Total);
public sealed record SbLessonSummary(string Key, string Title, string Summary, bool Review, string Status, int Sentences,
    IReadOnlyDictionary<string, SbDifficultyProgress> Progress);
public sealed record SbPointSummary(string Key, string Title, string Level, int? GrammarLessonId, int? GrammarCourseId, SbLessonSummary[] Lessons);
public sealed record SbTokenDto(string Text, string Pos, string? Ipa);
public sealed record SbChunkDto(string Text, string Vi, string Role);
public sealed record SbItemDto(string Id, string Tier, string Prompt, string Answer, int Slots, string AudioId, string[] Voices,
    SbTokenDto[] Tokens, SbChunkDto[] Chunks, string? Note, bool Done);
public sealed record SbLessonResponse(SbPointSummary Point, SbLessonSummary Lesson, string Difficulty, SbItemDto[] Items, int ResumeIndex);
public sealed record SbAttemptRequest(string ItemId, string? Typed, bool Revealed = false);
public sealed record SbAttemptResponse(int Correct, int Total, bool Perfect, string Answer);
public sealed record SbCompleteRequest(string Difficulty, DateTime StartedAtUtc);
public sealed record SbCompleteResponse(int Items, int Completed, int FirstTry, decimal Score, string[] Missed, bool CountedForMastery);

/// <summary>
/// "Gõ câu theo ngữ pháp". Content: <see cref="SentenceBuilderLibrary"/>. Attempts reuse DictationAttempts (one row per
/// checked item), audio reuses DictationAudio. Finishing a lesson at the advanced difficulty adds an ExerciseResult to the
/// matching lesson of the grammar library, so the library's mastery level counts it.
/// </summary>
[ApiController, Authorize, Route("api/v1/sentence-builder"), Tags("Sentence builder")]
public sealed class SentenceBuilderController(SentenceBuilderLibrary library, EnglishLearningDbContext db, TimeProvider time,
    ILogger<SentenceBuilderController> logger) : ControllerBase
{
    public const string ResultSource = "sentence-builder";

    [HttpGet("points")]
    public Task<IActionResult> Points(CancellationToken ct) => WithUser(async userId =>
    {
        var done = await PerfectAsync(userId, ct);
        var grammar = await GrammarLessonsAsync(ct);
        return Ok(library.Points.Select(point => Summary(point, done, grammar)).ToArray());
    }, ct);

    [HttpGet("points/{pointKey}/lessons/{lessonKey}")]
    public Task<IActionResult> Lesson(string pointKey, string lessonKey, [FromQuery] string difficulty = "basic", CancellationToken ct = default) => WithUser(async userId =>
    {
        if (!SentenceBuilderLibrary.Difficulties.Contains(difficulty)) return Problem(statusCode: 400, title: "Độ khó không hợp lệ.");
        var point = library.Point(pointKey);
        var lesson = point?.Lessons.FirstOrDefault(item => item.Key == lessonKey);
        if (point is null || lesson is null) return Problem(statusCode: 404, title: "Không tìm thấy bài gõ câu.");
        var done = await PerfectAsync(userId, ct);
        var voices = await VoicesAsync(ct);
        var items = SentenceBuilderLibrary.Items(lesson, difficulty).Select(item => Dto(item, voices, done.Contains(item.Id))).ToArray();
        var resume = Array.FindIndex(items, item => !item.Done);
        var summary = Summary(point, done, await GrammarLessonsAsync(ct));
        return Ok(new SbLessonResponse(summary, summary.Lessons.Single(item => item.Key == lessonKey), difficulty, items, resume < 0 ? 0 : resume));
    }, ct);

    /// <summary>Grades on the server (never trusts a score from the browser) and records the checked item.</summary>
    [HttpPost("attempts"), LearningActivity(LearningKind.Grammar)]
    public Task<IActionResult> Attempt(SbAttemptRequest request, CancellationToken ct) => WithUser(async userId =>
    {
        var item = library.Item(request.ItemId ?? "");
        if (item is null) return Problem(statusCode: 404, title: "Không tìm thấy mục gõ câu.");
        SbGrade grade;
        // Opening the answer counts as a miss for that item, so the first-try score stays honest.
        if (request.Revealed) grade = new(0, SentenceBuilderLibrary.Words(item.Answer).Length, false, item.Answer);
        else if (request.Typed is not { Length: > 0 and <= 400 } typed || SentenceBuilderLibrary.Words(typed).Length == 0)
            return Problem(statusCode: 400, title: "Hãy gõ câu trả lời.");
        else grade = SentenceBuilderLibrary.Grade(item, typed);
        db.DictationAttempts.Add(new DictationAttempt { UserId = userId, CefrLevel = item.Level, SentenceHash = item.Hash,
            CorrectWords = grade.Correct, TotalWords = grade.Total, SubmittedAtUtc = time.GetUtcNow().UtcDateTime });
        await db.SaveChangesAsync(ct);
        return Ok(new SbAttemptResponse(grade.Correct, grade.Total, grade.Perfect, grade.Answer));
    }, ct);

    /// <summary>
    /// Lesson summary since <c>StartedAtUtc</c> (at most 6 hours back): an item counts as "first try" when its first check
    /// in that window was perfect. At the advanced difficulty, a fully completed lesson is saved as an ExerciseResult.
    /// </summary>
    [HttpPost("points/{pointKey}/lessons/{lessonKey}/complete")]
    public Task<IActionResult> Complete(string pointKey, string lessonKey, SbCompleteRequest request, CancellationToken ct) => WithUser(async userId =>
    {
        if (!SentenceBuilderLibrary.Difficulties.Contains(request.Difficulty ?? "")) return Problem(statusCode: 400, title: "Độ khó không hợp lệ.");
        var point = library.Point(pointKey);
        var lesson = point?.Lessons.FirstOrDefault(item => item.Key == lessonKey);
        if (point is null || lesson is null) return Problem(statusCode: 404, title: "Không tìm thấy bài gõ câu.");
        var now = time.GetUtcNow().UtcDateTime;
        var since = request.StartedAtUtc.Kind == DateTimeKind.Unspecified ? DateTime.SpecifyKind(request.StartedAtUtc, DateTimeKind.Utc) : request.StartedAtUtc.ToUniversalTime();
        if (since > now || since < now.AddHours(-6)) since = now.AddHours(-6);
        var items = SentenceBuilderLibrary.Items(lesson, request.Difficulty!);
        var hashes = items.Select(item => item.Id).ToHashSet(StringComparer.Ordinal);
        var attempts = (await db.DictationAttempts.AsNoTracking().Where(item => item.UserId == userId && item.SubmittedAtUtc >= since)
                .Select(item => new { item.SentenceHash, item.CorrectWords, item.TotalWords, item.SubmittedAtUtc, item.AttemptId }).ToListAsync(ct))
            .Select(item => new { Id = Convert.ToHexStringLower(item.SentenceHash), Perfect = item.CorrectWords == item.TotalWords, item.SubmittedAtUtc, item.AttemptId })
            .Where(item => hashes.Contains(item.Id)).ToLookup(item => item.Id);
        var completed = items.Count(item => attempts[item.Id].Any(attempt => attempt.Perfect));
        var firstTry = items.Where(item => attempts[item.Id].OrderBy(a => a.SubmittedAtUtc).ThenBy(a => a.AttemptId).FirstOrDefault()?.Perfect == true).ToArray();
        var missed = items.Where(item => attempts[item.Id].Any() && !firstTry.Contains(item)).Select(item => item.Id).ToArray();
        var score = items.Count == 0 ? 0 : decimal.Round(100m * firstTry.Length / items.Count, 2, MidpointRounding.AwayFromZero);
        var counted = false;
        if (request.Difficulty == "advanced" && completed == items.Count && items.Count > 0
            && (await GrammarLessonsAsync(ct)).GetValueOrDefault(point.Title) is { } grammar)
        {
            db.ExerciseResults.Add(new ExerciseResult
            {
                UserId = userId, LessonId = grammar.LessonId, Score = score, TotalQuestions = items.Count, CorrectAnswers = firstTry.Length,
                TimeSpentSeconds = (int)Math.Clamp((now - since).TotalSeconds, 0, 6 * 3600),
                WrongAnswersJson = JsonSerializer.Serialize(new { version = 1, source = ResultSource, lesson = lesson.Key, missed = missed.Length }),
            });
            await db.SaveChangesAsync(ct);
            counted = true;
        }
        return Ok(new SbCompleteResponse(items.Count, completed, firstTry.Length, score, missed, counted));
    }, ct);

    private static SbPointSummary Summary(SbPoint point, HashSet<string> done, IReadOnlyDictionary<string, (int LessonId, int CourseId)> grammar)
    {
        var link = grammar.TryGetValue(point.Title, out var found) ? found : ((int, int)?)null;
        return new(point.Key, point.Title, point.Level, link?.Item1, link?.Item2, [.. point.Lessons.Select(lesson => new SbLessonSummary(
            lesson.Key, lesson.Title, lesson.Summary, lesson.Review, lesson.Status, lesson.Sentences.Length,
            SentenceBuilderLibrary.Difficulties.ToDictionary(difficulty => difficulty, difficulty =>
            {
                var items = SentenceBuilderLibrary.Items(lesson, difficulty);
                return new SbDifficultyProgress(items.Count(item => done.Contains(item.Id)), items.Count);
            })))]);
    }

    private static SbItemDto Dto(SbItem item, IReadOnlyDictionary<string, string[]> voices, bool done)
    {
        var sentence = item.Sentence;
        SbTokenDto[] tokens = item.Tier switch
        {
            "word" => [new(item.Word!.En, item.Word.Pos, item.Word.Ipa)],
            "chunk" => ChunkTokens(sentence, item.Chunk!),
            _ => [.. sentence.Tokens.Select(token => new SbTokenDto(token.Text, token.Pos, token.Ipa))],
        };
        return new(item.Id, item.Tier, item.Prompt, item.Answer, SentenceBuilderLibrary.Words(item.Answer).Length, item.AudioId,
            voices.GetValueOrDefault(item.AudioId) ?? [], tokens,
            item.Tier == "sentence" ? [.. sentence.Chunks.Select(chunk => new SbChunkDto(chunk.En, chunk.Vi, chunk.Role))] : [],
            item.Tier == "sentence" ? sentence.Note : null, done);
    }

    private static SbTokenDto[] ChunkTokens(SbSentence sentence, SbChunk chunk)
    {
        var words = SentenceBuilderLibrary.Words(chunk.En);
        for (var start = 0; start + words.Length <= sentence.Tokens.Length; start++)
            if (words.Select((word, i) => string.Equals(word, sentence.Tokens[start + i].Text, StringComparison.OrdinalIgnoreCase)).All(same => same))
                return [.. sentence.Tokens.Skip(start).Take(words.Length).Select(token => new SbTokenDto(token.Text, token.Pos, token.Ipa))];
        return [.. words.Select(word => new SbTokenDto(word, "other", null))];
    }

    private async Task<HashSet<string>> PerfectAsync(int userId, CancellationToken ct) =>
        (await db.DictationAttempts.AsNoTracking().Where(item => item.UserId == userId && item.CorrectWords == item.TotalWords)
            .Select(item => item.SentenceHash).ToListAsync(ct)).Select(Convert.ToHexStringLower).ToHashSet(StringComparer.Ordinal);

    private async Task<Dictionary<string, string[]>> VoicesAsync(CancellationToken ct) =>
        (await db.DictationAudio.AsNoTracking().Select(item => new { item.SentenceHash, item.Voice }).ToListAsync(ct))
            .GroupBy(item => Convert.ToHexStringLower(item.SentenceHash))
            .ToDictionary(group => group.Key, group => group.Select(item => item.Voice).Order(StringComparer.Ordinal).ToArray());

    /// <summary>Grammar library lessons by title (the importer gives each grammar point one lesson with its title).</summary>
    private async Task<IReadOnlyDictionary<string, (int LessonId, int CourseId)>> GrammarLessonsAsync(CancellationToken ct)
    {
        var courseId = await db.Courses.AsNoTracking()
            .Where(item => item.Title == GrammarLibraryService.CourseTitle && item.SourceType == "system" && item.IsPublished)
            .OrderBy(item => item.CourseId).Select(item => (int?)item.CourseId).FirstOrDefaultAsync(ct);
        if (courseId is null) return new Dictionary<string, (int, int)>();
        var lessons = await db.Lessons.AsNoTracking().Where(item => item.CourseId == courseId && item.IsActive && item.SkillType == "grammar")
            .OrderBy(item => item.LessonId).Select(item => new { item.Title, item.LessonId }).ToListAsync(ct);
        return lessons.GroupBy(item => item.Title).ToDictionary(group => group.Key, group => (group.First().LessonId, courseId.Value));
    }

    private async Task<IActionResult> WithUser(Func<int, Task<IActionResult>> action, CancellationToken ct)
    {
        Response.Headers.CacheControl = "private, no-store";
        if (!int.TryParse(User.FindFirstValue(JwtRegisteredClaimNames.Sub), out var userId) || userId <= 0) return Unauthorized();
        try
        {
            if (!await db.Users.AsNoTracking().AnyAsync(item => item.UserId == userId && item.IsActive, ct)) return Unauthorized();
            return await action(userId);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { return StatusCode(499); }
        catch (Exception error) when (error is SqlException or DbUpdateException or IOException or JsonException
            or InvalidOperationException or InvalidDataException or OperationCanceledException)
        {
            logger.LogError(error, "Sentence builder request failed.");
            return Problem(statusCode: 503, title: "Chưa thể mở bài gõ câu. Vui lòng thử lại.");
        }
    }
}
