<#
.SYNOPSIS
    InfraPulse Cosmos Stay Hotel operational control script.
.DESCRIPTION
    Provides Start, Stop, Restart, Status, Backup, Restore, and Install-StartupTask
    for the local Docker Compose deployment and Windows Network Agent.
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("Start", "Stop", "Restart", "Status", "Backup", "Restore", "Install-StartupTask", "Install-Agent", "Uninstall-Agent")]
    [string]$Action,

    [string]$ComposeDir = "C:\AI\InfraPulse-v180-demo",
    [string]$ComposeFile = "compose.yml",
    [string]$BackupDir = "C:\AI\InfraPulse-backups",
    [string]$BackupFile = "",
    [string]$RepoDir = "C:\AI\InfraPulse-v190"
)

$ErrorActionPreference = "Stop"

function Invoke-Compose {
    param([string[]]$Args)
    Push-Location $ComposeDir
    try {
        & docker compose -f $ComposeFile @Args
        if ($LASTEXITCODE -ne 0) {
            throw "docker compose failed with exit code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

function Get-PostgresContainer {
    Push-Location $ComposeDir
    try {
        $cid = (& docker compose -f $ComposeFile ps -q postgres).Trim()
        return $cid
    }
    finally {
        Pop-Location
    }
}

switch ($Action) {
    "Start" {
        Invoke-Compose @("up", "-d")
        Write-Host "InfraPulse started. Checking http://127.0.0.1:8088/ready ..."
        for ($i = 0; $i -lt 20; $i++) {
            try {
                $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8088/ready" -TimeoutSec 3
                Write-Host ("Ready: " + ($resp | ConvertTo-Json -Compress))
                break
            }
            catch {
                Start-Sleep -Seconds 2
            }
        }
    }
    "Stop" {
        Invoke-Compose @("stop")
    }
    "Restart" {
        Invoke-Compose @("restart")
    }
    "Status" {
        Invoke-Compose @("ps")
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:8088/health" -TimeoutSec 3
            Write-Host ("UI Health: " + ($health | ConvertTo-Json -Compress))
        }
        catch {
            Write-Warning "UI Health check failed: $_"
        }
        $os = Get-CimInstance Win32_OperatingSystem
        $freeMb = [math]::Round($os.FreePhysicalMemory / 1024, 1)
        $totalMb = [math]::Round($os.TotalVisibleMemorySize / 1024, 1)
        $disk = Get-PSDrive C
        $freeGb = [math]::Round($disk.Free / 1GB, 2)
        Write-Host "Host RAM Free: $freeMb MB / $totalMb MB | C: Free: $freeGb GB"
        & docker stats --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}"
    }
    "Backup" {
        New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
        $cid = Get-PostgresContainer
        if (-not $cid) { throw "Postgres container is not running" }
        $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
        $dest = Join-Path $BackupDir "infrapulse-$stamp.dump"
        & docker exec $cid pg_dump -U infrapulse -d infrapulse_demo -Fc -f /tmp/infrapulse.dump
        if ($LASTEXITCODE -ne 0) { throw "pg_dump failed" }
        & docker cp "${cid}:/tmp/infrapulse.dump" $dest
        & docker exec $cid rm -f /tmp/infrapulse.dump
        $hash = (Get-FileHash $dest -Algorithm SHA256).Hash
        Write-Host "Backup created: $dest (SHA256: $hash)"
    }
    "Restore" {
        if (-not $BackupFile -or -not (Test-Path $BackupFile)) {
            throw "Specify a valid -BackupFile path"
        }
        $cid = Get-PostgresContainer
        if (-not $cid) { throw "Postgres container is not running" }
        & docker cp $BackupFile "${cid}:/tmp/restore.dump"
        & docker exec $cid pg_restore -U infrapulse -d infrapulse_demo --clean --if-exists /tmp/restore.dump
        $rc = $LASTEXITCODE
        & docker exec $cid rm -f /tmp/restore.dump
        if ($rc -ne 0) { throw "pg_restore failed with exit code $rc" }
        Write-Host "Restore completed from $BackupFile"
    }
    "Install-StartupTask" {
        $scriptPath = $MyInvocation.MyCommand.Path
        $taskName = "InfraPulse-Hotel-Stack"
        $actionObj = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`" Start -ComposeDir `"$ComposeDir`" -ComposeFile `"$ComposeFile`""
        $triggerObj = New-ScheduledTaskTrigger -AtStartup
        $settingsObj = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
        Register-ScheduledTask -TaskName $taskName -Action $actionObj -Trigger $triggerObj -Settings $settingsObj -Force | Out-Null
        Write-Host "Registered startup task: $taskName"
    }
    "Install-Agent" {
        $agentRunner = Join-Path $RepoDir "scripts\hotel\start-agent.ps1"
        $taskName = "InfraPulse-Windows-Agent"
        $actionObj = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$agentRunner`" -RepoDir `"$RepoDir`""
        $triggerObj = New-ScheduledTaskTrigger -AtLogOn
        $settingsObj = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
        Register-ScheduledTask -TaskName $taskName -Action $actionObj -Trigger $triggerObj -Settings $settingsObj -Force | Out-Null
        Write-Host "Registered Windows Agent task: $taskName"
    }
    "Uninstall-Agent" {
        Unregister-ScheduledTask -TaskName "InfraPulse-Windows-Agent" -Confirm:$false -ErrorAction SilentlyContinue
        Write-Host "Unregistered Windows Agent task: InfraPulse-Windows-Agent"
    }
}
