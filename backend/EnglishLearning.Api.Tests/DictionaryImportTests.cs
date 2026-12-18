using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using EnglishLearning.Api.Services;
using EnglishLearning.DictionaryImport;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using MongoDB.Bson;
using MongoDB.Driver;
using System.Net;
using System.Net.Http.Json;

namespace EnglishLearning.Api.Tests;

public sealed class DictionaryImportTests
{
    private static string Fixture()
    {
        var path = Path.Combine(Path.GetTempPath(), "dictionary-fixture-" + Guid.NewGuid().ToString("N") + ".db");
        using var connection = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = path, Pooling = false }.ToString());
        connection.Open();
        using var command = connection.CreateCommand();
        command.CommandText = """
            CREATE TABLE words(id INTEGER PRIMARY KEY, word TEXT, lang_code TEXT);
            CREATE TABLE definitions(id INTEGER PRIMARY KEY, definition TEXT, pos TEXT, sub_pos TEXT, definition_lang TEXT, links TEXT);
            CREATE TABLE word_definitions(id INTEGER PRIMARY KEY, word_id INTEGER, definition_id INTEGER, example TEXT, source_id INTEGER);
            CREATE TABLE sources(id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE pronunciations(id INTEGER PRIMARY KEY, word_id INTEGER, ipa TEXT, region TEXT);
            CREATE TABLE translations(id INTEGER PRIMARY KEY, word_id INTEGER, lang_code TEXT, translation TEXT);
            CREATE TABLE word_relations(id INTEGER PRIMARY KEY, word_id INTEGER, related_word TEXT, relation_type TEXT);
            INSERT INTO sources VALUES (1, 'Wiktionary');
            INSERT INTO words VALUES (1,'hello','en'),(2,'HELLO','en'),(3,'học sinh','vi'),(4,'hòa','vi'),(5,'hoà','vi'),(6,'api','vi'),(7,'đi học','vi'),(8,'bad123','en');
            INSERT INTO definitions VALUES (1,'Xin chào.','O',NULL,'vi','["greeting"]'),(2,'a student','N',NULL,'en',NULL),(3,'peaceful','A',NULL,'en',NULL),(4,'ignored','N',NULL,'fr',NULL);
            INSERT INTO word_definitions VALUES (1,1,1,'Hello there.',1),(2,2,1,'Hello there.',1),(3,3,2,NULL,1),(4,5,3,NULL,1),(5,1,4,NULL,1);
            INSERT INTO pronunciations VALUES (1,1,'/həˈləʊ/','UK');
            INSERT INTO translations VALUES (1,6,'en','application programming interface'),(2,6,'en','API');
            INSERT INTO word_relations VALUES (1,1,'hi','s'),(2,1,'goodbye','a');
            """;
        command.ExecuteNonQuery();
        return path;
    }

    [Fact]
    public void Sqlite_mapping_merges_normalized_keys_and_preserves_metadata()
    {
        var path = Fixture();
        try
        {
            using var source = new SqliteDictionary(path);
            var counts = new ImportCounts();
            var english = Assert.Single(source.Read("en-vi", DateTime.UnixEpoch, counts));
            Assert.Equal(1, counts.InvalidWords);
            Assert.Equal(1, counts.MergedWords);
            var entry = Assert.Single(english.Payload.Entries);
            var definition = Assert.Single(Assert.Single(entry.Meanings).Definitions);
            Assert.Equal("Hello there.", definition.Example);
            Assert.Equal("Wiktionary", definition.SourceMetadata!.SourceName);
            Assert.Equal("O", definition.SourceMetadata.OriginalPartOfSpeech);
            Assert.Equal("CC BY-SA 4.0", entry.License!.Name);
            Assert.Equal("UK", Assert.Single(entry.Phonetics).Region);
            Assert.Equal("hi", Assert.Single(entry.Meanings[0].Synonyms));
            var vietnamese = source.Read("vi-en", DateTime.UnixEpoch, new()).ToDictionary(d => d.NormalizedWord);
            Assert.Empty(vietnamese["hòa"].Payload.Entries[0].Meanings);
            Assert.Equal(2, vietnamese["api"].Payload.Entries[0].Translations!.Length);
        }
        finally { File.Delete(path); }
    }

    [MongoFact]
    public async Task Import_verifies_both_collections_retries_idempotently_and_serves_authenticated_http()
    {
        var path = Fixture();
        var suffix = Guid.NewGuid().ToString("N");
        var report = Path.Combine(Path.GetTempPath(), "dictionary-report-" + suffix + ".json");
        var databaseName = Environment.GetEnvironmentVariable("ENGLISHLEARNING_TEST_MONGODB_DATABASE") ?? "EnglishLearningDictionaryTests";
        Assert.EndsWith("Tests", databaseName);
        var connectionString = Environment.GetEnvironmentVariable("ENGLISHLEARNING_TEST_MONGODB_CONNECTION_STRING")!;
        var database = new MongoClient(connectionString).GetDatabase(databaseName);
        var settings = new MongoDbSettings
        {
            ConnectionString = connectionString, DatabaseName = databaseName,
            EnglishVietnameseCollectionName = "VocabularyEntriesEnVi_test_" + suffix,
            VietnameseEnglishCollectionName = "VocabularyEntriesViEn_test_" + suffix
        };
        // Import uses the same URI variable as a deployment job. Do not mutate process-wide environment in tests.
        var originalUri = Environment.GetEnvironmentVariable("MongoDbSettings__ConnectionString");
        Assert.True(originalUri is null || originalUri == connectionString, "Run this integration test with a matching MongoDbSettings__ConnectionString.");
        try
        {
            // Test defaults to local MongoDB. For remote test servers pass the URI through the deployment variable.
            Assert.True(originalUri is not null || connectionString is "mongodb://127.0.0.1:27017" or "mongodb://localhost:27017");
            string[] args = ["--source", path, "--apply", "true", "--database", databaseName,
                "--en-vi", settings.EnglishVietnameseCollectionName, "--vi-en", settings.VietnameseEnglishCollectionName, "--report", report];
            // Resume an interrupted import with one incomplete batch and an expired lease.
            using (var source = new SqliteDictionary(path))
            {
                await database.GetCollection<BsonDocument>(BilingualDataset.ManifestCollection).InsertOneAsync(new BsonDocument
                {
                    { "_id", BilingualDataset.Key(settings) }, { "sha256", source.Sha256 }, { "formatVersion", BilingualDataset.FormatVersion },
                    { "enVi", settings.EnglishVietnameseCollectionName }, { "viEn", settings.VietnameseEnglishCollectionName },
                    { "importedAtUtc", DateTime.UnixEpoch }, { "status", "loading" }, { "owner", "interrupted" },
                    { "leaseUntilUtc", DateTime.UtcNow.AddMinutes(-5) }
                });
                await MongoVocabularySchema.InitializeAsync(database, settings.EnglishVietnameseCollectionName, default, "en-vi");
                var partial = source.Read("en-vi", DateTime.UnixEpoch, new()).Single().ToBson();
                partial["entries"][0]["meanings"][0]["definitions"][0]["definition"] = "outdated partial batch";
                await database.GetCollection<BsonDocument>(settings.EnglishVietnameseCollectionName).InsertOneAsync(partial);
            }
            var pendingService = new BilingualVocabularyService(new BilingualDictionaryStore(database, Options.Create(settings), NullLoggerFactory.Instance));
            Assert.Equal(503, (await Assert.ThrowsAsync<VocabularyException>(() => pendingService.LookupAsync("hello", "en-vi", default))).StatusCode);
            Assert.Equal(0, await ImportProgram.Main(args));
            Assert.Equal(0, await ImportProgram.Main(args));
            Assert.Equal(1, await ImportProgram.Main([.. args, "--expected-sha256", "wrong-version"]));
            Assert.Equal(1, await database.GetCollection<BsonDocument>(settings.EnglishVietnameseCollectionName).CountDocumentsAsync(FilterDefinition<BsonDocument>.Empty));
            var store = new BilingualDictionaryStore(database, Options.Create(settings), NullLoggerFactory.Instance);
            await store.EnsureReadyAsync(default);
            var service = new BilingualVocabularyService(store);
            Assert.Equal("hoà", (await service.LookupAsync("hòa", "vi-en", default)).Word);
            Assert.Empty((await service.LookupAsync("api", "vi-en", default)).Entries[0].Meanings);

            await using var factory = new WebApplicationFactory<Program>().WithWebHostBuilder(builder => builder.UseEnvironment("Development")
                .ConfigureAppConfiguration((_, config) => config.AddInMemoryCollection(new Dictionary<string, string?>
                {
                    ["Dictionary:EnableGeminiFallback"] = "false", ["Dictionary:EnableAiPersistence"] = "false",
                    ["Jwt:SigningKey"] = TestJwt.SigningKey, ["ConnectionStrings:DefaultConnection"] = "test-only",
                    ["MongoDbSettings:EnglishVietnameseCollectionName"] = settings.EnglishVietnameseCollectionName,
                    ["MongoDbSettings:VietnameseEnglishCollectionName"] = settings.VietnameseEnglishCollectionName
                })).ConfigureServices(services =>
                {
                    services.RemoveAll<IMongoDatabase>(); services.AddSingleton(database);
                    services.RemoveAll<EnglishLearningDbContext>();
                    services.AddScoped(_ => new EnglishLearningDbContext(new DbContextOptionsBuilder<EnglishLearningDbContext>().UseInMemoryDatabase(suffix).Options));
                    services.RemoveAll<IHttpClientFactory>();
                    services.AddSingleton<IHttpClientFactory>(new AudioTestFactory((_, _) => throw new InvalidOperationException("HTTP lookup must not run.")));
                }));
            using var scope = factory.Services.CreateScope();
            var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
            db.Users.Add(new User { UserId = 1, Email = "dictionary@example.com", FullName = "Test", PasswordHash = "test" });
            await db.SaveChangesAsync();
            using var client = factory.CreateClient();
            Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/api/v1/health/dictionary")).StatusCode);
            Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/v1/vocabulary?word=hello&direction=en-vi")).StatusCode);
            client.DefaultRequestHeaders.Authorization = new("Bearer", TestJwt.Create());
            var english = await client.GetFromJsonAsync<VocabularyResponse>("/api/v1/vocabulary?word=HELLO&direction=en-vi");
            Assert.Equal("Xin chào.", english!.Entries[0].Meanings[0].Definitions[0].Definition);
            Assert.Equal("mongodb", english.Source);
            Assert.False(english.Entries[0].Meanings[0].Definitions[0].DefinitionAudio!.CanPrepare);
            var translated = await client.GetFromJsonAsync<VocabularyResponse>("/api/v1/vocabulary?word=api&direction=vi-en");
            Assert.Equal(2, translated!.Entries[0].Translations!.Length);
            Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync("/api/v1/vocabulary?word=unknown&direction=en-vi")).StatusCode);
            await database.DropCollectionAsync(settings.VietnameseEnglishCollectionName);
            // The warmed entry remains available during a storage outage. An uncached word still fails.
            Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/api/v1/vocabulary?word=hello&direction=en-vi")).StatusCode);
            Assert.Equal(HttpStatusCode.ServiceUnavailable, (await client.GetAsync("/api/v1/vocabulary?word=uncached&direction=en-vi")).StatusCode);
            Assert.Equal(HttpStatusCode.ServiceUnavailable, (await client.GetAsync("/api/v1/health/dictionary")).StatusCode);
        }
        finally
        {
            await database.DropCollectionAsync(settings.EnglishVietnameseCollectionName);
            await database.DropCollectionAsync(settings.VietnameseEnglishCollectionName);
            await database.GetCollection<BsonDocument>(BilingualDataset.ManifestCollection).DeleteOneAsync(new BsonDocument("_id", BilingualDataset.Key(settings)));
            File.Delete(path); File.Delete(report);
        }
    }
}
