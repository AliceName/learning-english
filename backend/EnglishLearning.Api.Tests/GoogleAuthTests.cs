using System.IdentityModel.Tokens.Jwt;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Security.Claims;
using System.Security.Cryptography;
using EnglishLearning.Api.Authentication;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using Google.Apis.Http;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.IdentityModel.Tokens;

namespace EnglishLearning.Api.Tests;

public sealed class PasswordLoginMappingTests
{
    [Theory]
    [InlineData("Off", false)]
    [InlineData("Link", true)]
    public async Task Development_login_only_queries_the_Google_column_when_enabled(string mode, bool mapsGoogle)
    {
        await using var server = new WebApplicationFactory<Program>().WithWebHostBuilder(builder =>
            builder.UseEnvironment("Development").ConfigureAppConfiguration((_, config) =>
                config.AddInMemoryCollection(new Dictionary<string, string?>
                {
                    ["Jwt:SigningKey"] = TestJwt.SigningKey,
                    ["Cloudinary:Enabled"] = "false",
                    ["ConnectionStrings:DefaultConnection"] = "Server=localhost;Database=QueryOnly;Integrated Security=True",
                    ["GoogleAuth:ClientId"] = "123456-web.apps.googleusercontent.com",
                    ["GoogleAuth:Mode"] = mode
                })));
        using var scope = server.Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
        var query = db.Users.Where(u => u.Email == "learner@example.invalid").ToQueryString();
        Assert.Contains("[PasswordHash]", query);
        Assert.Contains("[AuthVersion]", query);
        Assert.Equal(mapsGoogle, query.Contains("[GoogleSubject]"));
    }
}

public sealed class GoogleAuthTests : IAsyncLifetime
{
    private const string ClientId = "123456-web.apps.googleusercontent.com";
    private const string Email = "student@example.invalid";
    private const string Password = "TestPassword123!";
    private const string SignIn = "/api/v1/auth/google";
    private const string Account = "/api/v1/account/google";
    private WebApplicationFactory<Program> factory = null!;
    private HttpClient client = null!;
    private IConfiguration config = null!;
    // Use the actual Google token validator against an offline key. Its certificate cache is process-wide.
    private static readonly RSA Key = RSA.Create(2048);

    private sealed class Certificates : HttpMessageHandler, Google.Apis.Http.IHttpClientFactory
    {
        public ConfigurableHttpClient CreateHttpClient(CreateHttpClientArgs args) =>
            new(new ConfigurableMessageHandler(this) { FollowRedirect = false }, false);

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            var rsa = Key.ExportParameters(false);
            var result = new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = JsonContent.Create(new { keys = new[] { new { kty = "RSA", kid = "test", alg = "RS256", use = "sig",
                    n = Base64UrlEncoder.Encode(rsa.Modulus!), e = Base64UrlEncoder.Encode(rsa.Exponent!) } } })
            };
            result.Headers.CacheControl = new CacheControlHeaderValue { MaxAge = TimeSpan.FromHours(1) };
            return Task.FromResult(result);
        }
    }

    private static string Token(string nonce, string subject = "ExactSubject", string email = Email, bool verified = true,
        string audience = ClientId, string issuer = "https://accounts.google.com", int age = 0, RSA? signer = null)
    {
        var issued = DateTime.UtcNow.AddSeconds(-age);
        var token = new JwtSecurityToken(issuer, audience, [
            new Claim("sub", subject), new Claim("nonce", nonce), new Claim("email", email),
            new Claim("email_verified", verified.ToString().ToLowerInvariant(), ClaimValueTypes.Boolean),
            new Claim("iat", new DateTimeOffset(issued).ToUnixTimeSeconds().ToString(), ClaimValueTypes.Integer64)
        ], expires: issued.AddHours(1), signingCredentials: new SigningCredentials(
            new RsaSecurityKey(signer ?? Key) { KeyId = "test" }, SecurityAlgorithms.RsaSha256));
        return new JwtSecurityTokenHandler().WriteToken(token);
    }

    public async Task InitializeAsync()
    {
        var database = Guid.NewGuid().ToString();
        factory = new WebApplicationFactory<Program>().WithWebHostBuilder(builder => builder.UseEnvironment("Development")
            .ConfigureAppConfiguration((_, config) => config.AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["Jwt:SigningKey"] = TestJwt.SigningKey, ["ConnectionStrings:DefaultConnection"] = "in-memory-only",
                ["Cloudinary:Enabled"] = "false", ["GoogleAuth:ClientId"] = ClientId, ["GoogleAuth:Mode"] = "Link"
            }))
            .ConfigureServices(services =>
            {
                services.RemoveAll<EnglishLearningDbContext>();
                services.AddScoped(_ => new EnglishLearningDbContext(new DbContextOptionsBuilder<EnglishLearningDbContext>()
                    .UseInMemoryDatabase(database).Options));
                services.AddSingleton<Google.Apis.Http.IHttpClientFactory, Certificates>();
            }));
        client = factory.CreateClient();
        config = factory.Services.GetRequiredService<IConfiguration>();
        using var scope = factory.Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
        var hasher = scope.ServiceProvider.GetRequiredService<IPasswordHasher<User>>();
        foreach (var email in new[] { Email, "other@example.invalid" })
        {
            var user = new User { Email = email, FullName = "Student", TargetLevel = "B2" };
            user.PasswordHash = hasher.HashPassword(user, Password);
            db.Users.Add(user);
        }
        await db.SaveChangesAsync();
    }

    public async Task DisposeAsync() { client.Dispose(); await factory.DisposeAsync(); }

    private async Task<LoginResponse> PasswordLogin(string email = Email)
    {
        var response = await client.PostAsJsonAsync("/api/v1/auth/login", new { email, password = Password, useRefreshSession = true });
        return (await response.EnsureSuccessStatusCode().Content.ReadFromJsonAsync<LoginResponse>())!;
    }

    private void Authorize(LoginResponse result) => client.DefaultRequestHeaders.Authorization = new("Bearer", result.AccessToken);

    private async Task<GoogleChallenge> Challenge(string path = SignIn)
    {
        var response = await client.PostAsJsonAsync(path + "/challenge", new { });
        Assert.True(response.Headers.CacheControl?.NoStore);
        return (await response.EnsureSuccessStatusCode().Content.ReadFromJsonAsync<GoogleChallenge>())!;
    }

    private Task<HttpResponseMessage> Submit(GoogleChallenge challenge, string? password = null, string? token = null, string? previous = null) =>
        client.PostAsJsonAsync(password == null ? SignIn : Account + "/link", new
        {
            challenge.Nonce, challenge.Binding, credential = token ?? Token(challenge.Nonce), password, previousRefreshToken = previous
        });

    [Fact]
    public async Task Only_verified_fresh_and_correctly_signed_Google_tokens_are_accepted()
    {
        var verifier = factory.Services.GetRequiredService<IGoogleIdentityVerifier>();
        Task<GoogleIdentity?> Verify(string jwt) => verifier.VerifyAsync(jwt, ClientId, "nonce", default);
        Assert.Equal(new GoogleIdentity("ExactSubject", Email), await Verify(Token("nonce", email: Email.ToUpperInvariant())));
        using var wrongKey = RSA.Create(2048);
        foreach (var jwt in new[] { Token("nonce", signer: wrongKey), Token("different"), Token("nonce", subject: ""),
            Token("nonce", verified: false), Token("nonce", age: 3610), Token("nonce", age: 400), Token("nonce", age: -100),
            Token("nonce", audience: "another-client"), Token("nonce", issuer: "https://example.invalid"), "bad" })
            Assert.Null(await Verify(jwt));
    }

    [Fact]
    public async Task Link_login_and_unlink_use_the_same_account_and_revoke_previous_sessions()
    {
        Assert.Equal(HttpStatusCode.Forbidden, (await Submit(await Challenge())).StatusCode);
        var password = await PasswordLogin();
        Authorize(password);
        var link = await Challenge(Account);
        Assert.Equal(HttpStatusCode.NoContent, (await Submit(link, Password)).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/v1/auth/me")).StatusCode);
        var old = await PasswordLogin();
        var login = await Challenge();
        var result = await Submit(login, previous: old.RefreshToken);
        Assert.True(result.Headers.CacheControl?.NoStore);
        var google = (await result.EnsureSuccessStatusCode().Content.ReadFromJsonAsync<LoginResponse>())!;
        Assert.Equal(password.User, google.User);
        Assert.NotNull(google.RefreshToken);
        Assert.Equal(HttpStatusCode.Unauthorized, (await Submit(login)).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.PostAsJsonAsync("/api/v1/auth/refresh", new { old.RefreshToken })).StatusCode);

        Authorize(google);
        Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/api/v1/auth/me")).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.PostAsJsonAsync(Account + "/unlink", new { password = "wrong" })).StatusCode);
        Assert.Equal(HttpStatusCode.NoContent, (await client.PostAsJsonAsync(Account + "/unlink", new { password = Password })).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/v1/auth/me")).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await Submit(await Challenge())).StatusCode);
        Assert.Equal(password.User, (await PasswordLogin()).User);
    }

    [Fact]
    public async Task Challenges_are_bound_to_browser_purpose_session_and_email()
    {
        var login = await Challenge();
        Assert.Equal(HttpStatusCode.Unauthorized, (await Submit(login with { Binding = new string('x', 43) })).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.PostAsJsonAsync(Account + "/challenge", new { })).StatusCode);
        var a = await PasswordLogin();
        Authorize(a);
        var link = await Challenge(Account);
        Assert.Equal(HttpStatusCode.Unauthorized, (await Submit(login, Password)).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await Submit(link)).StatusCode);
        Authorize(await PasswordLogin());
        Assert.Equal(HttpStatusCode.Unauthorized, (await Submit(link, Password)).StatusCode);
        Authorize(a);
        Assert.Equal(HttpStatusCode.BadRequest, (await Submit(link, "wrong")).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await Submit(link, Password)).StatusCode);
        var fresh = await Challenge(Account);
        Assert.Equal(HttpStatusCode.Conflict, (await Submit(fresh, Password, Token(fresh.Nonce, email: "other@example.invalid"))).StatusCode);
    }

    [Fact]
    public async Task Login_is_by_case_sensitive_subject_and_never_moves_an_existing_link()
    {
        Authorize(await PasswordLogin());
        Assert.Equal(HttpStatusCode.NoContent, (await Submit(await Challenge(Account), Password)).StatusCode);
        var changed = await Challenge();
        var result = await Submit(changed, token: Token(changed.Nonce, email: "changed@example.invalid"));
        Assert.Equal(Email, (await result.EnsureSuccessStatusCode().Content.ReadFromJsonAsync<LoginResponse>())!.User.Email);
        var wrong = await Challenge();
        Assert.Equal(HttpStatusCode.Forbidden, (await Submit(wrong, token: Token(wrong.Nonce, "exactsubject"))).StatusCode);
        const string other = "other@example.invalid";
        var collision = await Challenge();
        Assert.Equal(HttpStatusCode.Forbidden, (await Submit(collision, token: Token(collision.Nonce, email: other))).StatusCode);
        Authorize(await PasswordLogin(other));
        var takeover = await Challenge(Account);
        Assert.Equal(HttpStatusCode.Conflict, (await Submit(takeover, Password, Token(takeover.Nonce, email: other))).StatusCode);
    }

    [Fact]
    public async Task Disabled_feature_never_prevents_password_login_and_modes_are_checked_on_submit()
    {
        var login = await Challenge();
        config["GoogleAuth:Mode"] = "Off";
        Assert.Equal(HttpStatusCode.ServiceUnavailable, (await Submit(login)).StatusCode);
        Authorize(await PasswordLogin());
        config["GoogleAuth:Mode"] = "LinkedOnly";
        Assert.Equal(HttpStatusCode.Forbidden, (await client.PostAsJsonAsync(Account + "/challenge", new { })).StatusCode);
        config["GoogleAuth:ClientId"] = "";
        Assert.Equal(HttpStatusCode.ServiceUnavailable, (await client.PostAsJsonAsync(SignIn + "/challenge", new { })).StatusCode);
    }

    private async Task<HttpResponseMessage> RegisterGoogle(string email, string? fullName = "Student",
        string subject = "NewStudent", bool createIfMissing = true)
    {
        var challenge = await Challenge();
        return await client.PostAsJsonAsync(SignIn, new
        {
            challenge.Nonce, challenge.Binding, credential = Token(challenge.Nonce, subject, email),
            createIfMissing, fullName, role = "admin"
        });
    }

    [Fact]
    public async Task Google_only_registration_requires_consent_and_a_trusted_email_then_supports_password_recovery()
    {
        const string email = "fresh.student@gmail.com";
        Assert.Equal(HttpStatusCode.Forbidden, (await RegisterGoogle(email)).StatusCode);
        config["GoogleAuth:Mode"] = "Full";
        Assert.Equal(HttpStatusCode.Forbidden, (await RegisterGoogle(Email)).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await RegisterGoogle("unverified@example.invalid")).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await RegisterGoogle(email, createIfMissing: false)).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await RegisterGoogle(email, null)).StatusCode);
        var response = await RegisterGoogle(email);
        var google = (await response.EnsureSuccessStatusCode().Content.ReadFromJsonAsync<LoginResponse>())!;
        Assert.Equal(UserRoles.User, google.User.Role);
        Assert.Null(google.User.TargetLevel);
        Assert.DoesNotContain("NewStudent", await response.Content.ReadAsStringAsync());
        Authorize(google);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.PostAsJsonAsync("/api/v1/auth/login", new { email, password = Password })).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.PostAsJsonAsync(Account + "/unlink", new { password = Password })).StatusCode);
        using (var scope = factory.Services.CreateScope())
        {
            var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
            Assert.Null((await db.Users.SingleAsync(u => u.Email == email)).PasswordHash);
            var admin = scope.ServiceProvider.GetRequiredService<Services.AdminUserService>();
            await Assert.ThrowsAsync<Services.AdminUserException>(() => admin.SetRoleAsync(1, google.User.UserId, UserRoles.Admin, "test", default));
        }
        async Task<HttpResponseMessage> SetPassword(string subject)
        {
            var challenge = await Challenge(Account + "/password");
            return await client.PostAsJsonAsync(Account + "/password", new
            {
                challenge.Nonce, challenge.Binding, credential = Token(challenge.Nonce, subject, email),
                password = Password, confirmPassword = Password
            });
        }
        Assert.Equal(HttpStatusCode.Unauthorized, (await SetPassword("Different")).StatusCode);
        Assert.Equal(HttpStatusCode.NoContent, (await SetPassword("NewStudent")).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/v1/auth/me")).StatusCode);
        var backup = await PasswordLogin(email);
        Assert.Equal(google.User.UserId, backup.User.UserId);
        Authorize(backup);
        Assert.Equal(HttpStatusCode.Forbidden, (await client.PostAsJsonAsync(Account + "/password/challenge", new { })).StatusCode);
        Assert.Equal(HttpStatusCode.NoContent, (await client.PostAsJsonAsync(Account + "/unlink", new { password = Password })).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await RegisterGoogle(email)).StatusCode);
    }

    [Theory]
    [InlineData(false, UserRoles.User)]
    [InlineData(true, UserRoles.Admin)]
    public async Task Disabled_or_administrative_accounts_cannot_use_Google(bool active, string role)
    {
        using var scope = factory.Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
        var user = await db.Users.SingleAsync(u => u.Email == Email);
        user.IsActive = active;
        user.Role = role;
        user.GoogleSubject = "ExactSubject";
        await db.SaveChangesAsync();
        Assert.Equal(HttpStatusCode.Forbidden, (await Submit(await Challenge())).StatusCode);
    }

    [SqlServerFact]
    public async Task Sql_concurrent_registration_creates_one_account_and_a_unique_stable_link()
    {
        var connection = SqlServerTestTarget.ConnectionString();
        await using var sql = factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.RemoveAll<EnglishLearningDbContext>();
            services.AddScoped(_ => new EnglishLearningDbContext(new DbContextOptionsBuilder<EnglishLearningDbContext>()
                .UseSqlServer(connection).Options));
        }));
        using var browser = sql.CreateClient();
        sql.Services.GetRequiredService<IConfiguration>()["GoogleAuth:Mode"] = "Full";
        var subject = "test-" + Guid.NewGuid().ToString("N");
        var email = subject + "@gmail.com";
        using var scope = sql.Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
        async Task<LoginResponse> Register()
        {
            var start = await browser.PostAsJsonAsync(SignIn + "/challenge", new { });
            var challenge = (await start.EnsureSuccessStatusCode().Content.ReadFromJsonAsync<GoogleChallenge>())!;
            var result = await browser.PostAsJsonAsync(SignIn, new
            {
                challenge.Nonce, challenge.Binding, credential = Token(challenge.Nonce, subject, email),
                createIfMissing = true, fullName = "SQL test"
            });
            return (await result.EnsureSuccessStatusCode().Content.ReadFromJsonAsync<LoginResponse>())!;
        }
        try
        {
            var results = await Task.WhenAll(Register(), Register());
            Assert.Equal(results[0].User.UserId, results[1].User.UserId);
            var user = await db.Users.SingleAsync(u => u.Email == email);
            Assert.Null(user.PasswordHash);
            Assert.Equal(subject, user.GoogleSubject);
            Assert.False(await db.Users.AnyAsync(u => u.GoogleSubject == subject.ToUpper()));
        }
        finally
        {
            await db.Users.Where(u => u.Email == email && u.GoogleSubject == subject).ExecuteDeleteAsync();
        }
    }

    private sealed class Clock : TimeProvider
    {
        public DateTimeOffset Now = DateTimeOffset.UtcNow;
        public override DateTimeOffset GetUtcNow() => Now;
    }

    [Fact]
    public void Only_one_concurrent_consumer_succeeds_and_expired_challenges_fail()
    {
        var clock = new Clock();
        var challenges = new GoogleChallenges(clock);
        var a = challenges.Issue(ClientId, null)!;
        var b = challenges.Issue(ClientId, null)!;
        var count = 0;
        Parallel.For(0, 12, _ => { if (challenges.Consume(a.Nonce, a.Binding, ClientId, null)) Interlocked.Increment(ref count); });
        Assert.Equal(1, count);
        clock.Now = clock.Now.AddMinutes(5);
        Assert.False(challenges.Consume(b.Nonce, b.Binding, ClientId, null));
    }
}
