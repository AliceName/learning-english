using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using MongoDB.Driver;

namespace EnglishLearning.Api.Services;

public interface IBilingualVocabularyService
{
    Task<VocabularyResponse> LookupAsync(string word, string direction, CancellationToken token);
}

public sealed class BilingualVocabularyService(IBilingualDictionaryStore store,
    CachedBilingualVocabularyService? cache = null) : IBilingualVocabularyService
{
    public async Task<VocabularyResponse> LookupAsync(string word, string direction, CancellationToken token)
    {
        if (direction is not ("en-vi" or "vi-en")) throw new ArgumentException("Invalid bilingual direction.", nameof(direction));
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromSeconds(5));
        try
        {
            await store.EnsureReadyAsync(deadline.Token);
            VocabularyResponse? translationResult = null;
            var exists = false;
            foreach (var candidate in VietnameseLookupCandidates.For(word, direction))
            {
                var document = await store.FindAsync(candidate, direction, deadline.Token);
                if (document is null) continue;
                exists = true;
                var result = document.Response("mongodb", true);
                if (result.Entries.Any(entry => entry.Meanings.Length > 0)) return result;
                if (result.Entries.Any(entry => entry.Translations is { Length: > 0 })) translationResult ??= result;
            }
            if (translationResult is not null) return translationResult;
            throw new VocabularyException(404, exists ? "definition_language_unavailable" : "word_not_found",
                exists ? "Mục từ chưa có nghĩa ở hướng tra đã chọn." : "Chưa tìm thấy từ này.");
        }
        // Use the old cache only on machines without an import. A pending or invalid
        // import must never be overwritten by the cache or an HTTP lookup.
        catch (DictionaryNotImportedException) when (cache is not null)
        {
            return await cache.LookupAsync(word, direction, token);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { throw; }
        catch (Exception error) when (error is MongoException or TimeoutException or OperationCanceledException or InvalidOperationException)
        {
            throw new VocabularyException(503, "dictionary_unavailable", "Dữ liệu từ điển chưa sẵn sàng. Vui lòng thử lại.");
        }
    }
}
