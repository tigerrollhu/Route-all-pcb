# Core30 的 Windows 隔离运行库

离线预览和 `plan --dry-run` 读取已安装的 v1.7.6 题库即可。`demo`、`start` 和隔离集成测试还需要两套独立的本地运行库。仓库提供适配源码，不分发 KiCad、Java、Freerouting 或 Python 依赖的二进制文件。

## 目录与版本

主控使用 Windows x64、Python 3.12 和 pywin32。按[评分器说明](../for_score/benchmark_v1.7.6/README.md)准备 KiCad 10.0.6 并设置 `KPY`。评分器自己的 Python 环境与下面两套工具环境分开配置。

在 `core30/` 下创建本地文件 `runtimes.local.json`，指向两份专门为隔离执行准备的只读运行库。相对路径从 `core30/` 解析。省略该文件时使用 `runtime/python` 和 `runtime/native`。

```json
{
  "python": "D:/Core30Runtime/python",
  "native": "D:/Core30Runtime/native"
}
```

两个根目录各自保留 KiCad 10.0.6 的 `bin/`、`etc/` 和 `share/` 布局。`bin/python.exe` 为 KiCad 自带的 Python 3.11.5，需要可导入 pcbnew 和 wx。各自的 `deps/` 放置兼容该解释器的 NumPy 2.4.6、SciPy 1.17.0 和 Shapely 2.1.2。建议使用独立目录，不要把整个工作区或已有账户目录用作运行库。

| 运行库 | 额外文件 | 用途 |
| --- | --- | --- |
| python | 将 [support/lab/](support/lab/) 中的两个脚本原样放入 `lab/` | 隔离探测及执行模型提出的 Python 操作 |
| native | 将 [support/harness/](support/harness/) 中的两个脚本原样放入 `pcbr/harness/` | 原生 KiCad 操作 |
| native | `bin/kicad-cli.exe`、`freerouting-2.6.0.jar`、完整 JRE 目录 `java/` | DRC 和一次原始自动布线 |

验证环境使用 Eclipse Adoptium x64 HotSpot JRE 25.0.4.1+1-LTS。下表列出 [Freerouting 适配器](support/adapter/fr_pipeline.py) 核验的 SHA-256。运行前可以用 PowerShell 的 `Get-FileHash` 比对。

| 文件 | SHA-256 |
| --- | --- |
| `freerouting-2.6.0.jar` | `a2929fe37767a71d119f52ac99a1615a9aa2b0538742fa514ddafd72a7785729` |
| `java/bin/java.exe` | `5808527e3dfc4eb285c7664ba356bc267055ef906e83ed4660d9f7976da7349b` |

## 删除 KiCad 自带的示例工程

KiCad 安装包带有布好线的示例板。其中 `vme-wren` 就是 H01 题的成品，另有一块是 05 题的另一版本。Windows 允许所有 AppContainer 读取 `C:\Program Files`，所以两处都要删。

```powershell
Remove-Item -Recurse 'D:\Core30Runtime\python\share\kicad\demos'
Remove-Item -Recurse 'C:\Program Files\KiCad\10.0\share\kicad\demos'     # 需要管理员窗口。KiCad 装在别处可跳过
```

删除不影响 KiCad 和评分器。示例板还在时，框架会拒绝启动并列出位置。

## 开放读取权限

新建的目录默认不对容器开放。对两个运行库各执行一次。`S-1-15-2-1` 是普通 AppContainer，`S-1-15-2-2` 是 LPAC。

```powershell
$py = 'D:\Core30Runtime\python'; $native = 'D:\Core30Runtime\native'
foreach ($d in 'bin','deps','etc','share','lab') { icacls "$py\$d" /grant '*S-1-15-2-2:(OI)(CI)(RX)' /T /Q }
icacls $native /grant '*S-1-15-2-1:(OI)(CI)(RX)' /T /Q
```

不要给 LPAC 开放原生运行库。

## 隔离检查

Windows 必须允许创建临时 AppContainer。固定工具使用普通 AppContainer，模型 Python 使用权限更低的 LPAC。普通容器对专用运行库只需读取和执行权限。LPAC 只应读取 Python 运行库中的必要组件，如 `bin/`、`deps/`、`etc/`、`share/` 和 `lab/`，不能访问原生运行库或 Freerouting JAR。不要向容器开放仓库、评分底板、密钥目录或原始题目。每次执行由框架提供单独的题面副本和工作区。

在仓库根目录运行以下检查。第一条核对运行库路径及四份辅助脚本的内容。第二组用合成板实际检查权限、Python、Freerouting、DRC 和签收流程，不接入模型。

```powershell
python -B -c "from core30.tools_env import check_runtime; check_runtime()"
$env:CORE30_TEST_WINDOWS_TOOLS = '1'
python -B -X utf8 -m unittest core30.tests.test_tools_env -v
```

如果隔离探测失败，先检查本机权限、目录布局和脚本版本。请保留探测与文件校验。确认检查通过后再运行 [离线合成演示](README.md)。
