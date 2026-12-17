using System.Data;
using EnglishLearning.Api.Authentication;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Services;

public sealed class GoogleAccounts(EnglishLearningDbContext db, RefreshSessions sessions)
{
    public async Task<(User? User, string? Error)> ResolveAsync(GoogleIdentity identity,
        GoogleCredentialRequest request, GoogleAuthOptions options, CancellationToken ct)
    {
        // One read covers an existing subject and a conflicting email, even when a
        // second browser completes registration between this read and the insert.
        var matches = await db.Users.AsNoTracking()
            .Where(u => u.GoogleSubject == identity.Subject || u.Email == identity.Email)
            .ToListAsync(ct);
        var user = matches.SingleOrDefault(u => u.GoogleSubject == identity.Subject);
        if (user is null)
        {
            if (!options.CanRegister || !request.CreateIfMissing || matches.Count > 0)
                return (null, "not_linked");
            if (!identity.CanRegister) return (null, "email_proof");
            var name = string.IsNullOrWhiteSpace(request.FullName) ? identity.Name : request.FullName.Trim();
            if (string.IsNullOrWhiteSpace(name) || name.Length > 150 || name.Any(char.IsControl))
                return (null, "name_required");
            user = new User
            {
                GoogleSubject = identity.Subject,
                Email = identity.Email,
                FullName = name,
                Role = UserRoles.User,
                PasswordHash = null
            };
            db.Users.Add(user);
            try { await db.SaveChangesAsync(ct); }
            catch (DbUpdateException ex) when (ex.InnerException is SqlException { Number: 2601 or 2627 })
            {
                db.Entry(user).State = EntityState.Detached;
                user = await BySubject(identity.Subject, ct);
                if (user is null || !string.Equals(user.Email, identity.Email, StringComparison.OrdinalIgnoreCase))
                    return (null, "conflict");
            }
        }
        if (!user.IsActive || user.Role != UserRoles.User || !options.Allows(user.UserId) ||
            user.GoogleSubject != identity.Subject || matches.Count > 1)
            return (null, "denied");
        return (user, null);
    }

    private Task<User?> BySubject(string subject, CancellationToken ct) =>
        db.Users.AsNoTracking().SingleOrDefaultAsync(u => u.GoogleSubject == subject, ct);

    // Recheck eligibility inside the transaction after the potentially slow provider call.
    public async Task<bool> SaveMethodAsync(User user, GoogleSession session, CancellationToken ct)
    {
        await using var transaction = db.Database.IsRelational() && db.Database.CurrentTransaction == null
            ? await db.Database.BeginTransactionAsync(IsolationLevel.RepeatableRead, ct) : null;
        if (!sessions.Touch(session.SessionId) || !await db.Users.AsNoTracking().AnyAsync(u =>
            u.UserId == session.UserId && u.AuthVersion == session.Version && u.IsActive &&
            u.Role == UserRoles.User && u.Email == user.Email, ct)) return false;
        user.AuthVersion = checked(user.AuthVersion + 1);
        user.UpdatedAt = DateTime.UtcNow;
        await db.SaveChangesAsync(ct);
        if (transaction != null) await transaction.CommitAsync(ct);
        sessions.RevokeUserSessions(user.UserId);
        return true;
    }
}
