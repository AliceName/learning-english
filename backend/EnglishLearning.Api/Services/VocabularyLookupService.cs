using System.Diagnostics;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Documents;
using Microsoft.Extensions.Caching.Memory;
using Microsoft.Extensions.Options;

namespace EnglishLearning.Api.Services;

public sealed class VocabularyLookupService(IVocabularyRepository repository, IDictionaryApiClient source,
    IOptions<DictionaryApiSettings> api, TimeProvider clock, IHostApplicationLifetime lifetime,
    ILogger<VocabularyLookupService> logger, IBilingualVocabularyService bilingual, IAiVocabularyStore ai,
    IDictionaryGemini gemini, AiVocabularyQueue queue, IOptions<DictionarySettings> configured,
    VocabularySupplement? supplement = null) : IDisposable
{
    private readonly DictionarySettings settings = configured.Value;
    private readonly MemoryCache cache = new(new MemoryCacheOptions { SizeLimit = 16 * 1024 * 1024 });
    private readonly MemoryCache accounts = new(new MemoryCacheOptions { SizeLimit = 10000 });
    private readonly Dictionary<string, Flight> flights = new();
    private readonly object gate = new();
    private int failures;
    private DateTimeOffset pausedUntil;

    private sealed class Flight
    {
        public required CancellationTokenSource Deadline;
        public required Lazy<Task<VocabularyResponse>> Work;
        public int Waiters;
    }

    public async Task<VocabularyResponse> LookupAsync(string word, string direction, int userId, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var key = $"{direction}:{word}";
        Flight flight;
        lock (gate)
        {
            if (!flights.TryGetValue(key, out flight!))
            {
                if (flights.Count >= api.Value.MaxConcurrentLookups)
                    throw new VocabularyException(503, "dictionary_busy", "Hệ thống đang xử lý nhiều từ. Vui lòng thử lại.", 2);
                var deadline = CancellationTokenSource.CreateLinkedTokenSource(lifetime.ApplicationStopping);
                deadline.CancelAfter(TimeSpan.FromSeconds(settings.TotalTimeoutSeconds));
                flight = new() { Deadline = deadline, Work = new(() => ResolveAsync(word, direction, userId, key, deadline.Token)) };
                flights.Add(key, flight);
            }
            flight.Waiters++;
        }
        try
        {
            using var caller = CancellationTokenSource.CreateLinkedTokenSource(token, flight.Deadline.Token);
            return await flight.Work.Value.WaitAsync(caller.Token);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested) { throw Timeout(); }
        finally
        {
            bool last;
            lock (gate)
            {
                last = --flight.Waiters == 0;
                if (last) flights.Remove(key);
            }
            if (last)
            {
                flight.Deadline.Cancel();
                flight.Deadline.Dispose();
            }
        }
    }

    private static CancellationTokenSource Budget(CancellationToken token, int seconds)
    {
        var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromSeconds(seconds));
        return deadline;
    }

    private async Task<VocabularyResponse> ResolveAsync(string word, string direction, int userId, string key, CancellationToken token)
    {
        var timer = Stopwatch.StartNew();
        VocabularyResponse Finish(VocabularyResponse result)
        {
            logger.LogInformation("Dictionary {Direction} {Source}/{Provider} in {Ms} ms.", direction, result.Source, result.Provider, timer.ElapsedMilliseconds);
            var bytes = System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(result).Length;
            cache.Set(key, result, new MemoryCacheEntryOptions { Size = Math.Max(1024, bytes), AbsoluteExpirationRelativeToNow = TimeSpan.FromMinutes(5) });
            return result;
        }

        var offline = false;
        VocabularyException failure = DictionaryGemini.Missing();
        using (var read = Budget(token, settings.MongoTimeoutSeconds))
        {
            try
            {
                if (direction == "en-en")
                {
                    var hit = await repository.FindAsync(VocabularyWord.Key(word), read.Token).WaitAsync(read.Token);
                    if (hit is not null) return Finish(hit.Response("mongodb", true));
                }
                else
                {
                    try
                    {
                        var original = await bilingual.LookupAsync(word, direction, read.Token).WaitAsync(read.Token);
                        return Finish(supplement?.Find(word, direction, clock.GetUtcNow().UtcDateTime, original) ?? original);
                    }
                    catch (VocabularyException e) when (e.StatusCode == 404) { failure = e; }
                }
                if (supplement?.Find(word, direction, clock.GetUtcNow().UtcDateTime) is { } local) return Finish(local);
                if (settings.EnableAiPersistence)
                {
                    var hit = await ai.ReadAsync(word, direction, read.Token).WaitAsync(read.Token);
                    if (hit is not null) return Finish(hit);
                }
            }
            catch (VocabularyException e) when (e.Code == "ai_entry_hidden") { cache.Remove(key); throw; }
            catch (Exception e) when (AiVocabularyQueue.StorageError(e) || e is VocabularyException { StatusCode: 503 or 504 })
            {
                token.ThrowIfCancellationRequested();
                offline = true;
                failure = DictionaryGemini.Unavailable();
                logger.LogWarning("Dictionary database unavailable ({Type}).", e.GetType().Name);
            }
            catch (Exception e) when (e is FormatException or KeyNotFoundException or InvalidCastException)
            { throw new VocabularyException(502, "invalid_entry", "Dữ liệu từ điển cần được kiểm tra."); }
        }
        token.ThrowIfCancellationRequested();
        if (cache.TryGetValue<VocabularyResponse>(key, out var prior) && prior is not null &&
            (offline || !prior.IsPersisted)) return prior;
        if (offline && supplement?.Find(word, direction, clock.GetUtcNow().UtcDateTime) is { } backup) return Finish(backup);

        if (direction == "en-en" && (!offline || !gemini.Enabled))
        {
            using var request = Budget(token, settings.ExternalApiTimeoutSeconds);
            try
            {
                var payload = await source.LookupAsync(word, request.Token).WaitAsync(request.Token);
                var now = DateTimeOffset.FromUnixTimeMilliseconds(clock.GetUtcNow().ToUnixTimeMilliseconds()).UtcDateTime;
                var entry = new VocabularyEntryDocument(word, payload, now);
                try
                {
                    var stored = await repository.SaveAsync(entry, request.Token).WaitAsync(request.Token);
                    return Finish(stored.Response("dictionaryApi", true));
                }
                catch (Exception e) when (AiVocabularyQueue.StorageError(e))
                { return Finish(entry.Response("dictionaryApi", false)); }
            }
            catch (VocabularyException e) { failure = e; }
            catch (OperationCanceledException) { failure = Timeout(); }
        }
        token.ThrowIfCancellationRequested();
        if (!gemini.Enabled) throw failure;
        if (LooksLikeKeyboardNoise(word))
            throw DictionaryGemini.Missing();
        Reserve(userId);
        VocabularyResponse generated;
        using (var request = Budget(token, settings.GeminiTimeoutSeconds))
        {
            try
            {
                generated = await gemini.GenerateAsync(word, direction, userId, request.Token).WaitAsync(request.Token);
                lock (gate) failures = 0;
            }
            catch (Exception e) when (!token.IsCancellationRequested &&
                e is OperationCanceledException or VocabularyException { StatusCode: >= 500 })
            {
                lock (gate)
                {
                    if (++failures >= 3) { pausedUntil = clock.GetUtcNow().AddSeconds(30); failures = 0; }
                }
                if (e is OperationCanceledException) throw Timeout();
                throw;
            }
        }
        if (settings.EnableAiPersistence)
        {
            var document = AiVocabularyStore.Document(generated, settings.Model);
            if (!offline && timer.Elapsed < TimeSpan.FromSeconds(settings.TotalTimeoutSeconds) - TimeSpan.FromMilliseconds(600))
            {
                using var write = CancellationTokenSource.CreateLinkedTokenSource(token);
                write.CancelAfter(500);
                try
                {
                    await ai.SaveAsync(document, write.Token).WaitAsync(write.Token);
                    return Finish(generated with { IsPersisted = true });
                }
                catch (Exception e) when (AiVocabularyQueue.StorageError(e))
                { logger.LogWarning("Deferring dictionary write ({Type}).", e.GetType().Name); }
            }
            queue.Enqueue(document);
        }
        return Finish(generated);
    }

    private static bool LooksLikeKeyboardNoise(string word)
    {
        if (word.Length < 6 || word.Contains(' ')) return false;
        if (word.Distinct().Count() == 1) return true;
        string[] rows = ["qwertyuiop", "asdfghjkl", "zxcvbnm"];
        return rows.Any(row => row.Contains(word) || row.Contains(new string(word.Reverse().ToArray())));
    }

    private void Reserve(int userId)
    {
        lock (gate)
        {
            var now = clock.GetUtcNow();
            if (pausedUntil > now) throw DictionaryGemini.Unavailable();
            if (!accounts.TryGetValue<Queue<DateTimeOffset>>(userId, out var recent) || recent is null)
            {
                recent = new();
                accounts.Set(userId, recent, new MemoryCacheEntryOptions { Size = 1, SlidingExpiration = TimeSpan.FromMinutes(2) });
            }
            while (recent.TryPeek(out var first) && first <= now.AddMinutes(-1)) recent.Dequeue();
            if (recent.Count >= settings.CallsPerUserPerMinute) throw DictionaryGemini.Limit(60);
            recent.Enqueue(now);
        }
    }

    private static VocabularyException Timeout() => new(504, "lookup_timeout", "Thời gian tra cứu quá lâu. Vui lòng thử lại.");
    public void Dispose() { accounts.Dispose(); cache.Dispose(); }
}
