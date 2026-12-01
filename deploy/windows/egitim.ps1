# Zamanlanmış Görev (Futbol-egitim, haftada bir, pazartesi gecesi): kendini geliştirme.
# Şampiyon modeli olan her lig yeni maç sonuçlarıyla yeniden eğitilir; yeni sürüm sınavı geçerse
# (test döneminde eskisinden kötü değil, tekdüze tahminden iyi) şampiyon olur ve denetim kaydına
# yazılır. Bellek azsa (botunuzu korumak için) o hafta atlanır. Düşük öncelikle çalışır.
. (Join-Path $PSScriptRoot 'ortak.ps1')
$ErrorActionPreference = 'Continue'
Ortam-Yukle
New-Item -ItemType Directory -Force -Path $Loglar | Out-Null
$log = Join-Path $Loglar 'egitim.log'
if ((Test-Path $log) -and (Get-Item $log).Length -gt 5MB) { Move-Item $log "$log.1" -Force }
$bos = Bos-Bellek-MB
if ($bos -lt 700) {
    Add-Content -Path $log -Value ("{0} atlandı: kullanılabilir bellek az ({1} MB)" -f (Get-Date -Format s), $bos)
    exit 0
}
$out = Join-Path $env:TEMP 'futbol-egitim.txt'
$p = Start-Process -FilePath $MlPy -ArgumentList @('-m', 'mi_ml.cli', 'retrain-all', '--trials', '10') -WorkingDirectory $Kok `
    -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError "$out.hata"
$null = $p.Handle
try { $p.PriorityClass = 'BelowNormal' } catch {}
$p.WaitForExit()
$ozet = (Get-Content $out -ErrorAction SilentlyContinue | Select-Object -Last 1)
Add-Content -Path $log -Value ("{0} retrain-all çıkış={1} {2}" -f (Get-Date -Format s), $p.ExitCode, $ozet)
if ($p.ExitCode -ne 0) { Get-Content "$out.hata" -Tail 20 -ErrorAction SilentlyContinue | Add-Content -Path $log }
Remove-Item $out, "$out.hata" -Force -ErrorAction SilentlyContinue
