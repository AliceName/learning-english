using System.Security.Cryptography;
using System.Text;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Data;
using Microsoft.Extensions.Options;
using MongoDB.Bson;
using MongoDB.Driver;

namespace EnglishLearning.Api.Services;

// Single-server outbox. Only validated dictionary content is spooled, never account identifiers or keys.
public sealed class AiVocabularyQueue(IAiVocabularyStore store, IHostEnvironment environment, IOptions<DictionarySettings> options,
    ILogger<AiVocabularyQueue> logger) : BackgroundService
{
    private readonly string root = Path.Combine(environment.ContentRootPath, "App_Data", "dictionary-pending");
    private readonly object gate = new();

    public static bool StorageError(Exception e) => e is MongoException or TimeoutException or OperationCanceledException
        or InvalidOperationException or IOException or UnauthorizedAccessException;

    public bool Enqueue(BsonDocument document)
    {
        try
        {
            lock (gate)
            {
                Directory.CreateDirectory(root);
                var id = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(document["_id"].AsString)));
                var path = Path.Combine(root, id + ".bson");
                if (File.Exists(path)) return true;
                if (Directory.EnumerateFiles(root, "*.bson").Take(options.Value.QueueLimit).Count() >= options.Value.QueueLimit)
                {
                    logger.LogError("Dictionary retry queue is full.");
                    return false;
                }
                File.WriteAllBytes(path + ".tmp", document.ToBson());
                File.Move(path + ".tmp", path);
                return true;
            }
        }
        catch (Exception e) when (StorageError(e))
        {
            logger.LogError("Cannot queue dictionary entry ({Type}).", e.GetType().Name);
            return false;
        }
    }

    public async Task DrainAsync(CancellationToken token)
    {
        if (!Directory.Exists(root)) return;
        foreach (var path in Directory.EnumerateFiles(root, "*.bson").Take(50))
        {
            token.ThrowIfCancellationRequested();
            using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
            deadline.CancelAfter(TimeSpan.FromSeconds(options.Value.MongoTimeoutSeconds));
            try
            {
                var bytes = await File.ReadAllBytesAsync(path, deadline.Token);
                var doc = MongoDB.Bson.Serialization.BsonSerializer.Deserialize<BsonDocument>(bytes);
                await store.SaveAsync(doc, deadline.Token);
                File.Delete(path);
            }
            catch (Exception e) when (e is FormatException or EndOfStreamException or MongoWriteException { WriteError.Code: 121 })
            {
                logger.LogError("Invalid dictionary queue item quarantined.");
                File.Move(path, path + ".invalid", true);
            }
        }
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        if (!options.Value.EnableAiPersistence) return;
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(15));
        do
        {
            try { await DrainAsync(stoppingToken); }
            catch (Exception e) when (StorageError(e))
            { logger.LogWarning("Dictionary persistence retry deferred ({Type}).", e.GetType().Name); }
        } while (await timer.WaitForNextTickAsync(stoppingToken));
    }
}
