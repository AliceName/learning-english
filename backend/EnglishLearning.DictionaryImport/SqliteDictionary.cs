using System.Security.Cryptography;
using System.Text.Json;
using EnglishLearning.Api.Documents;
using EnglishLearning.Api.Services;
using Microsoft.Data.Sqlite;
using MongoDB.Bson;

namespace EnglishLearning.DictionaryImport;

public sealed class ImportCounts
{
    public int SourceWords { get; set; }
    public int InvalidWords { get; set; }
    public int MergedWords { get; set; }
    public int Documents { get; set; }
    public int WithDefinitions { get; set; }
    public int TranslationOnly { get; set; }
    public int WithoutTarget { get; set; }
    public int InvalidLinks { get; set; }
    public long BsonBytes { get; set; }
    public List<string> InvalidWordExamples { get; } = [];
    public List<string> MergedKeys { get; } = [];
}

public sealed class SqliteDictionary : IDisposable
{
    public const string LicenseUrl = "https://creativecommons.org/licenses/by-sa/4.0/";
    private readonly SqliteConnection connection;
    private readonly SqliteCommand meanings;
    private readonly SqliteCommand phonetics;
    private readonly SqliteCommand translations;
    private readonly SqliteCommand relations;
    public string Sha256 { get; }
    private static readonly Dictionary<string, string> PartsOfSpeech = new()
    {
        ["A"] = "Tính từ", ["C"] = "Liên từ", ["D"] = "Phó từ", ["E"] = "Giới từ",
        ["I"] = "Tình thái từ", ["M"] = "Lượng từ", ["N"] = "Danh từ", ["O"] = "Thán từ",
        ["P"] = "Đại từ", ["R"] = "Trạng từ", ["S"] = "Từ đặc biệt", ["V"] = "Động từ",
        ["X"] = "Từ phụ trợ / khác", ["Z"] = "Hậu tố"
    };

    public SqliteDictionary(string path)
    {
        // Keep the source locked against replacement/writes while hashing and reading.
        source = new FileStream(Path.GetFullPath(path), FileMode.Open, FileAccess.Read, FileShare.Read);
        Sha256 = Convert.ToHexStringLower(SHA256.HashData(source));
        connection = new(new SqliteConnectionStringBuilder
        {
            DataSource = Path.GetFullPath(path), Mode = SqliteOpenMode.ReadOnly, Pooling = false
        }.ToString());
        connection.Open();
        using var check = connection.CreateCommand();
        check.CommandText = "PRAGMA quick_check";
        if ((string?)check.ExecuteScalar() != "ok") throw new InvalidOperationException("SQLite quick_check failed.");
        meanings = Command("""
            SELECT d.definition, d.pos, d.sub_pos, wd.example, s.name, d.links
            FROM word_definitions wd JOIN definitions d ON d.id = wd.definition_id
            LEFT JOIN sources s ON s.id = wd.source_id
            WHERE wd.word_id = $id AND d.definition_lang = $target AND length(trim(d.definition)) > 0
            ORDER BY wd.id
            """, true);
        phonetics = Command("SELECT ipa, region FROM pronunciations WHERE word_id = $id ORDER BY id");
        translations = Command("SELECT translation FROM translations WHERE word_id = $id AND lang_code = $target AND length(trim(translation)) > 0 ORDER BY id", true);
        relations = Command("SELECT related_word, relation_type FROM word_relations WHERE word_id = $id ORDER BY id");
    }

    private readonly FileStream source;
    private SqliteCommand Command(string sql, bool target = false)
    {
        var command = connection.CreateCommand();
        command.CommandText = sql;
        command.Parameters.AddWithValue("$id", 0);
        if (target) command.Parameters.AddWithValue("$target", "");
        command.Prepare();
        return command;
    }

    public IEnumerable<VocabularyEntryDocument> Read(string direction, DateTime importedAt, ImportCounts counts)
    {
        var target = VocabularyWord.DefinitionLanguage(direction);
        var groups = new SortedDictionary<string, List<long>>(StringComparer.Ordinal);
        using (var command = connection.CreateCommand())
        {
            command.CommandText = "SELECT id, word FROM words WHERE lang_code = $lang ORDER BY id";
            command.Parameters.AddWithValue("$lang", VocabularyWord.Language(direction));
            using var reader = command.ExecuteReader();
            while (reader.Read())
            {
                counts.SourceWords++;
                if (!VocabularyWord.TryNormalize(reader.GetString(1), direction, out var word))
                {
                    counts.InvalidWords++;
                    if (counts.InvalidWordExamples.Count < 20) counts.InvalidWordExamples.Add(reader.GetString(1));
                    continue;
                }
                if (!groups.TryGetValue(word, out var ids)) groups[word] = ids = [];
                else
                {
                    counts.MergedWords++;
                    if (counts.MergedKeys.Count < 20) counts.MergedKeys.Add(word);
                }
                ids.Add(reader.GetInt64(0));
            }
        }
        foreach (var (word, ids) in groups)
        {
            var definitions = new Dictionary<string, BsonArray>();
            var pronunciationItems = new BsonArray();
            var translationItems = new BsonArray();
            var synonyms = new BsonArray();
            var antonyms = new BsonArray();
            foreach (var id in ids)
            {
                meanings.Parameters["$id"].Value = id;
                meanings.Parameters["$target"].Value = target;
                using (var rows = meanings.ExecuteReader())
                {
                    while (rows.Read())
                    {
                        var pos = Text(rows, 1);
                        var label = pos is null ? "Chưa phân loại" : PartsOfSpeech.GetValueOrDefault(pos, pos);
                        if (!definitions.TryGetValue(label, out var items)) definitions[label] = items = [];
                        var definition = new BsonDocument
                        {
                            { "definition", rows.GetString(0).Trim() }, { "example", Value(Text(rows, 3)) },
                            { "synonyms", new BsonArray() }, { "antonyms", new BsonArray() },
                            { "definitionLanguage", target },
                            { "sourceMetadata", new BsonDocument
                                {
                                    { "provider", "minhqnd" }, { "sourceName", Value(Text(rows, 4)) },
                                    { "sourceUrl", "https://dict.minhqnd.com/" }, { "license", License() },
                                    { "originalPartOfSpeech", Value(pos) }, { "subPartOfSpeech", Value(Text(rows, 2)) },
                                    { "links", Links(Text(rows, 5), counts) }
                                }
                            }
                        };
                        if (!items.Contains(definition)) items.Add(definition);
                    }
                }
                phonetics.Parameters["$id"].Value = id;
                using (var rows = phonetics.ExecuteReader())
                    while (rows.Read())
                    {
                        var item = new BsonDocument { { "text", rows.GetString(0) }, { "region", Value(Text(rows, 1)) },
                            { "audio", BsonNull.Value }, { "sourceUrl", BsonNull.Value }, { "license", BsonNull.Value } };
                        if (!pronunciationItems.Contains(item)) pronunciationItems.Add(item);
                    }
                translations.Parameters["$id"].Value = id;
                translations.Parameters["$target"].Value = target;
                using (var rows = translations.ExecuteReader())
                    while (rows.Read())
                    {
                        var item = new BsonDocument { { "language", target }, { "text", rows.GetString(0).Trim() } };
                        if (!translationItems.Contains(item)) translationItems.Add(item);
                    }
                relations.Parameters["$id"].Value = id;
                using (var rows = relations.ExecuteReader())
                    while (rows.Read())
                    {
                        var items = rows.GetString(1) switch { "s" => synonyms, "a" => antonyms, _ => null };
                        var related = rows.GetString(0);
                        if (items is not null && !items.Contains(related)) items.Add(related);
                    }
            }
            var meaningItems = new BsonArray(definitions.Select(pair => new BsonDocument
            {
                { "partOfSpeech", pair.Key }, { "definitions", pair.Value }, { "synonyms", synonyms }, { "antonyms", antonyms }
            }));
            var entries = new BsonArray { new BsonDocument
            {
                { "word", word }, { "meanings", meaningItems }, { "translations", translationItems },
                { "phonetic", pronunciationItems.Count > 0 ? pronunciationItems[0]["text"] : BsonNull.Value },
                { "phonetics", pronunciationItems }, { "license", License() },
                { "sourceUrls", new BsonArray { "https://dict.minhqnd.com/" } }
            }};
            var document = new VocabularyEntryDocument(word, VocabularyPayload.FromBson(entries, true), importedAt, direction);
            var bson = document.ToBson();
            var size = bson.ToBson().Length;
            if (size >= 16 * 1024 * 1024 || VocabularyEntryDocument.Read(bson, document.Id, direction) is null)
                throw new InvalidOperationException("Mapped document failed validation for " + document.Id);
            counts.Documents++;
            counts.BsonBytes += size;
            if (meaningItems.Count > 0) counts.WithDefinitions++;
            else if (translationItems.Count > 0) counts.TranslationOnly++;
            else counts.WithoutTarget++;
            yield return document;
        }
    }

    private static string? Text(SqliteDataReader reader, int ordinal) => reader.IsDBNull(ordinal) ? null : reader.GetString(ordinal);
    private static BsonValue Value(string? value) => value is null ? BsonNull.Value : new BsonString(value);
    private static BsonDocument License() => new() { { "name", "CC BY-SA 4.0" }, { "url", LicenseUrl } };
    private static BsonArray Links(string? json, ImportCounts counts)
    {
        if (string.IsNullOrWhiteSpace(json)) return [];
        try
        {
            var strings = JsonSerializer.Deserialize<string[]>(json) ?? [];
            return new BsonArray(strings.Where(value => !string.IsNullOrWhiteSpace(value)).Distinct());
        }
        catch (JsonException) { counts.InvalidLinks++; return []; }
    }

    public void Dispose()
    {
        meanings.Dispose(); phonetics.Dispose(); translations.Dispose(); relations.Dispose();
        connection.Dispose(); source.Dispose();
    }
}
