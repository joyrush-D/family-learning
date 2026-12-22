# 一起成长 · Family Learning v2

面向家庭的极简、以心理健康与内驱力为核心的 Web 学习助理（电脑与手机浏览器通用，零外部重框架，Python 标准库单进程运行）。

**唯一产品文档：[PRD.md](PRD.md)。** 产品目标、架构设计、验收边界统一维护。

## 核心使用体验（双输入极简闭环）

日常通知由微信群 / QQ 群在后台自动静默汇总；家长日常**只需做两个极简动作**：

1. **📷 拍试卷 / 选图** + **🎙️ 语音 / 一句话描述**（原生支持手机/电脑系统语音输入法，同时支持本地 WhisperKit ASR 按钮）
2. 小助手自动整理错题（附原图入 FSRS 复习队列），并生成 **2–3 道由易到难的「改进巩固新题」**（先热身超小步护自信，再变式巩固，参考答案仅家长可见）
3. 家长点 **1 下确认**，即可把巩固新题直接派到孩子的专属「成长营地」；孩子做完后自动点亮「成长墙」并更新复习节奏（全程绝不打百分比、不贴“粗心”标签、不标“已掌握”、无兄弟排名）。

## v2 极简分层架构

```text
family_learning/
├── server.py               # 极薄 HTTP/TLS 入口与鉴权（100% 兼容现有 41 个家长会话与孩子隔离 Cookie）
├── core/                   # 基础设施：config · db(0-DDL/48表兼容) · auth · storage · llm(识图/出题/ASR) · pdf · tls · backup
├── domains/
│   ├── inbox/              # 微信 + QQ NapCat 通知整合、掉线主动提醒、精简抽取 worker、今日清单投影
│   ├── assistant/          # 拍照+语音统一路由、阶梯巩固新题生成、英语音节听读与数学前置类比脚手架
│   ├── learning/           # 错题与进展记录、FSRS 复习优先级、全科标签、家庭复习日程
│   └── growth/             # SDT 心理动力与 14 天隐形适配、孩子端成长营地（严格脱敏与隐私隔离）
└── web/                    # 极简双端 Web（parent/ · child/ · login/），支持浏览器原生打印
```

根目录仅保留 5 个极薄 LaunchAgent 入口（`app.py`、`family_agent.py`、`family_backup.py`、`family_qq_napcat.py`、`family_collect.py`）与公开源码打包工具 `export_source.py`。

## 快速启动与验证

```bash
python3 -m unittest -v tests/test_v2_architecture.py
python3 app.py          # 默认 http://127.0.0.1:8765/（孩子端 /child/）
```

> 真实资料、配置、原件与日志只留家庭 `private/` 目录；公开 Git 与源码包只含经审查公开文件与虚构示例。软件验收通过不代表真实教学效果，需在家庭日常使用中持续观察。
