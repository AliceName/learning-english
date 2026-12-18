using System.Net;
using System.Net.Mail;
using System.Net.Mime;
using System.Text;
using System.Threading.Channels;
using EnglishLearning.Api.Data;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Caching.Memory;

namespace EnglishLearning.Api.Authentication;

// Enqueue before looking up the account so the response never waits on SMTP for registered addresses.
public sealed class PasswordResetMail(IConfiguration config, IWebHostEnvironment environment,
    IServiceScopeFactory scopes, PasswordResetTokens tokens, ILogger<PasswordResetMail> logger) : BackgroundService
{
    private readonly Channel<string> requests = Channel.CreateBounded<string>(
        new BoundedChannelOptions(100) { SingleReader = true });

    private string? Origin
    {
        get
        {
            var value = config["PasswordReset:PublicOrigin"] ?? (environment.IsDevelopment() ? "http://localhost:3000" : null);
            if (!Uri.TryCreate(value, UriKind.Absolute, out var uri) || uri.UserInfo.Length > 0 ||
                uri.PathAndQuery != "/" || uri.Fragment.Length > 0) return null;
            if (uri.Scheme != Uri.UriSchemeHttps && !(environment.IsDevelopment() && uri.IsLoopback && uri.Scheme == Uri.UriSchemeHttp))
                return null;
            return uri.GetLeftPart(UriPartial.Authority);
        }
    }

    private string? Pickup => config["PasswordReset:PickupDirectory"];
    private string? Address => config["PasswordReset:GmailAddress"]?.Trim();
    private string? AppPassword => config["PasswordReset:AppPassword"]?.Replace(" ", "");

    private bool Configured => Origin is not null && (!string.IsNullOrEmpty(Pickup)
        ? environment.IsDevelopment() && Path.IsPathFullyQualified(Pickup) && Directory.Exists(Pickup)
        : MailAddress.TryCreate(Address, out var from) && from.Address == Address && AppPassword?.Length == 16);

    public bool TryEnqueue(string email) => Configured && requests.Writer.TryWrite(email);

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        using var recent = new MemoryCache(new MemoryCacheOptions { SizeLimit = 1000 });
        await foreach (var email in requests.Reader.ReadAllAsync(stoppingToken))
        {
            if (recent.TryGetValue(email, out _)) continue;
            recent.Set(email, true, new MemoryCacheEntryOptions().SetSize(1).SetAbsoluteExpiration(TimeSpan.FromMinutes(1)));
            try
            {
                using var timeout = CancellationTokenSource.CreateLinkedTokenSource(stoppingToken);
                timeout.CancelAfter(TimeSpan.FromSeconds(20));
                await DeliverAsync(email, timeout.Token);
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { break; }
            catch (Exception error)
            {
                // SMTP errors can contain the recipient or credentials. Never log the message or link.
                logger.LogError("Password reset delivery failed ({ErrorType}, SMTP {Status}). Check Gmail SMTP settings.",
                    error.GetType().Name, (error as SmtpException)?.StatusCode);
            }
        }
    }

    private async Task DeliverAsync(string email, CancellationToken cancellationToken)
    {
        await using var scope = scopes.CreateAsyncScope();
        var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
        var user = await db.Users.AsNoTracking().SingleOrDefaultAsync(u => u.Email == email && u.IsActive, cancellationToken);
        if (user is null || string.IsNullOrEmpty(user.PasswordHash) ||
            !MailAddress.TryCreate(user.Email, out var recipient) || recipient.Address != user.Email) return;

        var origin = Origin;
        if (!Configured || origin is null) throw new InvalidOperationException();
        var pickup = Pickup;
        using var smtp = new SmtpClient();
        if (!string.IsNullOrEmpty(pickup))
        {
            if (!environment.IsDevelopment()) throw new InvalidOperationException();
            smtp.DeliveryMethod = SmtpDeliveryMethod.SpecifiedPickupDirectory;
            smtp.PickupDirectoryLocation = pickup;
        }
        else
        {
            smtp.Host = "smtp.gmail.com";
            smtp.Port = 587;
            smtp.EnableSsl = true;
            smtp.Credentials = new NetworkCredential(Address, AppPassword);
        }

        // The fragment is read by the reset form only and never sent in the initial HTTP request.
        var link = WebUtility.HtmlEncode($"{origin}/reset-password#token={tokens.Issue(user)}");
        using var message = new MailMessage
        {
            From = new MailAddress(string.IsNullOrEmpty(pickup) ? Address! : "lewa@example.invalid", "LEWA"),
            Subject = "Đặt lại mật khẩu LEWA",
            SubjectEncoding = Encoding.UTF8,
            IsBodyHtml = true,
            BodyEncoding = Encoding.UTF8,
            BodyTransferEncoding = TransferEncoding.Base64,
            Body = $"""
                <!doctype html><html lang="vi"><body style="background:#f4f6ff;padding:24px;font:16px/1.6 Arial,sans-serif;color:#152952">
                <div style="max-width:520px;margin:auto;padding:28px;background:white;border-radius:16px">
                <strong style="color:#004ac6">LEWA</strong>
                <h1 style="font-size:24px">Đặt lại mật khẩu</h1>
                <p>Bạn vừa yêu cầu đặt lại mật khẩu cho tài khoản LEWA. Liên kết có hiệu lực trong {PasswordResetTokens.LifetimeMinutes} phút và chỉ dùng được một lần.</p>
                <p style="margin:26px 0"><a href="{link}" style="display:inline-block;background:#004ac6;color:#fff;border-radius:10px;padding:12px 22px;text-decoration:none;font-weight:bold">Đặt lại mật khẩu</a></p>
                <p>Nếu nút trên không hoạt động, hãy sao chép liên kết này vào trình duyệt.</p>
                <p style="word-break:break-all;font-size:13px;color:#004ac6">{link}</p>
                <p style="color:#586582;font-size:14px">Nếu bạn không yêu cầu đổi mật khẩu, hãy bỏ qua email này. Đừng chia sẻ liên kết với bất kỳ ai.</p>
                </div></body></html>
                """
        };
        message.To.Add(recipient);
        await smtp.SendMailAsync(message, cancellationToken);
    }
}
