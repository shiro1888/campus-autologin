# =====================================================================
#  Campus AutoLogin —— Git 历史敏感凭据清洗工具
#  注意：在执行本脚本前，请务必先登录校园网自助服务网站修改一次密码！
#
#  安全说明：本工具需要把历史旧凭据作为 git log -S 的命令行参数，并写入
#  %TEMP% 下的临时规则文件（正常情况下由 finally 删除）。凭据会短暂出现在
#  进程命令行与临时文件中，请勿在会被审计/共享的机器上执行；强杀进程可能
#  导致临时文件残留，必要时手动清理 %TEMP%\campus_filter_rules_*.txt。
#  本仓库历史已清洗完成，当前**无需**执行本脚本。
# =====================================================================
[CmdletBinding()]
param(
    [string]$Account,
    [string]$Password,
    [switch]$ForcePush
)

$ErrorActionPreference = "Stop"
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    [Console]::InputEncoding  = [System.Text.Encoding]::UTF8
} catch {}
$here = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
Set-Location $here

# ---------------------------------------------------------------------
# Git 原生命令执行包装函数
# 解决 PowerShell 5.1 下原生命令输出到 stderr 触发终止性异常的问题
# ---------------------------------------------------------------------
function Invoke-Git {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$GitArgs,
        [switch]$AllowFail
    )
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & git @GitArgs 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEAP
    }
    if ($code -ne 0 -and -not $AllowFail) {
        $msg = if ($out) { ($out | Out-String).Trim() } else { "退出码 $code" }
        throw "git $($GitArgs -join ' ') 执行失败 (退出码 $code): $msg"
    }
    return $out
}

# git-filter-repo 有两种可用形态：PATH 上的可执行文件，或 python 模块。
# 预检与真正执行必须走同一种形态，否则「预检通过、重写时 git 找不到命令」。
function Invoke-FilterRepo {
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet('exe', 'module')]
        [string]$Mode,
        [Parameter(Mandatory = $true)]
        [string[]]$RepoArgs
    )
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        if ($Mode -eq 'module') {
            $out = & python -m git_filter_repo @RepoArgs 2>&1
        } else {
            $out = & git filter-repo @RepoArgs 2>&1
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEAP
    }
    if ($code -ne 0) {
        $msg = if ($out) { ($out | Out-String).Trim() } else { "退出码 $code" }
        throw "git-filter-repo ($Mode) 执行失败 (退出码 $code): $msg"
    }
    return $out
}

# Windows PowerShell 5.1 调用原生命令时不会转义参数内的双引号（会被 CommandLineToArgvW 剥离），
# 并在参数含未引号空白时自动外包 "..."（但不翻倍末尾反斜杠，导致尾部 \ 转义闭合引号）；
# 若所有空白均位于奇数个双引号之后，PS 5.1 会误判为「已在引号内」而不加外层引号。
# 常规场景按 MSVC 规则转义双引号，在会被外包引号时翻倍末尾反斜杠；仅当所有空白均被
# 奇数个双引号前置时改用 MSVC/UCRT/MinGW 的双写引号（""），保证空白前引号数为偶数。
# PowerShell 7+ 会按 $PSNativeCommandArgumentPassing 自行转义，不能套用 PS 5.1 的补偿规则。
function ConvertTo-NativeArg {
    param([string]$Value)
    if ($PSVersionTable.PSVersion.Major -ge 7) { return $Value }
    $escaped = $Value -replace '(\\*)"', '$1$1\"'
    if ($escaped -match '\s') {
        if ($escaped -match '^([^"]*"[^"]*")*[^"]*\s') {
            $escaped = $escaped -replace '(\\+)$', '$1$1'
        } else {
            $escaped = ($Value -replace '(\\*)"', '$1$1""') -replace '(\\+)$', '$1$1'
        }
    }
    return $escaped
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Red
Write-Host "  Campus AutoLogin - Git 历史敏感凭据清洗脚本" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Red
Write-Host ""
Write-Host "  [重要前置要求]" -ForegroundColor Cyan
Write-Host "  无论是否清理 Git 历史，请确认已在学校校园网门户修改过个人密码！" -ForegroundColor Yellow
Write-Host "  只有在网关端废弃旧密码，才能彻底消除泄露风险。"
Write-Host ""

# 0. 工作区干净性预检（放宽未跟踪文件，只检查已跟踪文件的修改/暂存）
$dirty = Invoke-Git @('status', '--porcelain', '--untracked-files=no')
if ($dirty) {
    Write-Host "  [错误] 检测到已跟踪文件有未提交的修改，git filter-repo 要求干净工作区。" -ForegroundColor Red
    Write-Host "         请先提交、暂存或放弃工作区修改后再运行本脚本。" -ForegroundColor Yellow
    Write-Host ""
    exit 1
}

# 1. 检测 git-filter-repo 工具（可执行文件优先，其次 python 模块）
#    这里只记录调用形态，不立即退出：错误凭据的前置拦截应先于工具检查执行，
#    否则 E2E 在「未安装工具」环境会把工具缺失误判成「密码未命中历史」。
#    用与 Invoke-FilterRepo 相同的调用方式预检 --version，避免损坏的垫片或假命中。
$filterRepoMode = $null
if (Get-Command "git-filter-repo" -ErrorAction SilentlyContinue) {
    try {
        Invoke-FilterRepo -Mode 'exe' -RepoArgs @('--version') | Out-Null
        $filterRepoMode = 'exe'
    } catch {
        $filterRepoMode = $null
    }
}
if (-not $filterRepoMode -and (Get-Command "python" -ErrorAction SilentlyContinue)) {
    try {
        Invoke-FilterRepo -Mode 'module' -RepoArgs @('--version') | Out-Null
        $filterRepoMode = 'module'
    } catch {
        $filterRepoMode = $null
    }
}

# 2. 运行时获取需要脱敏的凭据（不将任何明文写入脚本自身）
# 本仓库已精简为纯 Chrome 扩展，不再有 config.json；凭据一律由参数或交互输入。
if (-not $Account) {
    $rawAccount = Read-Host "请输入【历史中泄露的旧账号/手机号】（直接回车可跳过）"
    $Account = if ($null -ne $rawAccount) { $rawAccount.Trim() } else { '' }
}

if (-not $Password) {
    $secPass = Read-Host "请输入【历史中泄露的旧密码】（掩码安全输入，回车退出）" -AsSecureString
    if ($secPass) {
        $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secPass)
        try {
            $Password = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        } finally {
            [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }
}

if ([string]::IsNullOrWhiteSpace($Account) -and [string]::IsNullOrWhiteSpace($Password)) {
    Write-Host "  [错误] 未提供需要抹除的历史旧账号或旧密码，已取消操作。" -ForegroundColor Red
    Write-Host ""
    exit 1
}

# 3. 前置存在性检查：确保输入的凭据真实存在于 Git 历史中，杜绝空转与误报
Write-Host "  [1/5] 执行前置定位检查（确认凭据真实存在于历史提交中）..." -ForegroundColor Green
if (-not [string]::IsNullOrWhiteSpace($Password)) {
    $prePass = Invoke-Git @('log', '--all', '--oneline', "-S$(ConvertTo-NativeArg $Password)") -AllowFail
    if (-not $prePass) {
        Write-Host "  [错误] 目标旧密码在 Git 全历史中未找到任何匹配记录！" -ForegroundColor Red
        Write-Host "         可能原因：您输入的是新密码，或密码拼写有误。" -ForegroundColor Yellow
        Write-Host "         也可能历史已清洗完成 —— 此时无需再运行本脚本，可改用 git log --all -S<旧凭据> 复核。" -ForegroundColor Yellow
        Write-Host "         脚本必须在历史中检索到泄露记录才可执行清洗。尚未改动任何历史，已安全终止。" -ForegroundColor Yellow
        Write-Host ""
        exit 1
    }
    Write-Host "  [OK] 已在 Git 历史中精确定位到旧密码记录。" -ForegroundColor Green
}
if (-not [string]::IsNullOrWhiteSpace($Account)) {
    $preAcc = Invoke-Git @('log', '--all', '--oneline', "-S$(ConvertTo-NativeArg $Account)") -AllowFail
    if (-not $preAcc) {
        Write-Host "  [错误] 目标旧账号在 Git 全历史中未找到任何匹配记录！" -ForegroundColor Red
        Write-Host "         可能原因：账号拼写有误。尚未改动任何历史，已安全终止。" -ForegroundColor Yellow
        Write-Host ""
        exit 1
    }
    Write-Host "  [OK] 已在 Git 历史中精确定位到旧账号记录。" -ForegroundColor Green
}

# 凭据前置检查已完成，此时再确认工具可用性：缺工具时尚未改动任何历史，可安全退出。
if (-not $filterRepoMode) {
    Write-Host "  [错误] 未检测到可用的 git-filter-repo。" -ForegroundColor Red
    Write-Host "  请先运行以下命令安装后重试:" -ForegroundColor Yellow
    Write-Host "      pip install git-filter-repo" -ForegroundColor White
    Write-Host "  若已安装但命令不可用，请把 Python 的 Scripts 目录加入 PATH，" -ForegroundColor Yellow
    Write-Host "  或确认 python -m git_filter_repo --version 能正常执行。" -ForegroundColor Yellow
    Write-Host ""
    exit 1
}

# 4.0 记录重写前的 origin 地址：filter-repo 会移除 origin，重写后需原样恢复。
# 绝不能硬编码仓库地址 —— fork / 换源后强行指向原地址会把本地历史推到错误仓库。
$originalOriginUrl = $null
$originBefore = Invoke-Git @('remote', 'get-url', 'origin') -AllowFail
if ($LASTEXITCODE -eq 0 -and $originBefore) { $originalOriginUrl = ($originBefore | Select-Object -First 1).ToString().Trim() }

# 4. 动态生成临时脱敏规则文件并执行重写
Write-Host "  [2/5] 开始重写 Git 历史对象（脱敏账号密码并移除历史 config.json）..." -ForegroundColor Green
# 按字面量长度降序排列规则：校园网默认密码常为学号/手机号后 6 位，若短密码排在长账号前面，
# filter-repo 会先把账号尾部替换掉，导致整段账号规则失配并残留账号前缀。
$ruleEntries = @()
if (-not [string]::IsNullOrWhiteSpace($Password)) {
    $ruleEntries += [pscustomobject]@{ Len = $Password.Length; Line = "literal:${Password}==>REDACTED_CAMPUS_PASSWORD" }
}
if (-not [string]::IsNullOrWhiteSpace($Account)) {
    $ruleEntries += [pscustomobject]@{ Len = $Account.Length; Line = "literal:${Account}==>REDACTED_CAMPUS_ACCOUNT" }
}
$rules = [System.Collections.Generic.List[string]]::new()
foreach ($entry in ($ruleEntries | Sort-Object -Property Len -Descending)) {
    $rules.Add($entry.Line)
}

$rulesFile = Join-Path $env:TEMP ("campus_filter_rules_" + [System.Guid]::NewGuid().ToString("N") + ".txt")
# 规则必须写为无 BOM 的 UTF-8：账号/密码可能含中文等非 ASCII 字符，
# 用 ASCII 会把它们写成 "?"，导致规则与历史中的真实凭据不匹配、重写后自检才失败（历史已被改写）。
[System.IO.File]::WriteAllLines($rulesFile, [string[]]$rules, (New-Object System.Text.UTF8Encoding($false)))

# 记录重写前的 HEAD，供事后验证「含凭据的旧对象」是否已被物理回收
$preRewriteHead = (Invoke-Git @('rev-parse', 'HEAD') -AllowFail)
if ($LASTEXITCODE -eq 0 -and $preRewriteHead) { $preRewriteHead = ($preRewriteHead | Select-Object -First 1).ToString().Trim() } else { $preRewriteHead = $null }

try {
    Invoke-FilterRepo -Mode $filterRepoMode -RepoArgs @(
        '--replace-text', $rulesFile,
        '--path', 'config.json',
        '--invert-paths',
        '--force'
    )
    Write-Host "  [OK] 历史对象重写完成。" -ForegroundColor Green
} finally {
    if (Test-Path $rulesFile) { Remove-Item $rulesFile -Force -ErrorAction SilentlyContinue }
}

# 5. 清洗后自检：多层校验确保目标彻底归零且无遗留明文凭据
Write-Host "  [3/5] 执行清洗后多维度自检..." -ForegroundColor Green

# 5.1 目标凭据归零校验
foreach ($secret in @($Password, $Account)) {
    if ([string]::IsNullOrWhiteSpace($secret)) { continue }
    $hits = Invoke-Git @('log', '--all', '--oneline', "-S$(ConvertTo-NativeArg $secret)") -AllowFail
    if ($hits) {
        $count = ($hits | Measure-Object).Count
        Write-Host ""
        Write-Host "  [严重错误] 清洗自检失败！历史中仍检出 $count 处凭据残留！" -ForegroundColor Red
        Write-Host "             尚未推送到远端，本次清洗已终止。请排查后重试。" -ForegroundColor Yellow
        Write-Host ""
        exit 1
    }
}

# 5.2 config.json 历史移除校验
$cfgHits = Invoke-Git @('log', '--all', '--oneline', '--', 'config.json') -AllowFail
if ($cfgHits) {
    Write-Host ""
    Write-Host "  [严重错误] 清洗自检失败！历史中仍残留 config.json！已终止推送。" -ForegroundColor Red
    Write-Host ""
    exit 1
}

# 5.3 全历史代码凭据模式扫描（动态收集合法占位符，强制要求 PCRE 环视引擎）
$pcreCheck = Invoke-Git @('grep', '-P', '-q', '^$', 'HEAD') -AllowFail
if ($LASTEXITCODE -ne 0 -and ($pcreCheck -match "cannot use Perl-compatible regexes" -or $pcreCheck -match "PCRE")) {
    Write-Host "  [错误] 当前 Git 环境不支持 PCRE (-P)，无法执行精确的历史凭据扫描。" -ForegroundColor Red
    Write-Host "         请安装或升级官方 Git for Windows 后重试（自检宁可失败也不放过疑似泄露）。" -ForegroundColor Yellow
    Write-Host ""
    exit 1
}

$benignTokens = [System.Collections.Generic.List[string]]::new()
# 内置排除表已独立覆盖历史中出现过的全部占位符
# （"校园网密码 —— 请填入你自己的" 等），不依赖任何已移除的模板文件。
foreach ($item in @('123', '你的密码', '校园网密码', 'REDACTED', 'example')) {
    $benignTokens.Add($item)
}
$tokenPattern = ($benignTokens | Sort-Object -Unique | Where-Object { $_ } | ForEach-Object { [regex]::Escape($_) }) -join '|'
# 使用 PCRE 十六进制转义 \x22 匹配双引号，避免 Windows PowerShell 5.1 传参给原生进程时剥离字面量 "
$credPat = "(?<![a-zA-Z0-9_])password[\x22']?[[:space:]]*[:=][[:space:]]*[\x22'](?!$tokenPattern)[^\x22']{3,}[\x22']"

$leak = @()
foreach ($rev in (Invoke-Git @('rev-list', '--all'))) {
    $hit = Invoke-Git @('grep', '-i', '-l', '-P', $credPat, $rev) -AllowFail
    if ($LASTEXITCODE -eq 0 -and $hit) { $leak += $hit }
}
$leak = $leak | Sort-Object -Unique
if ($leak.Count -gt 0) {
    Write-Host ""
    Write-Host "  [严重错误] 历史中仍检出 $($leak.Count) 处疑似凭据残留，尚未推送，已终止：" -ForegroundColor Red
    $leak | Select-Object -First 5 | ForEach-Object { Write-Host "    $_" -ForegroundColor DarkGray }
    Write-Host ""
    exit 1
}
Write-Host "  [OK] 自检全部通过：全历史目标归零、config.json 已抹除、无凭据字面量残留。" -ForegroundColor Green

# 6. 恢复重写前的原始 origin（filter-repo 会移除 origin，须原样恢复，绝不硬编码仓库地址）
Write-Host "  [4/5] 恢复远程仓库 origin 并准备推送..." -ForegroundColor Green
if (-not $originalOriginUrl) {
    Write-Host "  [警告] 未检测到原始 origin，跳过远程绑定；请手动配置 origin 后再推送。" -ForegroundColor Yellow
} else {
    $remotes = Invoke-Git @('remote') -AllowFail
    if ($LASTEXITCODE -eq 0 -and ($remotes -contains 'origin')) {
        Invoke-Git @('remote', 'set-url', 'origin', $originalOriginUrl)
    } else {
        Invoke-Git @('remote', 'add', 'origin', $originalOriginUrl)
    }
    Write-Host "  [OK] 已恢复原始远程 origin: $originalOriginUrl" -ForegroundColor Green
}

# 7. 远程推送
if ($ForcePush) {
    if (-not $originalOriginUrl) {
        Write-Host "  [警告] 指定了 -ForcePush，但未检测到原始 origin，已跳过远程推送；请先手动配置 origin 再推送。" -ForegroundColor Yellow
    } else {
        Write-Host "  正在推送分支与标签..." -ForegroundColor Yellow
        Invoke-Git @('push', 'origin', '--force', '--all')
        Invoke-Git @('push', 'origin', '--force', '--tags')
        Write-Host "  [完成] 本地全部分支/标签已强制推送覆盖。" -ForegroundColor Green
        Write-Host "  [注意] 只覆盖了本地存在的分支/标签；若远端存在本地没有的旧分支或旧标签，" -ForegroundColor Yellow
        Write-Host "         它们仍指向旧提交，需手动删除（git push origin --delete <分支/标签>）或改用 --mirror。" -ForegroundColor Yellow
    }
} else {
    Write-Host ""
    Write-Host "  本地历史已完成清洗并通过全量自检！请执行以下命令完成强制推送:" -ForegroundColor Cyan
    Write-Host "      git push origin --force --all" -ForegroundColor White
    Write-Host "      git push origin --force --tags" -ForegroundColor White
    Write-Host ""
    Write-Host "  （提示: 下次可直接带 -ForcePush 参数一键推送）" -ForegroundColor Gray
}

# 8. 清理本地备份与缓存残留：确保含凭据的旧对象在本地被物理清除
Write-Host "  [5/5] 清理本地备份与缓存残留（reflog / ORIG_HEAD / 悬空对象 / filter-repo 元数据）..." -ForegroundColor Green
try {
    $gitDirOut = Invoke-Git @('rev-parse', '--absolute-git-dir') -AllowFail
    $gitDir = if ($LASTEXITCODE -eq 0 -and $gitDirOut) { ($gitDirOut | Select-Object -First 1).ToString().Trim() } else { '' }
    if ($gitDir -and (Test-Path $gitDir)) {
        # reflog 会引用重写前的旧提交，过期后旧对象才可能被真正回收
        Invoke-Git @('reflog', 'expire', '--expire=now', '--all') -AllowFail | Out-Null
        # ORIG_HEAD 可能指向重写前的 HEAD，会"钉住"含凭据的旧提交
        $origHeadPath = Join-Path $gitDir 'ORIG_HEAD'
        if (Test-Path $origHeadPath) { Remove-Item $origHeadPath -Force -ErrorAction SilentlyContinue }
        # filter-repo 遗留的 commit-map / ref-map 等映射元数据
        $frDir = Join-Path $gitDir 'filter-repo'
        if (Test-Path $frDir) { Remove-Item $frDir -Recurse -Force -ErrorAction SilentlyContinue }
    }
    # 物理回收不可达对象（含旧凭据的历史提交）
    Invoke-Git @('gc', '--prune=now', '--quiet') -AllowFail | Out-Null

    # 验证：重写前的提交对象已不可达（cat-file -e 对已回收对象返回非 0）
    if ($preRewriteHead) {
        Invoke-Git @('cat-file', '-e', $preRewriteHead) -AllowFail | Out-Null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "  [警告] 重写前的提交对象仍可访问，请手动执行：" -ForegroundColor Yellow
            Write-Host "         git reflog expire --expire=now --all" -ForegroundColor Gray
            Write-Host "         git gc --prune=now" -ForegroundColor Gray
        } else {
            Write-Host "  [OK] 本地备份与缓存已清理：reflog 已过期、ORIG_HEAD 已移除、旧对象已物理回收。" -ForegroundColor Green
        }
    }
} catch {
    Write-Host "  [警告] 清理本地残留时出现异常（不影响已完成的清洗与推送）: $($_.Exception.Message)" -ForegroundColor Yellow
}
Write-Host ""
