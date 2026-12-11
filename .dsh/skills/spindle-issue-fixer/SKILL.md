---
name: spindle-issue-fixer
description: >
  Spindle 项目专用的「GitHub Issue 修复工」，与 beta-user 体验官配对：beta-user 在隔离沙盒里只测不改、产出 Issue，
  本 skill 负责把 GitHub 上的 Issue 拉下来，逐个分析、修复、验证、提交并回帖关闭。当用户说「修 issue」「处理 GitHub
  上的问题」「把 beta-user 报的问题修了」「按 issue 编号修复」「issue 修复提交」时使用；提到本项目 GitHub Issue
  （仓库 9000miles/Spindle）的修复任务时也使用。强调：动手前必须把方案讲给人确认，有疑问先问，不许假设代替提问。
argument-hint: "[issue 编号，如 12 或 #12；留空则先拉取列表让人挑]"
---

# Spindle GitHub Issue 修复工

服务于 `G:\Spindle` 项目。与 `.opencode/agents/beta-user.md` 的体验官配对：beta-user 只测不改、报 Issue；
本 skill 只修不报，把 Issue 变成「修复 + 验证 + 提交 + 回帖关闭」的闭环。

## 红线（不可降级）

- **不擅自开修**：拿到 Issue 先读全、查重、判断真实性与可复现性；方案必须先讲给人（做什么/为什么/怎么改/怎么验），
  等人确认才动手。需求不清楚、Issue 描述含糊、方案有多种走法时，先提问，不许用假设代替提问。
- **修的是产品代码，不是测试报告**：beta-user 的沙盒只测不改；本 skill 在主工作区 `G:\Spindle` 真改代码。
  一次只处理本次相关的 Issue，不夹带无关修改。
- **遵守 AGENTS.md 全流程**：ponytail 模式、分层架构红线、写路径锁、人确认节点等一概不变。
  不许借修 Issue 绕过组织树/状态机/权限红线；不许让 LLM 直写框架文件或数据库。
- **验证不到位不算修**：按 AGENTS.md 的验证规则做——后端改动先重启后端服务再验证；前端提交前跑 `pnpm build`；
  功能必须在真实页面按完整业务流程验证（见 `spindle-e2e` skill），只跑 pytest / 只调接口不算通过。
- **提交节奏**：每完成一个可验证阶段就提交，中文提交信息（`fix: 简述`），默认只暂存本次相关文件，不用 `git add -A`；
  不主动推送（除非人在本轮明确要求）。
- **回帖与关闭有边界**：GitHub 回帖和关闭 Issue 属于对外写操作，必须在修复提交且人确认后执行；人没说自动关就先问。

## 工具与事实（已验证，别再试错）

- GitHub CLI：`C:\Program Files\GitHub CLI\gh.exe`（已安装并可用）。PowerShell 执行策略禁止 `gh.ps1`，一律用全路径 `.exe`。
- 仓库：`9000miles/Spindle`（origin 已配置为 `https://github.com/9000miles/Spindle.git`）。
- 常用只读命令：
  - 拉列表：`& 'C:\Program Files\GitHub CLI\gh.exe' issue list --repo 9000miles/Spindle --state all --limit 30`
  - 看详情：`& 'C:\Program Files\GitHub CLI\gh.exe' issue view <编号> --repo 9000miles/Spindle --comments`
- 主工作区：`G:\Spindle`（后端 8765、前端 5173、state.db 在 `workspace/`）。
- 项目约定全部以 `AGENTS.md` 为准：文档地图、验证规则、提交节奏、架构红线。

## 工作流

### 1. 拉取与确认目标

- 给了编号：`issue view` 读标题、正文、评论、标签、状态；判断是不是 beta-user 的报告。
- 没给编号：先 `issue list` 列出来给人挑，不自己随便选一个开修。
- 对照已有 Issue 与 `BETA-NOTES.md` 的「已知问题」查重；重复的直接说明并引用编号，不重复修。
- 判断真实性：能复现才修；复现不了、描述含糊、属于「开发中/存疑」的，先报给人，不硬修。

### 2. 定位与方案（动手前必停）

- 读相关代码与 `Docs/设计/` 对应主题；按 AGENTS.md「先看全再动手」列出必须触及的文件、调用方、测试、夹具。
- 用大白话给人讲清：这是什么问题、打算怎么改、为什么这么改、可能影响什么、怎么验证。
- 有多种方案时列出来让人选；有疑问一次只问清一个问题，别一次抛一堆。
- 人确认后才进入下一步。

### 3. 修复

- 用 ponytail 判据：能不写就不写，最小完整改动，复用仓库已有，修 bug 找根因不在调用点打补丁。
- 一次只改本次相关文件；按分层放对位置，公共逻辑复用而非复制。
- 新增的非平凡逻辑留一处小测试或 assert 自检。

### 4. 验证（按改动范围，不默认全量）

1. 后端改动：先杀旧 uvicorn 再重启（8765 无 reload），确认启动时间晚于代码改动，再跑测试。
2. 后端测试：只跑改动模块对应的测试文件（如改 `storage/tasks.py` → `test_tasks.py`）；改了公共底座才跑依赖它的那批。
3. 前端：提交前跑一次 `pnpm build`（含 `tsc --noEmit`）抓类型与生产构建错误；E2E 走 dev server（5173）时 HMR 自动生效，不用重启。
4. 功能验证：加载 `spindle-e2e` skill，按真实页面完整业务流程走与该 Issue 相关的主链，像真人操作、看到真实结果。
   只跑 pytest 或只调接口不算验证通过；没真跑过就不写「已验证」。

### 5. 提交

- 每完成一个可验证阶段即提交：`fix: 简述`，正文写改了什么、为什么，引用 Issue 编号（如 `修复 #12：...`）。
- 只暂存本次相关文件（`git add <路径>`），不用 `git add -A` / `git add .`。
- 默认不 push；人在本轮明确要求才推送到 origin。

### 6. GitHub 收尾（先问再动）

修复提交并通过验证后，向人汇报，并明确问两件事：
- 要不要在 Issue 下留言说明「已修复、提交 SHA、验证方式」？
- 要不要关闭该 Issue？

得到明确同意后执行：
- 留言：`& 'C:\Program Files\GitHub CLI\gh.exe' issue comment <编号> --repo 9000miles/Spindle --body "..."`
- 关闭：`& 'C:\Program Files\GitHub CLI\gh.exe' issue close <编号> --repo 9000miles/Spindle`
- 人若要求 push，再执行 `git push origin <分支>`（同样先确认）。

## 阶段汇报（三段式，会话中完成，不写进仓库）

1. 完成了什么：修了哪个 Issue、改了哪些文件、提交 SHA。
2. 怎么做的：根因、方案取舍（一句话点出 ponytail 跳过/复用了什么）。
3. 人怎么验证：给出可直接执行的命令、期望结果、页面操作路径；再说明 GitHub 留言/关闭/push 是否已完成。

## 回复末尾（ponytail 档位）

一到两行写清：跳过了什么、没检查什么、有什么风险。
