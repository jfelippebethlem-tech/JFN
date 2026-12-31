$ErrorActionPreference='Continue'
$log='C:\JFN-Fluxo\compactar.log'; $v='C:\Users\iterj\AppData\Local\wsl\ubuntu-20261202\ext4.vhdx'; $pausa='C:\JFN-Fluxo\PAUSA'
function D($m){ Add-Content $log ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'),$m) }
function GB { [math]::Round((Get-Item $v).Length/1GB,1) }
D "INICIO vhdx=$(GB) GB; C livre=$([math]::Round((Get-PSDrive C).Free/1GB,1)) GB"
New-Item $pausa -ItemType File -Force | Out-Null
try {
  & wsl.exe -d Ubuntu -u iterj -e bash /mnt/c/Users/iterj/b56/drena.sh 2>&1 | % { D "drena: $_" }
  & wsl.exe -d Ubuntu -u root -e /usr/sbin/fstrim -v / 2>&1 | % { D "fstrim: $_" }   # sem isto o diskpart devolveu 20 de 250 GB (31/12/2026)
  Set-Service WSLService -StartupType Disabled
  & wsl.exe --shutdown; Start-Sleep 8
  Stop-Service WSLService -Force; Start-Sleep 8
  D "servico WSL: $((Get-Service WSLService).Status); vmmem: $(@(Get-Process vmmem* -ErrorAction SilentlyContinue).Count)"
  $dp="select vdisk file=`"$v`"`r`nattach vdisk readonly`r`ncompact vdisk`r`ndetach vdisk`r`nexit`r`n"
  Set-Content C:\JFN-Fluxo\compactar.dp $dp -Encoding ASCII
  & diskpart /s C:\JFN-Fluxo\compactar.dp 2>&1 | ? { "$_".Trim() -and "$_" -notmatch '%|percent|por cento' } | % { D "diskpart: $_" }
  D "diskpart rc=$LASTEXITCODE vhdx=$(GB) GB; C livre=$([math]::Round((Get-PSDrive C).Free/1GB,1)) GB"
} catch { D "ERRO $_" } finally {
  Set-Service WSLService -StartupType Automatic; Start-Service WSLService
  Remove-Item $pausa -Force
  & wsl.exe -d Ubuntu -u root -e bash -c "mount | grep ' / '; dmesg | grep -ciE 'ext4.*error|I/O error'" 2>&1 | % { D "wsl: $_" }
  D "FIM"
}
