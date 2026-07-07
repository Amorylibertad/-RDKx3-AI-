$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Sdk = Join-Path $env:LOCALAPPDATA "Android\Sdk"
$Platform = Join-Path $Sdk "platforms\android-36.1\android.jar"
$Tools = Join-Path $Sdk "build-tools\36.1.0"
$Aapt2 = Join-Path $Tools "aapt2.exe"
$Aapt = Join-Path $Tools "aapt.exe"
$D8 = Join-Path $Tools "d8.bat"
$ZipAlign = Join-Path $Tools "zipalign.exe"
$ApkSigner = Join-Path $Tools "apksigner.bat"

$Build = Join-Path $ProjectRoot "build"
$Generated = Join-Path $Build "generated"
$Classes = Join-Path $Build "classes"
$Dex = Join-Path $Build "dex"
$Dist = Join-Path $ProjectRoot "dist"
$KeystoreDir = Join-Path $ProjectRoot "keystore"
$Keystore = Join-Path $KeystoreDir "rdk-care-debug.keystore"

if (Test-Path -LiteralPath $Build) {
    Remove-Item -LiteralPath $Build -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $Build, $Generated, $Classes, $Dex, $Dist, $KeystoreDir | Out-Null

$CompiledResources = Join-Path $Build "compiled-res.zip"
$UnsignedApk = Join-Path $Build "unsigned.apk"
$AlignedApk = Join-Path $Build "aligned.apk"
$FinalApk = Join-Path $Dist "rdk-care-lan-debug.apk"
$ClassesJar = Join-Path $Build "classes.jar"

& $Aapt2 compile --dir (Join-Path $ProjectRoot "res") -o $CompiledResources
if ($LASTEXITCODE -ne 0) { throw "aapt2 compile failed" }

& $Aapt2 link `
    -o $UnsignedApk `
    -I $Platform `
    --manifest (Join-Path $ProjectRoot "AndroidManifest.xml") `
    --java $Generated `
    --min-sdk-version 24 `
    --target-sdk-version 36 `
    --version-code 3 `
    --version-name "0.3.0" `
    $CompiledResources
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

$Sources = @(
    Get-ChildItem -LiteralPath (Join-Path $ProjectRoot "src") -Recurse -Filter *.java |
        ForEach-Object { $_.FullName }
)
$Sources += @(
    Get-ChildItem -LiteralPath $Generated -Recurse -Filter *.java |
        ForEach-Object { $_.FullName }
)

$JavacArguments = @(
    "-encoding", "UTF-8",
    "-source", "11",
    "-target", "11",
    "-classpath", $Platform,
    "-d", $Classes
) + $Sources
& javac @JavacArguments
if ($LASTEXITCODE -ne 0) { throw "javac failed" }

& jar --create --file $ClassesJar -C $Classes .
if ($LASTEXITCODE -ne 0) { throw "jar failed" }

& $D8 --release --min-api 24 --lib $Platform --output $Dex $ClassesJar
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

Push-Location $Dex
try {
    & $Aapt add -f $UnsignedApk "classes.dex"
    if ($LASTEXITCODE -ne 0) { throw "aapt add classes.dex failed" }
}
finally {
    Pop-Location
}

& $ZipAlign -f 4 $UnsignedApk $AlignedApk
if ($LASTEXITCODE -ne 0) { throw "zipalign failed" }

if (-not (Test-Path -LiteralPath $Keystore)) {
    & keytool -genkeypair -noprompt `
        -keystore $Keystore `
        -storepass android `
        -alias androiddebugkey `
        -keypass android `
        -dname "CN=RDK Care Debug,O=RDK Care,C=CN" `
        -keyalg RSA `
        -keysize 2048 `
        -validity 10000
    if ($LASTEXITCODE -ne 0) { throw "keytool failed" }
}

& $ApkSigner sign `
    --ks $Keystore `
    --ks-pass pass:android `
    --key-pass pass:android `
    --out $FinalApk `
    $AlignedApk
if ($LASTEXITCODE -ne 0) { throw "apksigner sign failed" }

& $ApkSigner verify --verbose --print-certs $FinalApk
if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed" }

$Hash = Get-FileHash -Algorithm SHA256 -LiteralPath $FinalApk
Write-Output "APK=$FinalApk"
Write-Output "SHA256=$($Hash.Hash.ToLower())"
