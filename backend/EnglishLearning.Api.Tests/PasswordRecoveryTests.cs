using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.RegularExpressions;
using EnglishLearning.Api.Data;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace EnglishLearning.Api.Tests;

public sealed partial class AccountProfileSecurityTests
{
    private const string NewPassword = "Different-Fixture@2026";
    private readonly DirectoryInfo mailbox = Directory.CreateTempSubdirectory("lewa-reset-");
    private readonly RecoveryClock clock = new();

    private sealed class RecoveryClock : TimeProvider
    {
        public TimeSpan Advance { get; set; }
        public override DateTimeOffset GetUtcNow() => DateTimeOffset.UtcNow + Advance;
    }

    private Task<HttpResponseMessage> Forgot(string email) =>
        client.PostAsJsonAsync("/api/v1/auth/forgot-password", new { email });

    private Task<HttpResponseMessage> Reset(string token, string newPassword = NewPassword, string confirmPassword = NewPassword) =>
        client.PostAsJsonAsync("/api/v1/auth/reset-password", new { token, newPassword, confirmPassword });

    private async Task<string> ReadResetLink()
    {
        // The .eml file is delivered by the same HTML renderer as the SMTP path.
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        while (!timeout.IsCancellationRequested)
        {
            var file = mailbox.GetFiles("*.eml").SingleOrDefault();
            if (file is not null)
            {
                try
                {
                    var parts = (await File.ReadAllTextAsync(file.FullName)).Split("\r\n\r\n", 2);
                    if (parts.Length == 2 && parts[1].Length > 0)
                    {
                        Assert.Contains("To: " + Email, parts[0]);
                        var html = Encoding.UTF8.GetString(Convert.FromBase64String(parts[1]));
                        Assert.Contains("Đặt lại mật khẩu", html);
                        var match = Regex.Match(html, "href=\"https://lewa\\.example\\.invalid/reset-password#token=([A-Za-z0-9_-]+)\"");
                        Assert.True(match.Success, "The email must link to the trusted origin using a fragment.");
                        return match.Groups[1].Value;
                    }
                }
                catch (IOException) { /* .eml still being written */ }
            }
            await Task.Delay(30, timeout.Token);
        }
        throw new TimeoutException("No reset email received.");
    }

    [Fact]
    public async Task Recovery_hides_account_existence_normalizes_email_and_limits_delivery()
    {
        Assert.Equal(HttpStatusCode.BadRequest, (await Forgot("not-an-email")).StatusCode);
        using var scope = factory.Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
        var disabled = await db.Users.SingleAsync(u => u.UserId == other.UserId);
        disabled.IsActive = false;
        db.Users.Add(new() { Email = "google@example.invalid", GoogleSubject = "fixture", FullName = "Google fixture" });
        await db.SaveChangesAsync();
        foreach (var email in new[] { "unknown@example.invalid", disabled.Email, "google@example.invalid", $" {Email.ToUpperInvariant()} ", Email })
        {
            var response = await Forgot(email);
            Assert.Equal(HttpStatusCode.Accepted, response.StatusCode);
            Assert.Empty(await response.Content.ReadAsByteArrayAsync());
            Assert.True(response.Headers.CacheControl?.NoStore);
        }
        await ReadResetLink();
        Assert.Single(mailbox.GetFiles("*.eml"));
    }

    [Fact]
    public async Task Recovery_rejects_invalid_input_then_uses_link_once_and_revokes_sessions()
    {
        var login = await Login();
        Assert.Equal(HttpStatusCode.Accepted, (await Forgot(Email)).StatusCode);
        var token = await ReadResetLink();
        Assert.Equal(HttpStatusCode.BadRequest, (await Reset("not-a-token")).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await Reset(token, "short", "short")).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await Reset(token, NewPassword, "Mismatch")).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await Reset(token, Password, Password)).StatusCode);
        Assert.Equal(HttpStatusCode.OK, await Status(login.AccessToken));
        var changed = await Reset(token);
        Assert.Equal(HttpStatusCode.NoContent, changed.StatusCode);
        Assert.True(changed.Headers.CacheControl?.NoStore);
        Assert.Equal(HttpStatusCode.BadRequest, (await Reset(token, Password, Password)).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(login.AccessToken));
        Assert.Equal(HttpStatusCode.Unauthorized, await Refresh(login.RefreshToken!));
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.PostAsJsonAsync("/api/v1/auth/login", new { email = Email, password = Password })).StatusCode);
        Assert.Equal(HttpStatusCode.OK, await Status((await Login(password: NewPassword)).AccessToken));
        Assert.Equal(HttpStatusCode.OK, await Status((await Login(other.Email)).AccessToken));
    }

    [Fact]
    public async Task Recovery_never_uses_an_insecure_origin_or_reports_success_without_mail_settings()
    {
        var settings = factory.Services.GetRequiredService<IConfiguration>();
        settings["PasswordReset:PublicOrigin"] = "http://untrusted.example.invalid";
        Assert.Equal(HttpStatusCode.ServiceUnavailable, (await Forgot(Email)).StatusCode);
        settings["PasswordReset:PublicOrigin"] = "https://lewa.example.invalid";
        settings["PasswordReset:PickupDirectory"] = "";
        settings["PasswordReset:GmailAddress"] = "";
        settings["PasswordReset:AppPassword"] = "";
        Assert.Equal(HttpStatusCode.ServiceUnavailable, (await Forgot(Email)).StatusCode);
        Assert.Equal(HttpStatusCode.ServiceUnavailable, (await Forgot("unknown@example.invalid")).StatusCode);
        Assert.Empty(mailbox.GetFiles());
    }

    [Fact]
    public async Task Recovery_accepts_only_one_of_two_redemptions()
    {
        Assert.Equal(HttpStatusCode.Accepted, (await Forgot(Email)).StatusCode);
        var token = await ReadResetLink();
        var results = await Task.WhenAll(Reset(token), Reset(token, "Other-Fixture@2026", "Other-Fixture@2026"));
        Assert.Single(results, response => response.StatusCode == HttpStatusCode.NoContent);
        Assert.Single(results, response => response.StatusCode == HttpStatusCode.BadRequest);
    }

    [Fact]
    public async Task Recovery_link_is_revoked_when_password_is_changed_in_account_settings()
    {
        Assert.Equal(HttpStatusCode.Accepted, (await Forgot(Email)).StatusCode);
        var token = await ReadResetLink();
        Authorize((await Login()).AccessToken);
        var changed = await client.PostAsJsonAsync("/api/v1/auth/change-password",
            new { currentPassword = Password, newPassword = NewPassword, confirmPassword = NewPassword });
        Assert.Equal(HttpStatusCode.NoContent, changed.StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await Reset(token, Password, Password)).StatusCode);
    }

    [Fact]
    public async Task Recovery_rejects_expired_links_without_changing_password()
    {
        Assert.Equal(HttpStatusCode.Accepted, (await Forgot(Email)).StatusCode);
        var token = await ReadResetLink();
        clock.Advance = TimeSpan.FromMinutes(16);
        Assert.Equal(HttpStatusCode.BadRequest, (await Reset(token)).StatusCode);
        clock.Advance = TimeSpan.Zero;
        Assert.Equal(HttpStatusCode.OK, await Status((await Login()).AccessToken));
    }
}
