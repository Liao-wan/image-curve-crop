# 贡献指南

感谢你愿意参与改进！本文说明如何报告问题、提交代码以及本地验证。

## 1. 报告问题

- 先搜索 [Issues](https://github.com/<你的GitHub用户名>/image-curve-crop/issues)，确认不是重复问题。
- 使用仓库的 **Issue 模板**（Bug report / Feature request）提交。
- 缺陷请附带：Windows 版本、`python --version`、`pip list` 中 PySide6 / numpy / Pillow 的版本、
  复现步骤、完整报错信息。
- ⚠️ **请勿上传真实业务图片、客户资料、本机路径截图等个人或涉密信息**；
  复现问题请用 `tools/make_demo_images.py` 生成的假图，或自行打码。

## 2. 本地开发

~~~powershell
git clone https://github.com/<你的GitHub用户名>/image-curve-crop.git
cd image-curve-crop
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
~~~

运行与测试：

~~~powershell
python run.py demo_images        # 用演示图片启动
python -m pytest                 # 全部测试（离屏运行，无需显示器）
python -m pytest -m "not gui"    # 只跑非界面测试
python tools\smoke_gui.py        # 真实窗口冒烟测试
~~~

## 3. 代码约定

- **算法与界面解耦**：`geometry.py` / `planner.py` 不导入 Qt，可在无界面环境单独测试。
- **纯函数优先**：裁切规划、覆盖区间计算等逻辑写成纯函数，便于测试与复用。
- **坐标约定**：曲线点一律保存为 EXIF 校正后的原图像素坐标，缩放 / 平移 / 窗口变化都不得改动它们。
- **后台线程**：任何耗时操作（扫描、加载、规划、预览、导出）走 `QThread`，界面线程只做渲染。
- **输出安全**：不静默覆盖已有文件，不删除用户文件，不修改原图。
- 注释、文档、界面文案使用中文；缩进 4 空格，行尾 LF（见 `.editorconfig`）。

## 4. 提交 Pull Request

1. 从 `main` 拉出新分支：`git switch -c fix/xxx`；
2. 修改代码并补充或更新测试，确保 `python -m pytest` 全部通过；
3. 提交信息使用祈使句、说明「做了什么」，例如 `planner: 修复短曲线中心偏移`；
4. 推送分支并在 GitHub 上开 Pull Request，说明变更动机与验证方式；
5. CI（Actions）必须为绿色再合并。

## 5. 行为准则

请保持友善、就事论事，尊重不同经验水平的参与者；不接受人身攻击、歧视性言论或泄露他人隐私的内容。
