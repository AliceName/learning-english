using System.Security.Claims;
using EnglishLearning.Api.Authentication;
using EnglishLearning.Api.Controllers;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.FileProviders;
using Microsoft.Extensions.Hosting;

namespace EnglishLearning.Api.Tests;

public sealed class DictationTests
{
    private sealed class Env(string root) : IWebHostEnvironment
    {
        public string WebRootPath { get; set; } = root;
        public IFileProvider WebRootFileProvider { get; set; } = new NullFileProvider();
        public string ApplicationName { get; set; } = "test";
        public IFileProvider ContentRootFileProvider { get; set; } = new NullFileProvider();
        public string ContentRootPath { get; set; } = root;
        public string EnvironmentName { get; set; } = Environments.Development;
    }

    [Theory]
    [InlineData("Roy did n't like his girlfriend 's meals .", "Roy didn't like his girlfriend's meals.")]
    [InlineData("Do you need something to eat ?", "Do you need something to eat?")]
    [InlineData("Say good - bye to her old life .", "Say good-bye to her old life.")]
    [InlineData("I 'm sure , we 'll go .", "I'm sure, we'll go.")]
    public void Tokenised_sentences_are_joined_back_to_normal_writing(string raw, string expected) =>
        Assert.Equal(expected, DictationLibrary.Detokenize(raw));

    [Theory]
    [InlineData("Roy didn't like his girlfriend's meals.", 6)]
    [InlineData("Say good-bye — now!", 3)]
    [InlineData("Hi.", 1)]
    public void Word_count_matches_the_learner_page(string text, int expected) =>
        Assert.Equal(expected, DictationLibrary.WordCount(text));

    [Fact]
    public void Picks_distinct_sentences_of_the_requested_level_only()
    {
        var file = Path.Combine(Path.GetTempPath(), $"dictation-{Guid.NewGuid():N}.json");
        File.WriteAllText(file, """
            [{"level":"A1","lessons":[{"sentences":["I like tea .","I like tea .","She is tall ."]}]},
             {"level":"B1","lessons":[{"sentences":["He has n't arrived yet ."]}]},
             {"level":"X9","lessons":[{"sentences":["Ignored ."]}]}]
            """);
        try
        {
            var config = new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?> { ["Dictation:SentencesPath"] = file }).Build();
            var library = new DictationLibrary(config, new Env(Path.GetTempPath()));
            var a1 = library.Pick("A1", 10);
            Assert.Equal(2, library.Available("A1"));
            Assert.Equal(new[] { "I like tea.", "She is tall." }, a1.Select(s => s.Text).Order());
            var b1 = Assert.Single(library.Pick("B1", 5));
            Assert.Equal("He hasn't arrived yet.", b1.Text);
            Assert.Equal(Convert.ToHexStringLower(DictationLibrary.Hash(b1.Text)), b1.Id);
            Assert.Equal(b1, library.Find(b1.Id));
            Assert.Null(library.Find(new string('0', 64)));
            Assert.Empty(library.Pick("C1", 5));
            Assert.Equal(new Dictionary<string, int> { ["A1"] = 2, ["B1"] = 1 }, library.Counts());
            Assert.Contains("CC BY-NC-SA", DictationLibrary.Source);

            // Lower rank first: an untried sentence comes before a perfect one regardless of the shuffle.
            var perfect = a1.Single(s => s.Text == "I like tea.").Id;
            for (var seed = 0; seed < 20; seed++)
                Assert.Equal("She is tall.", library.Pick("A1", 1, entry => entry.Id == perfect ? 2 : 0, new Random(seed)).Single().Text);
        }
        finally { File.Delete(file); }
    }

    private sealed class Storage : IMediaStorage
    {
        public Task<(string FileName, string ContentType, long SizeBytes)> SaveAsync(IFormFile file, string kind, CancellationToken token) => throw new NotSupportedException();
        public Task<bool> ExistsAsync(string url, string typePrefix, CancellationToken token) => Task.FromResult(url.EndsWith(".mp3", StringComparison.Ordinal) && typePrefix == "audio/");
        public Task<CourseMediaPlayback?> OpenAsync(string fileName, string? range, CancellationToken token) => Task.FromResult<CourseMediaPlayback?>(null);
    }

    [Fact]
    public async Task Attempts_are_validated_counted_per_sentence_and_steer_the_next_pick()
    {
        var file = Path.Combine(Path.GetTempPath(), $"dictation-{Guid.NewGuid():N}.json");
        File.WriteAllText(file, """[{"level":"A1","lessons":[{"sentences":["I like tea .","She is tall ."]}]}]""");
        try
        {
            var config = new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?> { ["Dictation:SentencesPath"] = file }).Build();
            var library = new DictationLibrary(config, new Env(Path.GetTempPath()));
            using var db = new EnglishLearningDbContext(new DbContextOptionsBuilder<EnglishLearningDbContext>().UseInMemoryDatabase(Guid.NewGuid().ToString()).Options);
            var learner = new User { Email = "learner@example.test", FullName = "Learner", PasswordHash = "x", IsActive = true };
            var admin = new User { Email = "admin@example.test", FullName = "Admin", PasswordHash = "x", IsActive = true, Role = UserRoles.Admin };
            db.Users.AddRange(learner, admin);
            await db.SaveChangesAsync();
            DictationController As(User user) => new(library, db, new Storage(), TimeProvider.System, NullLogger<DictationController>.Instance)
            {
                ControllerContext = new() { HttpContext = new DefaultHttpContext { User = new ClaimsPrincipal(new ClaimsIdentity([new Claim("sub", user.UserId.ToString())], "test")) } }
            };
            var tea = library.Pick("A1", 2).Single(item => item.Text == "I like tea.");

            Assert.Equal(400, Assert.IsType<ObjectResult>(await As(learner).Attempt(new(tea.Id, 3, 4), default)).StatusCode);
            Assert.Equal(400, Assert.IsType<ObjectResult>(await As(learner).Attempt(new(tea.Id, 4, 3), default)).StatusCode);
            Assert.Equal(404, Assert.IsType<ObjectResult>(await As(learner).Attempt(new(new string('0', 64), 1, 3), default)).StatusCode);
            await As(learner).Attempt(new(tea.Id, 1, 3), default);
            var progress = Assert.IsType<DictationLevelProgress[]>(Assert.IsType<OkObjectResult>(await As(learner).Attempt(new(tea.Id, 3, 3), default)).Value);
            Assert.Equal(new DictationLevelProgress("A1", 2, 1, 1, 2), progress.Single(item => item.Level == "A1"));
            Assert.Equal(2, await db.DictationAttempts.CountAsync(item => item.UserId == learner.UserId && item.CefrLevel == "A1"));

            // The perfectly typed sentence goes last; with one sentence requested the other one comes back.
            for (var i = 0; i < 10; i++)
            {
                var set = Assert.IsType<DictationSet>(Assert.IsType<OkObjectResult>(await As(learner).Sentences("A1", 1)).Value);
                Assert.Equal("She is tall.", Assert.Single(set.Sentences).Text);
            }

            Assert.IsType<ForbidResult>(await As(learner).SetAudio(tea.Id, "us", new("/api/media/" + new string('a', 32) + ".mp3"), default));
            Assert.Equal(400, Assert.IsType<ObjectResult>(await As(admin).SetAudio(tea.Id, "us", new("https://evil.example/a.mp3"), default)).StatusCode);
            Assert.Equal(400, Assert.IsType<ObjectResult>(await As(admin).SetAudio(tea.Id, "au", new("/api/media/" + new string('a', 32) + ".mp3"), default)).StatusCode);
            Assert.IsType<NoContentResult>(await As(admin).SetAudio(tea.Id, "us", new("/api/media/" + new string('a', 32) + ".mp3"), default));
            Assert.IsType<NoContentResult>(await As(admin).SetAudio(tea.Id, "us", new("/api/media/" + new string('b', 32) + ".mp3"), default));
            Assert.Equal("/api/media/" + new string('b', 32) + ".mp3", (await db.DictationAudio.SingleAsync()).AudioUrl);
            var listed = Assert.IsAssignableFrom<IEnumerable<DictationAdminSentence>>(Assert.IsType<OkObjectResult>(await As(admin).AdminSentences(default)).Value).ToList();
            Assert.Equal(["us"], listed.Single(item => item.Id == tea.Id).Voices);
            Assert.Equal("/api/media/" + new string('b', 32) + ".mp3", listed.Single(item => item.Id == tea.Id).Urls["us"]);
            Assert.Empty(listed.Single(item => item.Id != tea.Id && item.Level == "A1").Urls);
            var both = Assert.IsType<DictationSet>(Assert.IsType<OkObjectResult>(await As(learner).Sentences("A1", 2)).Value);
            Assert.Equal(["us"], both.Sentences.Single(item => item.Id == tea.Id).Voices);
            Assert.Empty(both.Sentences.Single(item => item.Id != tea.Id).Voices);
        }
        finally { File.Delete(file); }
    }
}
