using System.Security.Cryptography;
using System.Threading.Channels;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Services.CloudinaryMedia;
using Microsoft.Extensions.Caching.Memory;
using Microsoft.Extensions.Options;

namespace EnglishLearning.Api.Services;

// The browser can GET validated bytes immediately. Cloud storage runs outside the playback path.
public sealed class BufferedDictionaryAudio(IDictionaryAudioStorage remote, IOptions<DictionaryAudioSettings> options,
    ILogger<BufferedDictionaryAudio> logger, DictionaryRecordingArchive? archive = null) : BackgroundService, IDictionaryAudioStorage
{
    private sealed record Pending(CachedDictionaryAudio Entry, DownloadedDictionaryAudio Audio);
    private readonly MemoryCache buffer = new(new MemoryCacheOptions { SizeLimit = 64 * 1024 * 1024 });
    private readonly Channel<Pending> uploads = Channel.CreateBounded<Pending>(8);
    public void EnsureWritable() { } // The transient memory store is available even during a cloud outage.

    public CachedDictionaryAudio? RestoreBundled(string key)
    {
        var item = archive?.Find(key);
        if (item is not null)
        {
            buffer.Set(key, item, new MemoryCacheEntryOptions { Size = item.SizeBytes, AbsoluteExpirationRelativeToNow = TimeSpan.FromMinutes(3) });
            logger.LogInformation("Serving a verified offline copy of the original dictionary recording.");
        }
        return item;
    }

    public async Task<CachedDictionaryAudio?> FindAsync(string key, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (buffer.TryGetValue(key, out var value))
            return value is Pending item ? item.Entry : (CachedDictionaryAudio?)value;
        using var lookup = CancellationTokenSource.CreateLinkedTokenSource(token);
        lookup.CancelAfter(TimeSpan.FromMilliseconds(options.Value.CacheLookupTimeoutMs));
        try { return await remote.FindAsync(key, lookup.Token).WaitAsync(lookup.Token); }
        catch (Exception e) when (!token.IsCancellationRequested && e is CloudMediaException or VocabularyException
            or HttpRequestException or IOException or OperationCanceledException or TimeoutException)
        {
            if (RestoreBundled(key) is { } copy) return copy;
            if (e is CloudMediaException { RetryAfterSeconds: not null }) throw;
            logger.LogWarning("Audio cache unavailable ({Type}), trying original recording.", e.GetType().Name);
            return null;
        }
    }

    public Task<CachedDictionaryAudio> StoreAsync(string key, DownloadedDictionaryAudio audio, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (audio.Bytes.Length < 32 || audio.Bytes.Length > Math.Min(options.Value.MaxFileBytes, 5 * 1024 * 1024) ||
            DictionaryAudioDownload.Detect(audio.Bytes) != (audio.Extension, audio.ContentType))
            throw new VocabularyException(502, "invalid_audio", "Tệp âm thanh chưa hợp lệ.");
        var entry = new CachedDictionaryAudio(key, Convert.ToHexStringLower(SHA256.HashData(audio.Bytes)),
            audio.Extension, audio.ContentType, audio.Bytes.Length, audio.Attribution, DateTime.UtcNow);
        var pending = new Pending(entry, audio);
        buffer.Set(key, pending, new MemoryCacheEntryOptions { Size = audio.Bytes.Length, AbsoluteExpirationRelativeToNow = TimeSpan.FromMinutes(3) });
        if (!uploads.Writer.TryWrite(pending)) logger.LogWarning("Audio upload queue full, serving temporary copy.");
        return Task.FromResult(entry);
    }

    public Task<DictionaryAudioPlayback> OpenAsync(CachedDictionaryAudio entry, string? range, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (buffer.TryGetValue(entry.Key, out var cached) && cached is Pending pending && pending.Entry.ContentHash == entry.ContentHash)
            return Task.FromResult(new DictionaryAudioPlayback(new MemoryStream(pending.Audio.Bytes, false), entry.ContentType,
                entry.SizeBytes, EnableRangeProcessing: true));
        if (archive?.Open(entry) is { } recording) return Task.FromResult(recording);
        return remote.OpenAsync(entry, range, token);
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        await foreach (var item in uploads.Reader.ReadAllAsync(stoppingToken))
        {
            for (var attempt = 0; attempt < 3; attempt++)
            {
                using var timeout = CancellationTokenSource.CreateLinkedTokenSource(stoppingToken);
                timeout.CancelAfter(TimeSpan.FromSeconds(options.Value.PreparationTimeoutSeconds));
                try { await remote.StoreAsync(item.Entry.Key, item.Audio, timeout.Token); break; }
                catch (Exception e) when (!stoppingToken.IsCancellationRequested)
                {
                    var retry = e is CloudMediaException { Retryable: true } or HttpRequestException or IOException
                        or OperationCanceledException or TimeoutException;
                    logger.LogWarning("Background audio upload attempt {Attempt} failed ({Type}).", attempt + 1, e.GetType().Name);
                    if (!retry || attempt == 2) break;
                    var seconds = (e as CloudMediaException)?.RetryAfterSeconds ?? (1 << attempt);
                    if (seconds > 30) break;
                    await Task.Delay(TimeSpan.FromSeconds(Math.Max(1, seconds)), stoppingToken);
                }
            }
        }
    }

    public override void Dispose() { base.Dispose(); buffer.Dispose(); }
}
