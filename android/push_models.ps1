param([switch]$VerifyOnly)
$ErrorActionPreference = 'Stop'
Import-Module Microsoft.PowerShell.Utility -ErrorAction Stop

# Check everything before touching the USB device. Paths in the signed-off list
# mirror the tablet's model directory and are independent of the build machine.
$checklist = Join-Path $PSScriptRoot 'models.sha256'
$expected = '2ec626ba96231dbb484203133d8e99618c64de391945c8e76460973352d5e04c'
if ((Get-FileHash -LiteralPath $checklist -Algorithm SHA256).Hash -ne $expected) {
    throw 'Danh sách kiểm tra bị thay đổi. Hãy chép lại cả thư mục MediVoice_Android.'
}
Write-Host 'Đang kiểm tra các mô hình. Vui lòng đợi…'
$models = [ordered]@{}
foreach ($line in Get-Content -LiteralPath $checklist -Encoding ASCII) {
    $hash, $rel = $line -split '  ', 2
    $file = Join-Path $PSScriptRoot $rel
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Thiếu tệp $rel" }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $hash) {
        throw "Tệp bị lỗi. Chép lại $rel rồi chạy lại."
    }
    if ($rel.StartsWith('models/')) { $models[$rel] = $hash }
}
Write-Host "Bộ cài đã được kiểm tra. Đủ $($models.Count) tệp mô hình và dữ liệu kèm theo."
$packs = [ordered]@{vsl_basic = 131; asl_basic = 157}
foreach ($pack in $packs.Keys) {
    $metadata = "models/sign/$pack.json"
    $model = "models/sign/$pack.onnx"
    if (!$models.Contains($model) -or !$models.Contains($metadata)) {
        throw "Thiếu dữ liệu nhận diện $pack."
    }
    $info = Get-Content -LiteralPath (Join-Path $PSScriptRoot $metadata) -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($info.pack -cne $pack -or $info.labels.Count -ne $packs[$pack] -or $info.sha -ne $models[$model].Substring(0,16)) {
        throw "Mô hình không khớp với danh sách kí hiệu."
    }
}

if ($VerifyOnly) { return }

$adb = if ($env:ADB) { $env:ADB } else { (Get-Command adb -ErrorAction Stop).Source }
$package = 'vn.medivoice.edge'
$directory = "/sdcard/Android/data/$package/files"

function Invoke-MediVoiceDevice([string[]]$Arguments) {
    # adb may send normal progress and startup messages to stderr.
    $ErrorActionPreference = 'Continue'
    $output = & $adb -s $serial @Arguments 2>&1
    $code = $LASTEXITCODE
    $result = ($output | Out-String).Trim()
    if ($code -ne 0 -or $result -match '(?m)^(Failure|Error:)') {
        throw "ADB gặp lỗi. $result"
    }
    return $result
}

function Test-MediVoiceCopy([string]$Target, [string]$Hash) {
    $result = Invoke-MediVoiceDevice @('shell', "if [ -f '$Target' ]; then sha256sum '$Target'; fi")
    return (($result -split '\s+', 2)[0] -eq $Hash)
}

function Copy-MediVoiceModel([string]$Relative, [string]$Hash) {
    $from = Join-Path $PSScriptRoot $Relative
    $to = "$directory/$Relative"
    $parent = $to.Substring(0, $to.LastIndexOf('/'))
    if (Test-MediVoiceCopy $to $Hash) { return }
    $null = Invoke-MediVoiceDevice @('shell', 'mkdir', '-p', $parent)
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            $null = Invoke-MediVoiceDevice @('push', $from, $to)
            if (Test-MediVoiceCopy $to $Hash) { return }
            throw 'Nội dung trên thiết bị chưa khớp.'
        } catch {
            if ($attempt -eq 3) { throw "Không chép được $Relative. $($_.Exception.Message)" }
            Write-Host 'Đang thử lại…'
            Start-Sleep -Seconds 1
        }
    }
}

# Select a single *USB* transport and keep using that serial throughout.
Write-Host 'Kết nối một máy Android qua USB, mở khóa màn hình và cho phép gỡ lỗi USB.'
$response = & $adb -d get-serialno
if ($LASTEXITCODE -ne 0 -or !$response -or $response -eq 'unknown') {
    throw 'Chưa kết nối được một thiết bị Android. Kiểm tra cáp dữ liệu và quyền gỡ lỗi USB.'
}
$serial = ($response | Out-String).Trim()
$sdk = Invoke-MediVoiceDevice @('shell', 'getprop', 'ro.build.version.sdk')
$abi = Invoke-MediVoiceDevice @('shell', 'getprop', 'ro.product.cpu.abilist')
if ([int]$sdk -lt 29 -or ($abi -split ',') -notcontains 'arm64-v8a') {
    throw 'Bản này cần máy Android 10 trở lên, hỗ trợ ứng dụng ARM64.'
}
$null = Invoke-MediVoiceDevice @('shell', 'am', 'force-stop', $package)

$i = 0
foreach ($row in $models.GetEnumerator()) {
    $i++
    Write-Host "[$i/$($models.Count)] $($row.Key)"
    Copy-MediVoiceModel $row.Key $row.Value
}
# Verify the four files on the same USB device before retiring the named older assets.
foreach ($pack in $packs.Keys) {
    foreach ($ext in 'onnx','json') {
        $relative = "models/sign/$pack.$ext"
        if (!(Test-MediVoiceCopy "$directory/$relative" $models[$relative])) {
            throw "Thiếu tệp hoặc kiểm tra không đạt. Giữ lại mô hình cũ."
        }
    }
}
# An adb-created directory can be private to shell. The app only needs read access.
$null = Invoke-MediVoiceDevice @('shell', "find $directory/models -type d -exec chmod 755 {} + && find $directory/models -type f -exec chmod 644 {} +")
$null = Invoke-MediVoiceDevice @('shell', 'am', 'start', '-W', '-n', "$package/.MainActivity")
Write-Host 'Đã chép và kiểm tra đủ mô hình trên thiết bị. Bạn có thể rút cáp.'
