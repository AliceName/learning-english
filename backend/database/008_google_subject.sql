-- Run in the target database after 004_profile_details_and_security.sql.
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS, QUOTED_IDENTIFIER, ANSI_PADDING, ANSI_WARNINGS, CONCAT_NULL_YIELDS_NULL, ARITHABORT ON;
SET NUMERIC_ROUNDABORT OFF;
BEGIN TRY
    BEGIN TRANSACTION;
    DECLARE @users INT = OBJECT_ID(N'dbo.Users', N'U');
    IF @users IS NULL OR COL_LENGTH(N'dbo.Users', N'AuthVersion') IS NULL
        THROW 51080, 'Apply the profile security migration first.', 1;
    IF COL_LENGTH(N'dbo.Users', N'GoogleSubject') IS NULL
        ALTER TABLE dbo.Users ADD GoogleSubject NVARCHAR(255) COLLATE Latin1_General_100_BIN2 NULL;

    IF NOT EXISTS (SELECT 1 FROM sys.columns WHERE object_id = @users AND name = N'GoogleSubject'
        AND TYPE_NAME(user_type_id) = N'nvarchar' AND max_length = 510 AND is_nullable = 1
        AND collation_name = N'Latin1_General_100_BIN2' AND default_object_id = 0)
        THROW 51081, 'Unexpected GoogleSubject column.', 1;

    IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = @users AND name = N'UX_Users_GoogleSubject')
        EXEC(N'CREATE UNIQUE INDEX UX_Users_GoogleSubject ON dbo.Users(GoogleSubject) WHERE GoogleSubject IS NOT NULL;');
    IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = @users AND name = N'UX_Users_GoogleSubject'
        AND is_unique = 1 AND is_disabled = 0 AND filter_definition = N'([GoogleSubject] IS NOT NULL)'
        AND INDEX_COL(N'dbo.Users', index_id, 1) = N'GoogleSubject'
        AND INDEX_COL(N'dbo.Users', index_id, 2) IS NULL)
        THROW 51082, 'Unexpected GoogleSubject index.', 1;
    COMMIT;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    THROW;
END CATCH;
