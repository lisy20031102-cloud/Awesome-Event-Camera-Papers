# 上传到 GitHub（浏览器与本地 Git）

本仓库的发布包为 `Awesome-Event-Camera-Papers-v0.1.0.zip`。先在本地解压它；**不要**把 ZIP 文件本身上传到仓库。解压后应只有一层
`Awesome-Event-Camera-Papers/` 顶级目录，进入这一层后再操作。

## 当前发布范围

`v0.1.0` 是经过验证的初始版本，规范数据包含 45 篇逐条审核的
CVPR 2024–2026 bounded seed。它不是完整的跨会议、跨期刊回填；后续数据只能
通过官方会议页面或合格出版社证据进入公开列表，发现来源不能单独提升论文。

## 方式 A：使用浏览器上传

适用于已经创建并初始化了
[`lisy20031102-cloud/Awesome-Event-Camera-Papers`](https://github.com/lisy20031102-cloud/Awesome-Event-Camera-Papers)
的情况。

1. 打开仓库的 `main` 分支。若初始化时已有占位 `README.md`，先打开该文件，点击编辑（铅笔）并用本发布包中的 `README.md` 替换内容；也可以删除占位文件并提交一次。这样可避免上传时同名文件冲突。
2. 在解压目录中进入 `Awesome-Event-Camera-Papers/`，选择其中的**内容**，而不是外层目录本身。必须包含 `README.md`、`README.zh-CN.md`、`src/`、`data/`、`config/`、`docs/`、`tests/`、`scripts/`、`templates/`、`LICENSE`、`LICENSE-DATA`、`pyproject.toml`、`Makefile`、`CHANGELOG.md`、`CONTRIBUTING.md`、`.gitignore`，以及隐藏目录 `.github/`。
3. 在 GitHub 仓库页面选择 **Add file → Upload files**，拖入或选择上述内容并提交到 `main`。不要上传外层目录，否则仓库会错误地出现 `Awesome-Event-Camera-Papers/Awesome-Event-Camera-Papers/...` 的双层结构。
4. 检查仓库根目录存在 `.github/workflows/ci.yml`、`.github/workflows/monthly-update.yml` 和 `.github/workflows/link-check.yml`。Windows 文件资源管理器默认可能隐藏点开头目录：启用“查看 → 隐藏的项目”，或在文件选择框的地址栏直接输入 `.github` 来选择其中的文件。
5. 如果浏览器上传器没有保留隐藏目录或嵌套目录，请用 **Add file → Create new file** 分别创建以下三个完整路径，并从发布包复制对应内容：
   - `.github/workflows/ci.yml`
   - `.github/workflows/monthly-update.yml`
   - `.github/workflows/link-check.yml`

浏览器上传适合一次性引导；后续代码或数据变更建议使用下方的本地 Git 方式，以保留清晰的提交历史。

## 启用每月自动更新

上传完成后，在仓库中依次执行：

1. 打开 **Settings → Actions → General**。
2. 在 **Workflow permissions** 选择 **Read and write permissions**，并保存。
3. 勾选 **Allow GitHub Actions to create and approve pull requests**，并保存。该项目不会自动批准或合并 PR；这个开关允许工作流创建或刷新每月更新 PR。
4. 打开 **Actions → Monthly paper update → Run workflow**，选择 `main` 后点击 **Run workflow**。这是首次手动验证；该工作流随后按每月 1 日北京时间 09:17（GitHub cron 为 `17 1 1 * *` UTC）执行。
5. 等待工作流结束。若发现经过验证的新增数据，它会推送到 `automation/papers-YYYY-MM` 分支，并创建或更新 PR；没有变化时会正常结束且不新建 PR。
6. 在 PR 中查看运行报告、源错误、`data/`、两个 README 和月度报告的改动。确认官方证据、链接和分类后，手动合并 PR。工作流**永不自动合并**。

`monthly-update.yml` 还会创建并附加 `automated-update` 标签，因此仓库令牌除了 `contents: write` 和 `pull-requests: write` 外，还需要 `issues: write`。如果组织策略限制该权限，标签创建或 PR 编辑可能失败；请在组织的 Actions / GitHub App 策略中允许 `GITHUB_TOKEN` 的相应仓库权限，或由维护者手动添加标签并检查失败日志。

如果仓库启用了分支保护，`GITHUB_TOKEN` 可能不能直接推送到受保护的 `main`。这是正常且推荐的：本工作流只向 `automation/papers-YYYY-MM` 分支推送，并通过 PR 请求合并。请确保分支保护规则允许维护者合并通过检查的 PR，而不要为自动化放宽 `main` 的保护。

## 方式 B：使用本地 Git（推荐）

若网络环境可以访问 GitHub，解压发布包后在其父目录执行：

```powershell
cd path\\to\\Awesome-Event-Camera-Papers
git init -b main                 # 仅当目录尚不是 Git 仓库时执行
git remote add origin https://github.com/lisy20031102-cloud/Awesome-Event-Camera-Papers.git
git add .
git commit -m "docs: prepare v0.1.0 release"
git push -u origin main
```

若远程仓库已由 GitHub 初始化且包含提交，先克隆它，再把发布包**内容**复制到克隆目录中（保留 `.git/`），之后执行：

```powershell
git add .
git commit -m "docs: prepare v0.1.0 release"
git push origin main
```

如出现 SSH 的 22 端口网络错误，使用 HTTPS remote；如 HTTPS 的 443 端口也无法连接，请检查本地网络、代理或防火墙后重试。提交时若 GitHub 要求身份验证，使用浏览器登录或具有仓库写权限的 Personal Access Token，切勿把令牌写入仓库文件。
