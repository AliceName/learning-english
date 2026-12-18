using System.Reflection;
using System.Text;
using EnglishLearning.Api.Authentication;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using System.IdentityModel.Tokens.Jwt;
using System.Net.Http.Headers;
using System.Threading.RateLimiting;
using EnglishLearning.Api.Services;
using EnglishLearning.Api.Services.AiCourses;
using EnglishLearning.Api.Services.CloudinaryMedia;
using EnglishLearning.Api.Services.MediaMigration;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.AspNetCore.Authorization;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;
using Microsoft.Extensions.Configuration.UserSecrets;
using Microsoft.IdentityModel.Tokens;
using Microsoft.OpenApi.Models;
using MongoDB.Driver;

var builder = WebApplication.CreateBuilder(args);

// Read-only deployment preflight: no listener, database access, AI calls or secret values in output.
if (builder.Configuration.GetValue<bool>("ai-course-preflight"))
{
    var cloud = builder.Configuration.GetSection(CloudinarySettings.SectionName).Get<CloudinarySettings>() ?? new();
    var geminiConfigured = GeminiCourseClient.IsConfigured(builder.Configuration);
    var cloudConfigured = cloud.Enabled && new CloudinarySettingsValidator().Validate(null, cloud).Succeeded;
    Console.WriteLine(System.Text.Json.JsonSerializer.Serialize(new { geminiConfigured, cloudConfigured }));
    Environment.ExitCode = geminiConfigured && cloudConfigured ? 0 : 2;
    return;
}

// Explicit migration CLI: SELECT/Find reference audit only, no API listener, startup seed or DB/schema writes.
if (builder.Configuration["media-migration"] is not null)
{
    using var migrationDeadline = new CancellationTokenSource(TimeSpan.FromMinutes(20));
    Console.CancelKeyPress += (_, eventArgs) => { eventArgs.Cancel = true; migrationDeadline.Cancel(); };
    Environment.ExitCode = await MediaMigrationCommand.RunAsync(builder.Configuration, builder.Environment.ContentRootPath, migrationDeadline.Token);
    return;
}

if (builder.Configuration["media-cutover"] is not null)
{
    using var cutoverDeadline = new CancellationTokenSource(TimeSpan.FromMinutes(20));
    Console.CancelKeyPress += (_, eventArgs) => { eventArgs.Cancel = true; cutoverDeadline.Cancel(); };
    Environment.ExitCode = await MediaCutoverCommand.RunAsync(builder.Configuration, builder.Environment.ContentRootPath, cutoverDeadline.Token);
    return;
}

// Explicit environment check: no SQL/Mongo access, API listener, or runtime media-provider switch.
if (builder.Configuration.GetValue<bool>("cloudinary-smoke") || builder.Configuration.GetValue<bool>("cloudinary-adapter-smoke") ||
    builder.Configuration.GetValue<bool>("cloudinary-dictionary-smoke") || builder.Configuration.GetValue<bool>("cloudinary-course-smoke"))
{
    var configured = builder.Configuration.GetSection(CloudinarySettings.SectionName).Get<CloudinarySettings>() ?? new();
    CloudinarySmokeReport report;
    var recoveryPath = builder.Configuration["cloudinary-smoke-cleanup-report"];
    if (builder.Configuration.GetValue<bool>("cloudinary-course-smoke"))
        report = await CloudinaryAdapterSmoke.RunAsync(configured, builder.Environment.ContentRootPath, courseMedia: true);
    else if (builder.Configuration.GetValue<bool>("cloudinary-dictionary-smoke"))
        report = await CloudinaryAdapterSmoke.RunAsync(configured, builder.Environment.ContentRootPath, dictionaryAudio: true);
    else if (builder.Configuration.GetValue<bool>("cloudinary-adapter-smoke"))
        report = await CloudinaryAdapterSmoke.RunAsync(configured, builder.Environment.ContentRootPath);
    else if (!string.IsNullOrWhiteSpace(recoveryPath))
    {
        try
        {
            if (new FileInfo(recoveryPath).Length > 65536) throw new InvalidOperationException();
            var previous = System.Text.Json.JsonSerializer.Deserialize<CloudinarySmokeReport>(await File.ReadAllTextAsync(recoveryPath),
                new System.Text.Json.JsonSerializerOptions(System.Text.Json.JsonSerializerDefaults.Web)) ?? throw new InvalidOperationException();
            report = await CloudinarySmokeRecovery.RunAsync(configured, previous);
        }
        catch (Exception) { report = new("failed", DateTime.UtcNow, null, [], [], "invalid_smoke_recovery_report"); }
    }
    else report = await CloudinaryEnvironmentSmoke.RunAsync(configured);
    // Report provider names only to diagnose different local shells without disclosing values.
    var configurationProviders = ((IConfigurationRoot)builder.Configuration).Providers.Reverse().ToArray();
    report = report with { ConfigurationSources = new[] { "Enabled", "CloudName", "ApiKey", "ApiSecret", "EnvironmentPrefix" }
        .ToDictionary(key => key, key =>
        {
            var provider = configurationProviders.FirstOrDefault(candidate => candidate.TryGet("Cloudinary:" + key, out _));
            var label = provider?.GetType().Name ?? "missing";
            if (provider is FileConfigurationProvider file)
            {
                var filename = Path.GetFileName(file.Source.Path);
                if (filename is "secrets.json" or "appsettings.json" or "appsettings.Development.json" or "appsettings.Production.json")
                    label += ":" + filename;
            }
            return label;
        }) };
    var json = System.Text.Json.JsonSerializer.Serialize(report, new System.Text.Json.JsonSerializerOptions(System.Text.Json.JsonSerializerDefaults.Web) { WriteIndented = true });
    Console.WriteLine(json);
    var reportPath = builder.Configuration["cloudinary-smoke-report"];
    if (!string.IsNullOrWhiteSpace(reportPath)) await File.WriteAllTextAsync(reportPath, json);
    Environment.ExitCode = report.Status == "passed" ? 0 : report.Status == "not_configured" ? 2 : 1;
    return;
}

builder.Services.AddSingleton<IValidateOptions<CloudinarySettings>, CloudinarySettingsValidator>();
builder.Services.AddOptions<CloudinarySettings>().Bind(builder.Configuration.GetSection(CloudinarySettings.SectionName)).ValidateOnStart();
builder.Services.AddSingleton(services => CloudinaryClientFactory.Create(services.GetRequiredService<IOptions<CloudinarySettings>>().Value));
builder.Services.AddOptions<CloudinaryMediaOptions>().Bind(builder.Configuration.GetSection(CloudinaryMediaOptions.SectionName))
    .ValidateDataAnnotations().ValidateOnStart();
builder.Services.AddHttpClient("CloudinaryDelivery", client => client.Timeout = Timeout.InfiniteTimeSpan)
    .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler
    { AllowAutoRedirect = false, UseCookies = false, AutomaticDecompression = System.Net.DecompressionMethods.None });
builder.Services.AddSingleton<ICloudinaryAssetTransport, CloudinaryAssetTransport>();
builder.Services.AddSingleton<ICloudMediaStore, CloudinaryMediaStore>();
builder.Services.AddSingleton<MediaStorageSelection>();
builder.Services.AddSingleton<MediaRuntimeState>();

if (builder.Environment.IsDevelopment())
{
    var secretsId = typeof(Program).Assembly.GetCustomAttribute<UserSecretsIdAttribute>()!.UserSecretsId;
    DevelopmentJwtSigningKey.EnsureConfigured(builder.Configuration,
        PathHelper.GetSecretsPathFromSecretsId(secretsId));
}

var connectionString = builder.Configuration.GetConnectionString("DefaultConnection");
if (string.IsNullOrWhiteSpace(connectionString))
{
    throw new InvalidOperationException(
        "Configure ConnectionStrings:DefaultConnection before starting the API.");
}

builder.Services.AddDbContext<EnglishLearningDbContext>(options =>
    options.UseSqlServer(connectionString, sql => sql.CommandTimeout(10)));
builder.Services.AddScoped<IPasswordHasher<User>, PasswordHasher<User>>();
builder.Services.AddScoped<RegistrationService>();
builder.Services.AddScoped<LearningActivityService>();
builder.Services.AddScoped<LoginService>();
builder.Services.AddScoped<CourseCatalogService>();
builder.Services.AddScoped<CourseAuthoringService>();
builder.Services.AddScoped<AdminUserService>();
builder.Services.AddSingleton<AdminAuditLog>();
builder.Services.AddSingleton<AdminLearnerFilter>();
builder.Services.AddScoped<AdminOverviewService>();
builder.Services.AddScoped<AdminContentStatsService>();
builder.Services.AddSingleton<AdminServiceHealth>();
builder.Services.AddHttpClient(AdminServiceHealth.SpeakingClient, client => client.Timeout = TimeSpan.FromSeconds(10))
    .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
builder.Services.AddSingleton<AiCourseStore>();
builder.Services.AddSingleton<AiApiGateway>();
builder.Services.AddHttpClient<GeminiCourseClient>(client =>
{
    client.Timeout = Timeout.InfiniteTimeSpan;
    client.MaxResponseContentBufferSize = 32 * 1024 * 1024;
}).ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
builder.Services.AddScoped<AiCourseService>();
builder.Services.AddHostedService<AiCourseWorker>();
builder.Services.AddSingleton<WritingTaskLibrary>();
builder.Services.AddSingleton<DictationLibrary>();
builder.Services.AddSingleton<SentenceBuilderLibrary>();
builder.Services.Configure<WritingApiOptions>(builder.Configuration.GetSection("WritingAi:Api"));
builder.Services.AddSingleton<WritingApiBudget>();
builder.Services.AddHttpClient<WritingApiClient>(client => client.Timeout = Timeout.InfiniteTimeSpan)
    .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
builder.Services.AddHttpClient<WritingAiClient>(client =>
{
    client.BaseAddress = new Uri(builder.Configuration["WritingAi:LocalBaseUrl"] ?? builder.Configuration["WritingAi:BaseUrl"] ?? "http://127.0.0.1:8000/");
    client.Timeout = TimeSpan.FromMinutes(5);
}).ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
builder.Services.AddScoped<WritingAnalysisRouter>();
if (builder.Environment.IsDevelopment() && Assembly.GetEntryAssembly() == typeof(Program).Assembly &&
    string.IsNullOrEmpty(Environment.GetEnvironmentVariable("CI")) &&
    builder.Configuration.GetValue("WritingAi:AutoStart", true))
{
    builder.Services.AddHostedService<WritingAiStartup>();
}
builder.Services.AddScoped<TranslationPracticeService>();
builder.Services.AddScoped<TranslationBankCommand>();
builder.Services.AddSingleton<TranslationRequestReplay>();
builder.Services.AddSingleton<TranslationAiBudget>();
builder.Services.Configure<TranslationAiOptions>(builder.Configuration.GetSection("TranslationAi"));
builder.Services.AddHttpClient<TranslationAiClient>(client =>
{
    client.Timeout = TimeSpan.FromSeconds(30);
    client.MaxResponseContentBufferSize = 64 * 1024;
}).ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
builder.Services.AddScoped<GrammarPracticeService>();
builder.Services.AddScoped<GrammarLibraryService>();
builder.Services.AddScoped<CourseReadingGrading>();
builder.Services.AddScoped<CourseTextLessonService>();
builder.Services.AddScoped<CourseVocabularyService>();
builder.Services.AddScoped<SpeakingLessonService>();
builder.Services.AddSingleton(services => new SpeakingStorage(services.GetRequiredService<IConfiguration>(), services.GetRequiredService<IWebHostEnvironment>(),
    services.GetRequiredService<IOptions<CloudinarySettings>>(), () => services.GetRequiredService<ICloudMediaStore>(), services.GetRequiredService<ILogger<SpeakingStorage>>()));
builder.Services.AddHttpClient<ISpeakingScorer, SpeakingScorerClient>((services, client) =>
{
    var configuration = services.GetRequiredService<IConfiguration>();
    client.BaseAddress = new Uri((configuration["SpeakingAi:BaseUrl"] ?? "http://127.0.0.1:8001").TrimEnd('/') + "/");
    client.Timeout = TimeSpan.FromSeconds(55);
    client.MaxResponseContentBufferSize = 2 * 1024 * 1024;
    var apiToken = configuration["SpeakingAi:ApiToken"];
    if (!string.IsNullOrWhiteSpace(apiToken))
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", apiToken);
});
builder.Services.AddDataProtection();
builder.Services.AddSingleton<ListeningGradingService>();
builder.Services.AddScoped<ListeningPracticeService>();
builder.Services.AddSingleton<IpaTranscriber>();
builder.Services.AddSingleton<MediaStorage>();
builder.Services.AddSingleton<IMediaStorage>(services => services.GetRequiredService<MediaStorageSelection>().Create(
    () => services.GetRequiredService<MediaStorage>(),
    () => new CloudinaryCourseMediaStorage(
        () => services.GetRequiredService<ICloudMediaStore>(), () => services.GetRequiredService<ICloudinaryAssetTransport>(),
        () => services.GetRequiredService<MediaStorage>(), services.GetRequiredService<IOptions<CloudinarySettings>>())));
builder.Services.AddScoped<AdminBootstrapService>();
builder.Services.Configure<BootstrapAdminOptions>(builder.Configuration.GetSection(BootstrapAdminOptions.SectionName));
builder.Services.AddSingleton(TimeProvider.System);
builder.Services.AddSingleton<JwtTokenService>();
builder.Services.AddSingleton<RefreshSessions>();
builder.Services.AddSingleton<LoginAttemptLimiter>();
builder.Services.AddSingleton<PasswordResetTokens>();
builder.Services.AddSingleton<PasswordResetMail>();
builder.Services.AddHostedService(services => services.GetRequiredService<PasswordResetMail>());
builder.Services.AddSingleton<GoogleChallenges>();
builder.Services.AddScoped<GoogleAccounts>();
builder.Services.AddSingleton<IGoogleIdentityVerifier, GoogleIdentityVerifier>();
builder.Services.Configure<GoogleAuthOptions>(builder.Configuration.GetSection("GoogleAuth"));
builder.Services.AddOptions<JwtOptions>()
    .Bind(builder.Configuration.GetSection(JwtOptions.SectionName))
    .ValidateDataAnnotations()
    .Validate(options => !string.IsNullOrWhiteSpace(options.SigningKey) && Encoding.UTF8.GetByteCount(options.SigningKey) >= 32,
        "Configure a JWT signing key with at least 32 bytes using User Secrets or Jwt__SigningKey.")
    .ValidateOnStart();
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme).AddJwtBearer();
builder.Services.AddOptions<JwtBearerOptions>(JwtBearerDefaults.AuthenticationScheme)
    .Configure<IOptions<JwtOptions>>((bearer, configured) =>
    {
        var jwt = configured.Value;
        bearer.MapInboundClaims = false;
        bearer.IncludeErrorDetails = false;
        bearer.Events = new JwtBearerEvents
        {
            OnTokenValidated = AccountTokenValidation.Validate,
            OnChallenge = AccountTokenValidation.Challenge
        };
        bearer.TokenValidationParameters = new TokenValidationParameters
        {
            ValidateIssuer = true,
            ValidIssuer = jwt.Issuer,
            ValidateAudience = true,
            ValidAudience = jwt.Audience,
            ValidateIssuerSigningKey = true,
            IssuerSigningKey = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(jwt.SigningKey)),
            RequireSignedTokens = true,
            RequireExpirationTime = true,
            ValidateLifetime = true,
            ValidAlgorithms = [SecurityAlgorithms.HmacSha256],
            NameClaimType = "name",
            RoleClaimType = UserRoles.ClaimType,
            ClockSkew = TimeSpan.FromSeconds(30)
        };
    });
builder.Services.AddAuthorization();

builder.Services.AddControllers();
builder.Services.AddOpenApi(options =>
{
    options.AddDocumentTransformer((document, _, _) =>
    {
        document.Components ??= new OpenApiComponents();
        document.Components.SecuritySchemes["Bearer"] = new OpenApiSecurityScheme
        {
            Type = SecuritySchemeType.Http,
            Scheme = "bearer",
            BearerFormat = "JWT"
        };
        return Task.CompletedTask;
    });
    options.AddOperationTransformer((operation, context, _) =>
    {
        if (context.Description.ActionDescriptor.EndpointMetadata.OfType<IAuthorizeData>().Any())
            operation.Security.Add(new OpenApiSecurityRequirement
            {
                [new OpenApiSecurityScheme
                {
                    Reference = new OpenApiReference { Type = ReferenceType.SecurityScheme, Id = "Bearer" }
                }] = []
            });
        return Task.CompletedTask;
    });
});
builder.Services.AddProblemDetails();

builder.Services.AddOptions<MongoDbSettings>().Bind(builder.Configuration.GetSection(MongoDbSettings.SectionName))
    .ValidateDataAnnotations().Validate(options => new[] { options.VocabularyCollectionName, options.EnglishVietnameseCollectionName,
        options.VietnameseEnglishCollectionName }.Distinct().Count() == 3, "Vocabulary collections must have distinct names.").ValidateOnStart();
builder.Services.AddOptions<DefinitionAudioSettings>().Bind(builder.Configuration.GetSection("DefinitionAudioSettings"))
    .ValidateDataAnnotations().Validate(options => options.MaxPendingPreparations >= options.MaxConcurrentPreparations,
        "Definition audio preparation limits are invalid.").ValidateOnStart();
builder.Services.AddHttpClient("DefinitionAudio", client => client.Timeout = Timeout.InfiniteTimeSpan)
    .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false });
builder.Services.AddSingleton<BilingualVocabularyService>();
builder.Services.AddSingleton<IBilingualDictionaryStore, BilingualDictionaryStore>();
builder.Services.AddSingleton<IBilingualVocabularyService>(services => services.GetRequiredService<BilingualVocabularyService>());
builder.Services.AddSingleton<DefinitionAudioService>();
builder.Services.AddOptions<DictionaryApiSettings>().Bind(builder.Configuration.GetSection(DictionaryApiSettings.SectionName))
    .ValidateDataAnnotations().ValidateOnStart();
builder.Services.AddSingleton<IMongoClient>(services =>
{
    var configured = services.GetRequiredService<IOptions<MongoDbSettings>>().Value;
    var settings = MongoClientSettings.FromConnectionString(configured.ConnectionString);
    settings.ServerSelectionTimeout = TimeSpan.FromMilliseconds(configured.OperationTimeoutMs);
    settings.ConnectTimeout = TimeSpan.FromMilliseconds(configured.OperationTimeoutMs);
    settings.RetryWrites = false;
    return new MongoClient(settings);
});
builder.Services.AddSingleton(services => services.GetRequiredService<IMongoClient>()
    .GetDatabase(services.GetRequiredService<IOptions<MongoDbSettings>>().Value.DatabaseName));
builder.Services.AddSingleton<IVocabularyRepository, MongoVocabularyRepository>();
builder.Services.AddHttpClient("DictionaryApi", client =>
{
    client.BaseAddress = new Uri("https://api.dictionaryapi.dev/api/v2/entries/en/");
    client.Timeout = Timeout.InfiniteTimeSpan;
    client.DefaultRequestHeaders.Accept.ParseAdd("application/json");
});
builder.Services.AddSingleton<IDictionaryApiClient, DictionaryApiClient>();
builder.Services.AddOptions<DictionarySettings>().Bind(builder.Configuration.GetSection("Dictionary"))
    .ValidateDataAnnotations().Validate<IOptions<MongoDbSettings>>((dictionary, mongo) =>
        !new[] { mongo.Value.VocabularyCollectionName, mongo.Value.EnglishVietnameseCollectionName,
            mongo.Value.VietnameseEnglishCollectionName, "BilingualDictionaryImports" }.Contains(dictionary.AiCollectionName),
        "AI vocabulary must use a separate collection.").ValidateOnStart();
builder.Services.AddHttpClient("DictionaryGemini", client =>
{
    client.Timeout = Timeout.InfiniteTimeSpan;
    client.MaxResponseContentBufferSize = 128 * 1024;
}).ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
builder.Services.AddSingleton<IDictionaryGemini, DictionaryGemini>();
builder.Services.AddSingleton<AiVocabularyStore>();
builder.Services.AddSingleton<IAiVocabularyStore>(sp => sp.GetRequiredService<AiVocabularyStore>());
builder.Services.AddSingleton<AiVocabularyQueue>();
builder.Services.AddHostedService(sp => sp.GetRequiredService<AiVocabularyQueue>());
builder.Services.AddSingleton<VocabularySupplement>();
builder.Services.AddSingleton<VocabularyLookupService>();
builder.Services.AddOptions<DictionaryAudioSettings>()
    .Bind(builder.Configuration.GetSection(DictionaryAudioSettings.SectionName)).ValidateDataAnnotations()
    .Validate(options => options.MaxCacheBytes >= options.MaxFileBytes * 2L && options.MaxPendingPreparations >= options.MaxConcurrentPreparations,
        "Audio cache capacity or preparation limits are invalid.").ValidateOnStart();
builder.Services.AddHttpClient("DictionaryAudio", (services, client) =>
{
    client.Timeout = Timeout.InfiniteTimeSpan;
    client.DefaultRequestHeaders.UserAgent.ParseAdd(services.GetRequiredService<IOptions<DictionaryAudioSettings>>().Value.UserAgent);
}).ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false, AutomaticDecompression = System.Net.DecompressionMethods.None });
builder.Services.AddSingleton<WikimediaAudioResolver>();
builder.Services.AddSingleton<IDictionaryAudioDownload, DictionaryAudioDownload>();
builder.Services.AddSingleton<DictionaryAudioStorage>();
builder.Services.AddSingleton<DictionaryRecordingArchive>();
builder.Services.AddSingleton(services => new CloudinaryDictionaryAudioStorage(
    () => services.GetRequiredService<ICloudMediaStore>(), () => services.GetRequiredService<DictionaryAudioStorage>(),
    services.GetRequiredService<IOptions<CloudinarySettings>>(), services.GetRequiredService<IOptions<DictionaryAudioSettings>>()));
builder.Services.AddSingleton(services => new BufferedDictionaryAudio(services.GetRequiredService<CloudinaryDictionaryAudioStorage>(),
    services.GetRequiredService<IOptions<DictionaryAudioSettings>>(), services.GetRequiredService<ILogger<BufferedDictionaryAudio>>(),
    services.GetRequiredService<DictionaryRecordingArchive>()));
builder.Services.AddSingleton<IDictionaryAudioStorage>(sp => sp.GetRequiredService<BufferedDictionaryAudio>());
builder.Services.AddHostedService(sp => sp.GetRequiredService<BufferedDictionaryAudio>());
builder.Services.AddSingleton<DictionaryAudioService>();
builder.Services.AddRateLimiter(options =>
{
    options.AddPolicy("PasswordRecovery", context => RateLimitPartition.GetFixedWindowLimiter(
        context.Connection.RemoteIpAddress?.ToString() ?? "anonymous",
        _ => new FixedWindowRateLimiterOptions
        {
            PermitLimit = 30, Window = TimeSpan.FromMinutes(1), QueueLimit = 0, AutoReplenishment = true
        }));
    options.AddPolicy("GoogleAuth", context => RateLimitPartition.GetFixedWindowLimiter(
        context.User.FindFirst(JwtRegisteredClaimNames.Sub)?.Value ?? "anonymous",
        key => new FixedWindowRateLimiterOptions
        {
            PermitLimit = key == "anonymous" ? 1200 : 30,
            Window = TimeSpan.FromMinutes(1), QueueLimit = 0, AutoReplenishment = true
        }));
    foreach (var (name, limit) in new[] { ("TranslationNext", 45), ("TranslationGrade", 20) })
        options.AddPolicy(name, context => RateLimitPartition.GetFixedWindowLimiter(
            context.User.FindFirst(JwtRegisteredClaimNames.Sub)?.Value ?? "anonymous",
            _ => new FixedWindowRateLimiterOptions
            {
                PermitLimit = limit, Window = TimeSpan.FromMinutes(1), QueueLimit = 0, AutoReplenishment = true
            }));
    options.AddPolicy("DefinitionAudio", context => RateLimitPartition.GetFixedWindowLimiter(
        context.User.FindFirst(JwtRegisteredClaimNames.Sub)?.Value ?? "anonymous",
        _ => new FixedWindowRateLimiterOptions
        {
            PermitLimit = builder.Configuration.GetValue<int?>("DefinitionAudioSettings:RequestsPerMinute") ?? 30,
            Window = TimeSpan.FromMinutes(1), QueueLimit = 0, AutoReplenishment = true
        }));
    options.AddPolicy("VocabularyAudio", context => RateLimitPartition.GetFixedWindowLimiter(
        context.User.FindFirst(JwtRegisteredClaimNames.Sub)?.Value ?? "anonymous",
        _ => new FixedWindowRateLimiterOptions
        {
            PermitLimit = builder.Configuration.GetValue<int?>("DictionaryAudioSettings:RequestsPerMinute") ?? 120,
            Window = TimeSpan.FromMinutes(1), QueueLimit = 0, AutoReplenishment = true
        }));
    options.AddPolicy("Vocabulary", context => RateLimitPartition.GetFixedWindowLimiter(
        context.User.FindFirst(JwtRegisteredClaimNames.Sub)?.Value ?? "anonymous",
        _ => new FixedWindowRateLimiterOptions
        {
            PermitLimit = builder.Configuration.GetValue<int?>("DictionaryApiSettings:RequestsPerMinute") ?? 30,
            Window = TimeSpan.FromMinutes(1), QueueLimit = 0, AutoReplenishment = true
        }));
    options.OnRejected = async (context, token) =>
    {
        context.HttpContext.Response.StatusCode = 429;
        context.HttpContext.Response.Headers.CacheControl = "no-store";
        if (context.Lease.TryGetMetadata(MetadataName.RetryAfter, out var retryAfter))
            context.HttpContext.Response.Headers.RetryAfter = Math.Ceiling(retryAfter.TotalSeconds).ToString(System.Globalization.CultureInfo.InvariantCulture);
        var translation = context.HttpContext.Request.Path.StartsWithSegments("/api/v1/translation-practice");
        var recovery = context.HttpContext.Request.Path.StartsWithSegments("/api/v1/auth");
        await context.HttpContext.Response.WriteAsJsonAsync(new Microsoft.AspNetCore.Mvc.ProblemDetails
        {
            Status = 429, Title = translation || recovery ? "Bạn đã gửi quá nhiều yêu cầu. Vui lòng chờ một lát." : "Bạn đã tra quá nhiều lần. Vui lòng chờ một lát.",
            Extensions = { ["code"] = translation ? "translation_rate_limited" : recovery ? "auth_rate_limited" : "lookup_rate_limited" }
        }, cancellationToken: token);
    };
});

var allowedOrigins = builder.Configuration.GetSection("Cors:AllowedOrigins").Get<string[]>()
    ?? [];
builder.Services.AddCors(options =>
    options.AddPolicy("Frontend", policy =>
        policy.WithOrigins(allowedOrigins).AllowAnyHeader().AllowAnyMethod()));

var app = builder.Build();

if (builder.Configuration["translation-command"] is { } translationCommand)
{
    using var deadline = new CancellationTokenSource(TimeSpan.FromMinutes(2));
    await using var scope = app.Services.CreateAsyncScope();
    try { await scope.ServiceProvider.GetRequiredService<TranslationBankCommand>().RunAsync(translationCommand, deadline.Token); }
    catch (TranslationPracticeException error) { Console.Error.WriteLine($"{error.Code}: {error.Message}"); Environment.ExitCode = 1; }
    catch (Exception error) when (error is ArgumentException or IOException or System.Text.Json.JsonException)
    { Console.Error.WriteLine(error.Message); Environment.ExitCode = 1; }
    catch (Exception error) when (error is Microsoft.Data.SqlClient.SqlException or DbUpdateException or OperationCanceledException)
    { Console.Error.WriteLine("The translation bank command could not finish. Check the database setup and try again."); Environment.ExitCode = 1; }
    return;
}

if (builder.Configuration.GetValue<bool>("initialize-ai-vocabulary"))
{
    using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
    await app.Services.GetRequiredService<AiVocabularyStore>().InitializeAsync(timeout.Token);
    app.Logger.LogInformation("AI dictionary collection and validator ready. Gemini configured: {Enabled}",
        app.Services.GetRequiredService<IDictionaryGemini>().Enabled);
    return;
}

if (builder.Configuration.GetValue<bool>("initialize-bilingual-vocabulary"))
{
    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(30));
    var options = app.Services.GetRequiredService<IOptions<MongoDbSettings>>().Value;
    var database = app.Services.GetRequiredService<IMongoDatabase>();
    await MongoVocabularySchema.InitializeAsync(database, options.EnglishVietnameseCollectionName, deadline.Token, "en-vi");
    await MongoVocabularySchema.InitializeAsync(database, options.VietnameseEnglishCollectionName, deadline.Token, "vi-en");
    app.Logger.LogInformation("Bilingual vocabulary collections and validators initialized.");
    return;
}

if (builder.Configuration.GetValue<bool>("initialize-vocabulary"))
{
    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
    var options = app.Services.GetRequiredService<IOptions<MongoDbSettings>>().Value;
    await MongoVocabularySchema.InitializeAsync(app.Services.GetRequiredService<IMongoDatabase>(), options.VocabularyCollectionName, deadline.Token);
    app.Logger.LogInformation("Vocabulary collection and validator initialized. No SQL schema was changed.");
    return;
}

// Explicit provisioning command only; normal startup never creates or resets accounts.
if (builder.Configuration.GetValue<bool>("bootstrap-admin"))
{
    await using var scope = app.Services.CreateAsyncScope();
    var result = await scope.ServiceProvider.GetRequiredService<AdminBootstrapService>().InitializeAsync();
    app.Logger.LogInformation("Admin bootstrap {Result}: {Email} (UserId {UserId}). Password was not printed.",
        result.Created ? "created" : "already exists", result.Email, result.UserId);
    return;
}

app.UseExceptionHandler(new ExceptionHandlerOptions
{
    StatusCodeSelector = error => error is BadHttpRequestException requestError
        ? requestError.StatusCode
        : StatusCodes.Status500InternalServerError
});

if (app.Environment.IsDevelopment())
{
    app.MapOpenApi();
    app.UseSwaggerUI(options =>
        options.SwaggerEndpoint("/openapi/v1.json", "English Learning API v1"));
}
else
{
    app.UseHttpsRedirection();
}

app.UseRouting();
app.UseCors("Frontend");
app.UseAuthentication();
app.UseAuthorization();
app.UseRateLimiter();
app.MapControllers();

app.Run();

public partial class Program { }
