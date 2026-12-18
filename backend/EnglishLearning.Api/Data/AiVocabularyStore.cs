using System.Text.Json;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Documents;
using EnglishLearning.Api.Services;
using Microsoft.Extensions.Options;
using MongoDB.Bson;
using MongoDB.Driver;

namespace EnglishLearning.Api.Data;

public interface IAiVocabularyStore
{
    Task<VocabularyResponse?> ReadAsync(string word, string direction, CancellationToken token);
    Task SaveAsync(BsonDocument document, CancellationToken token);
    Task<bool> ReportAsync(string key, CancellationToken token);
}

public sealed class AiVocabularyStore(IMongoDatabase database, IOptions<DictionarySettings> options) : IAiVocabularyStore
{
    private readonly string name = options.Value.AiCollectionName;
    private IMongoCollection<BsonDocument> Collection => database.GetCollection<BsonDocument>(name);
    private const string Schema = """
    {
      "bsonType":"object", "additionalProperties":false,
      "required":["_id","language","targetLanguage","normalizedWord","entries","provider","model","schemaVersion","isActive","isVerified","reportCount","createdAtUtc","updatedAtUtc"],
      "properties":{
        "_id":{"bsonType":"string","pattern":"^(en-en|en-vi|vi-en):.{1,100}$"},
        "language":{"enum":["en","vi"]}, "targetLanguage":{"enum":["en","vi"]},
        "normalizedWord":{"bsonType":"string","minLength":1,"maxLength":100},
        "entries":{"bsonType":"array","minItems":1,"items":{"bsonType":"object","required":["word","meanings"],
          "properties":{"word":{"bsonType":"string"},"meanings":{"bsonType":"array","minItems":1,
          "items":{"bsonType":"object","required":["partOfSpeech","definitions"],"properties":{
          "partOfSpeech":{"bsonType":"string"},"definitions":{"bsonType":"array","minItems":1,
          "items":{"bsonType":"object","required":["definition","definitionLanguage"],"properties":{
          "definition":{"bsonType":"string","minLength":1,"maxLength":500},"definitionLanguage":{"enum":["vi","en"]}}}}}}}}}},
        "provider":{"enum":["gemini"]},"model":{"bsonType":"string","minLength":1},
        "schemaVersion":{"enum":[1]},"isActive":{"bsonType":"bool"},"isVerified":{"bsonType":"bool"},
        "reportCount":{"bsonType":"int","minimum":0},"createdAtUtc":{"bsonType":"date"},"updatedAtUtc":{"bsonType":"date"}
      }
    }
    """;
    public static BsonDocument Validator() => new() {
        { "$jsonSchema", BsonDocument.Parse(Schema) },
        { "$expr", BsonDocument.Parse("""{"$eq":["$_id",{"$concat":["$language","-","$targetLanguage",":","$normalizedWord"]}]}""") }
    };

    public async Task InitializeAsync(CancellationToken token)
    {
        using var cursor = await database.ListCollectionsAsync(new() { Filter = new BsonDocument("name", name) }, token);
        var existing = await cursor.FirstOrDefaultAsync(token);
        if (existing is null)
            await database.CreateCollectionAsync(name, new CreateCollectionOptions<BsonDocument> { Validator = Validator() }, token);
        else if (!existing["options"].AsBsonDocument.TryGetValue("validator", out var validator) || !validator.Equals(Validator()))
            throw new InvalidOperationException("Collection AI hiện có dùng validator khác. Hãy kiểm tra trước khi cập nhật.");
    }

    public static BsonDocument Document(VocabularyResponse result, string model) => new()
    {
        { "_id", $"{result.Direction}:{result.Word}" }, { "language", result.Language },
        { "targetLanguage", result.DefinitionLanguage }, { "normalizedWord", result.Word },
        { "entries", MongoDB.Bson.Serialization.BsonSerializer.Deserialize<BsonArray>(JsonSerializer.Serialize(result.Entries, JsonSerializerOptions.Web)) },
        { "provider", "gemini" }, { "model", model }, { "schemaVersion", 1 }, { "isVerified", false },
        { "isActive", true }, { "reportCount", 0 }, { "createdAtUtc", result.FetchedAtUtc }, { "updatedAtUtc", result.FetchedAtUtc }
    };

    public async Task<VocabularyResponse?> ReadAsync(string word, string direction, CancellationToken token)
    {
        var doc = await Collection.Find(new BsonDocument("_id", $"{direction}:{word}")).FirstOrDefaultAsync(token);
        if (doc is null) return null;
        if (!doc.GetValue("isActive", false).ToBoolean())
            throw new VocabularyException(404, "ai_entry_hidden", "Nghĩa này đang được kiểm duyệt.");
        var target = VocabularyWord.DefinitionLanguage(direction);
        if (doc["targetLanguage"] != target || doc["normalizedWord"] != word || doc["language"] != VocabularyWord.Language(direction)
            || doc["provider"] != "gemini" || doc["schemaVersion"] != 1) throw new FormatException();
        var entries = VocabularyPayload.FromBson(doc["entries"].AsBsonArray).Entries;
        if (entries.Any(entry => entry.Word != word || entry.Meanings.SelectMany(m => m.Definitions).Any(d => d.DefinitionLanguage != target)))
            throw new FormatException();
        return new(word, VocabularyWord.Language(direction), "mongodb", true, doc["updatedAtUtc"].ToUniversalTime(),
            entries, direction, target, "gemini");
    }

    public async Task SaveAsync(BsonDocument document, CancellationToken token)
    {
        var id = document["_id"];
        var fields = document.DeepClone().AsBsonDocument;
        fields.Remove("_id");
        try
        {
            var result = await Collection.UpdateOneAsync(new BsonDocument("_id", id), new BsonDocument("$setOnInsert", fields),
                new UpdateOptions { IsUpsert = true }, token);
            if (!result.IsAcknowledged) throw new InvalidOperationException();
        }
        catch (MongoWriteException e) when (e.WriteError.Category == ServerErrorCategory.DuplicateKey) { }
    }

    public async Task<bool> ReportAsync(string key, CancellationToken token)
    {
        var update = Builders<BsonDocument>.Update.Inc("reportCount", 1).CurrentDate("updatedAtUtc");
        var result = await Collection.UpdateOneAsync(new BsonDocument { { "_id", key }, { "isActive", true } }, update, cancellationToken: token);
        return result.MatchedCount == 1;
    }
}
