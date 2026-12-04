# 发布到 GitHub 完整步骤（首次发布 · 独立仓库 · 不使用 fork）

本文把「本地写好的项目 → 一个公开的 GitHub 仓库 → 一个可下载的 v1.0.0 版本」的每一步都写清楚，
假设你是第一次发布。

> **两条路线，任选其一：**
>
> - **路线 A（推荐，长期维护）**：装 Git，按第 1–8 章走，命令行操作，能本地跑测试、回滚、打标签。
> - **路线 B（不装任何软件）**：全程用浏览器，直接跳到 [第 9 章](#9-完全不装-git-的纯网页方案)，
>   同样能建仓库、传文件、发 Release，只是没有本地版本库。
>
> 两条路线产出的仓库完全一样，选哪个都不影响使用者下载和运行。

> **说明：本项目是 Windows 桌面程序，不是网站或服务端程序。**
> 因此发布过程**不需要购买服务器、不需要域名、不需要部署、不需要数据库**。
> GitHub 只承担两件事：① 保存源代码；② 提供一个 Release 页面让人下载源码压缩包。
> 使用者在自己电脑上运行 `python run.py`，与你没有任何服务器关系。

---

## 0. 最终会得到什么

| 产物 | 位置 | 说明 |
| --- | --- | --- |
| 公开仓库 | `https://github.com/<你的用户名>/image-curve-crop` | 保存全部源代码与文档 |
| Release 页面 | 仓库右侧 **Releases** | 展示版本说明，提供 `Source code (zip)` 下载 |
| 版本标签 | `v1.0.0` | 指向首次发布的提交，便于日后对比 |

整个过程约 15–30 分钟：路线 A 大部分时间在装 Git 和敲命令，路线 B 主要花在拖拽文件上。

---

## 1. 注册 / 准备 GitHub 账号

1. 打开 <https://github.com> → **Sign up**，用邮箱注册一个账号并完成邮箱验证。
2. 记下你的**用户名**（Username），它会出现在仓库地址里；本文所有 `<你的用户名>` 都替换成它。
3. 建议在 **Settings → Emails** 里勾选 *Keep my email addresses private*，
   并记下页面给出的 `xxxxx+用户名@users.noreply.github.com` 地址 —— 第 3 步会用到，
   这样提交记录里不会暴露你的真实邮箱。

---

## 2. 安装 Git for Windows

任选一种方式：

**方式 A（推荐，一条命令）** —— 在 PowerShell 中执行：

~~~powershell
winget install --id Git.Git -e --source winget
~~~

**方式 B（图形安装）** —— 打开 <https://git-scm.com/download/win> 下载 64 位安装包，
一路「下一步」即可（默认选项已经合适，其中 *Git Credential Manager* 保持勾选）。

安装完成后**关闭并重新打开 PowerShell**，验证：

~~~powershell
git --version
# 期望输出类似：git version 2.47.1.windows.1
~~~

> 如果提示「无法将 git 项识别为 cmdlet」，说明 PATH 尚未生效：重启终端或注销后重试。

---

## 3. 配置提交身份（顺便保护隐私）

~~~powershell
git config --global user.name "你的名字或昵称"
git config --global user.email "12345678+你的用户名@users.noreply.github.com"
git config --global init.defaultBranch main
git config --global core.quotepath false    # 让中文文件名正常显示，而不是 \344\276\213
~~~

检查：

~~~powershell
git config --global --list
~~~

> `user.email` 请填第 1 步记下的 GitHub 隐私邮箱；随意编造会导致 GitHub 无法把提交关联到你的账号。

---

## 4. 在 GitHub 上创建**独立仓库**（不 fork）

1. 右上角 **+** → **New repository**。
2. 填写：

   | 字段 | 填写内容 |
   | --- | --- |
   | Repository name | `image-curve-crop` |
   | Description | `本地离线的图片曲线标注与最少 1024×1024 裁切工具（Windows / PySide6）` |
   | 可见性 | **Public**（想先私有也可以，后文说明如何改） |
   | Add a README file | **不勾选** |
   | Add .gitignore | **None** |
   | Choose a license | **None** |

   > 三个初始化选项都必须留空：本项目的 README、.gitignore、LICENSE 已经写好放在本地，
   > 若在网页上再生成一份，首次推送会因为「历史不一致」而被拒绝。

3. 点 **Create repository**，页面会显示一段「…or push an existing repository from the command line」，
   记住其中的仓库地址：`https://github.com/<你的用户名>/image-curve-crop.git`。

> **为什么叫「独立仓库」**：整个过程是把本地目录`git init`成一个全新的仓库，
> 再推送到你自己新建的空仓库；没有 fork 按钮、没有 upstream、没有原作者的提交历史。

---

## 5. 本地初始化为 Git 仓库

打开 PowerShell，进入项目目录（**注意是 `image-curve-crop` 这一层，不是它的上一级**）：

~~~powershell
cd "C:\Users\Admin\Documents\dshtest\image-curve-crop"
git init -b main
git add .
git status
~~~

**在 `git status` 的输出里逐个确认**（这是发布前最重要的一次检查）：

- [ ] 没有 `.venv/`、`__pycache__/`、`.pytest_cache/`
- [ ] 没有 `crop_project.json`、`裁切结果_1024/`、`manifest.csv`
- [ ] 没有个人路径、截图、密钥文件（如 `.env`、`*.key`、`*.pem`）
- [ ] 没有几十 MB 以上的图片或压缩包（GitHub 单文件上限 100 MB）

如果发现不该提交的文件，把它们补进 `.gitignore` 后执行 `git rm --cached <文件>` 再继续。

确认无误后提交：

~~~powershell
git commit -m "chore: 初始化仓库，发布 v1.0.0"
~~~

---

## 6. 关联远程仓库并首次推送

~~~powershell
git remote add origin https://github.com/<你的用户名>/image-curve-crop.git
git remote -v                       # 确认 origin 指向你的仓库
git push -u origin main
~~~

**关于认证**：推送时会弹出一个窗口要求登录（Git Credential Manager）。

- 推荐：选择 **Sign in with your browser**，在浏览器里登录 GitHub 并授权，之后 Windows 会记住凭据。
- 也可以使用 **Personal Access Token**：GitHub → **Settings → Developer settings →
  Personal access tokens → Tokens (classic) → Generate new token**，勾选 `repo` 权限，
  把生成的 token 当作密码粘贴（**token 只显示一次，不要写进任何文件或截图**）。

推送成功后刷新仓库页面，应当能看到 `curve_crop/`、`tests/`、`README.md` 等文件。

> 若提示 `remote: Repository not found`：检查仓库地址里的用户名/仓库名拼写，以及是否已登录正确账号。

---

## 7. 仓库设置（让项目看起来专业）

1. 仓库首页右侧 **About** → 齿轮图标：
   - Description：上面的中文描述；
   - Website：留空（没有网站，本项目不部署服务）；
   - Topics：`python` `pyqt` `pyside6` `qt6` `image-processing` `annotation-tool` `curve` `computer-vision` `desktop-app` `windows`。
2. **Settings → General → Features**：勾选 **Issues**、**Discussions**（可选）、**Projects**（可选）；
   不需要 **Wiki**、**Sponsorships**。
3. **Settings → General → Pull Requests**：保持允许合并即可（个人项目可关闭。
4. **Settings → Actions → General**：确认 *Allow all actions* 已启用，
   这样 `.github/workflows/tests.yml` 才能自动跑测试。
5. **Actions** 标签页：首次 push 后会自动出现一次 workflow 运行；点进去可以看到
   Windows + Python 3.12 环境下 77 项测试的结果。若显示绿色 ✅，说明发布质量达标。
6. 替换占位符 `<你的GitHub用户名>`（共 10 处，分布在 6 个文件）：

   | 文件 | 处数 | 用途 |
   | --- | --- | --- |
   | `README.md` | 4 | CI 徽章、Release 徽章、克隆地址 |
   | `CONTRIBUTING.md` | 2 | 克隆地址、Issue 链接 |
   | `CHANGELOG.md` | 1 | 版本对比链接 |
   | `docs/PUBLISHING.md` | 2 | 本文中的示例地址 |
   | `docs/RELEASE_NOTES_v1.0.0.md` | 1 | 许可证链接（占位符写作 `<你的用户名>`，请手动改） |
   | `.github/ISSUE_TEMPLATE/config.yml` | 1 | 「使用说明」链接 |

   用 VS Code 打开项目目录，按 <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>H</kbd> 全局替换最快；
   或在 PowerShell 中一次改完（UTF-8 无 BOM 写回，不会破坏中文）：

   ~~~powershell
   $old = '<你的GitHub用户名>'
   $new = '你的真实用户名'
   $utf8 = New-Object System.Text.UTF8Encoding($false)
   Get-ChildItem -Recurse -File | Where-Object { $_.Extension -in '.md', '.yml' } | ForEach-Object {
       $text = [System.IO.File]::ReadAllText($_.FullName)
       if ($text.Contains($old)) {
           [System.IO.File]::WriteAllText($_.FullName, $text.Replace($old, $new), $utf8)
           Write-Host "已更新 $($_.Name)"
       }
   }
   ~~~

   然后提交：

   ~~~powershell
   git add -A
   git status                     # 确认只有这 6 个文件被修改
   git commit -m "docs: 填入仓库地址，启用徽章"
   git push
   ~~~

   刷新页面后，顶部的 CI 徽章与 Release 徽章就会显示出来。

---

## 8. 发布 v1.0.0（Release，不涉及服务器）

Release 只是给某个提交打一个标签，并附上一段说明和一个可下载的压缩包。GitHub 会自动生成
`Source code (zip/tar.gz)`，**你不需要自己打包上传**（想要固定文件名时也可以额外上传自己的 zip）。

### 8.1 打标签

~~~powershell
git tag -a v1.0.0 -m "v1.0.0 首个公开版本"
git push origin v1.0.0
~~~

### 8.2 在网页上创建 Release

1. 仓库首页右侧 **Releases** → **Create a new release**（或 **Draft a new release**）。
2. **Choose a tag**：选择刚推送的 `v1.0.0`。
3. **Release title**：`v1.0.0 首个公开版本`。
4. **Describe this release**：把 [`docs/RELEASE_NOTES_v1.0.0.md`](RELEASE_NOTES_v1.0.0.md) 的正文整段复制进去
   （GitHub 支持 Markdown）。
5. 附件（可选）：如果你希望下载后是一个**固定名字**的包，可以把自己的 zip 拖进
   *Attach binaries by dropping them here*；否则留空即可，用户点 `Source code (zip)` 同样能下载。
6. 勾选 **Set as the latest release** → 点 **Publish release**。

发布完成后，`https://github.com/<你的用户名>/image-curve-crop/releases/latest` 就是给使用者的下载入口。

> ⚠️ **压缩包里不要放**：`.venv/`、`__pycache__/`、`裁切结果_1024/`、`crop_project.json`、
> 你自己的测试图片、任何密钥或 token。仓库里已有 `.gitignore`，用 `git archive` 或网页的
> `Source code (zip)` 下载都是干净的。

---

## 9. 完全不装 Git 的纯网页方案

**可以。** 首次发布 + 以后更新 + 发 Release，全部在浏览器里点鼠标完成，命令行一行都不用敲。
代价是没有本地版本库（不能本地回滚、不能先跑测试再提交），适合偶尔改改文档的项目。

### 9.1 网页上传的限制（先看能不能接受）

| 项目 | 网页上传 | 说明 |
| --- | --- | --- |
| 单次文件数 | 最多 100 个（一次拖拽） | 本项目共 51 个文件，分两批拖即可 |
| 单文件大小 | ≤ 25 MB | 本项目最大是 `docs/screenshot.png` 459 KB |
| 目录结构 | 拖文件夹会保留层级 | 拖之前确认没有 `.venv` 等多余目录 |
| `.gitignore` | **不生效** | 上传什么就传什么，不会自动过滤 |
| 隐藏文件（`.gitignore`、`.github`） | 拖拽常常带不上 | 需按 9.3 手工创建（8 个文件） |
| 历史记录 | 每次提交/编辑仍生成 commit | 可以在 Commits 页看历史 |
| 二进制替换 | 直接覆盖同名文件即可 | 会生成一条新提交 |

### 9.2 上传主文件（43 个）

1. 按第 4 章建一个**空仓库**（三个初始化选项都不勾选）。
2. 打开仓库首页，点 **Add file → Upload files**（或首页上的 *uploading an existing file* 链接）。
3. 分两批拖，比较稳：

   **第 1 批 —— 5 个文件夹**：`curve_crop`、`tests`、`tools`、`docs`、`demo_images`
   （直接把文件夹拖进上传区，浏览器会保留里面的层级）

   **第 2 批 —— 9 个根文件**：`run.py`、`requirements.txt`、`requirements-dev.txt`、
   `pytest.ini`、`conftest.py`、`README.md`、`LICENSE`、`CHANGELOG.md`、`CONTRIBUTING.md`

4. 页面底部 **Commit changes**，消息填 `chore: 初始化仓库，发布 v1.0.0`，直接提交到 `main`。
5. 若一次拖太多页面报错，就按文件夹拆成 3–4 次提交，效果一样。

> ⚠️ **网页上传不读 `.gitignore`。** 拖之前先确认项目目录里**没有**：
> `.venv/`、`__pycache__/`、`.pytest_cache/`、`裁切结果_1024/`、`crop_project.json`。
> 有就删掉再拖——否则这些文件会原样公开到仓库里（`.venv` 有几百 MB，会直接失败）。
> 当前交付给你的目录已经是干净的，直接用即可。

### 9.3 手工创建 8 个隐藏文件

拖拽通常带不上以 `.` 开头的文件和 `.github` 目录，逐个创建：

**Add file → Create new file**，在文件名框里**直接输入带路径的完整名字**
（输入 `/` 会自动创建文件夹），内容从本机对应文件复制粘贴：

| # | 文件名（原样输入） | 内容来自 |
| --- | --- | --- |
| 1 | `.gitignore` | `image-curve-crop/.gitignore` |
| 2 | `.gitattributes` | 同上 |
| 3 | `.editorconfig` | 同上 |
| 4 | `.github/workflows/tests.yml` | CI 配置，**必须一字不差**，否则 Actions 不运行 |
| 5 | `.github/ISSUE_TEMPLATE/bug_report.yml` | Bug 模板 |
| 6 | `.github/ISSUE_TEMPLATE/feature_request.yml` | 功能建议模板 |
| 7 | `.github/ISSUE_TEMPLATE/config.yml` | Issue 模板配置 |
| 8 | `.github/PULL_REQUEST_TEMPLATE.md` | PR 模板 |

每个文件点一次 **Commit changes** 即可（可以连续提交到 `main`）。
想少建几个也可以：第 4–8 项属于「锦上添花」，缺了不影响程序运行，只是没有 CI 和模板。

### 9.4 网页发布 v1.0.0（同样不需要 Git）

1. 仓库右侧 **Releases → Draft a new release**；
2. **Choose a tag** → 输入 `v1.0.0` → 点出现的 **Create new tag: v1.0.0 on publish**
   （没有 `git tag` 也能建标签）；
3. **Target**：`main`；
4. **Release title**：`v1.0.0 首个公开版本`；
5. **Describe this release**：粘贴 `docs/RELEASE_NOTES_v1.0.0.md` 全文；
6. 勾选 **Set as the latest release** → **Publish release**。

发布后 GitHub 自动生成 **Source code (zip)** —— 这就是给使用者的下载包，不需要任何服务器。

### 9.5 以后怎么改

| 想做的事 | 网页操作 |
| --- | --- |
| 改一个文件 | 打开文件 → 右上角铅笔 ✏️ → 编辑 → **Commit changes** |
| 加文件 / 替换文件 | **Add file → Upload files**，同名文件会被覆盖 |
| 删文件 | 打开文件 → 右上角 `…` → **Delete file** |
| 改 README 里的 `<你的GitHub用户名>` | 打开 `README.md` → 编辑 → 全部替换 → 提交（4 处） |
| 发新版本 | Releases → Draft a new release → 新 tag `v1.1.0` |

### 9.6 什么时候该装 Git（或 GitHub Desktop）

- 文件数超过 200，或需要批量移动 / 重命名目录（网页只能一个个来）；
- 想先在本地跑 `python -m pytest` 再推送；
- 需要回滚、分支、查看逐行 diff；
- 打算长期维护这个项目。

**不想敲命令的话**，装 [GitHub Desktop](https://desktop.github.com/) 就够了：
登录账号 → *Add existing repository* → 选中 `image-curve-crop` 目录 →
以后每次改动在界面上点 *Commit to main* + *Push origin*，同样是图形化操作，但拥有完整的本地版本库。

---

## 9b. 两种方案怎么选

| 情况 | 建议 |
| --- | --- |
| 只发布这一次，之后很少改 | 纯网页（第 9 章），最省事 |
| 会持续改代码 / 加功能 | GitHub Desktop（界面操作）或 Git 命令行（第 2–6 步） |
| 公司电脑装不了软件 | 只能纯网页 |

---

## 10. 之后如何更新版本

日常改动：

~~~powershell
git add .
git commit -m "feat: 支持 PNG 输入"
git push
~~~

发新版本（例如 1.1.0）：

1. 修改 `curve_crop/__init__.py` 中的 `__version__ = "1.1.0"`；
2. 在 `CHANGELOG.md` 顶部新增 `## [1.1.0] - 日期` 段落；
3. 提交并推送；
4. 打标签并发布：

   ~~~powershell
   git tag -a v1.1.0 -m "v1.1.0"
   git push origin v1.1.0
   ~~~

5. 到 **Releases → Draft a new release**，选择 `v1.1.0`，粘贴该版本说明，发布。

---

## 11. 发布前隐私检查清单

逐项确认后再执行 `git push`：

- [ ] 全文搜索密钥类关键字：`api_key`、`secret`、`password`、`token`、`AKIA`、`BEGIN PRIVATE KEY`；
- [ ] 搜索本机绝对路径：`C:\\Users\\`、`Desktop`、`/home/`；
- [ ] 搜索个人标识：真实姓名、手机号、邮箱、公司名、内网地址（`192.168.`、`10.`、`localhost:`）；
- [ ] 截图里没有用户名、任务栏、文件路径、客户图片（本项目 `docs/screenshot.png` 只含演示数据）；
- [ ] 演示图片 `demo_images/` 是用 `tools/make_demo_images.py` 生成的假图，不是真实业务数据；
- [ ] 仓库中不存在 `.env`、`*.key`、`*.pem`、`credentials*`、浏览器导出的 cookie 等文件；
- [ ] `.gitignore` 已覆盖 `.venv/`、`__pycache__/`、`crop_project.json`、`裁切结果_1024/`；
- [ ] `git status` 中没有意料之外的大文件。

**如果已经误提交了密钥**：立刻到对应平台**吊销（revoke）该密钥**（这是唯一有效的补救），
然后清理历史（`git filter-repo` 或 BFG），强制推送；只删文件不吊销 = 密钥仍然泄露。

---

## 12. 常见问题排查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `fatal: not a git repository` | 不在项目根目录 | `cd` 到含 `.git` 的目录（`image-curve-crop` 这一层） |
| `error: remote origin already exists` | 已经加过远程 | `git remote set-url origin <新地址>` |
| `! [rejected] main -> main (fetch first)` | 远程有本地没有的提交（常见于网页上建了 README） | `git pull --rebase origin main` 后再 push |
| `Updates were rejected because the remote contains work…` | 同上 | 同上；或改用 `--force-with-lease`（仅在确认远程内容可丢弃时） |
| `warning: LF will be replaced by CRLF` | Windows 换行符提示 | 无害；本项目 `.gitattributes` 已统一为 LF |
| 中文文件名显示成 `\344\276\213` | Git 转义 | `git config --global core.quotepath false` |
| 推送很慢或失败，提示文件过大 | 提交了 `demo_images` 以外的大文件 | `git rm --cached <文件>`、补进 `.gitignore`，再 `git commit --amend` |
| Actions 显示红色 ❌ | 测试未通过 | 点开日志看失败用例；本地先跑 `python -m pytest` 修好再 push |
| 徽章不显示 | README 里仍是 `<你的GitHub用户名>` | 替换占位符并提交 |
| 想改成私有仓库 | — | **Settings → General → Danger Zone → Change visibility**；注意私有仓库的 Actions 有额度限制 |

---

## 13. 关于「不涉及服务器」的确认

| 可能被误解的事 | 本项目的实际情况 |
| --- | --- |
| 是否需要买云服务器部署 | 不需要，程序在用户本机运行 |
| 是否需要域名 / HTTPS 证书 | 不需要 |
| 是否会上传用户图片 | 不会，代码中没有任何网络请求 |
| 是否需要数据库 | 不需要，状态保存在本地 `crop_project.json` |
| 是否使用 GitHub Pages / Actions 部署站点 | 不使用；Actions 只跑测试，不发布任何服务 |
| Release 附件是否需要自己搭建下载服务 | 不需要，GitHub 免费托管 |
