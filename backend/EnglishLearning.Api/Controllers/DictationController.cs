using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text.RegularExpressions;
using EnglishLearning.Api.Authentication;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using EnglishLearning.Api.Services;
using EnglishLearning.Api.Services.CloudinaryMedia;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Controllers;

public sealed record DictationAttemptRequest(string SentenceId, int CorrectWords, int TotalWords);
public sealed record DictationLevelProgress(string Level, int Available, int Practised, int Perfect, int Attempts);
public sealed record DictationAudioRequest(string AudioUrl);
/// <summary><c>Urls</c>: voice → stored media URL, so another environment that shares the media storage can link the same files.</summary>
public sealed record DictationAdminSentence(string Id, string Level, string Text, string[] Voices, IReadOnlyDictionary<string, string> Urls);

/// <summary>
/// Dictation practice: sentences by CEFR level (CEFR-SP file), the learner's checked sentences (DictationAttempts)
/// and pre-generated audio (DictationAudio, files in the course media storage).
/// </summary>
[ApiController]
[Route("api/v1")]
[Tags("Dictation")]
public sealed partial class DictationController(DictationLibrary library, EnglishLearningDbContext db, IMediaStorage storage,
    TimeProvider time, ILogger<DictationController> logger, SentenceBuilderLibrary? builder = null) : ControllerBase
{
    public static readonly string[] Voices = ["us", "gb"];

    /// <summary>Signed-in learners get sentences they have not tried first, then ones they have not yet typed perfectly.</summary>
    [AllowAnonymous, HttpGet("dictation/sentences")]
    public async Task<IActionResult> Sentences([FromQuery] string level = "A2", [FromQuery] int count = 10, CancellationToken ct = default)
    {
        Response.Headers.CacheControl = "private, no-store";
        if (!DictationLibrary.Levels.Contains(level)) return BadRequest(new { detail = "Cấp độ phải là A1, A2, B1, B2 hoặc C1." });
        try
        {
            Func<DictationEntry, int>? rank = null;
            if (UserId() is int userId)
            {
                var done = await db.DictationAttempts.AsNoTracking().Where(item => item.UserId == userId && item.CefrLevel == level)
                    .Select(item => new { item.SentenceHash, Perfect = item.CorrectWords == item.TotalWords }).ToListAsync(ct);
                var state = done.GroupBy(item => Convert.ToHexStringLower(item.SentenceHash))
                    .ToDictionary(group => group.Key, group => group.Any(item => item.Perfect) ? 2 : 1);
                rank = entry => state.GetValueOrDefault(entry.Id);
            }
            var picked = library.Pick(level, count, rank);
            var voices = await VoicesAsync(ct);
            return Ok(new DictationSet(level, library.Available(level),
                [.. picked.Select(item => new DictationSentence(item.Id, item.Text, voices.GetValueOrDefault(item.Id) ?? []))], DictationLibrary.Source));
        }
        catch (Exception e) when (e is IOException or System.Text.Json.JsonException or InvalidOperationException or KeyNotFoundException)
        { return Problem(statusCode: 503, title: "Chưa tải được kho câu chép chính tả."); }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { return StatusCode(499); }
        catch (SqlException error)
        {
            logger.LogError(error, "Dictation sentences failed.");
            return Problem(statusCode: 503, title: "Chưa tải được câu chép chính tả. Vui lòng thử lại.");
        }
    }

    [AllowAnonymous, HttpGet("dictation/levels")]
    public IActionResult Levels()
    {
        try { return Ok(library.Counts()); }
        catch (Exception e) when (e is IOException or System.Text.Json.JsonException or InvalidOperationException or KeyNotFoundException)
        { return Problem(statusCode: 503, title: "Chưa tải được kho câu chép chính tả."); }
    }

    /// <summary>Records one checked sentence. The level comes from the sentence library, never from the browser.</summary>
    [Authorize, HttpPost("dictation/attempts"), LearningActivity(LearningKind.Listening)]
    public Task<IActionResult> Attempt(DictationAttemptRequest request, CancellationToken ct) => WithUser(async userId =>
    {
        var entry = library.Find(request.SentenceId ?? "");
        if (entry is null) return Problem(statusCode: 404, title: "Không tìm thấy câu chép chính tả.");
        if (request.TotalWords != DictationLibrary.WordCount(entry.Text) || request.CorrectWords < 0 || request.CorrectWords > request.TotalWords)
            return Problem(statusCode: 400, title: "Số từ đúng không hợp lệ.");
        db.DictationAttempts.Add(new DictationAttempt { UserId = userId, CefrLevel = entry.Level, SentenceHash = entry.Hash,
            CorrectWords = request.CorrectWords, TotalWords = request.TotalWords, SubmittedAtUtc = time.GetUtcNow().UtcDateTime });
        await db.SaveChangesAsync(ct);
        return Ok(await ProgressAsync(userId, ct));
    }, ct);

    [Authorize, HttpGet("dictation/progress")]
    public Task<IActionResult> Progress(CancellationToken ct) => WithUser(async userId => Ok(await ProgressAsync(userId, ct)), ct);

    /// <summary>Streams the stored audio of a sentence. 404 means the page should fall back to the browser voice.</summary>
    [Authorize, HttpGet("dictation/audio/{sentenceId}")]
    public Task<IActionResult> Audio(string sentenceId, [FromQuery] string voice, CancellationToken ct) => WithUser(async _ =>
    {
        var hash = AudioHash(sentenceId);
        if (hash is null || !Voices.Contains(voice)) return NotFound();
        var url = await db.DictationAudio.AsNoTracking().Where(item => item.SentenceHash == hash && item.Voice == voice)
            .Select(item => item.AudioUrl).SingleOrDefaultAsync(ct);
        if (url is null) return NotFound();
        var read = await storage.OpenAsync(url["/api/media/".Length..], Request.Headers.Range.ToString(), ct);
        if (read is null) return NotFound();
        // Sentence audio never changes for the same text and voice; let the browser keep it for a day.
        Response.Headers.CacheControl = "private, max-age=86400";
        Response.Headers.XContentTypeOptions = "nosniff";
        Response.Headers.AcceptRanges = "bytes";
        Response.StatusCode = read.Status;
        Response.ContentLength = read.Length;
        if (read.ContentRange is not null) Response.Headers.ContentRange = read.ContentRange;
        if (read.Status == 416) { await read.DisposeAsync(); return new EmptyResult(); }
        return File(read.Body, read.ContentType, enableRangeProcessing: read.EnableRangeProcessing);
    }, ct, cache: false);

    /// <summary>Every sentence with the voices and audio URLs it already has, for the audio import script.</summary>
    [Authorize(Roles = UserRoles.Admin), HttpGet("admin/dictation/sentences")]
    public Task<IActionResult> AdminSentences(CancellationToken ct) => WithUser(async _ =>
    {
        var entries = library.All().Select(item => (item.Id, item.Level, item.Text)).ToList();
        var known = entries.Select(item => item.Id).ToHashSet(StringComparer.Ordinal);
        // Words, chunks and sentences of the sentence builder share this audio store (same id: SHA-256 of the text).
        entries.AddRange((builder?.AudioTexts ?? new Dictionary<string, (string, string)>())
            .Where(pair => known.Add(pair.Key)).Select(pair => (pair.Key, pair.Value.Level, pair.Value.Text)));
        var rows = await db.DictationAudio.AsNoTracking().Select(item => new { item.SentenceHash, item.Voice, item.AudioUrl }).ToListAsync(ct);
        var urls = rows.GroupBy(row => Convert.ToHexStringLower(row.SentenceHash))
            .ToDictionary(group => group.Key, group => group.ToDictionary(row => row.Voice, row => row.AudioUrl, StringComparer.Ordinal));
        return Ok(entries.Select(item => urls.TryGetValue(item.Id, out var mine)
            ? new DictationAdminSentence(item.Id, item.Level, item.Text, [.. mine.Keys.Order(StringComparer.Ordinal)], mine)
            : new DictationAdminSentence(item.Id, item.Level, item.Text, [], new Dictionary<string, string>())));
    }, ct, admin: true);

    /// <summary>Links an uploaded file (POST admin/uploads, kind=audio) to a sentence and voice; replaces an earlier link.</summary>
    [Authorize(Roles = UserRoles.Admin), HttpPut("admin/dictation/audio/{sentenceId}/{voice}")]
    public Task<IActionResult> SetAudio(string sentenceId, string voice, DictationAudioRequest request, CancellationToken ct) => WithUser(async _ =>
    {
        var hash = AudioHash(sentenceId);
        if (hash is null) return Problem(statusCode: 404, title: "Không tìm thấy câu chép chính tả.");
        if (!Voices.Contains(voice)) return Problem(statusCode: 400, title: "Giọng phải là us hoặc gb.");
        if (request.AudioUrl is not { } url || !MediaAudioUrl().IsMatch(url) || !await storage.ExistsAsync(url, "audio/", ct))
            return Problem(statusCode: 400, title: "Audio phải là tệp đã tải lên kho media.");
        var row = await db.DictationAudio.SingleOrDefaultAsync(item => item.SentenceHash == hash && item.Voice == voice, ct);
        if (row is null) db.DictationAudio.Add(new DictationAudio { SentenceHash = hash, Voice = voice, AudioUrl = url, CreatedAtUtc = time.GetUtcNow().UtcDateTime });
        else { row.AudioUrl = url; row.CreatedAtUtc = time.GetUtcNow().UtcDateTime; }
        await db.SaveChangesAsync(ct);
        return NoContent();
    }, ct, admin: true);

    private async Task<DictationLevelProgress[]> ProgressAsync(int userId, CancellationToken ct)
    {
        // Grouped in memory: binary keys group by value everywhere, and one learner's attempts stay small.
        var attempts = await db.DictationAttempts.AsNoTracking().Where(item => item.UserId == userId)
            .Select(item => new { item.CefrLevel, item.SentenceHash, Perfect = item.CorrectWords == item.TotalWords }).ToListAsync(ct);
        // Only dictation sentences: sentence-builder items share the attempts table.
        var rows = attempts.Select(item => (item.CefrLevel, Id: Convert.ToHexStringLower(item.SentenceHash), item.Perfect))
            .Where(item => library.Find(item.Id) is not null).GroupBy(item => (item.CefrLevel, item.Id))
            .Select(group => new { group.Key.CefrLevel, Attempts = group.Count(), Perfect = group.Any(item => item.Perfect) }).ToList();
        return [.. DictationLibrary.Levels.Select(level =>
        {
            var mine = rows.Where(row => row.CefrLevel == level).ToArray();
            return new DictationLevelProgress(level, library.Available(level), mine.Length, mine.Count(row => row.Perfect), mine.Sum(row => row.Attempts));
        })];
    }

    /// <summary>Sentence id → voices with stored audio. At most two rows per sentence, so the whole table is read.</summary>
    private async Task<Dictionary<string, string[]>> VoicesAsync(CancellationToken ct)
    {
        var rows = await db.DictationAudio.AsNoTracking().Select(item => new { item.SentenceHash, item.Voice }).ToListAsync(ct);
        return rows.GroupBy(row => Convert.ToHexStringLower(row.SentenceHash))
            .ToDictionary(group => group.Key, group => group.Select(row => row.Voice).Order(StringComparer.Ordinal).ToArray());
    }

    /// <summary>Dictation sentence or sentence-builder text with this audio id.</summary>
    private byte[]? AudioHash(string id) => library.Find(id)?.Hash
        ?? (builder?.AudioTexts.TryGetValue(id, out var text) == true ? DictationLibrary.Hash(text.Text) : null);

    private int? UserId() => int.TryParse(User.FindFirstValue(JwtRegisteredClaimNames.Sub), out var id) && id > 0 ? id : null;

    private async Task<IActionResult> WithUser(Func<int, Task<IActionResult>> action, CancellationToken ct, bool admin = false, bool cache = true)
    {
        if (cache) Response.Headers.CacheControl = "private, no-store";
        if (UserId() is not int userId) return Unauthorized();
        try
        {
            var user = await db.Users.AsNoTracking().Where(item => item.UserId == userId && item.IsActive).Select(item => new { item.Role }).SingleOrDefaultAsync(ct);
            if (user is null) return Unauthorized();
            if (admin && user.Role != UserRoles.Admin) return Forbid();
            return await action(userId);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { return StatusCode(499); }
        catch (CloudMediaException error)
        {
            if (error.RetryAfterSeconds is int seconds) Response.Headers.RetryAfter = seconds.ToString(System.Globalization.CultureInfo.InvariantCulture);
            return Problem(statusCode: error.Status, title: "Kho âm thanh tạm thời chưa sẵn sàng.");
        }
        catch (Exception error) when (error is SqlException or DbUpdateException or IOException or System.Text.Json.JsonException
            or InvalidOperationException or OperationCanceledException)
        {
            logger.LogError(error, "Dictation request failed.");
            return Problem(statusCode: 503, title: "Chưa thể xử lý chép chính tả. Vui lòng thử lại.");
        }
    }

    [GeneratedRegex("^/api/media/[a-f0-9]{32}\\.mp3$", RegexOptions.CultureInvariant)]
    private static partial Regex MediaAudioUrl();
}
