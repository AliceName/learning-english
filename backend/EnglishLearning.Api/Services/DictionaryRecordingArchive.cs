using System.Security.Cryptography;
using System.Text.Json;
using EnglishLearning.Api.Configuration;
using Microsoft.Extensions.Options;

namespace EnglishLearning.Api.Services;

// Only immutable recordings shipped with this build qualify. A word alone never selects a voice.
public sealed class DictionaryRecordingArchive
{
    private readonly Dictionary<string, (CachedDictionaryAudio Entry, byte[] Bytes)> assets = new();

    public DictionaryRecordingArchive(IOptions<DictionaryAudioSettings> settings)
    {
        var assembly = typeof(DictionaryRecordingArchive).Assembly;
        using var index = assembly.GetManifestResourceStream("Vocabulary.Audio.index.json")
            ?? throw new InvalidDataException("Missing audio index.");
        foreach (var entry in JsonSerializer.Deserialize<CachedDictionaryAudio[]>(index, JsonSerializerOptions.Web)!)
        {
            var credit = entry.Attribution;
            var reference = WikimediaAudioResolver.Identify(new(null, null, credit.SourceUrl, null));
            var url = WikimediaAudioResolver.Https(credit.FileUrl);
            if (reference?.Key != entry.Key || url is null || !WikimediaAudioResolver.AllowedDownload(url) ||
                string.IsNullOrWhiteSpace(credit.Author) || string.IsNullOrWhiteSpace(credit.LicenseName))
                throw new InvalidDataException("Invalid source or attribution for bundled audio.");
            using var stream = assembly.GetManifestResourceStream("Vocabulary.Audio." + url.Segments[^1])
                ?? throw new InvalidDataException("Missing recording.");
            if (stream.Length > settings.Value.MaxFileBytes) continue;
            var bytes = new byte[checked((int)stream.Length)];
            stream.ReadExactly(bytes);
            if (entry.SizeBytes != bytes.Length || entry.ContentHash != Convert.ToHexStringLower(SHA256.HashData(bytes)) ||
                DictionaryAudioDownload.Detect(bytes) != (entry.Extension, entry.ContentType))
                throw new InvalidDataException("Invalid bundled recording.");
            assets.Add(entry.Key, (entry, bytes));
        }
    }

    public CachedDictionaryAudio? Find(string key) => assets.TryGetValue(key, out var item) ? item.Entry : null;
    public DictionaryAudioPlayback? Open(CachedDictionaryAudio entry)
    {
        if (!assets.TryGetValue(entry.Key, out var item) || item.Entry.ContentHash != entry.ContentHash) return null;
        return new(new MemoryStream(item.Bytes, false), entry.ContentType, entry.SizeBytes, EnableRangeProcessing: true);
    }
}
