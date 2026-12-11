# beta-assets

跨轮测试资产，提交到 `beta-user` 分支。换机器时随分支一起带走。

| 文件/目录 | 用途 |
| --- | --- |
| `settings.yaml` | 沙盒全局模型配置模板（只许 NVIDIA，key 用环境变量引用） |
| `scripts/` | 可复用的一次性脚本（按需新建） |
| `seeds/` | 种子数据（按需新建） |
| `requests/` | 接口请求样本（按需新建） |

规矩：

- 不放密钥、令牌、本机绝对路径。
- 截图、日志、`state.db`、项目池放 `workspace/`，不进 Git。
- e2e 探针仍放 `frontend/e2e/`，不放这里。
