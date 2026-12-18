# Run locally with the Windows user who starts EnglishLearning.Api in Development.
[CmdletBinding()]
param(
    [string]$PublicOrigin = 'http://localhost:3000'
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..\EnglishLearning.Api\EnglishLearning.Api.csproj')).Path
$origin = [Uri]$PublicOrigin
if (!$origin.IsAbsoluteUri -or $origin.UserInfo -or $origin.Fragment -or $origin.PathAndQuery -ne '/' -or
    ($origin.Scheme -ne 'https' -and !($origin.IsLoopback -and $origin.Scheme -eq 'http'))) {
    throw 'Địa chỉ website phải dùng HTTPS hoặc HTTP trên máy cục bộ. Chỉ nhập tên miền và cổng.'
}

Write-Host 'LEWA | Cấu hình Gmail gửi liên kết đặt lại mật khẩu' -ForegroundColor Cyan
Write-Host 'Bật xác minh 2 bước, rồi tạo mật khẩu ứng dụng tại https://myaccount.google.com/apppasswords'
Write-Host 'Không nhập mật khẩu đăng nhập Google. Thông tin sẽ được lưu trong .NET User Secrets của tài khoản Windows này.'
$sender = (Read-Host 'Địa chỉ Gmail gửi thư').Trim()
if (!$sender -or $sender -notmatch '^[^\s@]+@[^\s@]+\.[^\s@]+$' -or ([Net.Mail.MailAddress]$sender).Address -cne $sender) {
    throw 'Địa chỉ gửi thư không hợp lệ.'
}

Write-Host 'Dán đủ 4 nhóm, mỗi nhóm 4 ký tự. Có thể giữ khoảng trắng. Để trống rồi nhấn Enter để hủy.'
try {
    while ($true) {
        $secure = Read-Host 'Mật khẩu ứng dụng Google gồm 16 ký tự' -AsSecureString
        if ($null -eq $secure) { return }
        try {
            # A paste from a browser may include zero-width separators.
            $secret = ([Net.NetworkCredential]::new('', $secure)).Password -replace '[\s\u200B\uFEFF]', ''
        }
        finally {
            $secure.Dispose()
        }
        if (!$secret) {
            Write-Host 'Đã hủy. Cấu hình hiện tại được giữ nguyên.'
            return
        }
        if ($secret.Length -ne 16) {
            Write-Warning "Đã nhận $($secret.Length)/16 ký tự sau khi bỏ khoảng trắng. Hãy dán lại toàn bộ mật khẩu ứng dụng."
        }
        elseif ($secret -cmatch '[^a-zA-Z0-9]') {
            Write-Warning 'Có ký tự không hợp lệ. Hãy sao chép lại mật khẩu ứng dụng từ Google.'
        }
        else {
            break
        }
        $secret = $null
    }
    # Pass JSON on stdin. The password must not appear in the process arguments or shell history.
    @{
        'PasswordReset:GmailAddress' = $sender
        'PasswordReset:AppPassword' = $secret
        'PasswordReset:PublicOrigin' = $origin.GetLeftPart([UriPartial]::Authority)
    } | ConvertTo-Json -Compress | dotnet user-secrets set --project $project | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Không lưu được cấu hình gửi thư. Hãy kiểm tra .NET SDK.' }
    Write-Host 'Đã lưu cấu hình Gmail. Hãy mở trang Quên mật khẩu và thử với tài khoản LEWA của bạn.' -ForegroundColor Green
    Write-Host "$($origin.GetLeftPart([UriPartial]::Authority))/forgot-password"
}
finally {
    $secret = $null
}
