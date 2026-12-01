using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Hosting;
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
            Assert.Equal(2, a1.Available);
            Assert.Equal(new[] { "I like tea.", "She is tall." }, a1.Sentences.Select(s => s.Text).Order());
            Assert.Equal("He hasn't arrived yet.", Assert.Single(library.Pick("B1", 5).Sentences).Text);
            Assert.Empty(library.Pick("C1", 5).Sentences);
            Assert.Equal(new Dictionary<string, int> { ["A1"] = 2, ["B1"] = 1 }, library.Counts());
            Assert.Contains("CC BY-NC-SA", a1.Source);
        }
        finally { File.Delete(file); }
    }
}
