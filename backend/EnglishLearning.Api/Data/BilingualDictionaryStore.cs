using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Documents;
using Microsoft.Extensions.Options;
using MongoDB.Bson;
using MongoDB.Driver;

namespace EnglishLearning.Api.Data;

public interface IBilingualDictionaryStore
{
    Task EnsureReadyAsync(CancellationToken token);
    Task<VocabularyEntryDocument?> FindAsync(string word, string direction, CancellationToken token);
}

public sealed class DictionaryNotImportedException() : InvalidOperationException("No bilingual import manifest.");

public static class BilingualDataset
{
    public const string ManifestCollection = "BilingualDictionaryImports";
    public const int FormatVersion = 1;
    public static string Key(MongoDbSettings options) => options.EnglishVietnameseCollectionName + "|" + options.VietnameseEnglishCollectionName;
}

public sealed class BilingualDictionaryStore(IMongoDatabase database, IOptions<MongoDbSettings> options,
    ILoggerFactory loggerFactory) : IBilingualDictionaryStore
{
    private readonly Dictionary<string, MongoVocabularyRepository> repositories = new[] { "en-vi", "vi-en" }.ToDictionary(
        direction => direction, direction => new MongoVocabularyRepository(database, options,
            loggerFactory.CreateLogger<MongoVocabularyRepository>(), direction));

    public async Task EnsureReadyAsync(CancellationToken token)
    {
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(options.Value.OperationTimeoutMs);
        var manifest = await database.GetCollection<BsonDocument>(BilingualDataset.ManifestCollection)
            .Find(new BsonDocument("_id", BilingualDataset.Key(options.Value))).FirstOrDefaultAsync(deadline.Token);
        if (manifest is null) throw new DictionaryNotImportedException();
        if (manifest.GetValue("status", "") != "ready" ||
            manifest.GetValue("formatVersion", 0) != BilingualDataset.FormatVersion ||
            !manifest.TryGetValue("samples", out var samples) || !samples.IsBsonDocument)
            throw new InvalidOperationException("Bilingual dataset has not been verified.");
        foreach (var direction in repositories.Keys)
        {
            var collection = direction == "en-vi" ? options.Value.EnglishVietnameseCollectionName : options.Value.VietnameseEnglishCollectionName;
            var sampleValue = samples.AsBsonDocument.GetValue(direction, "");
            var sample = sampleValue.IsString ? sampleValue.AsString : "";
            if (sample.Length == 0 || !await database.GetCollection<BsonDocument>(collection)
                .Find(new BsonDocument("_id", sample)).Limit(1).AnyAsync(deadline.Token))
                throw new InvalidOperationException("Bilingual dataset collection is unavailable.");
        }
    }

    public Task<VocabularyEntryDocument?> FindAsync(string word, string direction, CancellationToken token) =>
        repositories[direction].FindAsync(Services.VocabularyWord.Key(word, direction), token);
}
