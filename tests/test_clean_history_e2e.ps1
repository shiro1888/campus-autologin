# =====================================================================
#  Campus AutoLogin —— clean_history.ps1 端到端自动化回归测试
#  注意：本脚本不包含任何硬编码真实凭据，通过环境变量安全注入测试。
# =====================================================================
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    [Console]::InputEncoding  = [System.Text.Encoding]::UTF8
} catch {}
$testsDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
$repoRoot = (Resolve-Path (Join-Path $testsDir "..")).Path
Set-Location $repoRoot

function ConvertTo-NativeArg {
    param(
        [string]$Value,
        [switch]$AlwaysQuoted
    )
    $escaped = $Value -replace '(\\*)"', '$1$1\"'
    if ($AlwaysQuoted) {
        # Start-Process 只负责把参数拼给子 PowerShell；Windows / Standard 原生 argv
        # 模式适用于子进程调用 git，而不是这里向 PowerShell 传参。
        return ($escaped -replace '(\\+)$', '$1$1')
    }
    if ($PSVersionTable.PSVersion.Major -ge 7) { return $Value }
    if ($escaped -match '\s') {
        if ($escaped -match '^([^"]*"[^"]*")*[^"]*\s') {
            return ($escaped -replace '(\\+)$', '$1$1')
        }
        return (($Value -replace '(\\*)"', '$1$1""') -replace '(\\+)$', '$1$1')
    }
    return $escaped
}

function Read-TextFile {
    param([string]$Path)
    if (Test-Path $Path) {
        $text = Get-Content $Path -Raw -Encoding UTF8
        if ($null -ne $text) { return $text }
    }
    return ""
}

function Write-ProcessFailureOutput {
    param(
        [string]$Stdout,
        [string]$Stderr
    )
    if ($Stdout) {
        Write-Host "  --- stdout ---" -ForegroundColor DarkGray
        Write-Host $Stdout -ForegroundColor DarkGray
    }
    if ($Stderr) {
        Write-Host "  --- stderr ---" -ForegroundColor Red
        Write-Host $Stderr -ForegroundColor Red
    }
    if (-not $Stdout -and -not $Stderr) {
        Write-Host "  (stdout 与 stderr 均为空)" -ForegroundColor DarkGray
    }
}

# Windows PowerShell 5.1 的 Start-Process 在构造子进程环境时，若环境变量存在
# 「仅大小写不同」的重复键（如代理工具同时注入 HTTP_PROXY 与 http_proxy），会抛
# "Item has already been added" 直接中断测试。此处仅在本测试进程内归一化：
# 读取值 -> 删除全部变体 -> 用大写规范名写回。不改系统/用户环境变量，值也不丢失。
try {
    $rawEnv = [System.Environment]::GetEnvironmentVariables()
    $dupGroups = @($rawEnv.Keys | Group-Object { $_.ToLowerInvariant() } | Where-Object { $_.Count -gt 1 })
    foreach ($g in $dupGroups) {
        $canonical = $g.Name.ToUpperInvariant()
        $val = [System.Environment]::GetEnvironmentVariable($g.Name)
        foreach ($name in $g.Group) {
            [System.Environment]::SetEnvironmentVariable($name, $null, 'Process')
        }
        if ($null -ne $val) {
            [System.Environment]::SetEnvironmentVariable($canonical, $val, 'Process')
        }
    }
    if ($dupGroups.Count -gt 0) {
        Write-Host "  [环境] 已归一化 $($dupGroups.Count) 组大小写重复环境变量（PowerShell 5.1 兼容）。" -ForegroundColor Gray
    }
} catch {
    # 归一化失败不阻断测试；若 Start-Process 仍失败，会由后续强断言明确暴露。
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  clean_history.ps1 端到端自动化回归测试" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Cyan

# 1. 前置条件检查
$originalHead = (git rev-parse HEAD).Trim()
Write-Host "  当前真实仓库 HEAD: $originalHead" -ForegroundColor Gray

# 2. 创建临时独立克隆目录（全隔离测试，绝不污染主仓库）
$tmpClone = Join-Path $env:TEMP ("campus_e2e_" + [System.Guid]::NewGuid().ToString("N"))
Write-Host "  正在克隆仓库至隔离测试目录: $tmpClone ..." -ForegroundColor Cyan
git clone $repoRoot $tmpClone --quiet
if ($LASTEXITCODE -ne 0) {
    Write-Host "  [错误] 克隆失败！" -ForegroundColor Red
    exit 1
}

try {
    $scriptInClone = Join-Path $tmpClone "clean_history.ps1"
    $skippedTests = 0

    # -------------------------------------------------------------
    # 测试用例 1: 错误密码拦截验证（杜绝假通过与误改动）
    # 动态生成随机 GUID 凭据，确保历史中绝对不存在该字符串，且强断言输出原因
    # -------------------------------------------------------------
    Write-Host ""
    Write-Host "  [测试 1/4] 验证【错误密码】前置拦截与强断言..." -ForegroundColor Yellow
    $headBeforeTest1 = (git -C $tmpClone rev-parse HEAD).Trim()
    $fakePassword = "NONEXISTENT_PASS_" + [System.Guid]::NewGuid().ToString("N")
    $fakeAccount  = "NONEXISTENT_ACC_"  + [System.Guid]::NewGuid().ToString("N")

    $t1OutPath = Join-Path $tmpClone "test1_stdout.txt"
    $t1ErrPath = Join-Path $tmpClone "test1_stderr.txt"
    $p1 = Start-Process powershell -ArgumentList "-NoProfile", "-File", "`"$scriptInClone`"", "-Account", "`"$(ConvertTo-NativeArg $fakeAccount -AlwaysQuoted)`"", "-Password", "`"$(ConvertTo-NativeArg $fakePassword -AlwaysQuoted)`"" -NoNewWindow -Wait -PassThru -RedirectStandardOutput $t1OutPath -RedirectStandardError $t1ErrPath

    $out1 = Read-TextFile $t1OutPath
    $err1 = Read-TextFile $t1ErrPath

    # 强断言 A: 退出码必须严格为 1
    if ($p1.ExitCode -ne 1) {
        Write-Host "  [失败] 预期退出码为 1，但实际返回 $($p1.ExitCode)" -ForegroundColor Red
        Write-ProcessFailureOutput -Stdout $out1 -Stderr $err1
        exit 1
    }

    # 强断言 B: 必须是被「前置旧密码记录定位失败」拦截，而非被工作区脏检查或其它意外拦截
    if ($out1 -notmatch "目标旧密码在 Git 全历史中未找到任何匹配记录") {
        Write-Host "  [失败] 退出码虽为 1，但并非由旧密码前置检查拦截！" -ForegroundColor Red
        Write-ProcessFailureOutput -Stdout $out1 -Stderr $err1
        exit 1
    }

    # 强断言 C: 历史对象绝对不能有任何修改
    $headAfterTest1 = (git -C $tmpClone rev-parse HEAD).Trim()
    if ($headBeforeTest1 -ne $headAfterTest1) {
        Write-Host "  [失败] 错误密码导致了历史改动！HEAD 发生变化。" -ForegroundColor Red
        exit 1
    }
    Write-Host "  [PASS] 测试 1 通过：错误密码被前置检查拦截（退出码 1，匹配预期拦截），历史 0 改动。" -ForegroundColor Green

    # -------------------------------------------------------------
    # 测试用例 2: 凭据清洗全流程脱敏与多重自检
    #
    # 旧版只在「注入了真实历史旧凭据」时才跑重写主路径，而本仓库历史已清洗
    # 完成，该条件永远不成立 —— clean_history.ps1 的 filter-repo 重写、替换
    # 规则、5 层自检、origin 恢复、reflog/gc 清理从未被真正执行验证过。
    #
    # 现在改为：优先用环境变量注入的真实凭据（若历史中确实存在）；否则在
    # **隔离克隆**里植入一组随机虚构凭据 + config.json 并提交，构造出含泄露
    # 记录的历史，再完整跑一遍清洗流程。这样主路径在任何环境都能被执行，
    # 且全程只在临时克隆里操作，绝不污染真实仓库。
    # -------------------------------------------------------------
    Write-Host ""
    Write-Host "  [测试 2/4] 验证【凭据清洗】全流程与多重自检..." -ForegroundColor Yellow

    # 工具可用性守卫：按 clean_history.ps1 相同顺序分别用 --version 校验 exe 与 module，
    # 避免损坏的 git-filter-repo 垫片跳过 python -m git_filter_repo 回退。
    $hasFilterRepo = $false
    if (Get-Command "git-filter-repo" -ErrorAction SilentlyContinue) {
        try {
            $exeCheck = Start-Process git -ArgumentList "filter-repo", "--version" -NoNewWindow -Wait -PassThru -ErrorAction Stop -RedirectStandardOutput (Join-Path $tmpClone "fr_exe_stdout.txt") -RedirectStandardError (Join-Path $tmpClone "fr_exe_stderr.txt")
            if ($exeCheck -and $exeCheck.ExitCode -eq 0) { $hasFilterRepo = $true }
        } catch {
            $hasFilterRepo = $false
        }
    }
    if (-not $hasFilterRepo -and (Get-Command "python" -ErrorAction SilentlyContinue)) {
        # Python 本身也可能是缺失的（此时 Start-Process 会直接抛异常，
        # 不能只靠 -ErrorAction SilentlyContinue），必须显式 try/catch。
        try {
            $pyCheck = Start-Process python -ArgumentList "-m", "git_filter_repo", "--version" -NoNewWindow -Wait -PassThru -ErrorAction Stop -RedirectStandardOutput (Join-Path $tmpClone "fr_py_stdout.txt") -RedirectStandardError (Join-Path $tmpClone "fr_py_stderr.txt")
            if ($pyCheck -and $pyCheck.ExitCode -eq 0) { $hasFilterRepo = $true }
        } catch {
            $hasFilterRepo = $false
        }
    }
    if (-not $hasFilterRepo) {
        $skippedTests += 2
        Write-Host "  [SKIP] 未检测到可用的 git-filter-repo，跳过清洗主路径与含引号凭据用例（pip install git-filter-repo 后可全量验证）。" -ForegroundColor Yellow
    } else {
        $realPass = $env:CAMPUS_LEAKED_PASSWORD
        $realAcc  = $env:CAMPUS_LEAKED_ACCOUNT
        $useReal  = $false
        if ($realPass -and $realAcc) {
            $preCheckHits = (git -C $tmpClone log --all --oneline "-S$(ConvertTo-NativeArg $realPass)")
            if ($preCheckHits) { $useReal = $true }
        }

        if ($useReal) {
            Write-Host "  [模式] 使用环境变量注入的历史真实旧凭据。" -ForegroundColor Gray
            $targetPass = $realPass
            $targetAcc  = $realAcc
        } else {
            # 在隔离克隆里植入虚构泄露记录：随机 GUID 保证与任何真实凭据无关，
            # 且绝不会写回主仓库。config.json 同时构造，用于验证 --invert-paths。
            Write-Host "  [模式] 在隔离克隆中植入随机虚构凭据，构造可清洗的历史。" -ForegroundColor Gray
            $targetPass = "E2E_LEAKED_PASS_" + [System.Guid]::NewGuid().ToString("N")
            $targetAcc  = "E2E_LEAKED_ACC_"  + [System.Guid]::NewGuid().ToString("N")
            $cfgPath = Join-Path $tmpClone "config.json"
            $cfgJson = (@{ account = $targetAcc; password = $targetPass } | ConvertTo-Json -Compress) + "`n"
            [System.IO.File]::WriteAllText(
                $cfgPath,
                $cfgJson,
                (New-Object System.Text.UTF8Encoding($false)))
            # .gitignore 明确忽略 config.json（防御性规则），必须用 -f 才能在
            # 隔离克隆里把它作为「历史遗留配置文件」植入提交。
            git -C $tmpClone add -f config.json | Out-Null
            git -C $tmpClone -c user.name="e2e-test" -c user.email="e2e@local.invalid" commit -m "e2e: plant synthetic leaked credentials" --quiet
            if ($LASTEXITCODE -ne 0) {
                Write-Host "  [失败] 无法在隔离克隆中植入测试提交。" -ForegroundColor Red
                exit 1
            }
            # 前置断言：凭据确实存在于历史中（否则下面的清洗流程会走「安全终止」分支，形成假绿）
            $plantedPass = (git -C $tmpClone log --all --oneline "-S$(ConvertTo-NativeArg $targetPass)")
            $plantedAcc  = (git -C $tmpClone log --all --oneline "-S$(ConvertTo-NativeArg $targetAcc)")
            if (-not $plantedPass -or -not $plantedAcc) {
                Write-Host "  [失败] 植入的虚构凭据未出现在历史中，测试前提不成立。" -ForegroundColor Red
                exit 1
            }
        }

        $originBefore = (git -C $tmpClone remote get-url origin).Trim()
        if ($LASTEXITCODE -ne 0 -or -not $originBefore) {
            Write-Host "  [失败] 无法读取测试前隔离克隆的 origin 地址。" -ForegroundColor Red
            exit 1
        }
        $preTest2Head = (git -C $tmpClone rev-parse HEAD).Trim()

        $t2OutPath = Join-Path $tmpClone "test2_stdout.txt"
        $t2ErrPath = Join-Path $tmpClone "test2_stderr.txt"
        $p2 = Start-Process powershell -ArgumentList "-NoProfile", "-File", "`"$scriptInClone`"", "-Account", "`"$(ConvertTo-NativeArg $targetAcc -AlwaysQuoted)`"", "-Password", "`"$(ConvertTo-NativeArg $targetPass -AlwaysQuoted)`"" -NoNewWindow -Wait -PassThru -RedirectStandardOutput $t2OutPath -RedirectStandardError $t2ErrPath

        $out2 = Read-TextFile $t2OutPath
        $err2 = Read-TextFile $t2ErrPath

        if ($p2.ExitCode -ne 0) {
            Write-Host "  [失败] 凭据清洗失败，退出码 $($p2.ExitCode)。" -ForegroundColor Red
            Write-ProcessFailureOutput -Stdout $out2 -Stderr $err2
            exit 1
        }

        if ($out2 -notmatch "自检全部通过") {
            Write-Host "  [失败] 清洗脚本未输出自检通过标识！" -ForegroundColor Red
            Write-ProcessFailureOutput -Stdout $out2 -Stderr $err2
            exit 1
        }

        # 深度复核克隆库中的全历史 Commit Blob
        $remainPass = (git -C $tmpClone log --all --oneline "-S$(ConvertTo-NativeArg $targetPass)")
        $remainAcc  = (git -C $tmpClone log --all --oneline "-S$(ConvertTo-NativeArg $targetAcc)")
        $remainCfg  = (git -C $tmpClone log --all --oneline -- config.json)

        if ($remainPass) {
            Write-Host "  [失败] 历史中仍残留密码记录！" -ForegroundColor Red
            exit 1
        }
        if ($remainAcc) {
            Write-Host "  [失败] 历史中仍残留账号记录！" -ForegroundColor Red
            exit 1
        }
        if ($remainCfg) {
            Write-Host "  [失败] 历史中仍残留 config.json！" -ForegroundColor Red
            exit 1
        }

        # 校验 origin 原样恢复
        $originAfter = (git -C $tmpClone remote get-url origin).Trim()
        if ($LASTEXITCODE -ne 0 -or $originAfter -ne $originBefore) {
            Write-Host "  [失败] 清洗后 origin 未原样恢复！预期: $originBefore，实际: $originAfter" -ForegroundColor Red
            exit 1
        }

        # 校验本地残留清理（reflog / ORIG_HEAD / filter-repo 元数据 / 旧提交对象）
        $reflogAfter = (git -C $tmpClone reflog --all)
        if ($reflogAfter) {
            Write-Host "  [失败] 清洗后 reflog 未清空！" -ForegroundColor Red
            exit 1
        }
        $gitDir = (git -C $tmpClone rev-parse --absolute-git-dir).Trim()
        if (Test-Path (Join-Path $gitDir "ORIG_HEAD")) {
            Write-Host "  [失败] 清洗后仍残留 ORIG_HEAD！" -ForegroundColor Red
            exit 1
        }
        if (Test-Path (Join-Path $gitDir "filter-repo")) {
            Write-Host "  [失败] 清洗后仍残留 filter-repo/ 元数据目录！" -ForegroundColor Red
            exit 1
        }
        $prevEAP = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            git -C $tmpClone cat-file -e $preTest2Head 2>$null
            $oldObjCode = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $prevEAP
        }
        if ($oldObjCode -eq 0) {
            Write-Host "  [失败] 重写前的旧提交对象未被物理回收：$preTest2Head" -ForegroundColor Red
            exit 1
        }

        Write-Host "  [PASS] 测试 2 通过：全流程成功（退出码 0），凭据/config.json 归零，origin 已恢复，reflog/ORIG_HEAD/filter-repo 已清理且旧对象已回收。" -ForegroundColor Green

        # -------------------------------------------------------------
        # 测试用例 3: 含空格/双引号/尾部反斜杠密码的 round-trip 清洗与 EOF stdin 保护
        # 使用非 config.json 文件，确保由 --replace-text 与 git log -S
        # 转义逻辑完成定位与替换，而不是被 --invert-paths 掩盖。
        # -------------------------------------------------------------
        Write-Host ""
        Write-Host "  [测试 3/4] 验证【含空格/双引号/尾部反斜杠密码】round-trip 清洗与空 stdin 容错..." -ForegroundColor Yellow
        $quotedPass = 'E2E_pass "word" 123_' + [System.Guid]::NewGuid().ToString("N") + '\'
        $quotedFile = Join-Path $tmpClone "quoted_leak.txt"
        $quotedKey = "pass" + "word"
        $quotedLine = $quotedKey + "='" + $quotedPass + "'`n"
        [System.IO.File]::WriteAllText(
            $quotedFile,
            $quotedLine,
            (New-Object System.Text.UTF8Encoding($false)))
        git -C $tmpClone add quoted_leak.txt | Out-Null
        git -C $tmpClone -c user.name="e2e-test" -c user.email="e2e@local.invalid" commit -m "e2e: plant quoted trailing-backslash password" --quiet
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  [失败] 无法在隔离克隆中植入含空格/双引号/尾部反斜杠密码测试提交。" -ForegroundColor Red
            exit 1
        }
        $plantedQuoted = (git -C $tmpClone log --all --oneline "-S$(ConvertTo-NativeArg $quotedPass)")
        if (-not $plantedQuoted) {
            Write-Host "  [失败] 植入的含空格/双引号/尾部反斜杠密码未出现在历史中，测试前提不成立。" -ForegroundColor Red
            exit 1
        }

        # 故意省略 -Account 并重定向空 stdin，同时回归验证 Read-Host EOF 空值保护
        $t3InPath  = Join-Path $tmpClone "test3_stdin.txt"
        $t3OutPath = Join-Path $tmpClone "test3_stdout.txt"
        $t3ErrPath = Join-Path $tmpClone "test3_stderr.txt"
        [System.IO.File]::WriteAllText($t3InPath, "", (New-Object System.Text.UTF8Encoding($false)))
        $p3 = Start-Process powershell -ArgumentList "-NoProfile", "-File", "`"$scriptInClone`"", "-Password", "`"$(ConvertTo-NativeArg $quotedPass -AlwaysQuoted)`"" -NoNewWindow -Wait -PassThru -RedirectStandardInput $t3InPath -RedirectStandardOutput $t3OutPath -RedirectStandardError $t3ErrPath

        $out3 = Read-TextFile $t3OutPath
        $err3 = Read-TextFile $t3ErrPath
        if ($p3.ExitCode -ne 0) {
            Write-Host "  [失败] 含空格/双引号/尾部反斜杠密码清洗失败，退出码 $($p3.ExitCode)。" -ForegroundColor Red
            Write-ProcessFailureOutput -Stdout $out3 -Stderr $err3
            exit 1
        }
        if ($out3 -notmatch "自检全部通过") {
            Write-Host "  [失败] 含空格/双引号/尾部反斜杠密码清洗未输出自检通过标识！" -ForegroundColor Red
            Write-ProcessFailureOutput -Stdout $out3 -Stderr $err3
            exit 1
        }
        $remainQuoted = (git -C $tmpClone log --all --oneline "-S$(ConvertTo-NativeArg $quotedPass)")
        if ($remainQuoted) {
            Write-Host "  [失败] 历史中仍残留含空格/双引号/尾部反斜杠密码记录！" -ForegroundColor Red
            exit 1
        }
        $rewrittenQuoted = Read-TextFile $quotedFile
        $expectedQuotedLine = "$quotedKey='REDACTED_CAMPUS_PASSWORD'"
        if ($rewrittenQuoted.Trim() -ne $expectedQuotedLine -or $rewrittenQuoted.Contains($quotedPass)) {
            Write-Host "  [失败] quoted_leak.txt 未按预期脱敏！预期: $expectedQuotedLine，实际: $rewrittenQuoted" -ForegroundColor Red
            exit 1
        }
        Write-Host "  [PASS] 测试 3 通过：含空格/双引号/尾部反斜杠密码与空 stdin 容错均通过 round-trip 校验。" -ForegroundColor Green
    }

    # -------------------------------------------------------------
    # 测试用例 4: PS 5.1 原生参数转义矩阵与 Start-Process 尾部反斜杠传参校验
    # 不依赖 git-filter-repo：验证无空白尾部反斜杠凭据经 Start-Process -AlwaysQuoted
    # 传入 clean_history.ps1 后被 git log -S 精确命中，并用 git rev-parse --sq-quote
    # 与真实 git log -S 校验各类引号/空白/反斜杠/中文组合的字节级 round-trip。
    # -------------------------------------------------------------
    Write-Host ""
    Write-Host "  [测试 4/4] 验证【PS 5.1 原生参数转义矩阵】与 Start-Process 无空白尾部反斜杠传参..." -ForegroundColor Yellow

    $argvMatrix = @(
        'a"b',
        'a\"b',
        'abc\',
        'abc\\',
        'a b\',
        'a b\\',
        ("a`tb\"),
        'a "b" c\',
        'a"b c\',
        ([string]::new([char[]]@(0x4E2D,0x6587)) + ' "' + [string]::new([char[]]@(0x6D4B,0x8BD5)) + '"\'),
        'pass"word123'
    )
    foreach ($sample in $argvMatrix) {
        $sqGot = (git -C $tmpClone rev-parse --sq-quote "-S$(ConvertTo-NativeArg $sample)")
        $sqExp = " '" + ("-S$sample" -replace "'", "'\''") + "'"
        if ($LASTEXITCODE -ne 0 -or $sqGot -ne $sqExp) {
            Write-Host "  [失败] git 原生 argv 精确往返失败！样例: [$sample] 预期: [$sqExp] 实际: [$sqGot]" -ForegroundColor Red
            exit 1
        }
    }

    # 植入无空白尾部反斜杠凭据（如 abc\）与含空格/引号/反斜杠/中文矩阵，校验真实 git log -S
    # 以及 Start-Process -AlwaysQuoted 向 clean_history.ps1 传参时尾部 \ 不被误转为 "。
    $trailBsPass = 'E2E_bs_only_' + [System.Guid]::NewGuid().ToString("N") + '\'
    $trailBsLines = [System.Collections.Generic.List[string]]::new()
    $trailBsLines.Add("token=$trailBsPass")
    for ($idx = 0; $idx -lt $argvMatrix.Count; $idx++) {
        $trailBsLines.Add("case_${idx}_$($argvMatrix[$idx])")
    }
    $trailBsFile = Join-Path $tmpClone "argv_matrix.txt"
    [System.IO.File]::WriteAllText(
        $trailBsFile,
        (($trailBsLines -join "`n") + "`n"),
        (New-Object System.Text.UTF8Encoding($false)))
    git -C $tmpClone add argv_matrix.txt | Out-Null
    git -C $tmpClone -c user.name="e2e-test" -c user.email="e2e@local.invalid" commit -m "e2e: plant trailing-backslash and argv matrix" --quiet
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  [失败] 无法在隔离克隆中植入尾部反斜杠测试提交。" -ForegroundColor Red
        exit 1
    }

    for ($idx = 0; $idx -lt $argvMatrix.Count; $idx++) {
        $needle = "case_${idx}_$($argvMatrix[$idx])"
        $matrixHit = (git -C $tmpClone log --all --oneline "-S$(ConvertTo-NativeArg $needle)")
        if ($LASTEXITCODE -ne 0 -or -not $matrixHit) {
            Write-Host "  [失败] 真实 git log -S 未命中转义矩阵样例 #$idx`: [$needle]" -ForegroundColor Red
            exit 1
        }
    }

    $t4FakeAcc = "NONEXISTENT_ACC_" + [System.Guid]::NewGuid().ToString("N")
    $t4OutPath = Join-Path $tmpClone "test4_stdout.txt"
    $t4ErrPath = Join-Path $tmpClone "test4_stderr.txt"
    $p4 = Start-Process powershell -ArgumentList "-NoProfile", "-File", "`"$scriptInClone`"", "-Password", "`"$(ConvertTo-NativeArg $trailBsPass -AlwaysQuoted)`"", "-Account", "`"$(ConvertTo-NativeArg $t4FakeAcc -AlwaysQuoted)`"" -NoNewWindow -Wait -PassThru -RedirectStandardOutput $t4OutPath -RedirectStandardError $t4ErrPath

    $out4 = Read-TextFile $t4OutPath
    $err4 = Read-TextFile $t4ErrPath
    if ($p4.ExitCode -ne 1 -or $out4 -notmatch "已在 Git 历史中精确定位到旧密码记录" -or $out4 -notmatch "目标旧账号在 Git 全历史中未找到任何匹配记录") {
        Write-Host "  [失败] Start-Process 传入无空白尾部反斜杠密码（$trailBsPass）未能被 clean_history.ps1 精确命中！退出码: $($p4.ExitCode)" -ForegroundColor Red
        Write-ProcessFailureOutput -Stdout $out4 -Stderr $err4
        exit 1
    }
    Write-Host "  [PASS] 测试 4 通过：$($argvMatrix.Count) 组原生 argv 边界用例与 Start-Process 无空白尾部反斜杠传参全部校验通过。" -ForegroundColor Green

    # PS 7 已自行处理原生 argv；若套用 PS 5.1 的补偿规则会把含引号密码传坏。
    if (Get-Command pwsh -ErrorAction SilentlyContinue) {
        Write-Host "  [扩展] 验证 PowerShell 7 的 Windows / Standard 原生参数传递..." -ForegroundColor Yellow
        $ps7Probe = @'
$scriptText = [System.IO.File]::ReadAllText($args[0], [System.Text.Encoding]::UTF8)
$start = $scriptText.IndexOf('function ConvertTo-NativeArg {')
$end = $scriptText.IndexOf("`n}", $start)
if ($start -lt 0 -or $end -lt 0) { throw 'ConvertTo-NativeArg 函数不完整' }
Invoke-Expression $scriptText.Substring($start, $end + 2 - $start)
$samples = @('a"b', 'a b\', 'a "b" c\', 'a"b c\', 'abc\', 'a b', 'a\"b')
foreach ($sample in $samples) {
    $arg = "-S$(ConvertTo-NativeArg $sample)"
    $got = (git -C $args[1] rev-parse --sq-quote $arg)
    $exp = " '" + ("-S$sample" -replace "'", "'\''") + "'"
    if ($LASTEXITCODE -ne 0 -or $got -ne $exp) { throw "PS 7 argv 失配 [$sample] arg=[$arg] got=[$got] exp=[$exp]" }
}
'@
        foreach ($mode in @('Windows', 'Standard')) {
            $ps7Path = Join-Path $tmpClone "ps7_$mode.ps1"
            [System.IO.File]::WriteAllText($ps7Path, ('$PSNativeCommandArgumentPassing = "' + $mode + '"' + "`n" + $ps7Probe), (New-Object System.Text.UTF8Encoding($false)))
            $ps7OutPath = Join-Path $tmpClone "ps7_${mode}_stdout.txt"
            $ps7ErrPath = Join-Path $tmpClone "ps7_${mode}_stderr.txt"
            $ps7Proc = Start-Process pwsh -ArgumentList "-NoProfile", "-File", "`"$ps7Path`"", "`"$scriptInClone`"", "`"$tmpClone`"" -NoNewWindow -Wait -PassThru -RedirectStandardOutput $ps7OutPath -RedirectStandardError $ps7ErrPath
            if ($ps7Proc.ExitCode -ne 0) {
                Write-Host "  [失败] PowerShell 7 $mode 模式参数传递失败。" -ForegroundColor Red
                Write-ProcessFailureOutput -Stdout (Read-TextFile $ps7OutPath) -Stderr (Read-TextFile $ps7ErrPath)
                exit 1
            }
        }
        Write-Host "  [PASS] PowerShell 7 两种原生参数模式均通过。" -ForegroundColor Green
    }

    # -------------------------------------------------------------
    # 隔离核验: 确认真实主仓库未受任何影响
    # -------------------------------------------------------------
    $realHeadAfter = (git -C $repoRoot rev-parse HEAD).Trim()
    if ($realHeadAfter -ne $originalHead) {
        Write-Host "  [失败] 真实主仓库 HEAD 发生意外变动！" -ForegroundColor Red
        exit 1
    }
    Write-Host ""
    Write-Host "  [PASS] 真实主仓库核验通过：HEAD 保持 $originalHead，未受测试影响。" -ForegroundColor Green

    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    if ($skippedTests -gt 0) {
        # 不能报 100%：如实标注被跳过的用例，避免「测试全绿」掩盖未覆盖的路径。
        Write-Host "  [PARTIAL] 已通过：错误密码拦截 + 原生参数转义核验 + 主仓库隔离核验。" -ForegroundColor Yellow
        Write-Host "  [PARTIAL] 已跳过：$skippedTests 个用例（通常为缺少 git-filter-repo 工具）。" -ForegroundColor Yellow
        Write-Host "            （清洗主路径现通过隔离克隆内植入虚构凭据验证，不再依赖真实历史泄露记录）" -ForegroundColor Yellow
    } else {
        Write-Host "  端到端自动化测试全部通过 (100% SUCCESS)！" -ForegroundColor Green
    }
    Write-Host "============================================================" -ForegroundColor Green
} finally {
    Set-Location $repoRoot
    if (Test-Path $tmpClone) {
        Remove-Item $tmpClone -Recurse -Force -ErrorAction SilentlyContinue
    }
}
