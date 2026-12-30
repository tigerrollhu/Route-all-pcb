# Using a case · 使用说明

## 1. Select a case

Read [cases.csv](cases.csv) with `id` as text. Give the router only the selected `exam/` directory. Preserve all four filenames so KiCad can associate project rules with the input board. Use a separate working copy for each attempt.

选择题号时按字符串读取。下例用 `08` 展示文件结构。它属于测试集，调参时请从 `dev` 中选题。

| 文件 | 内容 |
| --- | --- |
| [input.kicad_pcb](catalog/08/exam/input.kicad_pcb) | 固定布局的起始板，含封装、焊盘、板框和固定铜区 |
| [input.kicad_pro](catalog/08/exam/input.kicad_pro) | 同名 KiCad 工程配置与设计规则 |
| [input.kicad_dru](catalog/08/exam/input.kicad_dru) | 自定义规则文件，即使内容很短也要随工程保留 |
| [challenge.json](catalog/08/exam/challenge.json) | 题号、可编辑网络、路径端点、评测对象、测量方法与资源预算 |

## 2. Route a copy

The reference environment uses KiCad 10.0.6. From the directory containing this guide, the following PowerShell example creates a fresh working directory outside the dataset and prints its location. Open the copied project, route the board and save it there. For batch use, pass that copy to your router.

在本说明所在的目录打开 PowerShell。下面的命令把四份输入复制到临时工作目录，并打印需要打开的工程路径。

```powershell
$id = '08'
$work = Join-Path ([System.IO.Path]::GetTempPath()) ("pcb-" + $id + "-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $work | Out-Null
Copy-Item -Path "catalog/$id/exam/*" -Destination $work
Join-Path $work 'input.kicad_pro'
```

在 KiCad 10.0.6 中打开副本并进入 PCB 编辑器，或将副本交给布线器。以 `challenge.json` 的 `editable` 为准添加走线和过孔。保持板框、叠层、封装位置与方向、焊盘、网络定义、固定铜区和工程规则不变。可在副本中重铺铜区并做 DRC 自检。

## 3. Return one routed board

Return one routed KiCad PCB for each case. Keep the original ID with the output. Only routing geometry is imported for evaluation. The organizer checks the fixed design and applies the original rules independently.

例如，保存工作副本中的 `input.kicad_pcb` 后，可用下列命令在工作目录内整理答卷。文件名是本地归档示例，题号与答卷始终一一对应。

```powershell
Copy-Item -LiteralPath (Join-Path $work 'input.kicad_pcb') -Destination (Join-Path $work "$id.kicad_pcb")
```

每次上限 3,600 秒，内存为整个布线进程树合计 8,192 MiB。正式计时包含题面复制、格式转换、布线、自检与收件。排队和独立评分不计入。上述手动示例只演示输入和输出，不执行计时或内存限制。

## 4. Read the evaluation fields

- `nets` 和 `paths` 描述网络及路径端点。`reference` 描述参考层和参考网络。
- `dq_mar.method` 决定 DQ-Mar 的测量方式。79 题使用 `TOF-Layer+Via`（ps），32 题使用 `EQ-MM-FALLBACK`（mm），16 题为 `NOT_APPLICABLE`。请分开报告不同单位的原始值。
- CP 资格涵盖按时交卷、固定设计一致、必连网络完整、原生铜检查与制造线宽等条件。仅达到 100% 连通率不能证明已通过 CP。
- HS-Score 为唯一综合分。遇到指定端点的真实多路径，评分器取每个几何对象全部可行组合中最不利的读数。无法完整测量的对象保留在分母内且不获信用。绕线真正离开本网铜皮才算长度，在线宽以内来回画的锯齿按直线计。HS-Upper 只用于诊断。未通过 CP 的计时槽位计零。综合时先在各板内平均种子，再在家族内平均板，最后等权平均家族。该分数用于几何质量比较，无法替代电气签核。

## 5. Check the original files

Run these checks on the unmodified dataset. Each line of [SHA256SUMS](SHA256SUMS) covers one of the four inputs for a case. The files are stored byte-for-byte, including line endings.

在原始题库目录执行以下命令。出现不一致时，请重新取得对应输入，再开始实验。

```powershell
$checks = Get-Content -LiteralPath SHA256SUMS
if ($checks.Count -ne 508) { throw 'Expected 508 entries' }
foreach ($line in $checks) {
    $sha, $path = $line -split '  ', 2
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256 -ErrorAction Stop).Hash -ne $sha) {
        throw "Checksum mismatch for $path"
    }
}
'508 files verified'
```

Linux 环境可在同一目录运行 `sha256sum -c SHA256SUMS`。
