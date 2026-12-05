using EnglishLearning.Api.Entities;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Data;

internal static class DictationModel
{
    internal static void Configure(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<DictationAttempt>(entity =>
        {
            entity.ToTable("DictationAttempts", "dbo", table =>
            {
                table.HasCheckConstraint("CK_DictationAttempts_CefrLevel", "[CefrLevel] COLLATE Latin1_General_100_BIN2 IN (N'A1', N'A2', N'B1', N'B2', N'C1')");
                table.HasCheckConstraint("CK_DictationAttempts_Words", "[TotalWords] BETWEEN 1 AND 100 AND [CorrectWords] BETWEEN 0 AND [TotalWords]");
            });
            entity.HasKey(item => item.AttemptId);
            entity.Property(item => item.AttemptId).UseIdentityColumn();
            entity.Property(item => item.CefrLevel).HasMaxLength(10);
            entity.Property(item => item.SentenceHash).HasColumnType("binary(32)");
            entity.HasOne<User>().WithMany().HasForeignKey(item => item.UserId).OnDelete(DeleteBehavior.NoAction);
        });
        modelBuilder.Entity<DictationAudio>(entity =>
        {
            entity.ToTable("DictationAudio", "dbo", table =>
                table.HasCheckConstraint("CK_DictationAudio_Voice", "[Voice] COLLATE Latin1_General_100_BIN2 IN (N'us', N'gb')"));
            entity.HasKey(item => new { item.SentenceHash, item.Voice });
            entity.Property(item => item.SentenceHash).HasColumnType("binary(32)");
            entity.Property(item => item.Voice).HasMaxLength(10);
            entity.Property(item => item.AudioUrl).HasMaxLength(500);
        });
    }
}
