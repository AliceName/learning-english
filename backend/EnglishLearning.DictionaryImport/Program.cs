using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Documents;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;
using MongoDB.Bson;
using MongoDB.Driver;

namespace EnglishLearning.DictionaryImport;

public static class ImportProgram
{
    public static async Task<int> Main(string[] args)
    {
        try { return await RunAsync(args); }
        catch (Exception error)
        {
            // Driver errors can include connection details. Report safe diagnostics only.
            Console.Error.WriteLine(error is ArgumentException or InvalidOperationException or FileNotFoundException
                ? error.Message : "Import failed (" + error.GetType().Name + "). The dataset remains unready; retry the same version after resolving the error.");
            return 1;
        }
    }

    private static async Task<int> RunAsync(string[] args)
    {
        var config = new Microsoft.Extensions.Configuration.ConfigurationBuilder().AddCommandLine(args).Build();
        var path = config["source"] ?? throw new ArgumentException("Supply --source <dictionary.db>.");
        var apply = config["apply"] == "true";
        var verifyOnly = config["verify-only"] == "true";
        var reportPath = Path.GetFullPath(config["report"] ?? "reports/dictionary-import.json");
        var timer = Stopwatch.StartNew();
        using var source = new SqliteDictionary(path);
        if (config["expected-sha256"] is { } expected && !source.Sha256.Equals(expected, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Source SHA-256 differs from the expected version.");
        var settings = new MongoDbSettings
        {
            ConnectionString = Environment.GetEnvironmentVariable("MongoDbSettings__ConnectionString") ?? "mongodb://127.0.0.1:27017",
            DatabaseName = config["database"] ?? Environment.GetEnvironmentVariable("MongoDbSettings__DatabaseName") ?? "EnglishLearningDB",
            EnglishVietnameseCollectionName = config["en-vi"] ?? "",
            VietnameseEnglishCollectionName = config["vi-en"] ?? ""
        };
        IMongoDatabase? database = null;
        IMongoCollection<BsonDocument>? manifests = null;
        BsonDocument? manifest = null;
        var owner = Guid.NewGuid().ToString("N");
        var importedAt = DateTimeOffset.FromUnixTimeMilliseconds(DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()).UtcDateTime;
        var alreadyReady = false;
        var pairKey = BilingualDataset.Key(settings);
        if (apply || verifyOnly)
        {
            if (!System.Text.RegularExpressions.Regex.IsMatch(settings.EnglishVietnameseCollectionName, @"^VocabularyEntriesEnVi_[a-zA-Z0-9_]+$") ||
                !System.Text.RegularExpressions.Regex.IsMatch(settings.VietnameseEnglishCollectionName, @"^VocabularyEntriesViEn_[a-zA-Z0-9_]+$"))
                throw new ArgumentException("Supply versioned --en-vi VocabularyEntriesEnVi_<version> and --vi-en VocabularyEntriesViEn_<version>.");
            var clientSettings = MongoClientSettings.FromConnectionString(settings.ConnectionString);
            clientSettings.ServerSelectionTimeout = TimeSpan.FromSeconds(10);
            database = new MongoClient(clientSettings).GetDatabase(settings.DatabaseName).WithWriteConcern(WriteConcern.WMajority);
            manifests = database.GetCollection<BsonDocument>(BilingualDataset.ManifestCollection);
            manifest = await manifests.Find(new BsonDocument("_id", pairKey)).FirstOrDefaultAsync();
            if (manifest is not null)
            {
                if (manifest["sha256"] != source.Sha256 || manifest["formatVersion"] != BilingualDataset.FormatVersion)
                    throw new InvalidOperationException("Destination belongs to another source or format. Choose a new collection pair.");
                importedAt = manifest["importedAtUtc"].ToUniversalTime();
                alreadyReady = manifest["status"] == "ready";
            }
            if (verifyOnly && !alreadyReady) throw new InvalidOperationException("The requested dataset has not been marked ready.");
            if (!alreadyReady)
            {
                await manifests.Indexes.CreateManyAsync([
                    new CreateIndexModel<BsonDocument>(new BsonDocument("enVi", 1), new CreateIndexOptions { Unique = true }),
                    new CreateIndexModel<BsonDocument>(new BsonDocument("viEn", 1), new CreateIndexOptions { Unique = true })
                ]);
                if (manifest is null)
                {
                    foreach (var name in new[] { settings.EnglishVietnameseCollectionName, settings.VietnameseEnglishCollectionName })
                        if (await database.GetCollection<BsonDocument>(name).Find(FilterDefinition<BsonDocument>.Empty).Limit(1).AnyAsync())
                            throw new InvalidOperationException("Destination contains unowned data. Choose a new collection pair.");
                }
                var now = DateTime.UtcNow;
                var filter = new BsonDocument { { "_id", pairKey }, { "status", new BsonDocument("$ne", "ready") },
                    { "$or", new BsonArray { new BsonDocument("leaseUntilUtc", new BsonDocument("$lt", now)),
                        new BsonDocument("leaseUntilUtc", new BsonDocument("$exists", false)) } } };
                var insert = new BsonDocument
                {
                    { "sha256", source.Sha256 }, { "formatVersion", BilingualDataset.FormatVersion },
                    { "enVi", settings.EnglishVietnameseCollectionName }, { "viEn", settings.VietnameseEnglishCollectionName },
                    { "importedAtUtc", importedAt }
                };
                try
                {
                    await manifests.FindOneAndUpdateAsync(filter, new BsonDocument
                    {
                        { "$setOnInsert", insert },
                        { "$set", new BsonDocument { { "status", "loading" }, { "owner", owner }, { "leaseUntilUtc", now.AddMinutes(2) } } }
                    }, new FindOneAndUpdateOptions<BsonDocument> { IsUpsert = true });
                }
                catch (MongoCommandException) { throw new InvalidOperationException("Destination is owned by another import. Retry after its two-minute lease expires or use a new pair."); }
                catch (MongoWriteException) { throw new InvalidOperationException("Destination is owned by another import. Retry after its two-minute lease expires or use a new pair."); }
                await MongoVocabularySchema.InitializeAsync(database, settings.EnglishVietnameseCollectionName, default, "en-vi");
                await MongoVocabularySchema.InitializeAsync(database, settings.VietnameseEnglishCollectionName, default, "vi-en");
            }
        }
        var counts = new Dictionary<string, ImportCounts>();
        var hashes = new Dictionary<string, string>();
        var samples = new BsonDocument();
        var stats = new Dictionary<string, Dictionary<string, long>>();
        foreach (var direction in new[] { "en-vi", "vi-en" })
        {
            var name = direction == "en-vi" ? settings.EnglishVietnameseCollectionName : settings.VietnameseEnglishCollectionName;
            var collection = database?.GetCollection<BsonDocument>(name);
            counts[direction] = new();
            using var digest = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            var batch = new List<WriteModel<BsonDocument>>();
            var batchBytes = 0;
            foreach (var entry in source.Read(direction, importedAt, counts[direction]))
            {
                var document = entry.ToBson();
                var bytes = document.ToBson();
                digest.AppendData(bytes);
                if (!samples.Contains(direction)) samples[direction] = entry.Id;
                if (apply && !alreadyReady)
                {
                    batch.Add(new ReplaceOneModel<BsonDocument>(new BsonDocument("_id", entry.Id), document) { IsUpsert = true });
                    batchBytes += bytes.Length;
                    if (batch.Count >= 500 || batchBytes >= 8 * 1024 * 1024)
                    {
                        await FlushAsync(collection!, batch);
                        await RenewAsync(manifests!, pairKey, owner);
                        batchBytes = 0;
                    }
                }
            }
            if (batch.Count > 0) await FlushAsync(collection!, batch);
            hashes[direction] = Convert.ToHexStringLower(digest.GetHashAndReset());
            if (collection is not null)
            {
                await VerifyAsync(collection, direction, counts[direction].Documents, hashes[direction]);
                var storage = await database!.RunCommandAsync<BsonDocument>(new BsonDocument("collStats", name));
                stats[direction] = new[] { "count", "size", "storageSize", "totalIndexSize", "totalSize" }
                    .ToDictionary(field => field, field => storage[field].ToInt64());
            }
            Console.WriteLine(direction + " mapped " + counts[direction].Documents + " documents.");
        }
        if (apply && !alreadyReady)
        {
            var result = await manifests!.UpdateOneAsync(new BsonDocument { { "_id", pairKey }, { "owner", owner }, { "status", "loading" } },
                new BsonDocument { { "$set", new BsonDocument
                    {
                        { "status", "ready" }, { "samples", samples },
                        { "hashes", new BsonDocument(hashes.Select(pair => new BsonElement(pair.Key, pair.Value))) },
                        { "counts", new BsonDocument(counts.Select(pair => new BsonElement(pair.Key, pair.Value.Documents))) }
                    } }, { "$unset", new BsonDocument { { "owner", "" }, { "leaseUntilUtc", "" } } } });
            if (result.ModifiedCount != 1) throw new InvalidOperationException("Import lease was lost. Dataset has not been published.");
        }
        if (database is not null)
            await new BilingualDictionaryStore(database, Options.Create(settings), NullLoggerFactory.Instance).EnsureReadyAsync(default);
        Directory.CreateDirectory(Path.GetDirectoryName(reportPath)!);
        await File.WriteAllTextAsync(reportPath, JsonSerializer.Serialize(new
        {
            mode = database is null ? "dry-run" : "verified",
            sha256 = source.Sha256, formatVersion = BilingualDataset.FormatVersion, importedAt,
            elapsedSeconds = timer.Elapsed.TotalSeconds, counts, hashes,
            collections = new[] { settings.EnglishVietnameseCollectionName, settings.VietnameseEnglishCollectionName },
            storage = stats
        }, new JsonSerializerOptions { WriteIndented = true }));
        Console.WriteLine("Report saved to " + reportPath);
        return 0;
    }

    private static async Task FlushAsync(IMongoCollection<BsonDocument> collection, List<WriteModel<BsonDocument>> batch)
    {
        var result = await collection.BulkWriteAsync(batch, new BulkWriteOptions { IsOrdered = false });
        if (!result.IsAcknowledged) throw new InvalidOperationException("Import write was not acknowledged.");
        batch.Clear();
    }

    private static async Task RenewAsync(IMongoCollection<BsonDocument> manifests, string key, string owner)
    {
        var result = await manifests.UpdateOneAsync(new BsonDocument { { "_id", key }, { "owner", owner }, { "status", "loading" } },
            new BsonDocument("$set", new BsonDocument("leaseUntilUtc", DateTime.UtcNow.AddMinutes(2))));
        if (result.MatchedCount != 1) throw new InvalidOperationException("Import lease was lost.");
    }

    private static async Task VerifyAsync(IMongoCollection<BsonDocument> collection, string direction, int expectedCount, string expectedHash)
    {
        using var digest = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        using var cursor = await collection.Find(FilterDefinition<BsonDocument>.Empty).Sort(new BsonDocument("_id", 1)).ToCursorAsync();
        var count = 0;
        while (await cursor.MoveNextAsync())
            foreach (var document in cursor.Current)
            {
                if (VocabularyEntryDocument.Read(document, document["_id"].AsString, direction) is null)
                    throw new InvalidOperationException("Imported document cannot be read by the backend.");
                digest.AppendData(document.ToBson());
                count++;
            }
        if (count != expectedCount || Convert.ToHexStringLower(digest.GetHashAndReset()) != expectedHash)
            throw new InvalidOperationException("Imported dataset count or content hash differs from source mapping.");
    }
}
