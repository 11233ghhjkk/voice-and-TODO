# 🎙️ 语音 Todo 提醒助手

用语音说出你的任务，AI（Claude Opus 4.6）自动解析时间和优先级，在指定时间推送提醒。

## 功能

- **语音识别**：浏览器 Web Speech API，支持中文连续识别
- **智能分析**：Claude Opus 4.6 + Adaptive Thinking 解析任务标题、描述、时间、优先级
- **自然语言时间**：支持"明天下午三点"、"两小时后"、"下周一早上"等表达
- **实时提醒**：Server-Sent Events 推送 + 浏览器 Notification API
- **Todo 管理**：完成、删除、清除已完成

## 快速开始

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=your_key_here
python app.py
```

浏览器访问 http://localhost:5000

## 使用方法

1. 点击麦克风按钮开始录音（或直接在文本框输入）
2. 说出你的任务，例如：
   - "明天下午两点开会，提醒我准备PPT"
   - "今晚九点记得给妈妈打电话"
   - "下周五前完成项目报告，高优先级"
3. 点击「分析并创建 Todo」
4. Claude 自动提取任务并在对应时间发送提醒

## 技术栈

- **后端**：Python Flask + APScheduler
- **AI**：Anthropic Claude Opus 4.6（Adaptive Thinking）
- **前端**：原生 JS + Web Speech API + SSE
- **存储**：JSON 文件

## 环境变量

| 变量 | 说明 |
|------|------|
| `ANTHROPIC_API_KEY` | Anthropic API 密钥（必填） |
