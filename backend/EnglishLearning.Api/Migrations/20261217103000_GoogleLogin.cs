using EnglishLearning.Api.Data;
using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Migrations;

namespace EnglishLearning.Api.Migrations;

// The versioned SQL is the source of truth for both sqlcmd and EF installations.
[DbContext(typeof(EnglishLearningDbContext))]
[Migration("20261217103000_GoogleLogin")]
public sealed class GoogleLogin : Migration
{
    protected override void Up(MigrationBuilder migrationBuilder)
    {
        foreach (var resource in new[] { "Migrations.008.sql", "Migrations.009.sql" })
        {
            using var stream = typeof(GoogleLogin).Assembly.GetManifestResourceStream(resource)
                ?? throw new InvalidOperationException($"Missing migration resource: {resource}");
            using var reader = new StreamReader(stream);
            migrationBuilder.Sql(reader.ReadToEnd());
        }
    }

    protected override void Down(MigrationBuilder migrationBuilder) =>
        throw new NotSupportedException("Do not remove the only login method of Google accounts.");
}
