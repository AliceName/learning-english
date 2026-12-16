using System.Text.Json;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Documents;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.Options;

namespace EnglishLearning.Api.Services;

/// <summary>Reads the official Minhqnd v2.0.0 CC BY-SA snapshot, when installed.</summary>
public sealed class OfflineBilingualDictionary(IHostEnvironment environment, IOptions<MinhqndDictionarySettings> settings,
    ILogger<OfflineBilingualDictionary> logger)
{
    public async Task<VocabularyPayload?> FindAsync(string word, string direction, CancellationToken token)
    {
        var configuredPath = settings.Value.OfflineDatabasePath;
        if (string.IsNullOrWhiteSpace(configuredPath)) return null;
        var path = Path.GetFullPath(configuredPath, environment.ContentRootPath);
        if (!File.Exists(path)) return null;

        var language = VocabularyWord.Language(direction);
        var definitionLanguage = VocabularyWord.DefinitionLanguage(direction);
        var connectionString = new SqliteConnectionStringBuilder
        {
            DataSource = path,
            Mode = SqliteOpenMode.ReadOnly,
            Pooling = false,
            DefaultTimeout = 3
        }.ToString();
        await using var connection = new SqliteConnection(connectionString);
        try
        {
            await connection.OpenAsync(token);
            var definitions = await ReadRowsAsync(connection, """
                SELECT w.id, d.definition, d.pos, d.sub_pos, wd.example, s.name
                FROM words w
                JOIN word_definitions wd ON wd.word_id = w.id
                JOIN definitions d ON d.id = wd.definition_id
                LEFT JOIN sources s ON s.id = wd.source_id
                WHERE w.word = $word AND w.lang_code = $language AND d.definition_lang = $definitionLanguage
                  AND length(trim(d.definition)) > 0
                ORDER BY wd.id
                LIMIT 64
                """, reader => new
                {
                    id = reader.GetInt64(0), definition = reader.GetString(1), pos = Text(reader, 2),
                    sub_pos = Text(reader, 3), example = Text(reader, 4), source = Text(reader, 5),
                    definition_lang = definitionLanguage
                }, token, ("$word", word), ("$language", language), ("$definitionLanguage", definitionLanguage));
            if (definitions.Count == 0) return null;
            var wordId = definitions[0].id; // The snapshot indexes (word, lang_code) as unique.
            var pronunciations = await ReadRowsAsync(connection, """
                SELECT ipa, region FROM pronunciations WHERE word_id = $id ORDER BY id LIMIT 24
                """, reader => new { ipa = reader.GetString(0), region = Text(reader, 1) }, token, ("$id", wordId));
            var relations = await ReadRowsAsync(connection, """
                SELECT related_word, relation_type FROM word_relations WHERE word_id = $id ORDER BY id LIMIT 40
                """, reader => new { related_word = reader.GetString(0), relation_type = reader.GetString(1) }, token, ("$id", wordId));

            var payload = JsonSerializer.SerializeToUtf8Bytes(new
            {
                exists = true,
                word,
                results = new[] { new { lang_code = language, meanings = definitions, pronunciations, relations } }
            });
            if (payload.Length > settings.Value.MaxResponseBytes) return null;
            return MinhqndDictionaryClient.Map(payload, direction, fromOfflineSnapshot: true);
        }
        catch (SqliteException error) when (!token.IsCancellationRequested)
        {
            logger.LogWarning("Offline dictionary could not be read (SQLite {Code}). Trying the online source.", error.SqliteErrorCode);
            return null;
        }
    }

    private static async Task<List<T>> ReadRowsAsync<T>(SqliteConnection connection, string sql, Func<SqliteDataReader, T> map,
        CancellationToken token, params (string Name, object Value)[] parameters)
    {
        await using var command = connection.CreateCommand();
        command.CommandText = sql;
        foreach (var (name, value) in parameters) command.Parameters.AddWithValue(name, value);
        await using var reader = await command.ExecuteReaderAsync(token);
        var rows = new List<T>();
        while (await reader.ReadAsync(token)) rows.Add(map(reader));
        return rows;
    }

    private static string? Text(SqliteDataReader reader, int index) => reader.IsDBNull(index) ? null : reader.GetString(index);
}
