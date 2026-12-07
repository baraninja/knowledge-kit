# Install knowledge-kit on Windows: the `kp` engine (with the MCP server), where the template is, and the
# five Claude Code skills as directory junctions in ~\.claude\skills. Safe to run again. Publishes nothing.
#   pwsh -File install.ps1 [-Template <mallens-sökväg>]      (standard: ..\knowledge-package-template)
param([string]$Template = "")
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"

$Kit = $PSScriptRoot
if (-not $Template) { $Template = Join-Path (Split-Path $Kit -Parent) "knowledge-package-template" }
$Template = (Resolve-Path $Template).Path
$SkillsDir = if ($env:CLAUDE_SKILLS_DIR) { $env:CLAUDE_SKILLS_DIR } elseif ($env:CLAUDE_CONFIG_DIR) { Join-Path $env:CLAUDE_CONFIG_DIR "skills" } else { Join-Path $HOME ".claude\skills" }

Write-Host "1/3 Installerar motorn kp (med MCP) från $Kit\engine"
uv tool install --force --editable "$(Join-Path $Kit 'engine')[mcp]" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "uv tool install misslyckades" }
if (-not (Get-Command kp -ErrorAction SilentlyContinue)) {
  $bin = (uv tool dir --bin)
  Write-Host "kp finns inte i PATH – kör 'uv tool update-shell' och öppna en ny terminal (verktygsmapp: $bin)"
  exit 1
}
kp --version

Write-Host "2/3 Mallen: $Template"
kp config set template-dir "$Template" | Out-Null
$tag = git -C "$Template" describe --tags --abbrev=0 2>$null
if ($tag) { Write-Host "    senaste mallversion: $tag" }

Write-Host "3/3 Skills i $SkillsDir"
New-Item -ItemType Directory -Force -Path $SkillsDir | Out-Null
foreach ($s in "create-knowledge-package", "create-knowledge-mcp", "create-knowledge-review-web", "distribute-knowledge-package", "maintain-knowledge-package") {
  $link = Join-Path $SkillsDir $s
  $target = Join-Path $Kit "skills\$s"
  $item = Get-Item $link -Force -ErrorAction SilentlyContinue
  if ($item -and $item.LinkType -and ($item.Target -contains $target -or "$($item.Target)" -eq $target)) {
    Write-Host "    /$s finns redan"
  } elseif ($item) {
    Write-Host "    VARNING: $link finns redan och är inte vår länk – lämnas orörd"
  } else {
    # A junction needs no administrator rights or developer mode, unlike a symbolic link.
    New-Item -ItemType Junction -Path $link -Target $target | Out-Null
    Write-Host "    /$s installerad"
  }
}
Write-Host "Klart. Starta om Claude Code (eller en ny session) för att se kommandona."
