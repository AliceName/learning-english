using System.Security.Claims;
using EnglishLearning.Api.Controllers;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.FileProviders;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging.Abstractions;

namespace EnglishLearning.Api.Tests;

public sealed class SentenceBuilderTests : IDisposable
{
    private readonly string root = Path.Combine(Path.GetTempPath(), $"sb-{Guid.NewGuid():N}");

    private sealed class Env(string path) : IWebHostEnvironment
    {
        public string WebRootPath { get; set; } = path;
        public IFileProvider WebRootFileProvider { get; set; } = new NullFileProvider();
        public string ApplicationName { get; set; } = "test";
        public IFileProvider ContentRootFileProvider { get; set; } = new NullFileProvider();
        public string ContentRootPath { get; set; } = path;
        public string EnvironmentName { get; set; } = Environments.Production;
    }

    public SentenceBuilderTests()
    {
        var folder = Path.Combine(root, "sentence-builder", "b1-present-perfect");
        Directory.CreateDirectory(folder);
        File.WriteAllText(Path.Combine(root, "grammar-library-x.json"),
            """[{"key":"b1-present-perfect","level":"B1","title":"Hiện tại hoàn thành và quá khứ đơn"}]""");
        File.WriteAllText(Path.Combine(root, "sentence-builder", "plan.json"), """
            {"points":[{"point":"b1-present-perfect","lessons":[
              {"key":"for-since","title":"For, since","summary":"s","focus":"f"},
              {"key":"draft-only","title":"Draft","summary":"s","focus":"f"},
              {"key":"review","title":"Ôn tập","summary":"s","focus":"f","review":true}]}]}
            """);
        const string sentences = """
            [{"en":"I have lived here for five years.","vi":"Tôi đã sống ở đây năm năm.","accepted":["I've lived here for five years."],
              "tokens":[["I","pronoun"],["have","auxiliary"],["lived","verb"],["here","adverb"],["for","preposition"],["five","numeral"],["years","noun"]],
              "chunks":[{"en":"I have lived","vi":"tôi đã sống","role":"verb"},{"en":"for five years","vi":"năm năm","role":"adverbial"}],
              "words":[{"en":"live","vi":"sống","pos":"verb"},{"en":"year","vi":"năm","pos":"noun"}],"note":"for + khoảng thời gian"},
             {"en":"She has worked here since May.","vi":"Cô ấy làm ở đây từ tháng Năm.","accepted":["She's worked here since May."],
              "tokens":[["She","pronoun"],["has","auxiliary"],["worked","verb"],["here","adverb"],["since","preposition"],["May","noun"]],
              "chunks":[{"en":"She","vi":"cô ấy","role":"subject"},{"en":"has worked","vi":"đã làm","role":"verb"},{"en":"since May","vi":"từ tháng Năm","role":"adverbial"}],
              "words":[{"en":"work","vi":"làm việc","pos":"verb"},{"en":"year","vi":"năm","pos":"noun"}],"note":"since + mốc"}]
            """;
        File.WriteAllText(Path.Combine(folder, "for-since.json"), $$"""{"point":"b1-present-perfect","lesson":"for-since","status":"approved","reviewedBy":"QA","sentences":{{sentences}}}""");
        File.WriteAllText(Path.Combine(folder, "draft-only.json"), $$"""{"point":"b1-present-perfect","lesson":"draft-only","status":"draft","sentences":{{sentences}}}""");
    }

    public void Dispose() { try { Directory.Delete(root, true); } catch (IOException) { } }

    private SentenceBuilderLibrary Library(bool drafts = false) => new(
        new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["SentenceBuilder:Root"] = Path.Combine(root, "sentence-builder"),
            ["SentenceBuilder:IncludeDrafts"] = drafts ? "true" : "false",
        }).Build(), new Env(root), new IpaTranscriber(), NullLogger<SentenceBuilderLibrary>.Instance);

    [Fact]
    public void Only_approved_lessons_are_served_unless_drafts_are_enabled()
    {
        Assert.Equal(["for-since"], Library().Point("b1-present-perfect")!.Lessons.Select(lesson => lesson.Key));
        Assert.Equal(["for-since", "draft-only"], Library(drafts: true).Point("b1-present-perfect")!.Lessons.Select(lesson => lesson.Key));
    }

    [Fact]
    public void Difficulties_build_words_then_chunks_then_the_sentence_without_repeating_words()
    {
        var lesson = Library().Point("b1-present-perfect")!.Lessons[0];
        // The second sentence's one-word chunk "She" stays in the breakdown but is not a practice item.
        Assert.Equal(3, lesson.Sentences[1].Chunks.Length);
        Assert.Equal("word word chunk chunk sentence word chunk chunk sentence",
            string.Join(' ', SentenceBuilderLibrary.Items(lesson, "basic").Select(item => item.Tier)));
        Assert.Equal("word word sentence word sentence", string.Join(' ', SentenceBuilderLibrary.Items(lesson, "intermediate").Select(item => item.Tier)));
        Assert.Equal("sentence sentence", string.Join(' ', SentenceBuilderLibrary.Items(lesson, "advanced").Select(item => item.Tier)));
        var basic = SentenceBuilderLibrary.Items(lesson, "basic");
        var advanced = SentenceBuilderLibrary.Items(lesson, "advanced");
        Assert.NotEqual(basic[4].Id, advanced[0].Id); // progress is kept per difficulty
        Assert.Equal(basic[4].AudioId, advanced[0].AudioId); // but the audio is shared
        Assert.Equal(Convert.ToHexStringLower(DictationLibrary.Hash("I have lived here for five years.")), advanced[0].AudioId);
    }

    [Theory]
    [InlineData("I have lived here for five years", 7, true)]
    [InlineData("i've lived here for five years.", 6, true)]
    [InlineData("I have live here for five year", 5, false)]
    [InlineData("I have lived here for five years now", 7, false)]
    public void Grading_picks_the_closest_accepted_answer(string typed, int correct, bool perfect)
    {
        var item = SentenceBuilderLibrary.Items(Library().Point("b1-present-perfect")!.Lessons[0], "advanced")[0];
        var grade = SentenceBuilderLibrary.Grade(item, typed);
        Assert.Equal((correct, perfect), (grade.Correct, grade.Perfect));
    }

    [Fact]
    public async Task Attempts_are_graded_on_the_server_and_an_advanced_lesson_counts_for_mastery()
    {
        var library = Library();
        using var db = new EnglishLearningDbContext(new DbContextOptionsBuilder<EnglishLearningDbContext>().UseInMemoryDatabase(Guid.NewGuid().ToString()).Options);
        var user = new User { Email = "l@example.test", FullName = "L", PasswordHash = "x", IsActive = true };
        var course = new Course { Title = GrammarLibraryService.CourseTitle, SourceType = "system", IsPublished = true };
        db.AddRange(user, course);
        await db.SaveChangesAsync();
        var grammarLesson = new Lesson { CourseId = course.CourseId, Title = "Hiện tại hoàn thành và quá khứ đơn", SkillType = "grammar", IsActive = true };
        db.Lessons.Add(grammarLesson);
        await db.SaveChangesAsync();
        var controller = new SentenceBuilderController(library, db, TimeProvider.System, NullLogger<SentenceBuilderController>.Instance)
        {
            ControllerContext = new() { HttpContext = new DefaultHttpContext { User = new ClaimsPrincipal(new ClaimsIdentity([new Claim("sub", user.UserId.ToString())], "t")) } }
        };
        var started = DateTime.UtcNow.AddMinutes(-1);
        var view = Assert.IsType<SbLessonResponse>(Assert.IsType<OkObjectResult>(await controller.Lesson("b1-present-perfect", "for-since", "advanced")).Value);
        Assert.Equal(grammarLesson.LessonId, view.Point.GrammarLessonId);
        Assert.Equal(0, view.ResumeIndex);
        var (first, second) = (view.Items[0], view.Items[1]);
        Assert.Equal(7, first.Slots);
        Assert.Equal(2, first.Chunks.Length);

        var wrong = Assert.IsType<SbAttemptResponse>(Assert.IsType<OkObjectResult>(await controller.Attempt(new(second.Id, "She have worked here since May"), default)).Value);
        Assert.Equal((5, false), (wrong.Correct, wrong.Perfect));
        await controller.Attempt(new(second.Id, "She has worked here since May"), default);
        var right = Assert.IsType<SbAttemptResponse>(Assert.IsType<OkObjectResult>(await controller.Attempt(new(first.Id, "I've lived here for five years."), default)).Value);
        Assert.True(right.Perfect);
        Assert.Equal(404, Assert.IsType<ObjectResult>(await controller.Attempt(new(new string('0', 64), "x"), default)).StatusCode);
        Assert.Equal(400, Assert.IsType<ObjectResult>(await controller.Attempt(new(first.Id, "  ...  "), default)).StatusCode);

        var summary = Assert.IsType<SbCompleteResponse>(Assert.IsType<OkObjectResult>(
            await controller.Complete("b1-present-perfect", "for-since", new("advanced", started), default)).Value);
        Assert.Equal((2, 2, 1, 50m, true), (summary.Items, summary.Completed, summary.FirstTry, summary.Score, summary.CountedForMastery));
        Assert.Equal([second.Id], summary.Missed);
        var result = await db.ExerciseResults.SingleAsync();
        Assert.Equal((grammarLesson.LessonId, 50m, 2, 1), (result.LessonId, result.Score, result.TotalQuestions, result.CorrectAnswers));
        Assert.Contains("\"source\":\"sentence-builder\"", result.WrongAnswersJson);

        // Basic difficulty is not finished and never writes a result; progress shows the advanced items as done.
        var basic = Assert.IsType<SbCompleteResponse>(Assert.IsType<OkObjectResult>(
            await controller.Complete("b1-present-perfect", "for-since", new("basic", started), default)).Value);
        Assert.False(basic.CountedForMastery);
        Assert.Equal(1, await db.ExerciseResults.CountAsync());
        var points = Assert.IsType<SbPointSummary[]>(Assert.IsType<OkObjectResult>(await controller.Points(default)).Value);
        Assert.Equal(new SbDifficultyProgress(2, 2), points[0].Lessons[0].Progress["advanced"]);
        Assert.Equal(0, points[0].Lessons[0].Progress["basic"].Done);
    }
}
