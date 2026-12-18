using System.Net;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Services;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace EnglishLearning.Api.Tests;

public class DictionaryRecoveryTests
{
    private sealed class Remote(bool slow) : IDictionaryAudioStorage
    {
        public int Attempts;
        public TaskCompletionSource Uploaded = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public void EnsureWritable() { }
        public async Task<CachedDictionaryAudio?> FindAsync(string key, CancellationToken token)
        {
            if (slow) await Task.Delay(Timeout.Infinite, token);
            return null;
        }
        public Task<CachedDictionaryAudio> StoreAsync(string key, DownloadedDictionaryAudio audio, CancellationToken token)
        {
            if (Interlocked.Increment(ref Attempts) == 1) throw new IOException();
            Uploaded.TrySetResult();
            return Task.FromResult(new CachedDictionaryAudio(key, Convert.ToHexStringLower(
                System.Security.Cryptography.SHA256.HashData(audio.Bytes)), audio.Extension, audio.ContentType,
                audio.Bytes.Length, audio.Attribution, DateTime.UtcNow));
        }
        public Task<DictionaryAudioPlayback> OpenAsync(CachedDictionaryAudio entry, string? range, CancellationToken token)
            => throw new InvalidOperationException();
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task Only_verified_recording_is_restored_when_cache_or_source_is_unavailable(bool slow)
    {
        var options = Options.Create(new DictionaryAudioSettings { CacheLookupTimeoutMs = 100 });
        var archive = new DictionaryRecordingArchive(options);
        var remote = new Remote(slow);
        using var buffer = new BufferedDictionaryAudio(remote, options, NullLogger<BufferedDictionaryAudio>.Instance, archive);
        var download = new FakeAudioDownload { Fetch = _ => throw new HttpRequestException() };
        var repo = new MemoryVocabularyRepository();
        repo.Items["en:match"] = AudioFixture.Entry();
        var service = AudioFixture.Service(repo, download, buffer, options.Value);
        var result = await service.PrepareAsync(new() { Word = "match" }, default);
        Assert.Equal(slow ? 0 : 1, download.Calls);
        Assert.Equal(AudioFixture.Source, result.Attribution.SourceUrl);
        Assert.Equal("71bec08d01a0622ac95c4290aa256104cf11745f61b323f1e3e2f659a3bf5866", result.ContentHash);
        Assert.Null(archive.Open(result with { ContentHash = "mismatch" }));
        Assert.Null(buffer.RestoreBundled("unknown"));
        await using var playback = await buffer.OpenAsync(result, null, default);
        Assert.Equal(14795, playback.Body.Length);
        Assert.Equal(0, remote.Attempts);
    }

    [Fact]
    public async Task Slow_cloud_and_wikimedia_failure_allow_playback_before_successful_upload_retry()
    {
        var options = Options.Create(new DictionaryAudioSettings { CacheLookupTimeoutMs = 100 });
        var remote = new Remote(true);
        using var buffer = new BufferedDictionaryAudio(remote, options, NullLogger<BufferedDictionaryAudio>.Instance,
            new DictionaryRecordingArchive(options));
        var factory = new AudioTestFactory((request, _) =>
        {
            if (request.RequestUri!.Host != "api.dictionaryapi.dev") throw new HttpRequestException();
            var response = new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent(AudioFixture.Wave()) };
            response.Content.Headers.ContentType = new("audio/wav");
            return Task.FromResult(response);
        });
        var download = new DictionaryAudioDownload(factory, new(factory, options), options, NullLogger<DictionaryAudioDownload>.Instance);
        var repo = new MemoryVocabularyRepository();
        repo.Items["en:match"] = AudioFixture.Entry("https://commons.wikimedia.org/w/index.php?curid=987654321");
        var service = AudioFixture.Service(repo, download, buffer, options.Value);
        var entry = await service.PrepareAsync(new() { Word = "match" }, default);
        Assert.Equal("audio/wav", entry.ContentType);
        await using var file = await buffer.OpenAsync(entry, null, default);
        Assert.Equal(AudioFixture.Wave().Length, file.Body.Length);
        Assert.Equal(0, remote.Attempts);
        await buffer.StartAsync(default);
        try { await remote.Uploaded.Task.WaitAsync(TimeSpan.FromSeconds(5)); }
        finally { await buffer.StopAsync(default); }
        Assert.Equal(2, remote.Attempts);
    }

    [Fact]
    public void Supplement_does_not_replace_updated_definitions_or_other_words()
    {
        var supplement = new VocabularySupplement();
        var now = DateTime.UtcNow;
        var original = supplement.Find("api", "en-vi", now)!;
        Assert.Same(original, supplement.Find("api", "en-vi", now, original));
        Assert.Null(supplement.Find("unlisted", "en-en", now));
    }
}
