# Zegron'un herkese açık Windows paketini gerçek Windows'ta dener.
#   kurulum    : yayındaki sürümün kurulum dosyası sessiz kurulur, dosyaları ZIP ile karşılaştırılır, oyun açılır, sessiz kaldırılır.
#   guncelleme : eski sürüm kurulur, oyun "-guncelle" ile açılır; kendini yenileyip yeniden açması beklenir, dosyalar yeni ZIP ile karşılaştırılır.
$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
$Site = 'https://zegron.com'; $Is = "$env:RUNNER_TEMP\zg"; $Cikti = "$PWD\cikti"
New-Item -ItemType Directory -Force $Is, $Cikti | Out-Null
$script:hata = 0
function Yaz($m) { $s = '{0:HH:mm:ss} {1}' -f (Get-Date), $m; Write-Host $s; Add-Content "$Cikti\sonuc.txt" $s }
function Sina($ad, $ok) { if ($ok) { Yaz "TAMAM  $ad" } else { Yaz "HATA   $ad"; $script:hata++ } }
function Indir($ad, $ozet) {
  if ($ad -notmatch '^[A-Za-z0-9._-]+$') { throw "dosya adi beklenmedik: $ad" }
  & curl.exe -sSfL --retry 3 -o "$Is\$ad" "$Site/$ad"; if ($LASTEXITCODE) { throw "indirilemedi: $ad" }
  Sina "SHA-256 $ad" ((Get-FileHash "$Is\$ad" -Algorithm SHA256).Hash -eq $ozet); "$Is\$ad"
}
Add-Type -AssemblyName System.Drawing, System.Windows.Forms
function Cek($ad) {
  try {
    $b = [Windows.Forms.Screen]::PrimaryScreen.Bounds; $r = New-Object Drawing.Bitmap $b.Width, $b.Height
    $g = [Drawing.Graphics]::FromImage($r); $g.CopyFromScreen($b.Location, [Drawing.Point]::Empty, $b.Size)
    $r.Save("$Cikti\$ad.png", [Drawing.Imaging.ImageFormat]::Png)
    # Ekran gerçekten çizilmiş mi: seyrek örneklemede kaç ayrı renk var
    $renk = @{}; for ($x = 5; $x -lt $b.Width; $x += 37) { for ($y = 5; $y -lt $b.Height; $y += 29) { $renk[$r.GetPixel($x, $y).ToArgb()] = 1 } }
    $g.Dispose(); $r.Dispose(); Yaz "ekran $ad $($b.Width)x$($b.Height), ayri renk $($renk.Count)"; return $renk.Count
  } catch { Yaz "ekran alinamadi: $_"; return 0 }
}
function OyunSureci { Get-Process Zegron -ErrorAction SilentlyContinue | Select-Object -First 1 }
function Karsilastir($zip, $klasor) {
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $z = [IO.Compression.ZipFile]::OpenRead($zip); $s = [Security.Cryptography.SHA256]::Create(); $n = 0; $fark = @()
  foreach ($e in $z.Entries) {
    if ($e.FullName.EndsWith('/')) { continue }
    $n++; $yol = Join-Path $klasor ($e.FullName -replace '^Zegron/', '')
    if (-not (Test-Path -LiteralPath $yol)) { $fark += "yok: $($e.FullName)"; continue }
    $a = $e.Open(); $h1 = [BitConverter]::ToString($s.ComputeHash($a)); $a.Dispose()
    $d = [IO.File]::OpenRead($yol); $h2 = [BitConverter]::ToString($s.ComputeHash($d)); $d.Dispose()
    if ($h1 -ne $h2) { $fark += "farkli: $($e.FullName)" }
  }
  $z.Dispose(); $fark | Select-Object -First 10 | ForEach-Object { Yaz "  $_" }
  Sina "kurulu dosyalar yayindaki ZIP ile ayni ($n dosya)" ($n -gt 20 -and $fark.Count -eq 0)
}
function Gunluk($yol, $ad) {
  if (-not (Test-Path $yol)) { Yaz "gunluk yok: $ad"; return }
  Copy-Item $yol "$Cikti\$ad.txt" -Force; $m = Get-Content $yol
  $m | Where-Object { $_ -match 'Renderer:|Direct3D|Version:.*level|\[Zegron\] güncelleme' } | Select-Object -First 8 | ForEach-Object { Yaz "  $ad> $_" }
  $k = @($m | Where-Object { $_ -match 'Exception|Crash!!!|DllNotFound|Failed to (load|initialize)' }); $k | Select-Object -First 12 | ForEach-Object { Yaz "  $ad!> $_" }
  Sina "$ad icinde istisna yok" ($k.Count -eq 0)
}

Yaz "$((Get-CimInstance Win32_OperatingSystem).Caption) · $((Get-CimInstance Win32_VideoController | Select-Object -First 1).Name) · tur $env:ZG_TUR"
try { Set-DisplayResolution -Width 1920 -Height 1080 -Force } catch { Yaz "cozunurluk degismedi: $_" }
$d = Invoke-RestMethod "$Site/surum.json"; Yaz "sitedeki surum $($d.surum)"
$zip = Indir $d.windows $d.windowsSha256
if ($env:ZG_TUR -eq 'kurulum') { $kur = Indir $d.windowsKurulum $d.windowsKurulumSha256 }
else {
  if ($env:ZG_ESKI -notmatch '^\d+\.\d+\.\d+$') { throw 'eski surum adi gecersiz' }
  $kur = Indir "Zegron-Shadow-Front-$env:ZG_ESKI-Windows-Kurulum.exe" $env:ZG_ESKI_SHA
}

$t = Get-Date; $p = Start-Process $kur '/S' -PassThru -Wait
$K = "$env:LOCALAPPDATA\Programs\Zegron"; $exe = "$K\Zegron.exe"
Yaz "sessiz kurulum cikis $($p.ExitCode), $([int]((Get-Date) - $t).TotalSeconds) sn"
Sina 'kuruldu' ($p.ExitCode -eq 0 -and (Test-Path $exe) -and (Test-Path "$K\Kaldir.exe"))
Sina 'masaustu ve baslat menusu kisayolu' ((Test-Path "$([Environment]::GetFolderPath('Desktop'))\Zegron - Shadow Front.lnk") -and (Test-Path "$([Environment]::GetFolderPath('Programs'))\Zegron\Zegron - Shadow Front.lnk"))

if ($env:ZG_TUR -eq 'kurulum') {
  Karsilastir $zip $K
  Start-Process $exe "-logFile `"$Is\oyun.log`"" -WorkingDirectory $K | Out-Null
  $renk = 0; $once = 0
  foreach ($sn in 15, 30, 60, 90) { Start-Sleep ($sn - $once); $once = $sn; $renk = [Math]::Max($renk, (Cek "acilis-$sn")) }
  $o = OyunSureci; Sina 'oyun 90 saniye sonra acik' ($null -ne $o); if ($o) { Yaz "bellek $([int]($o.WorkingSet64 / 1MB)) MB, yanit veriyor: $($o.Responding)" }
  Sina 'ekran cizildi' ($renk -gt 200)
  Gunluk "$Is\oyun.log" 'oyun'
  Get-Process Zegron -ErrorAction SilentlyContinue | Stop-Process -Force; Start-Sleep 3
  Start-Process "$K\Kaldir.exe" '/S' -Wait; for ($i = 0; $i -lt 30 -and (Test-Path $exe); $i++) { Start-Sleep 1 }
  Sina 'kaldirma kurulum klasorunu sildi' (-not (Test-Path $exe))
} else {
  $ilk = Start-Process $exe "-guncelle -logFile `"$Is\eski.log`"" -WorkingDirectory $K -PassThru; $t = Get-Date; $i = 0
  while (-not $ilk.HasExited -and ((Get-Date) - $t).TotalMinutes -lt 12) { Start-Sleep 10; if ($i++ % 3 -eq 0 -and $i -lt 40) { [void](Cek ("eski-{0:000}" -f ($i * 10))) } }
  Sina "eski surum kendini kapatti ($([int]((Get-Date) - $t).TotalSeconds) sn)" $ilk.HasExited
  Gunluk "$Is\eski.log" 'eski'
  $o = $null; for ($i = 0; $i -lt 90 -and -not $o; $i++) { Start-Sleep 2; $o = OyunSureci | Where-Object Id -ne $ilk.Id }
  Sina "guncelleyici oyunu yeniden acti ($($i * 2) sn)" ($null -ne $o)
  if ($o) {
    $renk = 0; foreach ($n in 1..3) { Start-Sleep 20; $renk = [Math]::Max($renk, (Cek "yeni-$($n * 20)")) }
    Sina 'yeni surum 60 saniye sonra acik' (-not $o.HasExited); Sina 'ekran cizildi' ($renk -gt 200)
  }
  Get-ChildItem "$env:USERPROFILE\AppData\LocalLow" -Recurse -Filter Player.log -ErrorAction SilentlyContinue | Select-Object -First 1 | ForEach-Object { Gunluk $_.FullName 'yeni' }
  Get-Process Zegron -ErrorAction SilentlyContinue | Stop-Process -Force; Start-Sleep 2
  Karsilastir $zip $K
  Yaz "kayitli surum (Program Ekle/Kaldir): $((Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Zegron').DisplayVersion)"
}
Yaz $(if ($script:hata) { "SONUC: $script:hata hata" } else { 'SONUC: hepsi tamam' })
exit [Math]::Min($script:hata, 1)
