-- Apply after 008 and only when all readers support accounts without passwords.
SET NOCOUNT ON;
SET XACT_ABORT ON;
BEGIN TRY
    BEGIN TRANSACTION;
    DECLARE @users INT = OBJECT_ID(N'dbo.Users', N'U');
    IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = @users AND name = N'UX_Users_GoogleSubject'
        AND is_unique = 1 AND is_disabled = 0)
        THROW 51090, 'Apply 008_google_subject.sql first.', 1;
    IF NOT EXISTS (SELECT 1 FROM sys.columns WHERE object_id = @users AND name = N'PasswordHash'
        AND TYPE_NAME(user_type_id) = N'nvarchar' AND max_length = 510)
        THROW 51091, 'Unexpected PasswordHash column.', 1;

    IF COLUMNPROPERTY(@users, N'PasswordHash', 'AllowsNull') = 0
        ALTER TABLE dbo.Users ALTER COLUMN PasswordHash NVARCHAR(255) NULL;
    IF OBJECT_ID(N'dbo.CK_Users_LoginMethod', N'C') IS NULL
        ALTER TABLE dbo.Users WITH CHECK ADD CONSTRAINT CK_Users_LoginMethod CHECK
            (NULLIF([PasswordHash], N'') IS NOT NULL OR NULLIF([GoogleSubject], N'') IS NOT NULL);
    IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE parent_object_id = @users
        AND name = N'CK_Users_LoginMethod' AND is_disabled = 0 AND is_not_trusted = 0
        AND definition = N'(nullif([PasswordHash],N'''') IS NOT NULL OR nullif([GoogleSubject],N'''') IS NOT NULL)')
        THROW 51092, 'Unexpected login method constraint.', 1;
    COMMIT;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    THROW;
END CATCH;
